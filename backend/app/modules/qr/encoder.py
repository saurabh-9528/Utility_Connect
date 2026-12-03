"""Zero-dependency pure-Python QR Code (Byte mode, ECC Level L, V1-V6) SVG/PNG renderer."""

import struct
import zlib

# Version capacities (ECC Level L): (data_codewords, ec_codewords, alignment_centers)
_VERSION_SPECS: dict[int, tuple[int, int, tuple[int, ...]]] = {
    1: (19, 7, ()),
    2: (34, 10, (6, 18)),
    3: (55, 15, (6, 22)),
    4: (80, 20, (6, 26)),
    5: (108, 26, (6, 30)),
    6: (136, 36, (6, 34)),  # V6 uses 2 blocks of (68 data, 18 ec)
}


def _gf_init() -> tuple[list[int], list[int]]:
    exp = [0] * 512
    log = [0] * 256
    val = 1
    for i in range(255):
        exp[i] = val
        log[val] = i
        val <<= 1
        if val & 0x100:
            val ^= 0x11D
    for i in range(255, 512):
        exp[i] = exp[i - 255]
    return exp, log


_GF_EXP, _GF_LOG = _gf_init()


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        next_poly = [0] * (len(poly) + 1)
        factor = _GF_EXP[i]
        for j, coef in enumerate(poly):
            next_poly[j] ^= coef
            next_poly[j + 1] ^= _gf_mul(coef, factor)
        poly = next_poly
    return poly


def _rs_remainder(data: list[int], ec_len: int) -> list[int]:
    gen = _rs_generator(ec_len)
    rem = list(data) + [0] * ec_len
    for i in range(len(data)):
        coef = rem[i]
        if coef != 0:
            for j in range(1, len(gen)):
                rem[i + j] ^= _gf_mul(gen[j], coef)
    return rem[len(data) :]


def _select_version(byte_len: int) -> int:
    # Byte mode overhead: 4-bit mode + 8-bit length + 4-bit terminator = 2 bytes
    for ver in range(1, 7):
        data_cap = _VERSION_SPECS[ver][0]
        if byte_len + 2 <= data_cap:
            return ver
    raise ValueError("Payload exceeds maximum QR code capacity (134 bytes).")


def _build_codewords(payload: bytes, version: int) -> list[int]:
    data_cap, ec_total, _ = _VERSION_SPECS[version]
    bits: list[int] = []

    def _push(val: int, width: int) -> None:
        for shift in range(width - 1, -1, -1):
            bits.append((val >> shift) & 1)

    _push(0b0100, 4)  # Byte mode
    _push(len(payload), 8)
    for b in payload:
        _push(b, 8)

    max_bits = data_cap * 8
    _push(0, min(4, max_bits - len(bits)))
    while len(bits) % 8 != 0:
        bits.append(0)

    data_bytes = [sum(bits[i + j] << (7 - j) for j in range(8)) for i in range(0, len(bits), 8)]
    pad_cycle = (0xEC, 0x11)
    idx = 0
    while len(data_bytes) < data_cap:
        data_bytes.append(pad_cycle[idx % 2])
        idx += 1

    if version == 6:
        b1_data, b2_data = data_bytes[:68], data_bytes[68:]
        b1_ec = _rs_remainder(b1_data, 18)
        b2_ec = _rs_remainder(b2_data, 18)
        interleaved: list[int] = []
        for i in range(68):
            interleaved.extend((b1_data[i], b2_data[i]))
        for i in range(18):
            interleaved.extend((b1_ec[i], b2_ec[i]))
        return interleaved

    return data_bytes + _rs_remainder(data_bytes, ec_total)


def _place_finder(
    grid: list[list[bool | None]], reserved: list[list[bool]], r0: int, c0: int
) -> None:
    size = len(grid)
    for dr in range(-1, 8):
        for dc in range(-1, 8):
            r, c = r0 + dr, c0 + dc
            if not (0 <= r < size and 0 <= c < size):
                continue
            in_pattern = 0 <= dr <= 6 and 0 <= dc <= 6
            is_dark = in_pattern and (
                dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4)
            )
            grid[r][c] = is_dark
            reserved[r][c] = True


def _place_alignment(
    grid: list[list[bool | None]], reserved: list[list[bool]], r0: int, c0: int
) -> None:
    for dr in range(-2, 3):
        for dc in range(-2, 3):
            r, c = r0 + dr, c0 + dc
            is_dark = abs(dr) == 2 or abs(dc) == 2 or (dr == 0 and dc == 0)
            grid[r][c] = is_dark
            reserved[r][c] = True


def _write_format_info(grid: list[list[bool | None]], mask: int) -> None:
    # ECC Level L = 01, format bits = (01 << 3) | mask
    fmt = (0b01 << 3) | mask
    rem = fmt << 10
    for shift in range(14, 9, -1):
        if (rem >> shift) & 1:
            rem ^= 0x537 << (shift - 10)
    code = ((fmt << 10) | rem) ^ 0x5412

    size = len(grid)
    for i in range(15):
        bit = bool((code >> i) & 1)
        # Top-left copy
        if i < 6:
            grid[8][i] = bit
        elif i < 8:
            grid[8][i + 1] = bit
        elif i == 8:
            grid[7][8] = bit
        else:
            grid[14 - i][8] = bit

        # Split copy (bottom-left & top-right)
        if i < 7:
            grid[size - 1 - i][8] = bit
        else:
            grid[8][size - 15 + i] = bit


def encode_qr_matrix(data: str) -> list[list[bool]]:
    """Encode UTF-8 `data` into a boolean QR matrix (True = dark module)."""
    payload = data.encode("utf-8")
    version = _select_version(len(payload))
    size = 17 + 4 * version
    grid: list[list[bool | None]] = [[None] * size for _ in range(size)]
    reserved: list[list[bool]] = [[False] * size for _ in range(size)]

    _place_finder(grid, reserved, 0, 0)
    _place_finder(grid, reserved, 0, size - 7)
    _place_finder(grid, reserved, size - 7, 0)

    # Timing patterns
    for i in range(8, size - 8):
        dark = i % 2 == 0
        grid[6][i] = dark
        grid[i][6] = dark
        reserved[6][i] = True
        reserved[i][6] = True

    # Dark module & reserved format info cells
    grid[size - 8][8] = True
    reserved[size - 8][8] = True
    for i in range(9):
        if i != 6:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(8):
        reserved[8][size - 1 - i] = True
        reserved[size - 1 - i][8] = True

    # Alignment patterns (Version >= 2)
    centers = _VERSION_SPECS[version][2]
    for r in centers:
        for c in centers:
            if not reserved[r][c]:
                _place_alignment(grid, reserved, r, c)

    codewords = _build_codewords(payload, version)
    bit_stream: list[int] = []
    for cw in codewords:
        for shift in range(7, -1, -1):
            bit_stream.append((cw >> shift) & 1)

    # Place data bits in upward/downward zig-zag columns using Mask 0: (r + c) % 2 == 0
    bit_idx = 0
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not reserved[r][c]:
                    bit = bit_stream[bit_idx] if bit_idx < len(bit_stream) else 0
                    bit_idx += 1
                    masked = bit ^ (1 if (r + c) % 2 == 0 else 0)
                    grid[r][c] = bool(masked)
        col -= 2
        upward = not upward

    _write_format_info(grid, mask=0)
    return [[bool(cell) for cell in row] for row in grid]


def render_qr_svg(data: str, *, scale: int = 8, border: int = 4) -> str:
    """Render `data` as a crisp standalone SVG QR code."""
    matrix = encode_qr_matrix(data)
    dim = (len(matrix) + 2 * border) * scale
    rects: list[str] = []
    for r, row in enumerate(matrix):
        for c, dark in enumerate(row):
            if dark:
                x = (c + border) * scale
                y = (r + border) * scale
                rects.append(f'<rect x="{x}" y="{y}" width="{scale}" height="{scale}"/>')
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" '
        f'width="{dim}" height="{dim}" shape-rendering="crispEdges">'
        f'<rect width="100%" height="100%" fill="#ffffff"/>'
        f'<g fill="#0f172a">{"".join(rects)}</g>'
        f"</svg>"
    )


def render_qr_png(data: str, *, scale: int = 8, border: int = 4) -> bytes:
    """Render `data` as a valid 8-bit grayscale PNG QR code using stdlib zlib."""
    matrix = encode_qr_matrix(data)
    modules = len(matrix)
    dim = (modules + 2 * border) * scale

    raw_rows = bytearray()
    white_row = bytes([255] * dim)
    for _ in range(border * scale):
        raw_rows.append(0)
        raw_rows.extend(white_row)

    for row in matrix:
        scanline = bytearray([255] * (border * scale))
        for dark in row:
            val = 0 if dark else 255
            scanline.extend([val] * scale)
        scanline.extend([255] * (border * scale))
        for _ in range(scale):
            raw_rows.append(0)
            raw_rows.extend(scanline)

    for _ in range(border * scale):
        raw_rows.append(0)
        raw_rows.extend(white_row)

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", dim, dim, 8, 0, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    return (
        b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")
    )
