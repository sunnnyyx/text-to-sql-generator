import hmac
from dataclasses import dataclass, replace
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StringConstraints
from sqlalchemy.exc import ArgumentError, DBAPIError

from database import ConnectionStore, Database, DatabaseRequest, DatabaseSetupError, custom_database, default_database, read_only
from schema_service import get_schema, relevant_tables, sample_rows
from settings import Settings, get_settings
from sql_generator import ProviderError, generate_sql, make_prompt
from sql_validator import SQLValidationError, prepare_query

app = FastAPI()
settings = get_settings()
connections = ConnectionStore()
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-Database-Connection"],
)

LOCAL_CLIENTS = {"localhost", "127.0.0.1", "::1"}
QUERY_ERRORS = {
    "42601": "The database rejected the SQL syntax.",
    "42703": "The database could not resolve a column.",
    "42803": "The database requires a valid GROUP BY for this aggregation.",
    "42804": "The database found incompatible expression types.",
    "42883": "The database could not resolve a function or operator for these types.",
    "42P01": "The database could not resolve a relation.",
    "22007": "The date format was invalid.",
    "22012": "The query attempted division by zero.",
    "22P02": "A filter or cast used an invalid value for the column type.",
}
NonemptyQuestion = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class QuestionRequest(BaseModel):
    question: NonemptyQuestion
    clarification: NonemptyQuestion | None = None


@app.exception_handler(RequestValidationError)
async def invalid_request(_request: Request, _error: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Check the required fields and their lengths."})


@dataclass(frozen=True)
class Access:
    owner: str
    settings: Settings


def authorize(request: Request, config: Settings = Depends(get_settings)) -> Access:
    origin = request.headers.get("origin")
    if origin and origin not in config.cors_origins:
        raise HTTPException(403, "This browser origin is not allowed.")
    header = request.headers.get("authorization", "").encode("utf-8")
    for owner, profile in config.access_profiles.items():
        if hmac.compare_digest(header, f"Bearer {profile['token']}".encode("utf-8")):
            scoped = replace(config, readonly_database_url=profile["readonly_database_url"],
                             database_targets=tuple(profile.get("database_targets", ())))
            return Access(owner, scoped)
    if config.access_token and hmac.compare_digest(header, f"Bearer {config.access_token}".encode("utf-8")):
        return Access("shared", config)
    if config.access_token or config.access_profiles:
        raise HTTPException(401, "Enter the app access token.")
    if not request.client or request.client.host not in LOCAL_CLIENTS or request.url.hostname not in LOCAL_CLIENTS:
        raise HTTPException(403, "Configure app access tokens for access from another machine.")
    return Access("local", config)


def active_database(request: Request, access: Access = Depends(authorize)) -> Database:
    token = request.headers.get("X-Database-Connection")
    if token:
        database = connections.get(token, access.owner)
        if database is None:
            raise HTTPException(410, "The database connection expired or belongs to a different access profile.")
        return database
    try:
        return default_database(access.settings)
    except (ArgumentError, DatabaseSetupError, ValueError):
        raise HTTPException(503, "Configure a valid default PostgreSQL connection or add a database.") from None


def database_error(error: DBAPIError) -> HTTPException:
    if getattr(error.orig, "pgcode", None) == "57014":
        return HTTPException(504, "PostgreSQL cancelled the query after the configured timeout.")
    return HTTPException(503, "PostgreSQL could not complete the request. Check the database and permissions.")


@app.get("/")
def read_root():
    return {"status": "ok", "message": "Text-to-SQL backend is running"}


@app.get("/db-check", dependencies=[Depends(authorize)])
def db_check(database: Database = Depends(active_database), config: Settings = Depends(get_settings)):
    try:
        with read_only(database, config.statement_timeout_ms) as connection:
            return {"database_connected": True, "result": connection.exec_driver_sql("SELECT 1").scalar_one()}
    except DBAPIError as error:
        raise database_error(error) from None


@app.get("/schema", dependencies=[Depends(authorize)])
def schema(database: Database = Depends(active_database), config: Settings = Depends(get_settings)):
    try:
        return get_schema(database, config)
    except DBAPIError as error:
        raise database_error(error) from None


@app.post("/connections", status_code=201, dependencies=[Depends(authorize)])
def connect(request: DatabaseRequest, access: Access = Depends(authorize)):
    config = access.settings
    database = None
    try:
        database = custom_database(request, config)
        tables = get_schema(database, config)
        if not tables:
            raise DatabaseSetupError("The role cannot read any application tables in this schema.")
        return {"connection_id": connections.add(database, access.owner), "schema": tables}
    except (DatabaseSetupError, DBAPIError) as error:
        if database is not None:
            database.engine.dispose()
        if isinstance(error, DatabaseSetupError):
            raise HTTPException(422, str(error)) from None
        raise database_error(error) from None


@app.delete("/connections/current", status_code=204, dependencies=[Depends(authorize)])
def disconnect(request: Request, access: Access = Depends(authorize)):
    token = request.headers.get("X-Database-Connection")
    if token:
        connections.remove(token, access.owner)


def execute_query(database: Database, sql: str, config: Settings) -> dict:
    with read_only(database, config.statement_timeout_ms) as connection:
        cursor = connection.execution_options(stream_results=True, no_parameters=True).exec_driver_sql(
            f"SELECT * FROM ({sql}) AS limited_result LIMIT {config.row_limit + 1}"
        )
        try:
            columns = list(cursor.keys())
            rows = [list(row) for row in cursor.fetchmany(config.row_limit + 1)]
        finally:
            cursor.close()
    return {
        "columns": columns,
        "rows": rows[:config.row_limit],
        "row_count": min(len(rows), config.row_limit),
        "truncated": len(rows) > config.row_limit,
    }


@app.post("/generate-sql", dependencies=[Depends(authorize)])
def generate_sql_endpoint(
    request: QuestionRequest,
    database: Database = Depends(active_database),
    config: Settings = Depends(get_settings),
):
    question = request.question
    if request.clarification:
        question = f"{question}\nUser clarification: {request.clarification}"
    try:
        tables = get_schema(database, config)
        if not tables:
            raise HTTPException(422, "No readable tables were found in the selected schema.")
        relevant = relevant_tables(tables, question)
        prompt = make_prompt(relevant, sample_rows(database, relevant, config), database.schema)
    except DBAPIError as error:
        raise database_error(error) from None

    feedback = None
    previous_sql = None
    for _ in range(config.max_corrections + 1):
        try:
            result = generate_sql(config, prompt, question, feedback, previous_sql)
        except ProviderError as error:
            raise HTTPException(error.status, str(error)) from None
        if result.clarification:
            return {"clarification": result.clarification}
        sql = result.sql or ""
        previous_sql = sql
        try:
            validated_sql = prepare_query(sql, relevant, database.schema)
            results = execute_query(database, validated_sql, config)
        except SQLValidationError as error:
            feedback = str(error)
            continue
        except DBAPIError as error:
            feedback = QUERY_ERRORS.get(getattr(error.orig, "pgcode", None))
            if feedback is None:
                raise database_error(error) from None
            continue
        return {"sql": validated_sql, "explanation": result.explanation, **results}
    raise HTTPException(422, "A valid query could not be generated. Try asking a more specific question.")
