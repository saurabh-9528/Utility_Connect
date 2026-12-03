"""Unit tests for CSV formula-injection escaping and analytics helpers."""

from app.modules.analytics.service import sanitize_csv_cell


def test_sanitize_csv_cell_escapes_formula_prefixes() -> None:
    assert sanitize_csv_cell(None) == ""
    assert sanitize_csv_cell("normal_value") == "normal_value"
    assert sanitize_csv_cell(1234) == "1234"
    assert sanitize_csv_cell("=CMD|'/C calc'!A0") == "'=CMD|'/C calc'!A0"
    assert sanitize_csv_cell("+1+1") == "'+1+1"
    assert sanitize_csv_cell("-2+3") == "'-2+3"
    assert sanitize_csv_cell("@SUM(1,2)") == "'@SUM(1,2)"
    assert sanitize_csv_cell("\tcmd") == "'\tcmd"
    assert sanitize_csv_cell("\rcmd") == "'\rcmd"
