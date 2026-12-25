import csv
import io
import math
import sqlite3
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path
from urllib.parse import quote

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

from sql_guard import SQLGLOT_DIALECTS, UnsafeSQL, cap_explicit_limit, check_select

QUERY_TIMEOUT_SECONDS = 15
CONNECT_TIMEOUT_SECONDS = 10
MAX_ROWS = 500          # rows fetched from the database for one query
MAX_CELL_CHARS = 10_000
JS_SAFE_INTEGER = 2**53 - 1

# what a SQLite connection may do; everything else is refused by the authorizer
_SQLITE_ALLOWED_ACTIONS = {
    sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE,
}
_SQLITE_ALLOWED_PRAGMAS = {
    # schema inspection
    "table_info", "table_xinfo", "table_list", "foreign_key_list",
    "index_list", "index_info", "index_xinfo",
    # read by SQLAlchemy / full-text search internals
    "read_uncommitted", "data_version", "encoding",
}


class DatabaseError(ValueError):
    """The target can't be used. The message is safe to show to the user."""


def _parse_target(database):
    """`database` is either a bare SQLite file path or a SQLAlchemy URL, e.g.
    "postgresql+psycopg2://user:pass@host:5432/dbname".
    """
    if "://" not in database:
        return "sqlite", database, None
    try:
        url = make_url(database)
    except Exception as e:
        raise DatabaseError("That is not a valid database URL.") from e
    dialect = url.get_backend_name()
    if dialect not in SQLGLOT_DIALECTS:
        raise DatabaseError(
            f"Unsupported database type '{dialect}'. Use SQLite, PostgreSQL, MySQL or MariaDB."
        )
    if dialect == "sqlite":
        path = url.database or ""
        # sqlite://data/x.db parses as host "data", file "x.db": a different file than was meant
        if url.host or url.query or path.startswith("file:"):
            raise DatabaseError(
                "Write SQLite URLs as sqlite:///relative/path.db or sqlite:////absolute/path.db, "
                "without options."
            )
        return "sqlite", path, None
    return dialect, None, url


def dialect_of(database):
    return _parse_target(database)[0]


def _sqlite_authorizer(action, arg1, arg2, db_name, trigger):
    if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() == "load_extension":
        return sqlite3.SQLITE_DENY
    if action in _SQLITE_ALLOWED_ACTIONS:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_PRAGMA and (arg1 or "").lower() in _SQLITE_ALLOWED_PRAGMAS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _open_sqlite(path):
    # mode=ro also stops SQLite from creating an empty file when the path is wrong
    uri = f"file:{quote(str(Path(path).resolve()))}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5, check_same_thread=False)
    conn.execute("PRAGMA query_only = ON")
    conn.set_authorizer(_sqlite_authorizer)
    return conn


def make_engine(database, timeout=QUERY_TIMEOUT_SECONDS):
    dialect, path, url = _parse_target(database)
    if dialect == "sqlite":
        if not path or path == ":memory:" or not Path(path).is_file():
            raise DatabaseError("SQLite file not found.")
        return create_engine("sqlite://", creator=lambda: _open_sqlite(path), poolclass=NullPool)

    connect_args = {}
    if url.get_driver_name() in ("psycopg2", "psycopg", "pymysql", "mysqldb"):
        connect_args["connect_timeout"] = CONNECT_TIMEOUT_SECONDS
    if url.get_driver_name() == "pymysql":
        # backstop in case the server-side limit can't be set
        connect_args["read_timeout"] = int(timeout) + 5
    return create_engine(url, connect_args=connect_args, poolclass=NullPool)


def _make_read_only(conn, dialect, timeout, max_rows):
    """Put a fresh server connection into a read-only transaction with a time limit."""
    if dialect == "postgresql":
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        conn.exec_driver_sql(f"SET LOCAL statement_timeout = {int(timeout * 1000)}")
        conn.exec_driver_sql("SET LOCAL lock_timeout = 5000")
        return

    # SET TRANSACTION can't change a transaction that has begun, so end that one first
    conn.exec_driver_sql("SET SESSION TRANSACTION READ ONLY")
    if max_rows is not None:
        conn.exec_driver_sql(f"SET SESSION sql_select_limit = {int(max_rows) + 1}")
    if conn.dialect.is_mariadb:
        conn.exec_driver_sql(f"SET SESSION max_statement_time = {float(timeout)}")
    else:
        conn.exec_driver_sql(f"SET SESSION max_execution_time = {int(timeout * 1000)}")
    conn.rollback()
    conn.exec_driver_sql("START TRANSACTION READ ONLY")


@contextmanager
def read_only_connection(database, timeout=QUERY_TIMEOUT_SECONDS, max_rows=None, should_stop=lambda: False):
    """The only way this app talks to a user's database."""
    engine = make_engine(database, timeout)
    try:
        with engine.connect() as conn:
            if engine.dialect.name == "sqlite":
                deadline = time.monotonic() + timeout
                conn.connection.driver_connection.set_progress_handler(
                    lambda: time.monotonic() > deadline or should_stop(), 10_000
                )
            else:
                _make_read_only(conn, engine.dialect.name, timeout, max_rows)
            yield conn
    finally:
        engine.dispose()


def _error_message(e, timeout):
    message = str(getattr(e, "orig", None) or e).strip()
    lowered = message.lower()
    if (lowered == "interrupted" or "statement timeout" in lowered
            or "maximum statement execution time" in lowered or "max_statement_time" in lowered):
        return f"The query was stopped after {timeout} seconds. Make it simpler or filter more rows."
    return message


def list_tables(database):
    """Names of all tables and views."""
    with read_only_connection(database) as conn:
        inspector = inspect(conn)
        return inspector.get_table_names() + inspector.get_view_names()


def _describe_table(inspector, name, kind):
    text = f"{kind}:{name} \n"
    pk_cols = set(inspector.get_pk_constraint(name).get("constrained_columns") or [])
    for col in inspector.get_columns(name):
        suffix = ", PK" if col["name"] in pk_cols else ""
        text += f"   {col['name']} ({col['type']}{suffix})\n"
    for fk in inspector.get_foreign_keys(name):
        for local_col, remote_col in zip(fk["constrained_columns"], fk["referred_columns"]):
            text += f"FK: {local_col} -> {fk['referred_table']}.{remote_col} \n"
    return text


def extract_schema(database, tables=None):
    """Build a text schema description for the LLM prompt, for all tables or just `tables`.

    Uses SQLAlchemy's inspector, which gives one API that works the same
    way across engines, so we don't need a separate PRAGMA/information_schema
    code path per database type.
    """
    parts, failures = [], []
    with read_only_connection(database) as conn:
        inspector = inspect(conn)
        views = inspector.get_view_names()
        names = inspector.get_table_names() + views if tables is None else tables
        for name in names:
            kind = "View" if name in views else "Table"
            # One broken view must not hide the tables that work. In Postgres an error also
            # ends the transaction, unless it happens inside a savepoint.
            guard = conn.begin_nested() if conn.dialect.name == "postgresql" else nullcontext()
            try:
                with guard:
                    parts.append(_describe_table(inspector, name, kind))
            except SQLAlchemyError as e:
                failures.append(e)
                parts.append(f"{kind}:{name} (can't be read, don't use it)\n")
    if tables is None and failures and len(failures) == len(names):
        raise failures[0]
    return "".join(parts)


def validate_database(database):
    """Raise DatabaseError unless `database` opens, reads and has at least one table.

    Caught broadly: a bad URL or missing driver can fail as ImportError or
    ValueError as easily as SQLAlchemyError.
    """
    try:
        with read_only_connection(database) as conn:
            inspector = inspect(conn)
            has_tables = bool(inspector.get_table_names() or inspector.get_view_names())
    except DatabaseError:
        raise
    except ImportError as e:
        raise DatabaseError(f"The driver for this database isn't installed ({e.name}).") from e
    except Exception as e:
        raise DatabaseError(f"Could not read the database: {_error_message(e, QUERY_TIMEOUT_SECONDS)}") from e
    if not has_tables:
        raise DatabaseError("The database has no tables.")


def _json_safe(value):
    """Make a cell safe for json.dumps *and* for JavaScript's JSON.parse."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value if abs(value) <= JS_SAFE_INTEGER else str(value)
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"<binary, {len(value)} bytes>"
    text = value if isinstance(value, str) else str(value)
    return text if len(text) <= MAX_CELL_CHARS else text[:MAX_CELL_CHARS] + "…"


@contextmanager
def _open_query(sql, database, max_rows, timeout, should_stop=lambda: False):
    """Check and start one SELECT; yields the open result."""
    dialect = dialect_of(database)
    sql = check_select(sql, dialect)
    if dialect in ("mysql", "mariadb"):
        # an explicit LIMIT overrides sql_select_limit, and the driver downloads whatever is left
        sql = cap_explicit_limit(sql, dialect, max_rows + 1)
    with read_only_connection(database, timeout, max_rows, should_stop) as conn:
        # Straight to the driver: SQLAlchemy's text() would treat ':x' inside a string
        # literal as a parameter, and drivers would do the same with '%'.
        result = conn.execution_options(no_parameters=True, stream_results=True).exec_driver_sql(sql)
        yield result
        result.close()


def run_query_data(sql, database, max_rows=MAX_ROWS, timeout=QUERY_TIMEOUT_SECONDS, should_stop=lambda: False):
    """Run one SELECT and return structured results for the API/frontend.

    Returns {"columns": [...], "rows": [[...], ...], "truncated": bool} on
    success, or {"error": "..."} on failure. At most `max_rows` rows are read.
    `should_stop` interrupts SQLite; servers stop at their own `timeout`.
    """
    try:
        with _open_query(sql, database, max_rows, timeout, should_stop) as result:
            columns = list(result.keys())
            rows = result.fetchmany(max_rows + 1)
        return {
            "columns": columns,
            "rows": [[_json_safe(v) for v in row] for row in rows[:max_rows]],
            "truncated": len(rows) > max_rows,
        }
    except (UnsafeSQL, DatabaseError) as e:
        return {"error": str(e)}
    except (SQLAlchemyError, sqlite3.Error) as e:
        return {"error": _error_message(e, timeout)}


def write_csv(sql, database, out, max_rows, max_chars, timeout):
    """Write a query's result to the text file `out`, a few rows at a time.

    Returns {"row_count": N, "truncated": bool} or {"error": "..."}. Cells are written
    in full, with binary values as hexadecimal.
    """
    def to_line(row):
        line = io.StringIO()
        csv.writer(line).writerow(
            [bytes(v).hex() if isinstance(v, (bytes, bytearray, memoryview)) else v for v in row]
        )
        return line.getvalue()

    # Postgres restarts its own timeout for every batch, so the total is watched here
    deadline = time.monotonic() + timeout
    count = 0
    try:
        with _open_query(sql, database, max_rows, timeout) as result:
            size = out.write(to_line(result.keys()))
            while True:
                rows = result.fetchmany(100)
                if time.monotonic() > deadline:
                    return {"error": f"The export was stopped after {timeout} seconds. Filter more rows."}
                if not rows:
                    return {"row_count": count, "truncated": False}
                for row in rows:
                    if count == max_rows:
                        return {"row_count": count, "truncated": True}
                    line = to_line(row)
                    if size + len(line) > max_chars:
                        return {"row_count": count, "truncated": True}
                    size += out.write(line)
                    count += 1
    except (UnsafeSQL, DatabaseError) as e:
        return {"error": str(e)}
    except (SQLAlchemyError, sqlite3.Error) as e:
        return {"error": _error_message(e, timeout)}


def run_query(sql, database):
    data = run_query_data(sql, database)
    if "error" in data:
        return f"Error: {data['error']}"
    return str([tuple(row) for row in data["rows"]])
