import sqlglot
from sqlglot import expressions as exp
from sqlglot.errors import OptimizeError, ParseError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import traverse_scope
from sqlglot.schema import MappingSchema


class SQLValidationError(Exception):
    """Raised when generated SQL is outside the supported read-only subset."""


ALLOWED_FUNCTIONS = {
    "ABS", "AVG", "CASE", "CAST", "CEIL", "CHAR_LENGTH", "COALESCE", "CONCAT",
    "COUNT", "CURRENT_DATE", "CURRENT_TIMESTAMP", "DATE_PART", "DATE_TRUNC",
    "DENSE_RANK", "EXTRACT", "FLOOR", "GREATEST", "IF", "LAG", "LEAD", "LEAST",
    "LENGTH", "LOWER", "MAX", "MIN", "NULLIF", "RANK", "ROUND", "ROW_NUMBER",
    "STDDEV", "STRING_AGG", "SUBSTRING", "SUM", "TIME_TO_STR", "TIMESTAMP_TRUNC",
    "TRIM", "UPPER",
}


def _parse(sql: str) -> exp.Query:
    try:
        statements = sqlglot.parse(sql, dialect="postgres")
    except (ParseError, RecursionError):
        raise SQLValidationError("SQL could not be parsed.") from None
    if len(statements) != 1 or not isinstance(statements[0], (exp.Select, exp.SetOperation)):
        raise SQLValidationError("Use one SELECT statement or a set operation over SELECT statements.")
    statement = statements[0]
    for node in statement.walk():
        # Select is a Query, while an operation such as DELETE is a DML.
        if isinstance(node, (exp.DML, exp.DDL, exp.Lock, exp.Into, exp.Command, exp.Parameter, exp.Placeholder)):
            raise SQLValidationError("The query contains an unsupported SQL operation.")
        if isinstance(node, exp.Func):
            name = node.name.upper() if isinstance(node, exp.Anonymous) else node.sql_name()
            if name not in ALLOWED_FUNCTIONS or isinstance(node.parent, exp.Dot):
                raise SQLValidationError("Use only supported PostgreSQL functions.")
        if isinstance(node, exp.Join) and node.args.get("method") == "NATURAL":
            raise SQLValidationError("Use an explicit join condition.")
        if isinstance(node, exp.DataType) and (node.this == exp.DataType.Type.USERDEFINED or node.args.get("kind")):
            raise SQLValidationError("Use built-in PostgreSQL types.")
    return statement


def validate_sql(sql: str) -> None:
    _parse(sql)


def check_schema_references(sql: str, schema: list[dict]) -> None:
    prepare_query(sql, schema)


def prepare_query(sql: str, schema: list[dict], db_schema: str = "public") -> str:
    statement = _parse(sql)
    known = {table["table"]: {col["name"]: "UNKNOWN" for col in table["columns"]} for table in schema}
    identifier = sqlglot.Dialect.get_or_raise("postgres").normalize_identifier
    try:
        seen = set()
        for scope in traverse_scope(statement):
            for node, source in scope.selected_sources.values():
                if isinstance(node, exp.Table):
                    seen.add(id(node))
                if not isinstance(source, exp.Table):
                    continue
                if not isinstance(source.this, exp.Identifier):
                    raise SQLValidationError("Use only tables in the connected schema.")
                table = identifier(source.this.copy()).name
                qualifier = source.args.get("db")
                if source.catalog or (qualifier and identifier(qualifier.copy()).name != db_schema) or table not in known:
                    raise SQLValidationError("The query references a table outside the connected schema.")
                source.set("db", exp.to_identifier(db_schema, quoted=True))
        if any(id(table) not in seen for table in statement.find_all(exp.Table)):
            raise SQLValidationError("The query references an unsupported qualified relation.")
        resolved = qualify(
            statement, dialect="postgres",
            schema=MappingSchema({db_schema: known}, dialect="postgres", normalize=False),
            infer_schema=False,
        )
    except (OptimizeError, RecursionError):
        raise SQLValidationError("A column is unknown, ambiguous, or belongs to a different table.") from None
    for star in resolved.find_all(exp.Star):
        if not isinstance(star.parent, exp.Count):
            raise SQLValidationError("Use explicit columns for this query.")
    return resolved.sql(dialect="postgres", comments=False)
