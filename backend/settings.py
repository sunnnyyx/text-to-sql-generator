import json
import os
from dataclasses import dataclass, field
from functools import lru_cache

from dotenv import load_dotenv

load_dotenv()


def csv_env(name: str, default: str) -> tuple[str, ...]:
    return tuple(value.strip() for value in os.getenv(name, default).split(",") if value.strip())


@dataclass(frozen=True)
class Settings:
    readonly_database_url: str | None = field(default_factory=lambda: os.getenv("READONLY_DATABASE_URL"), repr=False)
    groq_api_key: str | None = field(default_factory=lambda: os.getenv("GROQ_API_KEY"), repr=False)
    access_profiles: dict = field(default_factory=lambda: json.loads(os.getenv("APP_ACCESS_PROFILES") or "{}"), repr=False)
    access_token: str | None = field(default_factory=lambda: os.getenv("APP_ACCESS_TOKEN"), repr=False)
    groq_model: str = field(default_factory=lambda: os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"))
    cors_origins: tuple[str, ...] = field(default_factory=lambda: csv_env("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"))
    database_targets: tuple[str, ...] = field(default_factory=lambda: csv_env("APP_DATABASE_TARGETS", "localhost:5432,127.0.0.1:5432"))
    denied_columns: tuple[str, ...] = field(default_factory=lambda: csv_env("DENIED_COLUMNS", "email,password,password_hash,ssn,api_key,token"))
    include_sample_rows: bool = field(default_factory=lambda: os.getenv("INCLUDE_SAMPLE_ROWS", "").lower() == "true")
    row_limit: int = field(default_factory=lambda: int(os.getenv("QUERY_ROW_LIMIT", "100")))
    statement_timeout_ms: int = field(default_factory=lambda: int(os.getenv("QUERY_TIMEOUT_MS", "25000")))
    groq_timeout_seconds: float = field(default_factory=lambda: float(os.getenv("GROQ_TIMEOUT_SECONDS", "10")))
    max_corrections: int = 3

    def __post_init__(self) -> None:
        if not isinstance(self.access_profiles, dict):
            raise ValueError("APP_ACCESS_PROFILES must be a JSON object keyed by profile name.")
        tokens = set()
        for name, profile in self.access_profiles.items():
            if (not name or name in {"shared", "local"} or not isinstance(profile, dict)
                    or not isinstance(profile.get("token"), str) or not profile["token"]
                    or not isinstance(profile.get("readonly_database_url"), str)
                    or not isinstance(profile.get("database_targets", []), list)
                    or not all(isinstance(target, str) for target in profile.get("database_targets", []))):
                raise ValueError("Invalid APP_ACCESS_PROFILES entry.")
            if profile["token"] in tokens:
                raise ValueError("Each access profile needs a different token.")
            tokens.add(profile["token"])
        if not 1 <= self.row_limit <= 1000:
            raise ValueError("QUERY_ROW_LIMIT must be between 1 and 1000.")
        if not 1 <= self.statement_timeout_ms <= 60000:
            raise ValueError("QUERY_TIMEOUT_MS must be between 1 and 60000.")
        if not 0 < self.groq_timeout_seconds <= 60:
            raise ValueError("GROQ_TIMEOUT_SECONDS must be between 0 and 60.")


@lru_cache
def get_settings() -> Settings:
    return Settings()
