"""Decides whether a piece of model-written SQL may run at all.

This is the first of two layers. It parses the SQL in the target database's own
dialect and only lets a single SELECT through. The second layer is in db.py,
where the connection itself is read-only, so a statement that slips past the
parser still can't change anything.
"""

import logging

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.scope import traverse_scope
from sqlglot.tokens import TokenType

# sqlglot logs a warning when it meets syntax it doesn't model; we reject those anyway
logging.getLogger("sqlglot").setLevel(logging.ERROR)

# SQLAlchemy dialect name -> sqlglot dialect name. Databases outside this list are
# refused at connect time, because db.py has no read-only setup for them.
SQLGLOT_DIALECTS = {
    "sqlite": "sqlite",
    "postgresql": "postgres",
    "mysql": "mysql",
    "mariadb": "mysql",
}

FORBIDDEN_NODES = tuple(
    getattr(exp, name)
    for name in (
        "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "TruncateTable",
        "Command", "Copy", "LoadData", "Attach", "Detach", "Pragma", "Set", "Use", "Kill",
        "Transaction", "Commit", "Rollback", "Analyze", "Grant", "Into", "Lock",
    )
    if hasattr(exp, name)
)

# Callable from inside a plain SELECT, but they reach files, other servers, other
# sessions or settings, none of which a read-only transaction prevents.
FORBIDDEN_FUNCTIONS = {
    # sqlite
    "load_extension", "readfile", "writefile", "edit", "fts3_tokenizer",
    # postgres
    "set_config", "lo_import", "lo_export", "lo_get", "pg_sleep", "pg_sleep_for", "pg_sleep_until",
    "pg_terminate_backend", "pg_cancel_backend", "pg_reload_conf", "pg_rotate_logfile",
    "pg_switch_wal", "pg_promote", "pg_notify", "pg_logical_emit_message",
    "pg_stat_file", "pg_current_logfile",
    # mysql
    "load_file", "sleep", "benchmark", "get_lock", "release_lock", "release_all_locks",
    "sys_exec", "sys_eval", "master_pos_wait", "source_pos_wait",
}
FORBIDDEN_FUNCTION_PREFIXES = (
    "dblink", "pg_read_", "pg_ls_", "pg_advisory_", "pg_try_advisory_",
    "query_to_xml", "cursor_to_xml", "table_to_xml", "schema_to_xml", "database_to_xml",
)


class UnsafeSQL(ValueError):
    """The SQL was refused. The message is written for the model to act on."""


def _function_name(node):
    name = node.name if isinstance(node, exp.Anonymous) else node.sql_name()
    return str(name).lower()


def _single_statement(sql, dialect):
    try:
        statements = [s for s in sqlglot.parse(sql, dialect=SQLGLOT_DIALECTS[dialect])
                      if s is not None and not isinstance(s, exp.Semicolon)]
    except (SqlglotError, RecursionError) as e:
        raise UnsafeSQL(f"Could not parse the SQL: {e}") from e
    if len(statements) != 1:
        raise UnsafeSQL("Send exactly one SQL statement per call.")
    return statements[0]


def table_names_in(sql, dialect):
    """The real tables a statement reads (not its CTEs), or [] when it can't be parsed."""
    try:
        scopes = traverse_scope(_single_statement(sql, dialect))
    except (UnsafeSQL, SqlglotError):
        return []
    names = []
    for scope in scopes:
        for source in scope.sources.values():
            if isinstance(source, exp.Table) and isinstance(source.this, exp.Identifier):
                # Postgres reads an unquoted Orders as orders
                folds = dialect == "postgresql" and not source.this.quoted
                names.append(source.name.lower() if folds else source.name)
    return list(dict.fromkeys(names))


def check_select(sql, dialect):
    """Return `sql` stripped of its trailing semicolon, or raise UnsafeSQL."""
    if not isinstance(sql, str) or not sql.strip():
        raise UnsafeSQL("The sql argument must be a non-empty string.")
    sqlglot_dialect = SQLGLOT_DIALECTS.get(dialect)
    if sqlglot_dialect is None:
        raise UnsafeSQL(f"Unsupported database type '{dialect}'.")
    # MySQL runs the contents of /*! ... */ comments, but a parser sees only a comment
    if sqlglot_dialect == "mysql" and ("/*!" in sql or "/*M!" in sql.upper()):
        raise UnsafeSQL("MySQL executable comments (/*! ... */) are not allowed.")

    root = _single_statement(sql, dialect)
    if not isinstance(root, exp.Query):
        raise UnsafeSQL("Only SELECT queries are allowed. This database is read-only.")

    for node in root.walk():
        if isinstance(node, FORBIDDEN_NODES):
            raise UnsafeSQL(
                f"Only plain SELECT queries are allowed ({node.key.upper()} is not). "
                "This database is read-only."
            )
        if isinstance(node, exp.Func):
            name = _function_name(node)
            if name in FORBIDDEN_FUNCTIONS or name.startswith(FORBIDDEN_FUNCTION_PREFIXES):
                raise UnsafeSQL(f"The function {name}() is not allowed.")

    return sql.strip().rstrip(";").rstrip()


def cap_explicit_limit(sql, dialect, max_rows):
    """Lower the query's own outer LIMIT or FETCH FIRST to `max_rows`.

    Only the number is edited in the original text. Printing the parsed query back out
    could change unrelated parts of it into something the server doesn't accept.
    """
    # the parser decides whether there is a limit; the tokens only say where it is written
    root = _single_statement(sql, dialect)
    while isinstance(root, exp.Subquery) and root.args.get("limit") is None:
        root = root.this
    if root.args.get("limit") is None:
        return sql

    tokens = [t for t in sqlglot.tokenize(sql, dialect=SQLGLOT_DIALECTS[dialect])
              if t.token_type != TokenType.SEMICOLON]

    depths, depth = [], 0  # parenthesis depth of each token
    for token in tokens:
        if token.token_type == TokenType.R_PAREN:
            depth -= 1
        depths.append(depth)
        if token.token_type == TokenType.L_PAREN:
            depth += 1

    # in "(SELECT ... LIMIT 9)" the outer query is the one inside the parentheses
    first, last, outer = 0, len(tokens) - 1, 0
    while (first < last and tokens[first].token_type == TokenType.L_PAREN
           and tokens[last].token_type == TokenType.R_PAREN
           and all(d > outer for d in depths[first + 1:last])):
        first, last, outer = first + 1, last - 1, outer + 1

    starts = [i for i in range(first, last + 1) if depths[i] == outer
              and tokens[i].token_type in (TokenType.LIMIT, TokenType.FETCH)
              and tokens[i - 1].token_type != TokenType.DOT]  # t.limit is a column
    if not starts:
        return sql
    clause = tokens[starts[-1]:last + 1]
    numbers = [i for i, t in enumerate(clause) if t.token_type == TokenType.NUMBER]
    if not numbers:
        return sql  # FETCH FIRST ROW ONLY means one row
    count = clause[numbers[0]]
    if len(clause) > 3 and clause[2].token_type == TokenType.COMMA:
        count = clause[3]  # LIMIT offset, count
    if not count.text.isdigit():
        raise UnsafeSQL("LIMIT must be a whole number.")
    if int(count.text) <= max_rows:
        return sql
    return f"{sql[:count.start]}{max_rows}{sql[count.end + 1:]}"
