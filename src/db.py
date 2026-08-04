from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import SQLAlchemyError


def make_engine(database):
    """`database` can be either a bare SQLite file path (kept for backward
    compatibility with existing callers) or a full SQLAlchemy URL, e.g.
    "postgresql+psycopg2://user:pass@host:5432/dbname" or
    "mysql+pymysql://user:pass@host:3306/dbname".
    """
    database_url = database if "://" in database else f"sqlite:///{database}"
    return create_engine(database_url)


def extract_schema(database):
    """Build a text schema description for the LLM prompt.

    Uses SQLAlchemy's inspector, which gives one API that works the same
    way across engines, so we don't need a separate PRAGMA/information_schema
    code path per database type.
    """
    engine = make_engine(database)
    inspector = inspect(engine)

    schema_string = ""
    for table_name in inspector.get_table_names():
        schema_string += f"Table:{table_name} \n"

        pk_cols = set(inspector.get_pk_constraint(table_name).get("constrained_columns") or [])
        for col in inspector.get_columns(table_name):
            display = f"   {col['name']}"
            if col["name"] in pk_cols:
                display += f" ({col['type']}, PK)"
            else:
                display += f" ({col['type']})"
            schema_string += display + "\n"

        for fk in inspector.get_foreign_keys(table_name):
            for local_col, remote_col in zip(fk["constrained_columns"], fk["referred_columns"]):
                schema_string += f"FK: {local_col} -> {fk['referred_table']}.{remote_col} \n"

    engine.dispose()

    return schema_string

def _json_safe(value):
    # rows can contain Decimal/datetime/bytes etc. that json.dumps chokes on
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def run_query_data(sql, database):
    """Run a query and return structured results for the API/frontend.

    Returns {"columns": [...], "rows": [[...], ...]} on success,
    or {"error": "..."} on failure.
    """
    engine = make_engine(database)
    try:
        with engine.connect() as conn:
            result = conn.execute(text(sql))
            columns = list(result.keys())
            rows = [[_json_safe(v) for v in row] for row in result.fetchall()]
        return {"columns": columns, "rows": rows}
    except SQLAlchemyError as e:
        return {"error": str(e)}
    finally:
        engine.dispose()


def run_query(sql, database):
    data = run_query_data(sql, database)
    if "error" in data:
        return f"Error: {data['error']}"
    return str([tuple(row) for row in data["rows"]])