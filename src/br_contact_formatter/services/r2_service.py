"""Service coordinating R2 Parquet storage operations under memory concurrency guards."""

import gc
import logging
import threading
from typing import BinaryIO

from br_contact_formatter.domain.models import ProcessingSummary
from br_contact_formatter.storage.r2_repository import R2Repository

_LOGGER = logging.getLogger("br_contact_formatter.r2")


class R2Service:
    """Thread-safe service wrapping R2Repository operations for low-memory containers."""

    def __init__(self, repository: R2Repository, job_lock: threading.Semaphore) -> None:
        self._repository = repository
        self._job_lock = job_lock

    def list_tags(self) -> list[str]:
        return self._repository.list_tags()

    def save_result(
        self,
        file_obj: BinaryIO,
        tag: str,
        file_type: str,
        *,
        has_header: bool = True,
    ) -> dict:
        with self._job_lock:
            try:
                return self._repository.save_result(
                    file_obj,
                    tag,
                    file_type,
                    has_header=has_header,
                )
            finally:
                gc.collect()

    def compact_in_background(self, slug: str) -> None:
        try:
            with self._job_lock:
                self._repository.compact_tag(slug)
        except Exception:
            _LOGGER.exception("Failed to compact R2 tag %s", slug)
        finally:
            gc.collect()

    def preview_tag(self, slug: str, *, limit: int = 20) -> dict:
        with self._job_lock:
            return self._repository.preview_tag(slug, limit=limit)

    def export_tag_csv(self, slug: str, destination: str) -> str:
        with self._job_lock:
            try:
                return self._repository.export_tag_csv(slug, destination)
            finally:
                gc.collect()

    def load_tag_contacts_summary(
        self,
        slug: str,
        *,
        max_rows: int | None = None,
    ) -> ProcessingSummary:
        return self._repository.load_tag_contacts_summary(slug, max_rows=max_rows)
