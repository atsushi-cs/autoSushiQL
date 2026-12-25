import difflib
import time

from config import DEFAULT_MODEL, SAMPLE_DATABASE
from db import dialect_of, extract_schema, list_tables, run_query_data
from providers import Stopped, make_provider
from sql_guard import table_names_in

DATA = SAMPLE_DATABASE
MAX_ITERATIONS = 10         # model turns per question
MAX_TOOL_CALLS = 15         # tool calls per question, across all turns
MAX_SECONDS = 300           # model calls are interrupted after this long
MAX_HISTORY_TURNS = 5       # earlier turns a follow-up question can refer to
HISTORY_CHARS = 1500        # per question, query and answer
MODEL_RESULT_ROW_CAP = 50   # rows of a query result the model gets to see
MODEL_RESULT_CHAR_CAP = 12_000
FULL_SCHEMA_MAX_TABLES = 60       # beyond either limit the model gets schema tools instead
FULL_SCHEMA_MAX_CHARS = 12_000
LISTING_CHAR_CAP = 6_000
TABLES_PER_SCHEMA_CALL = 10

# neutral tool definitions; each provider converts to its own wire format
QUERY_TOOLS = [
    {
        'name': 'run_query',
        'description': 'Execute a read-only SQL query against the database and return the results.',
        'input_schema': {
            'type': 'object',
            'properties': {
                'sql': {
                    'type': 'string',
                    'description': 'A single SELECT statement.',
                },
            },
            'required': ['sql'],
        },
    },
]

# Only offered when the schema is too big for the prompt: small models pick worse
# when they have tools they don't need.
SCHEMA_TOOLS = [
    {
        'name': 'list_tables',
        'description': 'List table names in the database, optionally only those containing some text.',
        'input_schema': {
            'type': 'object',
            'properties': {
                'search': {'type': 'string', 'description': 'Only list names containing this text.'},
            },
        },
    },
    {
        'name': 'get_schema',
        'description': 'Get the columns, types and foreign keys of up to '
                       f'{TABLES_PER_SCHEMA_CALL} tables. Call this before querying a table.',
        'input_schema': {
            'type': 'object',
            'properties': {
                'tables': {
                    'type': 'array',
                    'items': {'type': 'string'},
                    'description': 'Exact table names.',
                },
                'page': {'type': 'integer', 'description': 'For long results: which page, from 1.'},
            },
            'required': ['tables'],
        },
    },
]

DIALECT_NAMES = {
    'sqlite': 'SQLite', 'postgresql': 'PostgreSQL', 'mysql': 'MySQL', 'mariadb': 'MariaDB',
}

NUDGE = (
    "You have not run a successful query yet, so you have no data to answer from. "
    "Call the run_query tool now. If the question does not need data from the "
    "database, say so without stating any figures."
)


class AgentError(RuntimeError):
    """The agent stopped without an answer. The message is shown to the user."""


def _result_for_model(data):
    if "error" in data:
        return f"Error: {data['error']}"
    rows = data["rows"]
    shown, size = [], 0
    for row in rows[:MODEL_RESULT_ROW_CAP]:
        text = str(tuple(row))
        if size + len(text) > MODEL_RESULT_CHAR_CAP:
            break
        shown.append(text)
        size += len(text)
    summary = f"Columns: {data['columns']}\nRows: [{', '.join(shown)}]"
    if data["truncated"]:
        summary += (
            f"\nOnly the first {len(shown)} rows are shown and there are "
            f"more than {len(rows)}. Use COUNT(*) if you need the total."
        )
    elif len(shown) < len(rows):
        summary += f"\nOnly the first {len(shown)} of {len(rows)} rows are shown."
    if len(shown) < min(len(rows), MODEL_RESULT_ROW_CAP):
        summary += " The rows are very wide; select fewer columns to see more of them."
    return summary


def _list_tables_result(table_names, arguments):
    search = arguments.get('search') or ''
    if not isinstance(search, str):
        return {"error": "'search' must be text."}
    found = [name for name in table_names if search.lower() in name.lower()]
    if not found:
        return {"error": f"No table name contains '{search}'."}
    shown, size = [], 0
    for name in found:
        size += len(name) + 2
        if size > LISTING_CHAR_CAP:
            break
        shown.append(name)
    text = ", ".join(shown)
    if len(shown) < len(found):
        text += f"\nOnly {len(shown)} of {len(found)} names are shown. Use 'search' to narrow it down."
    return {"text": text}


def _find_table(name, table_names):
    """The table called `name`, ignoring case only when that can't mean two tables."""
    if name in table_names:
        return name
    same = [t for t in table_names if t.lower() == name.lower()]
    return same[0] if len(same) == 1 else None


def _pages(schema):
    """Split a schema into pages that fit the model, repeating the table name on each."""
    pages, page, heading = [], "", ""
    for line in schema.splitlines(keepends=True):
        if page and len(page) + len(line) > MODEL_RESULT_CHAR_CAP:
            pages.append(page)
            page = "" if line.startswith(("Table:", "View:")) else f"{heading} (continued)\n"
        if line.startswith(("Table:", "View:")):
            heading = line.strip()
        page += line
    return pages + [page]


def _get_schema_result(database, table_names, arguments):
    wanted = arguments.get('tables')
    if isinstance(wanted, str):  # small models often send one name instead of a list
        wanted = [wanted]
    if not wanted or not isinstance(wanted, list) or not all(isinstance(name, str) for name in wanted):
        return {"error": "'tables' must be a list of table names."}
    if len(wanted) > TABLES_PER_SCHEMA_CALL:
        return {"error": f"Ask for at most {TABLES_PER_SCHEMA_CALL} tables at a time."}

    found = []
    for name in wanted:
        table = _find_table(name, table_names)
        if table is None:
            by_lower_name = {t.lower(): t for t in table_names}
            close = [t for t in table_names if t.lower() == name.lower()] or [
                by_lower_name[c] for c in difflib.get_close_matches(name.lower(), by_lower_name, n=3)
            ]
            hint = f" Did you mean {' or '.join(close)}?" if close else ""
            return {"error": f"There is no table called '{name}'.{hint}"}
        if table not in found:
            found.append(table)

    pages = _pages(extract_schema(database, found))
    page = arguments.get('page') or 1
    if not isinstance(page, int) or not 1 <= page <= len(pages):
        return {"error": f"'page' must be a number from 1 to {len(pages)}."}
    text = pages[page - 1]
    if page < len(pages):
        text += f"\nThis is page {page} of {len(pages)}. Call get_schema again with page {page + 1} for the rest."
    return {"text": text}


def _schema_hint(database, table_names, sql):
    """The real columns of the tables a failed query mentions.

    Small models tend to guess column names over and over instead of calling get_schema.
    """
    found = [_find_table(name, table_names) for name in table_names_in(sql, dialect_of(database))]
    mentioned = [name for name in found if name][:TABLES_PER_SCHEMA_CALL]
    if not mentioned:
        return "\nUse list_tables to find the right table names."
    return f"\nThese are the real columns:\n{_get_schema_result(database, table_names, {'tables': mentioned})['text']}"


def _describe_database(database):
    """Return (schema section of the prompt, tools to offer, table names)."""
    table_names = list_tables(database)
    if len(table_names) <= FULL_SCHEMA_MAX_TABLES:
        schema = extract_schema(database)
        if len(schema) <= FULL_SCHEMA_MAX_CHARS:
            return f"Schema:\n{schema}", QUERY_TOOLS, table_names
    section = (
        f"The database has {len(table_names)} tables, too many to describe here. Find the ones you need "
        "with list_tables, then read their columns with get_schema before you write a query. "
        "Never guess table or column names.\n"
        f"Tables: {_list_tables_result(table_names, {}).get('text', '(none)')}"
    )
    return section, QUERY_TOOLS + SCHEMA_TOOLS, table_names


def _system_prompt(dialect, schema_section):
    return (
        f"You are a SQL assistant. Answer questions about the {DIALECT_NAMES[dialect]} database "
        "below by calling the run_query tool.\n"
        "- Always execute queries with run_query; never just show SQL in your answer.\n"
        "- The database is read-only. Send one SELECT statement per call.\n"
        "- If a query returns an error, fix the SQL and call run_query again.\n"
        "- Base your final answer only on actual query results.\n\n"
        f"{schema_section}"
    )


def _with_history(question, history):
    """Put earlier turns in front of the question.

    They go in the user message instead of as past assistant turns, because small models
    copy the shape of past turns and start writing SQL as text instead of calling the tool.
    """
    if not history:
        return question
    turns = []
    for turn in history[-MAX_HISTORY_TURNS:]:
        parts = [f"Question: {turn['question'][:HISTORY_CHARS]}"]
        if turn.get('sql'):
            parts.append(f"SQL used: {turn['sql'][:HISTORY_CHARS]}")
        if turn.get('answer'):
            parts.append(f"Answer: {turn['answer'][:HISTORY_CHARS]}")
        turns.append("\n".join(parts))
    return (
        "Earlier in this conversation:\n\n" + "\n\n".join(turns)
        + "\n\nThe new question may refer to those. Run a new query to answer it.\n"
        f"New question: {question}"
    )


def run_agent_events(question, database=DATA, model=DEFAULT_MODEL, history=(), should_stop=lambda: False):
    """Generator version of the agent loop.

    `model` picks the provider: Claude model ids go to the
    Anthropic API (needs ANTHROPIC_API_KEY), anything else to local Ollama.

    `history` holds the {"question", "sql", "answer"} turns this question follows up on,
    oldest first. Leave it out for a new question: small models copy the SQL they are shown,
    and answer unrelated questions wrongly because of it. When
    `should_stop()` turns true, the model call or query in progress is interrupted.

    Yields event dicts as the loop progresses:
      {"type": "text", "content": ...}                       intermediate model text
      {"type": "tool_call", "name": ..., "sql": ..., "arguments": {...}}
      {"type": "tool_result", "content": ...}                what the model sees
      {"type": "data", "columns": [...], "rows": [...],
       "row_count": N, "truncated": bool, "sql": ...}        structured result for tables/charts

    and always ends with exactly one of:
      {"type": "final", "answer": ..., "grounded": bool}     grounded = a query succeeded
      {"type": "error", "detail": ..., "kind": "agent" | "system"}
                                                             system = the setup failed, not the model
    """
    try:
        yield from _agent_loop(_with_history(question, history), database, model, should_stop)
    except Stopped:
        yield {"type": "error", "detail": "Stopped.", "kind": "agent"}
    except AgentError as e:
        yield {"type": "error", "detail": str(e), "kind": "agent"}
    except Exception as e:
        yield {"type": "error", "detail": str(e) or type(e).__name__, "kind": "system"}


def _agent_loop(question, database, model, should_stop):
    deadline = time.monotonic() + MAX_SECONDS
    out_of_time = f"Stopped after {MAX_SECONDS} seconds without a final answer."
    provider = make_provider(model, lambda: should_stop() or time.monotonic() > deadline)
    schema_section, tools, table_names = _describe_database(database)
    provider.start(_system_prompt(dialect_of(database), schema_section), question)

    tool_calls = 0
    tried_query = False
    succeeded = False
    nudged = False

    for _ in range(MAX_ITERATIONS):
        if should_stop():
            raise Stopped
        if time.monotonic() > deadline:
            raise AgentError(out_of_time)
        try:
            result = provider.chat(tools)
        except Stopped:
            if should_stop():
                raise
            raise AgentError(out_of_time) from None

        if result.get('refused'):
            raise AgentError("The model declined this request.")
        # a cut-off reply can hold half an answer or half a query, so use neither
        if result.get('truncated'):
            raise AgentError("The model's reply was cut off before it finished. Try a narrower question.")

        if not result['tool_calls']:
            if not succeeded and not nudged:
                nudged = True
                if result['text']:
                    yield {"type": "text", "content": result['text']}
                provider.add_user_message(NUDGE)
                continue
            if not succeeded and tried_query:
                raise AgentError(
                    "None of the model's queries worked, so there is no data to answer from. "
                    "Try rephrasing the question."
                )
            if not result['text'].strip():
                raise AgentError("The model returned an empty answer.")
            yield {"type": "final", "answer": result['text'], "grounded": succeeded}
            return

        if result['text']:
            yield {"type": "text", "content": result['text']}

        for call in result['tool_calls']:
            tool_calls += 1
            if tool_calls > MAX_TOOL_CALLS:
                raise AgentError(f"Stopped after {MAX_TOOL_CALLS} tool calls without a final answer.")

            arguments = call['arguments'] if isinstance(call['arguments'], dict) else {}
            sql = arguments.get('sql')
            shown_sql = sql if isinstance(sql, str) else None
            yield {"type": "tool_call", "name": call['name'], "sql": shown_sql, "arguments": arguments}

            if call['name'] in ('list_tables', 'get_schema'):
                if call['name'] == 'list_tables':
                    lookup = _list_tables_result(table_names, arguments)
                else:
                    lookup = _get_schema_result(database, table_names, arguments)
                result_str = lookup.get("text") or f"Error: {lookup['error']}"
                yield {"type": "tool_result", "content": result_str}
                provider.add_tool_result(call, result_str)
                continue

            tried_query = True
            if call['name'] != 'run_query':
                data = {"error": f"unknown tool '{call['name']}'"}
            elif shown_sql is None:
                data = {"error": "run_query needs a 'sql' argument containing the query as a string."}
            else:
                if should_stop():
                    raise Stopped
                data = run_query_data(sql, database, should_stop=should_stop)
                if should_stop():
                    raise Stopped

            result_str = _result_for_model(data)
            if "error" in data and shown_sql and tools is not QUERY_TOOLS:
                result_str += _schema_hint(database, table_names, shown_sql)
            yield {"type": "tool_result", "content": result_str}
            if "error" not in data:
                succeeded = True
                yield {
                    "type": "data",
                    "columns": data["columns"],
                    "rows": data["rows"],
                    "row_count": len(data["rows"]),
                    "truncated": data["truncated"],
                    "sql": sql,
                }
            provider.add_tool_result(call, result_str)

    raise AgentError(f"Stopped after {MAX_ITERATIONS} steps without a final answer.")


def run_agent(question, database=DATA, model=DEFAULT_MODEL, **options):
    """Run to completion and return the final event; raises AgentError if there isn't one."""
    for event in run_agent_events(question, database, model, **options):
        if event["type"] == "final":
            return event
        if event["type"] == "error":
            raise AgentError(event["detail"])
    raise AgentError("The agent stopped without an answer.")


if __name__ == '__main__':
    question = input("Ask a question about the database: ")
    for event in run_agent_events(question):
        print(event)
