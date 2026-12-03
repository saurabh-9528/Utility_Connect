"""Unit tests for the initial Admin bootstrap CLI (mocked AsyncSession, no live DB)."""

import uuid
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.exc import IntegrityError, OperationalError

from app.core.security import hash_password, verify_password
from app.modules.auth.models import User, UserRole
from app.modules.auth.seed import main, seed_admin_user


def _scalar_result(value: object) -> MagicMock:
    res = MagicMock()
    res.scalar_one_or_none.return_value = value
    return res


def _make_mock_db(existing_user: User | None = None) -> AsyncMock:
    db = AsyncMock()
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    db.execute = AsyncMock(return_value=_scalar_result(existing_user))
    return db


def _make_user(
    *,
    email: str = "admin@example.com",
    role: UserRole = UserRole.ADMIN,
    password: str = "OriginalPassword!123",
    is_active: bool = True,
) -> User:
    return User(
        id=uuid.uuid4(),
        email=email,
        password_hash=hash_password(password),
        full_name="Existing User",
        role=role.value,
        is_active=is_active,
    )


async def test_seed_admin_creates_active_admin_with_argon2_and_preserves_whitespace() -> None:
    """Seed normalizes email, hashes password with Argon2id, preserves whitespace, and commits."""
    db = _make_mock_db(None)
    raw_password = "  Strong Admin Pass! 123  "

    result = await seed_admin_user(
        db,
        email="  Admin.Bootstrap@Example.COM ",
        full_name="  System Administrator  ",
        password=raw_password,
    )

    assert result.status == "created"
    assert result.email == "admin.bootstrap@example.com"
    db.add.assert_called_once()
    added = db.add.call_args.args[0]
    assert isinstance(added, User)
    assert added.email == "admin.bootstrap@example.com"
    assert added.full_name == "System Administrator"
    assert added.role == UserRole.ADMIN.value
    assert added.is_active is True
    assert added.password_hash.startswith("$argon2id$")
    assert added.password_hash != raw_password
    assert verify_password(raw_password, added.password_hash) is True
    db.commit.assert_awaited_once()
    db.rollback.assert_not_awaited()


async def test_seed_admin_idempotent_on_existing_admin_and_staff_without_overwrite() -> None:
    """Existing ADMIN or STAFF accounts are never overwritten, promoted, or mutated."""
    existing_admin = _make_user(email="admin@example.com", role=UserRole.ADMIN)
    original_hash = existing_admin.password_hash
    db_admin = _make_mock_db(existing_admin)

    res_admin = await seed_admin_user(
        db_admin,
        email="ADMIN@example.com",
        full_name="Different Name",
        password="NewPassword!1234",
    )
    assert res_admin.status == "already_exists"
    assert existing_admin.password_hash == original_hash
    assert existing_admin.full_name == "Existing User"
    db_admin.add.assert_not_called()
    db_admin.commit.assert_not_awaited()

    existing_staff = _make_user(
        email="staff@example.com", role=UserRole.STAFF, is_active=False
    )
    staff_hash = existing_staff.password_hash
    db_staff = _make_mock_db(existing_staff)

    res_staff = await seed_admin_user(
        db_staff,
        email="staff@example.com",
        full_name="Promoted Name",
        password="NewPassword!1234",
    )
    assert res_staff.status == "already_exists"
    assert existing_staff.role == UserRole.STAFF.value
    assert existing_staff.is_active is False
    assert existing_staff.password_hash == staff_hash
    db_staff.add.assert_not_called()
    db_staff.commit.assert_not_awaited()


async def test_seed_admin_repeated_execution_does_not_overwrite() -> None:
    """Second execution against the created user returns already_exists without mutation."""
    created_users: dict[str, User] = {}

    def _add(user: User) -> None:
        created_users[user.email] = user

    db = AsyncMock()
    db.add = MagicMock(side_effect=_add)
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[_scalar_result(None), _scalar_result(None)]
    )

    first = await seed_admin_user(
        db, email="ops@example.com", full_name="Ops Admin", password="FirstPassword!123"
    )
    assert first.status == "created"
    stored = created_users["ops@example.com"]
    first_hash = stored.password_hash

    db.execute = AsyncMock(return_value=_scalar_result(stored))
    second = await seed_admin_user(
        db, email="ops@example.com", full_name="Changed", password="SecondPassword!123"
    )
    assert second.status == "already_exists"
    assert stored.password_hash == first_hash
    assert db.commit.await_count == 1


async def test_seed_admin_handles_integrity_error_and_db_failure_with_rollback() -> None:
    """IntegrityError rolls back and returns already_exists; DB errors roll back and raise."""
    db_race = _make_mock_db(None)
    db_race.commit = AsyncMock(
        side_effect=IntegrityError("INSERT INTO users ...", {}, Exception("duplicate key"))
    )
    res_race = await seed_admin_user(
        db_race, email="race@example.com", full_name="Race Admin", password="RacePassword!123"
    )
    assert res_race.status == "already_exists"
    db_race.rollback.assert_awaited_once()

    db_err = _make_mock_db(None)
    db_err.commit = AsyncMock(
        side_effect=OperationalError("SELECT 1", {}, Exception("db down"))
    )
    with pytest.raises(OperationalError):
        await seed_admin_user(
            db_err, email="err@example.com", full_name="Err Admin", password="ErrPassword!1234"
        )
    db_err.rollback.assert_awaited_once()


@pytest.mark.parametrize(
    "bad_password",
    [
        "short11char",
        "x" * 129,
    ],
)
async def test_seed_admin_rejects_out_of_bounds_passwords(bad_password: str) -> None:
    """Passwords shorter than 12 or longer than 128 characters are rejected before DB access."""
    db = _make_mock_db(None)
    with pytest.raises(ValueError, match="12 and 128"):
        await seed_admin_user(
            db, email="admin@example.com", full_name="Admin", password=bad_password
        )
    db.execute.assert_not_awaited()
    db.commit.assert_not_awaited()


def test_cli_refuses_non_interactive_terminal_and_password_flag(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """CLI rejects non-TTY stdin and refuses --password CLI arguments."""
    with pytest.raises(SystemExit) as exc_arg:
        main(["--email", "a@b.com", "--full-name", "Admin", "--password", "secret"])
    assert exc_arg.value.code == 2

    with patch("app.modules.auth.seed.sys.stdin") as mock_stdin:
        mock_stdin.isatty.return_value = False
        code = main(["--email", "admin@example.com", "--full-name", "Admin"])

    assert code == 1
    captured = capsys.readouterr()
    assert "Interactive terminal is required" in captured.err


def test_cli_password_mismatch_and_secret_redaction_and_engine_disposal(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """CLI rejects mismatched passwords, disposes engine on DB error, and never leaks secrets."""
    secret_pw = "SuperSecretBootstrap!99"

    with (
        patch("app.modules.auth.seed.sys.stdin") as mock_stdin,
        patch(
            "app.modules.auth.seed.getpass.getpass",
            side_effect=[secret_pw, "DifferentPassword!99"],
        ),
    ):
        mock_stdin.isatty.return_value = True
        code_mismatch = main(["--email", "admin@example.com", "--full-name", "Admin"])

    assert code_mismatch == 1
    err_out = capsys.readouterr().err
    assert "does not match" in err_out
    assert secret_pw not in err_out

    # Test engine disposal and sanitized output on DB error
    mock_db = _make_mock_db(None)
    mock_db.commit = AsyncMock(
        side_effect=OperationalError(
            "postgresql+asyncpg://postgres:SUPER_SECRET_DB_PASS@127.0.0.1:5433/utility_connect",
            {},
            Exception("connection lost"),
        )
    )

    @asynccontextmanager
    async def _fake_session_cm():
        yield mock_db

    with (
        patch("app.modules.auth.seed.sys.stdin") as mock_stdin,
        patch("app.modules.auth.seed.getpass.getpass", side_effect=[secret_pw, secret_pw]),
        patch("app.modules.auth.seed.get_settings", return_value=MagicMock()),
        patch("app.modules.auth.seed.get_session_factory", return_value=_fake_session_cm),
        patch("app.modules.auth.seed.dispose_engine", new=AsyncMock()) as mock_dispose,
    ):
        mock_stdin.isatty.return_value = True
        code_db_err = main(["--email", "admin@example.com", "--full-name", "Admin"])

    assert code_db_err == 1
    mock_dispose.assert_awaited_once()
    captured = capsys.readouterr()
    assert "OperationalError" in captured.err
    assert secret_pw not in captured.err + captured.out
    assert "SUPER_SECRET_DB_PASS" not in captured.err + captured.out
    assert "$argon2id$" not in captured.err + captured.out


def test_cli_happy_path_disposes_engine_and_never_leaks_password(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """CLI creates Admin user via mocked session factory, disposes engine, and hides password."""
    secret_pw = "ValidBootstrapPass!2026"
    mock_db = _make_mock_db(None)

    @asynccontextmanager
    async def _fake_session_cm():
        yield mock_db

    with (
        patch("app.modules.auth.seed.sys.stdin") as mock_stdin,
        patch("app.modules.auth.seed.getpass.getpass", side_effect=[secret_pw, secret_pw]),
        patch("app.modules.auth.seed.get_settings", return_value=MagicMock()),
        patch("app.modules.auth.seed.get_session_factory", return_value=_fake_session_cm),
        patch("app.modules.auth.seed.dispose_engine", new=AsyncMock()) as mock_dispose,
    ):
        mock_stdin.isatty.return_value = True
        code = main(["--email", "  Boot.Admin@Example.com ", "--full-name", "Boot Admin"])

    assert code == 0
    mock_dispose.assert_awaited_once()
    mock_db.commit.assert_awaited_once()
    captured = capsys.readouterr()
    assert "boot.admin@example.com" in captured.out
    assert secret_pw not in captured.out + captured.err
    assert "$argon2id$" not in captured.out + captured.err
