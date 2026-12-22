"""Zero-copy streaming merge between already-contacted and primary contact summaries."""

from collections.abc import Iterator
from itertools import chain

from br_contact_formatter.domain.models import DiscardedRow, ProcessingSummary


class MergeResult:
    """Streaming view over the difference and union of two ProcessingSummary objects."""

    def __init__(self, contacted: ProcessingSummary, primary: ProcessingSummary) -> None:
        self.contacted = contacted
        self.primary = primary
        already = contacted.valid
        self.already_contacted_count = sum(1 for number in primary.valid if number in already)
        self.new_count = len(primary.valid) - self.already_contacted_count
        self.merged_count = len(already) + self.new_count

    @property
    def total_duplicates(self) -> int:
        return self.contacted.duplicates + self.primary.duplicates

    def iter_new(self) -> Iterator[tuple[str, str]]:
        """Yield (e164_number, name) for contacts present only in the primary list."""
        already = self.contacted.valid
        for number, name in self.primary.valid.items():
            if number not in already:
                yield number, name

    def iter_already_contacted(self) -> Iterator[tuple[str, str]]:
        """Yield (e164_number, name) for primary contacts already in the contacted list."""
        already = self.contacted.valid
        for number, name in self.primary.valid.items():
            if number in already:
                yield number, name

    def iter_merged(self) -> Iterator[tuple[str, str]]:
        """Yield deduplicated union: contacted first (filling missing names from primary), then new."""
        primary_names = self.primary.valid
        for number, name in self.contacted.valid.items():
            yield number, name or primary_names.get(number, "")
        yield from self.iter_new()

    def iter_landlines(self) -> Iterator[DiscardedRow]:
        return chain(self.contacted.landlines, self.primary.landlines)

    def iter_invalid(self) -> Iterator[DiscardedRow]:
        return chain(self.contacted.invalid, self.primary.invalid)


def merge_summaries(contacted: ProcessingSummary, primary: ProcessingSummary) -> MergeResult:
    """Cross-reference two processed summaries using normalized E.164 phone numbers."""
    return MergeResult(contacted=contacted, primary=primary)
