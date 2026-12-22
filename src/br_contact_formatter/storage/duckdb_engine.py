"""DuckDB connection helper and Parquet deduplication SQL (prod-compatible schema)."""

import duckdb

from br_contact_formatter.storage.s3_client import R2Config

# Internal column names MUST stay identical to existing production Parquet batches in R2.
PHONE_KEY_NAME = "telefone"
INTERNAL_COLUMNS: frozenset[str] = frozenset(
    {
        "__r2_key_column",
        "__r2_dedup_key",
        "__r2_created_at",
        "__r2_batch_id",
        "__r2_row_order",
        "__r2_phone_source",
        "__r2_phone_value",
    }
)
INTERNAL_COLUMNS_CASEFOLD: frozenset[str] = frozenset(c.casefold() for c in INTERNAL_COLUMNS)
PARQUET_INTERNAL_COLUMNS: frozenset[str] = INTERNAL_COLUMNS - {"__r2_phone_source"}


def sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def sql_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def open_duckdb_connection(config: R2Config, temp_dir: str) -> duckdb.DuckDBPyConnection:
    """Open a memory-bounded DuckDB connection configured for S3/R2 via httpfs."""
    conn = duckdb.connect()
    try:
        conn.execute(f"SET memory_limit={sql_literal(config.duckdb_memory_limit)}")
        conn.execute("SET threads=1")
        conn.execute(f"SET temp_directory={sql_literal(temp_dir)}")

        if config.duckdb_extension_dir:
            conn.execute(f"SET extension_directory={sql_literal(config.duckdb_extension_dir)}")

        try:
            conn.execute("LOAD httpfs")
        except duckdb.Error:
            conn.execute("INSTALL httpfs")
            conn.execute("LOAD httpfs")

        conn.execute(
            "CREATE SECRET r2_auth ("
            "TYPE S3, "
            f"KEY_ID {sql_literal(config.access_key)}, "
            f"SECRET {sql_literal(config.secret_key)}, "
            "REGION 'auto', "
            f"ENDPOINT {sql_literal(config.host)}, "
            "URL_STYLE 'path', "
            f"USE_SSL {'true' if config.use_ssl else 'false'}"
            ")"
        )
    except BaseException:
        conn.close()
        raise
    return conn


def deduplicated_query(*, include_metadata: bool = False) -> str:
    """SQL query keeping the most recent row for each non-empty phone deduplication key."""
    if include_metadata:
        select_clause = "SELECT * "
    else:
        excluded = ", ".join(sql_identifier(col) for col in sorted(PARQUET_INTERNAL_COLUMNS))
        select_clause = f"SELECT * EXCLUDE ({excluded}) "
    return (
        f"{select_clause}FROM read_parquet(?, union_by_name=true) "
        "QUALIFY ROW_NUMBER() OVER ("
        "PARTITION BY __r2_dedup_key "
        "ORDER BY __r2_created_at DESC, __r2_batch_id DESC, __r2_row_order DESC"
        ") = 1"
    )


def create_batch_parquet(
    conn: duckdb.DuckDBPyConnection,
    csv_path: str,
    parquet_path: str,
    batch_id: str,
    created_at: str,
    *,
    null_sentinel: str | None = None,
    phone_column: str = "__r2_phone_source",
) -> None:
    """Convert normalized CSV into a ZSTD-compressed Parquet batch with R2 metadata."""
    null_opt = f", nullstr={sql_literal(null_sentinel)}" if null_sentinel else ""
    batch_sql = sql_literal(batch_id)
    phone_col_sql = sql_identifier(phone_column)
    exclude_aux = (
        f" EXCLUDE ({phone_col_sql})" if phone_column == "__r2_phone_source" else ""
    )

    query = (
        "WITH fonte AS ("
        "SELECT *, ROW_NUMBER() OVER () AS __r2_row_order "
        f"FROM read_csv(?, header=true, all_varchar=true{null_opt})"
        "), com_telefone AS ("
        f"SELECT fonte.*{exclude_aux}, "
        f"CAST(fonte.{phone_col_sql} AS VARCHAR) AS __r2_phone_value "
        "FROM fonte"
        ") "
        "SELECT com_telefone.*, "
        f"{sql_literal(PHONE_KEY_NAME)} AS __r2_key_column, "
        "CASE WHEN NULLIF(TRIM(__r2_phone_value), '') IS NULL "
        f"THEN 'row:' || {batch_sql} || ':' || CAST(__r2_row_order AS VARCHAR) "
        "ELSE 'key:' || __r2_phone_value END AS __r2_dedup_key, "
        f"CAST({sql_literal(created_at)} AS TIMESTAMPTZ) AS __r2_created_at, "
        f"{batch_sql} AS __r2_batch_id "
        "FROM com_telefone"
    )
    conn.execute(
        f"COPY ({query}) TO ? (FORMAT PARQUET, COMPRESSION ZSTD)",
        [csv_path, parquet_path],
    )


def read_key_columns(conn: duckdb.DuckDBPyConnection, parquet_source) -> set[str]:
    """Inspect distinct deduplication key columns present in a tag's Parquet files."""
    rows = conn.execute(
        "SELECT DISTINCT __r2_key_column FROM read_parquet(?, union_by_name=true) LIMIT 2",
        [parquet_source],
    ).fetchall()
    return {row[0] for row in rows}
