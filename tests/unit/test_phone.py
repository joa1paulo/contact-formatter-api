"""Unit tests for Brazilian phone normalization to E.164."""

import pytest

from br_contact_formatter.domain.phone import normalize_br_phone


@pytest.mark.parametrize(
    ("raw", "expected_status", "expected_number"),
    [
        ("(34) 99123-4567", "ok", "+5534991234567"),
        ("34991234567", "ok", "+5534991234567"),
        ("+55 34 99123-4567", "ok", "+5534991234567"),
        ("5534991234567", "ok", "+5534991234567"),
        ("(34) 9123-4567", "ok", "+5534991234567"),
        ("034 9123 4567", "ok", "+5534991234567"),
        ("(55) 99123-4567", "ok", "+5555991234567"),
        ("5511900001001.0", "ok", "+5511900001001"),
        ("5511900001001,0", "ok", "+5511900001001"),
        ('="5511900001001"', "ok", "+5511900001001"),
        ("0055 34 99123-4567", "ok", "+5534991234567"),
        ("(34) 3234-5678", "fixo", None),
        ("(34) 99123-45", "invalido", None),
        ("(00) 99123-4567", "invalido", None),
        ("(34) 89123-4567", "invalido", None),
        ("", "invalido", None),
        ("   ", "invalido", None),
        (None, "invalido", None),
        ("5.5119000010E+12", "invalido", None),
        ("+1 415 555 2671", "invalido", None),
        ("0034 91 123 4567", "invalido", None),
        ("(21) 0123-4567", "invalido", None),
        ("(21) 1234-5678", "invalido", None),
        ("sem telefone", "invalido", None),
        ("34991234567 / 34988887777", "invalido", None),
    ],
)
def test_normalize_br_phone(raw: object, expected_status: str, expected_number: str | None) -> None:
    result = normalize_br_phone(raw)
    assert (result.status, result.number) == (expected_status, expected_number)


def test_discard_reasons_are_descriptive() -> None:
    assert normalize_br_phone("").reason == "vazio"
    assert normalize_br_phone("+1 415 555 2671").reason == "código de país diferente de +55"
    assert "notação científica" in normalize_br_phone("5.5E+12").reason
    assert normalize_br_phone("(34) 3234-5678").reason == "telefone fixo"
