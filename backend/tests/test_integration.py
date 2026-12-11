from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import DBAPIError

import main
from database import ConnectionStore
from settings import Settings, get_settings
from sql_generator import ModelReply, ProviderError

TABLES = [
    {"table": "customers", "columns": [{"name": "id", "type": "INTEGER"}],
     "primary_keys": ["id"], "foreign_keys": []}
]


@pytest.fixture
def api(monkeypatch):
    config = Settings(access_token="test-token", readonly_database_url=None)
    database = SimpleNamespace(schema="public", allow_sample_rows=False, engine=Mock())
    monkeypatch.setattr(main, "default_database", lambda _: database)
    monkeypatch.setattr(main, "custom_database", lambda _request, _settings: database)
    monkeypatch.setattr(main, "get_schema", lambda *_: TABLES)
    monkeypatch.setattr(main, "connections", ConnectionStore())
    main.app.dependency_overrides[get_settings] = lambda: config
    with TestClient(main.app, headers={"Authorization": "Bearer test-token"}) as client:
        yield client
    main.app.dependency_overrides.clear()


def test_data_endpoints_require_access_token(api):
    assert api.get("/schema", headers={"Authorization": ""}).status_code == 401


def test_data_endpoints_reject_an_untrusted_browser_origin(api):
    assert api.get("/schema", headers={"Origin": "https://example.test"}).status_code == 403


def test_connect_switch_and_disconnect(api):
    response = api.post("/connections", json={
        "host": "localhost", "database": "example", "username": "reader", "password": "test",
    })
    assert response.status_code == 201
    body = response.json()
    assert body["schema"] == TABLES
    assert "password" not in body
    headers = {"X-Database-Connection": body["connection_id"]}
    assert api.get("/schema", headers=headers).json() == TABLES
    assert api.delete("/connections/current", headers=headers).status_code == 204
    assert api.get("/schema", headers=headers).status_code == 410


def test_query_and_result(api, monkeypatch):
    generate = Mock(return_value=ModelReply(sql="SELECT COUNT(*) FROM customers", explanation="Counts customers."))
    execute = Mock(return_value={"columns": ["count"], "rows": [[4]], "row_count": 1, "truncated": False})
    monkeypatch.setattr(main, "generate_sql", generate)
    monkeypatch.setattr(main, "execute_query", execute)
    response = api.post("/generate-sql", json={"question": "How many customers?"})
    assert response.status_code == 200
    assert response.json()["rows"] == [[4]]
    assert '"public"."customers"' in response.json()["sql"]
    generate.assert_called_once()
    execute.assert_called_once()


def test_clarification_does_not_execute_sql(api, monkeypatch):
    generate = Mock(return_value=ModelReply(clarification="Which date range?"))
    execute = Mock()
    monkeypatch.setattr(main, "generate_sql", generate)
    monkeypatch.setattr(main, "execute_query", execute)
    assert api.post("/generate-sql", json={"question": "Recent customers?"}).json() == {
        "clarification": "Which date range?"
    }
    execute.assert_not_called()


def test_database_correction_retries_at_most_three_times(api, monkeypatch):
    generate = Mock(return_value=ModelReply(sql="SELECT id FROM customers", explanation="Gets IDs."))
    error = DBAPIError(None, None, Exception("private database error"))
    error.orig.pgcode = "42803"
    execute = Mock(side_effect=error)
    monkeypatch.setattr(main, "generate_sql", generate)
    monkeypatch.setattr(main, "execute_query", execute)
    response = api.post("/generate-sql", json={"question": "Show customer IDs."})
    assert response.status_code == 422
    assert execute.call_count == generate.call_count == 4
    assert generate.call_args.args[-2] == "The database requires a valid GROUP BY for this aggregation."
    assert "private database error" not in response.text


def test_provider_failure_has_actionable_status(api, monkeypatch):
    monkeypatch.setattr(main, "generate_sql", Mock(side_effect=ProviderError(503, "Check the Groq settings.")))
    response = api.post("/generate-sql", json={"question": "Show customer IDs."})
    assert response.status_code == 503
    assert response.json()["detail"] == "Check the Groq settings."


def test_connection_cannot_be_used_or_closed_by_another_access_profile(api):
    config = Settings(
        access_token=None,
        access_profiles={
            "one": {"token": "token-one", "readonly_database_url": "postgresql://localhost/one"},
            "two": {"token": "token-two", "readonly_database_url": "postgresql://localhost/two"},
        },
    )
    main.app.dependency_overrides[get_settings] = lambda: config
    first = {"Authorization": "Bearer token-one"}
    response = api.post("/connections", json={
        "host": "localhost", "database": "one", "username": "reader", "password": "test",
    }, headers=first)
    first["X-Database-Connection"] = response.json()["connection_id"]
    second = {**first, "Authorization": "Bearer token-two"}
    assert api.get("/schema", headers=second).status_code == 410
    assert api.delete("/connections/current", headers=second).status_code == 204
    assert api.get("/schema", headers=first).status_code == 200
