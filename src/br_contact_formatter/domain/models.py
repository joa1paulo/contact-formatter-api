"""Domain data models shared across parsing, merging, and export."""

from dataclasses import dataclass, field
from typing import Literal, NamedTuple

PhoneStatus = Literal["ok", "fixo", "invalido"]


class PhoneResult(NamedTuple):
    """Outcome of normalizing a raw phone value to Brazilian E.164."""

    status: PhoneStatus
    number: str | None
    reason: str = ""


class DiscardedRow(NamedTuple):
    """Row separated into landlines or invalid contacts."""

    name: str
    original: str
    reason: str


@dataclass
class ProcessingSummary:
    """Compact in-memory summary of a processed contact list."""

    total: int = 0
    duplicates: int = 0
    valid: dict[str, str] = field(default_factory=dict)  # E.164 (+55...) -> name
    landlines: list[DiscardedRow] = field(default_factory=list)
    invalid: list[DiscardedRow] = field(default_factory=list)
