import hashlib
import json
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

import db
from db import DatabaseError, extract_schema, read_only_connection, run_query_data, validate_database


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.mark.parametrize("sql", [
    "DROP TABLE orders",
    "DELETE FROM orders",
    "CREATE TABLE x (a)",
    "PRAGMA query_only = OFF",
    "PRAGMA writable_schema = ON",
    "ATTACH ':memory:' AS other",
    "SELECT load_extension('x')",
])
def test_connection_refuses_writes_without_the_sql_guard(shop, sql):
    """The second layer has to hold when something slips past the parser."""
    before = digest(shop)
    with pytest.raises(Exception):
        with read_only_connection(shop) as conn:
            conn.exec_driver_sql(sql)
    assert digest(shop) == before


def test_drop_table_is_an_error_and_changes_nothing(shop):
    before = digest(shop)
    assert "read-only" in run_query_data("DROP TABLE orders", shop)["error"]
    assert digest(shop) == before


def test_reads_at_most_max_rows(shop):
    result = run_query_data("SELECT * FROM orders", shop, max_rows=100)
    assert len(result["rows"]) == 100 and result["truncated"]


def test_exact_fit_is_not_truncated(shop):
    result = run_query_data("SELECT * FROM orders", shop, max_rows=1200)
    assert len(result["rows"]) == 1200 and not result["truncated"]


def test_slow_query_is_stopped(shop):
    endless = "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r) SELECT count(*) FROM r"
    assert "stopped after 0.3 seconds" in run_query_data(endless, shop, timeout=0.3)["error"]


def test_colons_and_percents_in_literals_survive(shop):
    assert run_query_data("SELECT ' :foo', '%s 100%'", shop)["rows"] == [[" :foo", "%s 100%"]]


def test_values_are_safe_for_strict_json_and_javascript(shop):
    row = run_query_data("SELECT 9e999, 9007199254740993, 9007199254740991, x'00ff', NULL", shop)["rows"][0]
    assert row == ["inf", "9007199254740993", 9007199254740991, "<binary, 2 bytes>", None]
    json.dumps(row, allow_nan=False)


def test_missing_file_is_an_error_and_is_not_created(tmp_path):
    missing = tmp_path / "missing.sqlite"
    with pytest.raises(DatabaseError, match="not found"):
        validate_database(str(missing))
    assert "not found" in run_query_data("SELECT 1", str(missing))["error"]
    assert not missing.exists()


def test_validation_rejects_junk_empty_and_unsupported(tmp_path):
    junk = tmp_path / "junk.sqlite"
    junk.write_text("not a database " * 100)
    with pytest.raises(DatabaseError, match="not a database"):
        validate_database(str(junk))

    empty = tmp_path / "empty.sqlite"
    sqlite3.connect(empty).execute("PRAGMA user_version = 1").connection.close()
    with pytest.raises(DatabaseError, match="no tables"):
        validate_database(str(empty))

    with pytest.raises(DatabaseError, match="Unsupported"):
        validate_database("oracle://user:pass@host/db")


@pytest.mark.parametrize("url", [
    "sqlite://data/shop.db", "sqlite:///file:/tmp/shop.db?mode=ro&uri=true", "sqlite:///shop.db?mode=rwc",
])
def test_ambiguous_sqlite_urls_are_refused(url):
    with pytest.raises(DatabaseError, match="Write SQLite URLs as"):
        validate_database(url)


def test_views_are_in_the_schema(shop):
    conn = sqlite3.connect(shop)
    conn.execute("CREATE VIEW big_orders AS SELECT id, total FROM orders WHERE total > 100")
    conn.commit()
    conn.close()
    assert "View:big_orders" in extract_schema(shop)


def test_wal_mode_database_can_be_read(tmp_path):
    path = tmp_path / "wal.sqlite"
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("CREATE TABLE t (a)")
    conn.execute("INSERT INTO t VALUES (1)")
    conn.commit()
    conn.close()
    assert run_query_data("SELECT * FROM t", str(path))["rows"] == [[1]]


def test_path_with_special_characters(tmp_path, shop):
    odd = tmp_path / "my data?mode=rwc#1%20.sqlite"
    odd.write_bytes(Path(shop).read_bytes())
    assert run_query_data("SELECT count(*) FROM orders", str(odd))["rows"] == [[1200]]


def test_schema_lists_columns_and_foreign_keys(shop):
    schema = extract_schema(shop)
    assert "Table:customer" in schema and "FK: customer_id -> customer.id" in schema


class RecordingConnection:
    def __init__(self, is_mariadb=False):
        self.dialect = SimpleNamespace(is_mariadb=is_mariadb)
        self.log = []

    def exec_driver_sql(self, sql):
        self.log.append(sql)

    def rollback(self):
        self.log.append("ROLLBACK")


def test_postgres_session_is_read_only_before_any_query():
    conn = RecordingConnection()
    db._make_read_only(conn, "postgresql", 15, 500)
    assert conn.log[0] == "SET TRANSACTION READ ONLY"
    assert "SET LOCAL statement_timeout = 15000" in conn.log


@pytest.mark.parametrize("is_mariadb, limit", [
    (False, "SET SESSION max_execution_time = 15000"),
    (True, "SET SESSION max_statement_time = 15.0"),
])
def test_mysql_session_ends_in_a_read_only_transaction(is_mariadb, limit):
    conn = RecordingConnection(is_mariadb)
    db._make_read_only(conn, "mysql", 15, 500)
    assert conn.log[-2:] == ["ROLLBACK", "START TRANSACTION READ ONLY"]
    assert limit in conn.log and "SET SESSION sql_select_limit = 501" in conn.log


@pytest.mark.parametrize("variable, setup", [
    ("TEST_POSTGRES_URL", "postgres"),
    ("TEST_MYSQL_URL", "mysql"),
])
def test_live_server_refuses_writes(variable, setup):
    """Opt-in: point the variable at a throwaway server. It only tries to create one table."""
    url = os.environ.get(variable)
    if not url:
        pytest.skip(f"{variable} is not set")
    with pytest.raises(Exception, match="(?i)read.only"):
        with read_only_connection(url) as conn:
            conn.exec_driver_sql("CREATE TABLE autosushiql_write_test (a int)")
    assert run_query_data("SELECT 1, ':x', '100%'", url)["rows"] == [[1, ":x", "100%"]]
    columns = "information_schema.columns"
    slow = f"SELECT count(*) FROM {columns} a, {columns} b, {columns} c, {columns} d WHERE a.column_name < d.column_name"
    assert "stopped" in run_query_data(slow, url, timeout=1).get("error", "")


def test_a_broken_view_does_not_hide_the_tables(shop):
    conn = sqlite3.connect(shop)
    conn.execute("CREATE VIEW broken AS SELECT * FROM missing_table")
    conn.commit()
    conn.close()
    schema = extract_schema(shop)
    assert "customer_id" in schema and "View:broken (can't be read" in schema
    assert "can't be read" in extract_schema(shop, ["broken"])
