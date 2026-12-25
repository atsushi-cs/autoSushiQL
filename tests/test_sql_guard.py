import pytest

from sql_guard import UnsafeSQL, cap_explicit_limit, check_select, table_names_in

ALLOWED = [
    ("sqlite", "SELECT 1;"),
    ("sqlite", "SELECT 1 -- trailing comment"),
    ("sqlite", "WITH t AS (SELECT 1 AS a) SELECT * FROM t"),
    ("sqlite", "SELECT 1 UNION ALL SELECT 2"),
    ("sqlite", "SELECT 'DROP TABLE x; DELETE FROM y'"),
    ("sqlite", "SELECT strftime('%H:%M', 'now')"),
    ("postgresql", "SELECT $$; drop table x$$"),
    ("postgresql", "SELECT date_trunc('month', d), count(*) FILTER (WHERE a > 1) FROM t GROUP BY 1"),
    ("mysql", "SELECT `a`, GROUP_CONCAT(b SEPARATOR ',') FROM t GROUP BY `a`"),
]

REFUSED = [
    ("sqlite", ""),
    ("sqlite", None),
    ("sqlite", "SELEC 1 FRM"),
    ("sqlite", "DROP TABLE x"),
    ("sqlite", "INSERT INTO x VALUES (1)"),
    ("sqlite", "DELETE FROM x RETURNING *"),
    ("sqlite", "WITH t AS (SELECT 1) DELETE FROM x"),
    ("sqlite", "PRAGMA query_only = OFF"),
    ("sqlite", "ATTACH 'other.db' AS o"),
    ("sqlite", "VACUUM INTO 'copy.db'"),
    ("sqlite", "SELECT 1; DROP TABLE x"),
    ("sqlite", "SELECT load_extension('x')"),
    ("postgresql", "SELECT * INTO y FROM x"),
    ("postgresql", "WITH d AS (DELETE FROM x RETURNING *) SELECT * FROM d"),
    ("postgresql", "SELECT * FROM x FOR UPDATE"),
    ("postgresql", "COPY x TO '/tmp/x'"),
    ("postgresql", "COPY x TO PROGRAM 'sh'"),
    ("postgresql", "EXPLAIN ANALYZE DELETE FROM x"),
    ("postgresql", "DO $$ BEGIN DELETE FROM x; END $$"),
    ("postgresql", "CALL wipe()"),
    ("postgresql", "SELECT pg_catalog.pg_read_file('/etc/passwd')"),
    ("postgresql", "SELECT \"pg_read_file\"('/etc/passwd')"),
    ("postgresql", "SELECT * FROM dblink('host=x', 'DROP TABLE y') AS t(a int)"),
    ("postgresql", "SELECT set_config('statement_timeout', '0', false)"),
    ("postgresql", "SELECT 1 WHERE (SELECT pg_terminate_backend(1))"),
    ("mysql", "SELECT 1 INTO OUTFILE '/tmp/x'"),
    ("mysql", "SELECT 1 INTO @a"),
    ("mysql", "SELECT 1 /*!50000 INTO OUTFILE '/tmp/x' */"),
    ("mysql", "SELECT LOAD_FILE('/etc/passwd')"),
    ("mysql", "SELECT SLEEP(100)"),
    ("mysql", "SELECT * FROM x LOCK IN SHARE MODE"),
    ("oracle", "SELECT 1 FROM dual"),
]


@pytest.mark.parametrize("dialect, sql", ALLOWED)
def test_allows_plain_selects(dialect, sql):
    assert check_select(sql, dialect)


@pytest.mark.parametrize("dialect, sql", REFUSED)
def test_refuses_everything_else(dialect, sql):
    with pytest.raises(UnsafeSQL):
        check_select(sql, dialect)


@pytest.mark.parametrize("sql, expected", [
    ("SELECT a FROM t", "SELECT a FROM t"),
    ("SELECT a FROM t LIMIT 5", "SELECT a FROM t LIMIT 5"),
    ("SELECT a FROM t LIMIT 1000000", "SELECT a FROM t LIMIT 501"),
    ("SELECT a FROM t LIMIT 20, 1000000", "SELECT a FROM t LIMIT 20, 501"),
    ("SELECT a FROM t UNION SELECT b FROM u LIMIT 1000000", "SELECT a FROM t UNION SELECT b FROM u LIMIT 501"),
])
def test_explicit_limits_are_capped(sql, expected):
    assert cap_explicit_limit(sql, "mysql", 501) == expected


@pytest.mark.parametrize("sql, expected", [
    ("(SELECT a FROM t LIMIT 1000000)", "(SELECT a FROM t LIMIT 501)"),
    ("((SELECT a FROM t LIMIT 5, 1000000))", "((SELECT a FROM t LIMIT 5, 501))"),
    ("SELECT a FROM t LIMIT 1000000; -- end", "SELECT a FROM t LIMIT 501; -- end"),
    ("(SELECT 1) UNION (SELECT a FROM t LIMIT 1000)", "(SELECT 1) UNION (SELECT a FROM t LIMIT 1000)"),
    ("SELECT a FROM t WHERE b IN (SELECT c FROM u LIMIT 1000)", "SELECT a FROM t WHERE b IN (SELECT c FROM u LIMIT 1000)"),
    ("SELECT 'é LIMIT 9999' FROM t WHERE f & 0xF AND a REGEXP 'x' LIMIT 1000",
     "SELECT 'é LIMIT 9999' FROM t WHERE f & 0xF AND a REGEXP 'x' LIMIT 501"),
    ("SELECT a FROM t FETCH FIRST ROW ONLY", "SELECT a FROM t FETCH FIRST ROW ONLY"),
    ("SELECT a FROM t FETCH FIRST 1000 ROWS ONLY", "SELECT a FROM t FETCH FIRST 501 ROWS ONLY"),
])
def test_capping_a_limit_changes_only_the_number(sql, expected):
    assert cap_explicit_limit(sql, "mariadb", 501) == expected


@pytest.mark.parametrize("sql", [
    "SELECT t.limit FROM t WHERE t.n > 1000",
    "SELECT t.fetch FROM t WHERE t.n > 1000",
    "SELECT `limit` FROM t WHERE n > 1000",
])
def test_a_column_called_limit_is_not_a_limit(sql):
    assert cap_explicit_limit(sql, "mysql", 501) == sql


def test_a_column_called_limit_next_to_a_real_one():
    assert cap_explicit_limit("SELECT t.limit FROM t LIMIT 1000", "mysql", 501) == "SELECT t.limit FROM t LIMIT 501"


@pytest.mark.parametrize("count", ["1.5", "1e3"])
def test_a_limit_that_is_not_whole_is_refused(count):
    with pytest.raises(UnsafeSQL):
        cap_explicit_limit(f"SELECT 42 LIMIT {count}", "mysql", 501)


@pytest.mark.parametrize("dialect, sql, names", [
    ("sqlite", "SELECT o.id FROM Orders o JOIN items i ON i.o = o.id", ["Orders", "items"]),
    ("sqlite", "SELECT 1 FROM a WHERE x IN (SELECT y FROM b)", ["a", "b"]),
    ("sqlite", 'WITH "Order Details" AS (SELECT id FROM orders) SELECT z FROM "Order Details"', ["orders"]),
    ("sqlite", "WITH orders AS (SELECT id FROM orders) SELECT z FROM orders", ["orders"]),
    ("sqlite", "SELECT a FROM x UNION SELECT a FROM y", ["x", "y"]),
    ("postgresql", "SELECT 1 FROM Orders", ["orders"]),
    ("postgresql", 'SELECT 1 FROM "Orders"', ["Orders"]),
    ("sqlite", "SELECT FROM WHERE (", []),
])
def test_table_names_in(dialect, sql, names):
    assert sorted(table_names_in(sql, dialect)) == sorted(names)
