"""Tag slug normalization and validation for S3/R2 object prefixes."""

import re
import unicodedata

from br_contact_formatter.exceptions.domain_errors import BadRequestError

TAGS_PREFIX = "tags/"
_SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
MAX_TAG_LENGTH = 80


def normalize_tag(tag: str) -> str:
    """Convert user-provided tag name into a safe lowercase ASCII slug."""
    ascii_text = unicodedata.normalize("NFKD", tag).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    if not slug:
        raise BadRequestError("Informe uma tag com pelo menos uma letra ou número.")
    if len(slug) > MAX_TAG_LENGTH:
        raise BadRequestError("A tag pode ter no máximo 80 caracteres.")
    return slug


def validate_slug(slug: str) -> str:
    """Validate an already-normalized slug before using it in S3 keys."""
    if len(slug) > MAX_TAG_LENGTH or not _SLUG_RE.fullmatch(slug):
        raise BadRequestError("Tag inválida.")
    return slug


def tag_prefix(slug: str) -> str:
    """Build the S3/R2 key prefix for a tag (must remain 'tags/{slug}/' for prod compatibility)."""
    return f"{TAGS_PREFIX}{validate_slug(slug)}/"
