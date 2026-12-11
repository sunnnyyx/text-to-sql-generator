import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Lock
from time import monotonic

from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine, URL, make_url
from sqlalchemy.pool import NullPool

from settings import Settings

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class DatabaseSetupError(Exception):
    pass


class DatabaseRequest(BaseModel):
    host: str = Field(min_length=1, max_length=253, pattern=r"^[a-zA-Z0-9.:-]+$")
    port: int = Field(default=5432, ge=1, le=65535)
    database: str = Field(min_length=1, max_length=63)
    username: str = Field(min_length=1, max_length=63)
    password: SecretStr = Field(max_length=1024)
    db_schema: str = Field(default="public", min_length=1, max_length=63)
    allow_sample_rows: bool = False


@dataclass(frozen=True)
class Database:
    engine: Engine
    schema: str = "public"
    allow_sample_rows: bool = False


def default_database(settings: Settings) -> Database:
    url = settings.readonly_database_url
    if not url:
        raise DatabaseSetupError("Connect a database or configure READONLY_DATABASE_URL.")
    return Database(make_engine(make_url(url)), allow_sample_rows=settings.include_sample_rows)


def make_engine(url: URL) -> Engine:
    if url.drivername not in {"postgresql", "postgresql+psycopg2", "postgres"}:
        raise DatabaseSetupError("The database must use PostgreSQL.")
    return create_engine(
        url.set(drivername="postgresql+psycopg2"),
        connect_args={"connect_timeout": 5},
        poolclass=NullPool,
        hide_parameters=True,
    )


def custom_database(request: DatabaseRequest, settings: Settings) -> Database:
    host = request.host.lower().rstrip(".")
    target = f"[{host}]:{request.port}" if ":" in host else f"{host}:{request.port}"
    if target not in settings.database_targets:
        raise DatabaseSetupError("This host and port are not in APP_DATABASE_TARGETS on the backend.")
    if request.db_schema == "information_schema" or request.db_schema.startswith("pg_"):
        raise DatabaseSetupError("Choose an application schema.")
    url = URL.create(
        "postgresql+psycopg2",
        username=request.username,
        password=request.password.get_secret_value(),
        host=host,
        port=request.port,
        database=request.database,
        query={} if host in LOCAL_HOSTS else {"sslmode": "verify-full", "sslrootcert": "system"},
    )
    return Database(make_engine(url), request.db_schema, request.allow_sample_rows)


@contextmanager
def read_only(database: Database, timeout_ms: int) -> Iterator[Connection]:
    with database.engine.connect() as connection, connection.begin():
        connection.exec_driver_sql("SET TRANSACTION READ ONLY")
        connection.execute(text("SELECT set_config('statement_timeout', :timeout, true)"), {"timeout": str(timeout_ms)})
        connection.exec_driver_sql("SET LOCAL search_path = pg_catalog")
        yield connection


class ConnectionStore:
    """Keeps session credentials in memory for one server process."""

    def __init__(self, ttl_seconds: int = 3600, capacity: int = 20):
        self.ttl_seconds = ttl_seconds
        self.capacity = capacity
        self.entries: dict[str, tuple[float, str, Database]] = {}
        self.lock = Lock()

    def _prune(self, now: float) -> None:
        for token, (expires, _, database) in list(self.entries.items()):
            if expires <= now:
                del self.entries[token]
                database.engine.dispose()

    def add(self, database: Database, owner: str) -> str:
        with self.lock:
            now = monotonic()
            self._prune(now)
            if len(self.entries) >= self.capacity:
                raise DatabaseSetupError("Too many database connections. Disconnect a database first.")
            token = secrets.token_urlsafe(32)
            self.entries[token] = (now + self.ttl_seconds, owner, database)
            return token

    def get(self, token: str, owner: str) -> Database | None:
        with self.lock:
            now = monotonic()
            self._prune(now)
            entry = self.entries.get(token)
            if entry is None or entry[1] != owner:
                return None
            self.entries[token] = (now + self.ttl_seconds, owner, entry[2])
            return entry[2]

    def remove(self, token: str, owner: str) -> None:
        with self.lock:
            entry = self.entries.get(token)
            if entry is not None and entry[1] == owner:
                del self.entries[token]
                entry[2].engine.dispose()
