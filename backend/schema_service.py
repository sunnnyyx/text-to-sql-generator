import json
import re

from sqlalchemy import inspect, text

from database import Database, read_only
from settings import Settings

MAX_PROMPT_TABLES = 12
SAMPLE_TYPES = {"SMALLINT", "INTEGER", "BIGINT", "NUMERIC", "DECIMAL", "REAL", "DOUBLE PRECISION", "DATE", "BOOLEAN"}


def get_schema(database: Database, settings: Settings) -> list[dict]:
    with read_only(database, settings.statement_timeout_ms) as connection:
        inspector = inspect(connection)
        # has_column_privilege also accounts for inherited grants and ownership.
        grants = connection.execute(text("""
            SELECT c.relname, array_agg(a.attname::text) AS columns
            FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid
            WHERE n.nspname = :schema AND c.relkind IN ('r', 'p')
                AND a.attnum > 0 AND NOT a.attisdropped
                AND pg_catalog.has_schema_privilege(n.oid, 'USAGE')
                AND pg_catalog.has_column_privilege(c.oid, a.attnum, 'SELECT')
            GROUP BY c.relname
        """), {"schema": database.schema}).all()
        allowed = {name: set(columns) for name, columns in grants}
        denied = {column.casefold() for column in settings.denied_columns}
        tables = []
        for name in sorted(allowed):
            columns = [
                {"name": col["name"], "type": str(col["type"]), "nullable": col["nullable"]}
                for col in inspector.get_columns(name, schema=database.schema)
                if col["name"] in allowed[name] and col["name"].casefold() not in denied
            ]
            if not columns:
                continue
            names = {column["name"] for column in columns}
            pk = inspector.get_pk_constraint(name, schema=database.schema).get("constrained_columns") or []
            foreign_keys = [
                {"column": fk["constrained_columns"], "references_table": fk["referred_table"],
                 "references_column": fk["referred_columns"]}
                for fk in inspector.get_foreign_keys(name, schema=database.schema)
                if fk["referred_schema"] in {None, database.schema} and set(fk["constrained_columns"]) <= names
            ]
            tables.append({"table": name, "columns": columns, "primary_keys": [col for col in pk if col in names],
                           "foreign_keys": foreign_keys})
    visible = {table["table"]: {col["name"] for col in table["columns"]} for table in tables}
    for table in tables:
        table["foreign_keys"] = [
            fk for fk in table["foreign_keys"]
            if set(fk["references_column"]) <= visible.get(fk["references_table"], set())
        ]
    return tables


def relevant_tables(schema: list[dict], question: str) -> list[dict]:
    def terms(value: str) -> set[str]:
        return {word.removesuffix("s") for word in re.findall(r"[a-z0-9]+", value.casefold())}

    words = terms(question)
    by_name = {table["table"]: table for table in schema}
    ranked = sorted(schema, key=lambda table: (
        -len(terms(table["table"]) & words),
        -sum(bool(terms(col["name"]) & words) for col in table["columns"]),
        table["table"],
    ))
    matched = [
        table for table in ranked
        if terms(table["table"]) & words or any(terms(col["name"]) & words for col in table["columns"])
    ]
    if not matched:
        return ranked[:MAX_PROMPT_TABLES]
    chosen = {table["table"]: table for table in matched}
    for table in matched:
        for key in table["foreign_keys"]:
            name = key["references_table"]
            if name in by_name:
                chosen.setdefault(name, by_name[name])
    return list(chosen.values())[:MAX_PROMPT_TABLES]


def format_schema_for_prompt(schema: list[dict]) -> str:
    return json.dumps(schema, ensure_ascii=False)


def sample_rows(database: Database, tables: list[dict], settings: Settings) -> dict:
    """Opt-in examples contain only selected numeric, date, and boolean columns."""
    if not database.allow_sample_rows:
        return {}
    samples = {}
    with read_only(database, settings.statement_timeout_ms) as connection:
        quote = connection.dialect.identifier_preparer.quote_identifier
        for table in tables[:5]:
            columns = [
                col["name"] for col in table["columns"]
                if col["type"].split("(", 1)[0] in SAMPLE_TYPES
                and col["name"] not in table["primary_keys"]
                and not re.search(r"id|password|token|secret|ssn|phone|email|account", col["name"], re.I)
            ][:4]
            if columns:
                names = ", ".join(quote(name) for name in columns)
                source = f"{quote(database.schema)}.{quote(table['table'])}"
                rows = connection.exec_driver_sql(f"SELECT {names} FROM {source} LIMIT 2").mappings()
                samples[table["table"]] = [dict(row) for row in rows]
    return samples
