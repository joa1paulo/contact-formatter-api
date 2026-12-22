"""Cloudflare R2 Parquet repository: save, compact, preview, export, and tag cross-reference."""

import csv
import io
import itertools
import os
import tempfile
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

from br_contact_formatter.config.settings import Settings
from br_contact_formatter.domain.models import ProcessingSummary
from br_contact_formatter.domain.phone import normalize_br_phone
from br_contact_formatter.exceptions.domain_errors import (
    BadRequestError,
    IncompatibleKeyError,
    RowLimitExceededError,
    TagNotFoundError,
)
from br_contact_formatter.io.analyzer import analyze_spreadsheet
from br_contact_formatter.io.reader import detect_delimiter
from br_contact_formatter.storage.duckdb_engine import (
    INTERNAL_COLUMNS_CASEFOLD,
    PHONE_KEY_NAME,
    create_batch_parquet,
    deduplicated_query,
    open_duckdb_connection,
    read_key_columns,
    sql_identifier,
)
from br_contact_formatter.storage.s3_client import (
    R2Config,
    create_s3_client,
    list_parquet_objects,
    list_tag_slugs,
    resolve_r2_config,
)
from br_contact_formatter.storage.tags import normalize_tag, tag_prefix, validate_slug

MAX_BATCHES_BEFORE_COMPACTION = 15
_FETCH_CHUNK_SIZE = 5_000


def normalize_columns(columns: list[str]) -> list[str]:
    """Ensure unique, non-empty, non-reserved column headers."""
    result: list[str] = []
    seen: set[str] = set()
    for idx, original in enumerate(columns):
        base = original.strip() or f"Coluna {idx + 1}"
        name = base
        suffix = 2
        while name.casefold() in seen:
            name = f"{base} ({suffix})"
            suffix += 1
        if name.casefold() in INTERNAL_COLUMNS_CASEFOLD:
            raise BadRequestError(
                f"O nome de coluna '{name}' é reservado pelo armazenamento."
            )
        result.append(name)
        seen.add(name.casefold())
    return result


def normalize_csv_for_parquet(source: BinaryIO, destination: str, *, has_header: bool) -> list[str]:
    """Re-encode any CSV (comma, semicolon, or tab delimited) into UTF-8 comma CSV for DuckDB."""
    source.seek(0)
    probe = source.read(65536)
    source.seek(0)
    delimiter = detect_delimiter(probe.decode("utf-8-sig", errors="ignore"))

    text_wrapper = io.TextIOWrapper(source, encoding="utf-8-sig", newline="")
    try:
        reader = csv.reader(text_wrapper, delimiter=delimiter)
        first = next(reader, None)
        if first is None:
            raise BadRequestError(
                "O arquivo formatado está vazio e não possui colunas para salvar."
            )
        if has_header:
            names = normalize_columns(first)
            data_rows = reader
        else:
            names = [f"Coluna {i + 1}" for i in range(len(first))]
            data_rows = itertools.chain([first], reader)

        with open(destination, "w", encoding="utf-8", newline="") as out_file:
            writer = csv.writer(out_file, lineterminator="\n")
            writer.writerow(names)
            writer.writerows(data_rows)
        return names
    except csv.Error as exc:
        raise BadRequestError(f"Não foi possível ler o CSV formatado: {exc}") from exc
    finally:
        text_wrapper.detach()


def _detect_phone_column_index(csv_path: str, columns: list[str]) -> int:
    with open(csv_path, "rb") as file_obj:
        analysis = analyze_spreadsheet(file_obj)
    if analysis is None:
        raise BadRequestError("Não foi possível identificar a coluna de telefone no resultado.")
    try:
        idx = analysis.phone_idx
        if not (0 <= idx < len(columns)):
            raise BadRequestError("A coluna de telefone não existe no resultado CSV.")
        return idx
    finally:
        analysis.close()


def normalize_zip_for_parquet(source: BinaryIO, destination: str) -> tuple[list[str], str]:
    """Flatten a processed contact ZIP archive into a unified CSV with __r2_phone_source."""
    source.seek(0)
    try:
        archive = zipfile.ZipFile(source)
    except zipfile.BadZipFile as exc:
        raise BadRequestError("O resultado ZIP está corrompido.") from exc

    members = []
    columns: list[str] = []
    columns_casefold: set[str] = set()
    found = False

    with archive:
        for member in archive.infolist():
            if member.is_dir():
                continue
            filename = Path(member.filename).name
            stem, ext = os.path.splitext(filename)
            kind = stem.casefold()
            ext = ext.casefold()
            if kind not in ("mesclados", "novos", "fixos", "invalidos") or ext not in (".csv", ".txt"):
                raise BadRequestError(
                    f"O ZIP contém um arquivo de resultado não reconhecido: {filename}."
                )
            if ext == ".txt" and kind not in ("mesclados", "novos"):
                raise BadRequestError(f"O arquivo {filename} não pode ser uma lista TXT.")
            found = True

            if ext == ".txt":
                with archive.open(member) as raw:
                    text = io.TextIOWrapper(raw, encoding="utf-8-sig", newline="")
                    try:
                        has_rows = any(line.strip() for line in text)
                    finally:
                        text.detach()
                names = ["numero"]
                phone_idx = 0
            else:
                with archive.open(member) as raw:
                    text = io.TextIOWrapper(raw, encoding="utf-8-sig", newline="")
                    try:
                        rows = csv.reader(text)
                        header = next(rows, None)
                        if header is None:
                            raise BadRequestError(f"O arquivo {filename} está vazio e sem cabeçalho.")
                        names = normalize_columns(header)
                        has_rows = next(
                            (True for row in rows if any(cell.strip() for cell in row)),
                            False,
                        )
                    finally:
                        text.detach()
                phone_field = "numero" if kind in ("mesclados", "novos") else "original"
                phone_idx = next(
                    (i for i, col in enumerate(names) if col.casefold() == phone_field),
                    -1,
                )
                if has_rows and phone_idx < 0:
                    raise BadRequestError(
                        f"O arquivo {filename} não contém a coluna esperada '{phone_field}'."
                    )

            members.append((member, kind, ext, names, phone_idx, has_rows))
            if has_rows:
                for col in names:
                    key = col.casefold()
                    if key not in columns_casefold:
                        columns.append(col)
                        columns_casefold.add(key)

    if not found:
        raise BadRequestError("O ZIP não contém arquivos de resultado reconhecidos.")

    null_sentinel = "__R2_NULL_" + uuid.uuid4().hex + "__"
    source.seek(0)
    with zipfile.ZipFile(source) as archive, open(destination, "w", encoding="utf-8", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow([*columns, "__r2_phone_source"])
        for member, _kind, ext, names, phone_idx, has_rows in members:
            if not has_rows:
                continue
            with archive.open(member) as raw:
                text = io.TextIOWrapper(raw, encoding="utf-8-sig", newline="")
                try:
                    if ext == ".txt":
                        for line in text:
                            phone = line.strip()
                            if phone:
                                values = {"numero": phone}
                                writer.writerow(
                                    [values.get(col, null_sentinel) for col in columns] + [phone]
                                )
                    else:
                        rows = csv.reader(text)
                        next(rows, None)
                        for row in rows:
                            if not any(cell.strip() for cell in row):
                                continue
                            values = {
                                col: row[i] if i < len(row) else null_sentinel
                                for i, col in enumerate(names)
                            }
                            phone = row[phone_idx] if phone_idx < len(row) else ""
                            writer.writerow(
                                [values.get(col, null_sentinel) for col in columns] + [phone]
                            )
                finally:
                    text.detach()

    return columns, null_sentinel


def extract_contacts_summary_from_parquet(
    conn,
    parquet_source,
    *,
    max_rows: int | None = None,
) -> ProcessingSummary:
    """Stream only phone (and optional name) columns from Parquet into a ProcessingSummary.

    Uses columnar projection pushdown so wide tables never transfer or sort unused columns
    in memory, and omits stale discarded rows to keep RAM minimal on 512 MB containers.
    """
    summary = ProcessingSummary()
    schema_cursor = conn.execute(
        "SELECT * FROM read_parquet(?, union_by_name=true) LIMIT 0",
        [parquet_source],
    )
    col_names = [desc[0] for desc in schema_cursor.description]
    name_col = next(
        (name for name in col_names if name.strip().lower().startswith("nome")),
        None,
    )

    if name_col is not None:
        select_cols = f"__r2_phone_value, {sql_identifier(name_col)}"
    else:
        select_cols = "__r2_phone_value, NULL AS __r2_no_name"

    projected_query = (
        f"SELECT {select_cols} "
        "FROM read_parquet(?, union_by_name=true) "
        "WHERE NULLIF(TRIM(__r2_phone_value), '') IS NOT NULL "
        "QUALIFY ROW_NUMBER() OVER ("
        "PARTITION BY __r2_dedup_key "
        "ORDER BY __r2_created_at DESC, __r2_batch_id DESC, __r2_row_order DESC"
        ") = 1"
    )
    cursor = conn.execute(projected_query, [parquet_source])

    valid_map = summary.valid
    while chunk := cursor.fetchmany(_FETCH_CHUNK_SIZE):
        for raw_phone, raw_name in chunk:
            summary.total += 1
            if max_rows is not None and summary.total > max_rows:
                raise RowLimitExceededError(
                    f"A lista salva passa do limite de {max_rows} linhas."
                )

            name = str(raw_name).strip() if raw_name is not None else ""
            result = normalize_br_phone(raw_phone)
            if result.status == "ok" and result.number is not None:
                existing = valid_map.get(result.number)
                if existing is None:
                    valid_map[result.number] = name
                else:
                    summary.duplicates += 1
                    if not existing and name:
                        valid_map[result.number] = name

    return summary


class R2Repository:
    """High-level S3/R2 Parquet operations for tagged contact lists."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _config(self) -> R2Config:
        return resolve_r2_config(self._settings)

    def _parquet_glob(self, config: R2Config, slug: str) -> str:
        return f"s3://{config.bucket}/{tag_prefix(slug)}*.parquet"

    def _verify_existing_key(self, conn, s3_client, config: R2Config, slug: str) -> list[str]:
        objects = list_parquet_objects(s3_client, config.bucket, tag_prefix(slug))
        if objects:
            keys = read_key_columns(conn, self._parquet_glob(config, slug))
            if keys != {PHONE_KEY_NAME}:
                current = ", ".join(sorted(keys)) or "(sem chave identificada)"
                raise IncompatibleKeyError(
                    f"A tag '{slug}' contém lotes antigos com chave incompatível ({current}). "
                    "Use outra tag ou migre esses lotes."
                )
        return objects

    def list_tags(self) -> list[str]:
        config = self._config()
        s3 = create_s3_client(config)
        return list_tag_slugs(s3, config.bucket)

    def save_result(
        self,
        file_obj: BinaryIO,
        tag: str,
        file_type: str,
        *,
        has_header: bool = True,
    ) -> dict:
        if file_type not in ("csv", "zip"):
            raise BadRequestError("O tipo de resultado deve ser CSV ou ZIP.")

        slug = normalize_tag(tag)
        config = self._config()
        s3 = create_s3_client(config)
        now_utc = datetime.now(UTC)
        batch_id = now_utc.strftime("%Y%m%dT%H%M%S%fZ") + "_" + uuid.uuid4().hex
        created_at = now_utc.isoformat(timespec="microseconds")

        with tempfile.TemporaryDirectory(prefix="r2-batch-") as tmp_dir:
            csv_path = str(Path(tmp_dir) / "result.csv")
            parquet_path = str(Path(tmp_dir) / "batch.parquet")

            if file_type == "csv":
                columns = normalize_csv_for_parquet(file_obj, csv_path, has_header=has_header)
                phone_idx = _detect_phone_column_index(csv_path, columns)
                phone_col = columns[phone_idx]
                null_sentinel = None
            else:
                columns, null_sentinel = normalize_zip_for_parquet(file_obj, csv_path)
                phone_col = "__r2_phone_source"

            if {col.casefold() for col in columns} & INTERNAL_COLUMNS_CASEFOLD:
                raise BadRequestError("O arquivo usa um nome de coluna reservado pelo armazenamento.")

            conn = open_duckdb_connection(config, tmp_dir)
            try:
                self._verify_existing_key(conn, s3, config, slug)
                create_batch_parquet(
                    conn,
                    csv_path,
                    parquet_path,
                    batch_id,
                    created_at,
                    null_sentinel=null_sentinel,
                    phone_column=phone_col,
                )
                object_key = tag_prefix(slug) + f"lote_{batch_id}.parquet"
                s3.upload_file(parquet_path, config.bucket, object_key)
                compaction_needed = (
                    len(list_parquet_objects(s3, config.bucket, tag_prefix(slug)))
                    > MAX_BATCHES_BEFORE_COMPACTION
                )
            finally:
                conn.close()

        return {
            "tag": slug,
            "object_key": object_key,
            "compaction_needed": compaction_needed,
        }

    def compact_tag(self, slug: str) -> bool:
        validated = validate_slug(slug)
        config = self._config()
        s3 = create_s3_client(config)
        prefix = tag_prefix(validated)
        objects = list_parquet_objects(s3, config.bucket, prefix)
        if len(objects) <= MAX_BATCHES_BEFORE_COMPACTION:
            return False

        with tempfile.TemporaryDirectory(prefix="r2-compact-") as tmp_dir:
            parquet_path = str(Path(tmp_dir) / "consolidado.parquet")
            conn = open_duckdb_connection(config, tmp_dir)
            try:
                conn.execute(
                    f"COPY ({deduplicated_query(include_metadata=True)}) TO ? "
                    "(FORMAT PARQUET, COMPRESSION ZSTD)",
                    [self._parquet_glob(config, validated), parquet_path],
                )
            finally:
                conn.close()

            consolidated_key = prefix + "consolidado.parquet"
            s3.upload_file(parquet_path, config.bucket, consolidated_key)
            stale_keys = [key for key in objects if key != consolidated_key]
            for start in range(0, len(stale_keys), 1000):
                response = s3.delete_objects(
                    Bucket=config.bucket,
                    Delete={
                        "Objects": [{"Key": k} for k in stale_keys[start : start + 1000]],
                        "Quiet": True,
                    },
                )
                if response.get("Errors"):
                    raise RuntimeError(
                        "O consolidado foi enviado, mas alguns lotes antigos não puderam ser removidos."
                    )
        return True

    def preview_tag(self, slug: str, *, limit: int = 20) -> dict:
        validated = validate_slug(slug)
        config = self._config()
        s3 = create_s3_client(config)
        if not list_parquet_objects(s3, config.bucket, tag_prefix(validated)):
            raise TagNotFoundError(f"A lista '{validated}' não possui contatos salvos.")

        with tempfile.TemporaryDirectory(prefix="r2-preview-") as tmp_dir:
            conn = open_duckdb_connection(config, tmp_dir)
            try:
                glob = self._parquet_glob(config, validated)
                keys = read_key_columns(conn, glob)
                if len(keys) != 1:
                    raise IncompatibleKeyError(
                        f"A tag '{validated}' contém lotes com colunas-chave incompatíveis."
                    )
                cursor = conn.execute(deduplicated_query() + " LIMIT ?", [glob, limit])
                columns = [desc[0] for desc in cursor.description]
                rows = [list(row) for row in cursor.fetchall()]
                return {
                    "tag": validated,
                    "columns": columns,
                    "rows": rows,
                    "key_column": next(iter(keys)),
                }
            finally:
                conn.close()

    def export_tag_csv(self, slug: str, destination: str) -> str:
        validated = validate_slug(slug)
        config = self._config()
        s3 = create_s3_client(config)
        if not list_parquet_objects(s3, config.bucket, tag_prefix(validated)):
            raise TagNotFoundError(f"A lista '{validated}' não possui contatos salvos.")

        with tempfile.TemporaryDirectory(prefix="r2-download-") as tmp_dir:
            conn = open_duckdb_connection(config, tmp_dir)
            try:
                glob = self._parquet_glob(config, validated)
                keys = read_key_columns(conn, glob)
                if len(keys) != 1:
                    raise IncompatibleKeyError(
                        f"A tag '{validated}' contém lotes com colunas-chave incompatíveis."
                    )
                conn.execute(
                    f"COPY ({deduplicated_query()}) TO ? (FORMAT CSV, HEADER true)",
                    [glob, destination],
                )
            finally:
                conn.close()

        if not os.path.isfile(destination):
            raise RuntimeError("Não foi possível gerar o CSV consolidado da lista.")
        return destination

    def load_tag_contacts_summary(
        self,
        slug: str,
        *,
        max_rows: int | None = None,
    ) -> ProcessingSummary:
        """Load deduplicated phone numbers from a saved tag for direct cross-referencing."""
        validated = validate_slug(slug)
        config = self._config()
        s3 = create_s3_client(config)
        if not list_parquet_objects(s3, config.bucket, tag_prefix(validated)):
            raise TagNotFoundError(f"A lista '{validated}' não possui contatos salvos.")

        with tempfile.TemporaryDirectory(prefix="r2-crossref-") as tmp_dir:
            conn = open_duckdb_connection(config, tmp_dir)
            try:
                glob = self._parquet_glob(config, validated)
                keys = read_key_columns(conn, glob)
                if len(keys) != 1:
                    raise IncompatibleKeyError(
                        f"A tag '{validated}' contém lotes com colunas-chave incompatíveis."
                    )
                return extract_contacts_summary_from_parquet(conn, glob, max_rows=max_rows)
            finally:
                conn.close()
