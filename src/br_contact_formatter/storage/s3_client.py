"""S3v4 path-style client configuration compatible with Cloudflare R2 and RustFS/MinIO."""

from dataclasses import dataclass
from urllib.parse import urlparse

from br_contact_formatter.config.settings import Settings
from br_contact_formatter.exceptions.domain_errors import R2NotConfiguredError
from br_contact_formatter.storage.tags import TAGS_PREFIX


@dataclass(frozen=True)
class R2Config:
    """Validated S3/R2 endpoint and credential configuration."""

    endpoint: str
    host: str
    use_ssl: bool
    bucket: str
    access_key: str
    secret_key: str
    duckdb_memory_limit: str
    duckdb_extension_dir: str


def resolve_r2_config(settings: Settings) -> R2Config:
    """Resolve and validate Cloudflare R2 or custom S3-compatible endpoint settings."""
    endpoint = settings.r2_endpoint_url.strip()
    account_id = settings.r2_account_id.strip()
    if not endpoint and account_id:
        endpoint = f"https://{account_id}.r2.cloudflarestorage.com"

    bucket = settings.r2_bucket_name.strip()
    access_key = settings.r2_access_key_id.strip()
    secret_key = settings.r2_secret_access_key.strip()

    missing = [
        name
        for name, value in (
            ("R2_BUCKET_NAME", bucket),
            ("R2_ACCESS_KEY_ID", access_key),
            ("R2_SECRET_ACCESS_KEY", secret_key),
            ("R2_ENDPOINT_URL ou R2_ACCOUNT_ID", endpoint),
        )
        if not value
    ]
    if missing:
        raise R2NotConfiguredError(
            "Configure as variáveis do armazenamento em nuvem: " + ", ".join(missing) + "."
        )

    parsed = urlparse(endpoint)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.path not in ("", "/"):
        raise R2NotConfiguredError(
            "R2_ENDPOINT_URL deve conter somente a URL base do endpoint S3."
        )

    return R2Config(
        endpoint=endpoint.rstrip("/"),
        host=parsed.netloc,
        use_ssl=parsed.scheme == "https",
        bucket=bucket,
        access_key=access_key,
        secret_key=secret_key,
        duckdb_memory_limit=settings.duckdb_memory_limit.strip() or "160MB",
        duckdb_extension_dir=settings.duckdb_extension_dir.strip(),
    )


def create_s3_client(config: R2Config):
    """Build a boto3 S3 client configured with S3v4 signing and path-style addressing."""
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        endpoint_url=config.endpoint,
        region_name="auto",
        aws_access_key_id=config.access_key,
        aws_secret_access_key=config.secret_key,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def list_parquet_objects(s3_client, bucket: str, prefix: str) -> list[str]:
    """Return all .parquet object keys under a prefix."""
    paginator = s3_client.get_paginator("list_objects_v2")
    keys: list[str] = []
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        keys.extend(
            item["Key"]
            for item in page.get("Contents", [])
            if item["Key"].endswith(".parquet")
        )
    return keys


def list_tag_slugs(s3_client, bucket: str) -> list[str]:
    """List tag folder prefixes under tags/ without reading any Parquet objects."""
    paginator = s3_client.get_paginator("list_objects_v2")
    tags: set[str] = set()
    for page in paginator.paginate(Bucket=bucket, Prefix=TAGS_PREFIX, Delimiter="/"):
        for common_prefix in page.get("CommonPrefixes", []):
            slug = common_prefix["Prefix"][len(TAGS_PREFIX) :].rstrip("/")
            if slug:
                tags.add(slug)
    return sorted(tags)
