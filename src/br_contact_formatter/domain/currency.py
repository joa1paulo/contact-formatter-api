"""Brazilian Real (BRL) currency parsing in integer cents and MMM.RRR,CC formatting."""

import re

_CURRENCY_RE = re.compile(
    r"^(?P<s1>[-+]?)\s*(?P<rs>R\s?\$)?\s*(?P<s2>[-+]?)\s*(?P<num>\d[\d.,]*)$",
    re.IGNORECASE,
)
MAX_INTEGER_DIGITS = 15


def _valid_thousand_groups(text: str, separator: str) -> bool:
    """Validate thousand grouping such as 1.234.567 (no leading zeros)."""
    groups = text.split(separator)
    first = groups[0]
    if not (1 <= len(first) <= 3) or (len(first) > 1 and first[0] == "0") or first == "0":
        return False
    return first.isdigit() and all(len(group) == 3 and group.isdigit() for group in groups[1:])


def parse_currency_value(raw: object) -> tuple[int, bool] | None:
    """Parse raw cell text into (cents, has_monetary_evidence) or None if not currency.

    has_monetary_evidence is True when 'R$' or decimal digits are present, helping
    column detection avoid confusing plain integer IDs/quantities with BRL amounts.
    """
    text = str(raw if raw is not None else "").strip()
    if not text:
        return None

    accounting_negative = text.startswith("(") and text.endswith(")")
    if accounting_negative:
        text = text[1:-1].strip()

    match = _CURRENCY_RE.match(text)
    if not match:
        return None

    signs = match["s1"] + match["s2"]
    if len(signs) > 1 or (accounting_negative and signs):
        return None

    num = match["num"]
    negative = accounting_negative or signs == "-"

    last_sep_idx = max(num.rfind("."), num.rfind(","))
    if last_sep_idx == -1:
        integer_part, fraction_part = num, ""
    else:
        head, tail = num[:last_sep_idx], num[last_sep_idx + 1 :]
        sep = num[last_sep_idx]
        if len(tail) in (1, 2):
            if sep in head:
                return None
            other = "," if sep == "." else "."
            if other in head and not _valid_thousand_groups(head, other):
                return None
            integer_part, fraction_part = head.replace(other, ""), tail
        elif len(tail) == 3:
            other = "," if sep == "." else "."
            if other in num or not _valid_thousand_groups(num, sep):
                return None
            integer_part, fraction_part = num.replace(sep, ""), ""
        else:
            return None

    if not integer_part or len(integer_part) > MAX_INTEGER_DIGITS:
        return None

    cents = int(integer_part) * 100 + (int(fraction_part.ljust(2, "0")) if fraction_part else 0)
    has_evidence = bool(match["rs"]) or bool(fraction_part)
    return (-cents if negative else cents), has_evidence


def format_brl(cents: int) -> str:
    """Format integer cents into standard Brazilian format MMM.RRR,CC."""
    sign = "-" if cents < 0 else ""
    reais, remainder = divmod(abs(cents), 100)
    return f"{sign}{reais:,}".replace(",", ".") + f",{remainder:02d}"
