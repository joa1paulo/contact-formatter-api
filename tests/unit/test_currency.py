"""Unit tests for BRL currency parsing and formatting."""

import pytest

from br_contact_formatter.domain.currency import format_brl, parse_currency_value


@pytest.mark.parametrize(
    ("raw", "expected_cents"),
    [
        ("R$ 1.234,56", 123456),
        ("R$1234,56", 123456),
        ("r$ 1.234.567,89", 123456789),
        ("1.234,56", 123456),
        ("1234,56", 123456),
        ("1234.56", 123456),
        ("1,234.56", 123456),
        ("1234,5", 123450),
        ("1234.5", 123450),
        ("0,50", 50),
        ("R$ 0,05", 5),
        ("1234", 123400),
        ("R$ 15", 1500),
        ("1.234", 123400),
        ("1,234", 123400),
        ("1.234.567", 123456700),
        ("-1.234,56", -123456),
        ("R$ -1.234,56", -123456),
        ("-R$ 1.234,56", -123456),
        ("(1.234,56)", -123456),
        ("  R$ 99,90  ", 9990),
        ("+10,00", 1000),
        ("999.999,99", 99999999),
    ],
)
def test_parse_valid_currency_values(raw: str, expected_cents: int) -> None:
    parsed = parse_currency_value(raw)
    assert parsed is not None
    assert parsed[0] == expected_cents


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        None,
        "abc",
        "R$",
        "12/05/2026",
        "10%",
        "123.456.789-01",
        "38400-000",
        "a@b.com",
        "1.234.56",
        "1,234,56",
        "1234.5678",
        "12,",
        "0.123",
        "01.234",
        "1.23.456",
        "12 34",
        "R$ 1,2,3",
        "5511900001001000000",
        "--5",
        "1e5",
        "(1.234,56",
        "(-1.234,56)",
    ],
)
def test_reject_non_currency_values(raw: object) -> None:
    assert parse_currency_value(raw) is None


def test_monetary_evidence_distinguishes_money_from_plain_integers() -> None:
    assert parse_currency_value("1234.56") == (123456, True)
    assert parse_currency_value("R$ 15") == (1500, True)
    assert parse_currency_value("0,5") == (50, True)
    assert parse_currency_value("1234") == (123400, False)
    assert parse_currency_value("1.234") == (123400, False)


@pytest.mark.parametrize(
    ("cents", "expected"),
    [
        (0, "0,00"),
        (5, "0,05"),
        (50, "0,50"),
        (100, "1,00"),
        (123456, "1.234,56"),
        (99999999, "999.999,99"),
        (123456789, "1.234.567,89"),
        (-123456, "-1.234,56"),
    ],
)
def test_format_brl_and_roundtrip(cents: int, expected: str) -> None:
    formatted = format_brl(cents)
    assert formatted == expected
    reparsed = parse_currency_value(formatted)
    assert reparsed is not None and reparsed[0] == cents
