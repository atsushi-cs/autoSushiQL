import asyncio
import csv
import io
import json
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api
from conftest import query


@pytest.fixture
def client(tmp_path, monkeypatch, shop):
    monkeypatch.setattr(api, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(api, "SAMPLE_DATABASE", shop)
    monkeypatch.setattr(api, "databases", {})
    with TestClient(api.app) as client:
        yield client


def upload(client, content, name="x.sqlite"):
    return client.post("/databases/upload", files={"file": (name, content)})


def saved_uploads():
    return list(api.UPLOAD_DIR.glob("*")) if api.UPLOAD_DIR.exists() else []


def test_missing_sample_is_not_listed(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "SAMPLE_DATABASE", str(tmp_path / "none.sqlite"))
    monkeypatch.setattr(api, "databases", {})
    with TestClient(api.app) as client:
        assert client.get("/databases").json() == []
        response = client.post("/ask", json={"question": "q"})
    assert response.status_code == 404 and "get_sample_data.py" in response.json()["detail"]


def test_upload_is_registered_then_removed_at_shutdown(tmp_path, monkeypatch, shop):
    monkeypatch.setattr(api, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(api, "databases", {})
    with TestClient(api.app) as client:
        body = upload(client, Path(shop).read_bytes(), "shop.db").json()
        assert body["label"] == "shop.db"
        assert body["database_id"] in [d["database_id"] for d in client.get("/databases").json()]
        assert len(saved_uploads()) == 1
    assert saved_uploads() == []


@pytest.mark.parametrize("content, name, status", [
    (b"not a database", "x.sqlite", 400),
    (b"SQLite format 3\x00" + b"junk" * 500, "x.sqlite", 400),
    (b"", "x.sqlite", 400),
    (b"SQLite format 3\x00", "x.txt", 400),
])
def test_bad_uploads_are_refused_and_leave_nothing_behind(client, content, name, status):
    assert upload(client, content, name).status_code == status
    assert saved_uploads() == []


def test_oversized_upload_is_refused(client, shop, monkeypatch):
    monkeypatch.setattr(api, "MAX_UPLOAD_BYTES", 4096)
    assert upload(client, Path(shop).read_bytes()).status_code == 413
    assert saved_uploads() == []


def test_oversized_upload_is_stopped_before_it_reaches_the_endpoint(client, monkeypatch):
    monkeypatch.setattr(api, "MAX_UPLOAD_BYTES", 1024)
    monkeypatch.setattr(api, "UPLOAD_CHUNK_BYTES", 1024)
    monkeypatch.setattr(api, "_save_upload", lambda *a: pytest.fail("the endpoint ran"))
    assert upload(client, b"SQLite format 3\x00" + b"x" * 100_000).status_code == 413


@pytest.mark.parametrize("url", ["nonsense://x", "sqlite:////no/such/file.db", "oracle://a:secret@h/d"])
def test_bad_connection_urls_are_a_400_without_the_password(client, url):
    response = client.post("/databases/connect", json={"database_url": url})
    assert response.status_code == 400 and "secret" not in response.text


def test_ask_and_stream_agree_on_success(client, scripted):
    turns = [{"tool_calls": [query("SELECT 9e999")]}, {"text": "done"}]
    scripted(turns)
    assert client.post("/ask", json={"question": "q"}).json() == {"answer": "done", "grounded": True}
    scripted(turns)
    lines = client.post("/ask/stream", json={"question": "q"}).text.splitlines()
    assert json.loads(lines[-1])["type"] == "final"
    assert not any("Infinity" in line for line in lines)


def test_ask_and_stream_agree_on_failure(client, scripted):
    scripted([RuntimeError("model is down")])
    response = client.post("/ask", json={"question": "q"})
    assert response.status_code == 502 and response.json()["detail"] == "model is down"
    scripted([RuntimeError("model is down")])
    last = client.post("/ask/stream", json={"question": "q"}).text.splitlines()[-1]
    assert json.loads(last) == {"type": "error", "detail": "model is down", "kind": "system"}


def test_edited_sql_runs_read_only(client):
    body = client.post("/query", json={"sql": "SELECT count(*) AS n FROM orders"}).json()
    assert body["columns"] == ["n"] and body["rows"] == [[1200]] and body["type"] == "data"
    refused = client.post("/query", json={"sql": "DELETE FROM orders"})
    assert refused.status_code == 400 and "read-only" in refused.json()["detail"]
    assert client.post("/query", json={"sql": "SELECT 1", "database_id": "nope"}).status_code == 404


def test_csv_has_every_row_and_quotes_correctly(client):
    sql = "SELECT id, 'a \"b\", Holý' AS name FROM orders"
    response = client.post("/query/csv", json={"sql": sql})
    rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert rows[0] == ["id", "name"] and rows[1] == ["0", 'a "b", Holý'] and len(rows) == 1201
    assert response.headers["x-truncated"] == "false"


def test_csv_says_when_it_was_cut_short(client, monkeypatch):
    monkeypatch.setattr(api, "EXPORT_MAX_ROWS", 10)
    response = client.post("/query/csv", json={"sql": "SELECT * FROM orders"})
    assert response.headers["x-truncated"] == "true" and len(response.text.splitlines()) == 11
    assert response.headers["x-row-count"] == "10"


def test_csv_stops_at_a_size_limit(client, monkeypatch):
    monkeypatch.setattr(api, "EXPORT_MAX_CHARS", 50)
    response = client.post("/query/csv", json={"sql": "SELECT * FROM orders"})
    assert response.headers["x-truncated"] == "true" and len(response.content) <= 50 + 3  # + byte order mark
    huge_cell = client.post("/query/csv", json={"sql": "SELECT printf('%.*c', 400, 'a') AS t"})
    assert huge_cell.headers["x-row-count"] == "0" and huge_cell.headers["x-truncated"] == "true"


@pytest.mark.parametrize("sql", ["SELECT 1", "SELECT 1 WHERE 0"])
def test_csv_export_has_an_overall_time_limit(client, monkeypatch, sql):
    monkeypatch.setattr(api, "EXPORT_TIMEOUT_SECONDS", 0)
    response = client.post("/query/csv", json={"sql": sql})
    assert response.status_code == 400 and "stopped after 0 seconds" in response.json()["detail"]


def test_csv_keeps_binary_and_long_values(client):
    response = client.post("/query/csv", json={"sql": "SELECT x'00ff' AS b, printf('%.*c', 20000, 'a') AS t"})
    row = response.text.splitlines()[1]
    assert row.startswith("00ff,") and len(row) == 20005
    assert client.post("/query/csv", json={"sql": "DROP TABLE orders"}).status_code == 400


def test_history_reaches_the_model(client, scripted):
    provider = scripted([{"tool_calls": [query("SELECT 1")]}, {"text": "ok"}])
    history = [{"question": "Sales by year?", "sql": "SELECT 1", "answer": "a"}]
    client.post("/ask", json={"question": "and 2012?", "history": history})
    assert "Sales by year?" in provider.user_messages[0]
    assert client.post("/ask", json={"question": "q", "history": history * 6}).status_code == 422


def test_leaving_stops_the_agent(client, shop, monkeypatch):
    """Drive the endpoint directly: the test client can't disconnect half way."""
    stopped = threading.Event()

    def slow_agent(question, should_stop, **kwargs):
        yield {"type": "text", "content": "working"}
        while not should_stop():
            time.sleep(0.01)
        stopped.set()

    monkeypatch.setattr(api, "run_agent_events", slow_agent)

    class Gone:
        async def is_disconnected(self):
            return True

    async def read_all():
        response = api.ask_stream(api.AskRequest(question="q"), Gone())
        return [line async for line in response.body_iterator]

    assert len(asyncio.run(read_all())) == 1
    assert stopped.wait(2)
