"""Brazilian mobile phone normalization to E.164 (+55DDD9XXXXXXXX)."""

import re

from br_contact_formatter.domain.models import PhoneResult

VALID_DDDS: frozenset[int] = frozenset(
    {
        *range(11, 20),
        21,
        22,
        24,
        27,
        28,
        *range(31, 36),
        37,
        38,
        *range(41, 50),
        51,
        53,
        54,
        55,
        *range(61, 70),
        71,
        73,
        74,
        75,
        77,
        79,
        *range(81, 90),
        *range(91, 100),
    }
)

_SCIENTIFIC_RE = re.compile(r"\d+(?:[.,]\d+)?[eE][+-]?\d+")
_DECIMAL_RE = re.compile(r"(\d+)[.,]0+")
_NON_DIGIT_RE = re.compile(r"[^0-9]")


def normalize_br_phone(raw: object) -> PhoneResult:
    """Normalize a Brazilian phone string into E.164 or classify as landline/invalid."""
    text = str(raw if raw is not None else "").strip()
    if not text:
        return PhoneResult("invalido", None, "vazio")

    if text.isascii() and text.isdigit():
        digits = text
    else:
        # Excel scientific notation (e.g. 5.5E+12) permanently loses trailing digits
        if _SCIENTIFIC_RE.fullmatch(text):
            return PhoneResult("invalido", None, "notação científica (o Excel cortou os dígitos)")

        decimal_match = _DECIMAL_RE.fullmatch(text)
        if decimal_match:
            text = decimal_match.group(1)

        digits = _NON_DIGIT_RE.sub("", text)

    if not digits:
        return PhoneResult("invalido", None, "sem dígitos")

    # Reject non-Brazilian international prefixes (+1..., 0034...)
    if (text.startswith("+") and not digits.startswith("55")) or (
        text.startswith("00") and not digits.startswith("0055")
    ):
        return PhoneResult("invalido", None, "código de país diferente de +55")

    digits = digits.lstrip("0")

    # Strip Brazilian country code 55 when present (55 + DDD + 8 or 9 digits)
    if len(digits) in (12, 13) and digits.startswith("55"):
        digits = digits[2:]

    if len(digits) not in (10, 11):
        return PhoneResult("invalido", None, "tamanho fora do padrão")

    ddd, subscriber = digits[:2], digits[2:]
    if int(ddd) not in VALID_DDDS:
        return PhoneResult("invalido", None, "DDD inexistente")

    if len(subscriber) == 8:
        if subscriber[0] in "6789":
            subscriber = "9" + subscriber
        elif subscriber[0] in "2345":
            return PhoneResult("fixo", None, "telefone fixo")
        else:
            return PhoneResult("invalido", None, "número inexistente")
    elif subscriber[0] != "9":
        return PhoneResult("invalido", None, "celular deve começar com 9")

    return PhoneResult("ok", f"+55{ddd}{subscriber}")
