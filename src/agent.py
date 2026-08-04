from db import extract_schema, run_query_data
from providers import make_provider

DATA = "data/Chinook_Sqlite.sqlite"
MAX_ITERATIONS = 10
MODEL_RESULT_ROW_CAP = 50   # rows of a query result the model gets to see
DATA_EVENT_ROW_CAP = 500    # rows sent to the frontend for tables/charts

# neutral tool definition; each provider converts to its own wire format
TOOLS = [
    {
        'name': 'run_query',
        'description': 'Execute a read-only SQL query against the database and return the results.',
        'input_schema': {
            'type': 'object',
            'properties': {
                'sql': {
                    'type': 'string',
                    'description': 'A valid SQL query to run.',
                },
            },
            'required': ['sql'],
        },
    },
]


def _result_for_model(data):
    if "error" in data:
        return f"Error: {data['error']}"
    rows = data["rows"]
    shown = [tuple(row) for row in rows[:MODEL_RESULT_ROW_CAP]]
    summary = str(shown)
    if len(rows) > MODEL_RESULT_ROW_CAP:
        summary += f" ... ({len(rows) - MODEL_RESULT_ROW_CAP} more rows omitted, {len(rows)} total)"
    return summary


def run_agent_events(question, database=DATA, model='llama3.1:8b'):
    """Generator version of the agent loop.

    `model` picks the provider: names starting with "claude" go to the
    Anthropic API (needs ANTHROPIC_API_KEY), anything else to local Ollama.

    Yields event dicts as the loop progresses:
      {"type": "text", "content": ...}                       intermediate model text
      {"type": "tool_call", "name": ..., "sql": ...}
      {"type": "tool_result", "content": ...}                what the model sees
      {"type": "data", "columns": [...], "rows": [...],
       "row_count": N, "sql": ...}                           structured result for tables/charts
      {"type": "final", "answer": ...}
    """
    system_prompt = (
        "You are a SQL assistant. Answer questions about the database below by "
        "calling the run_query tool.\n"
        "- Always execute queries with run_query; never just show SQL in your answer.\n"
        "- If a query returns an error, fix the SQL and call run_query again.\n"
        "- Base your final answer only on actual query results.\n\n"
        f"Schema:\n{extract_schema(database)}"
    )

    provider = make_provider(model)
    provider.start(system_prompt, question)

    for _ in range(MAX_ITERATIONS):
        result = provider.chat(TOOLS)

        if not result['tool_calls']:
            yield {"type": "final", "answer": result['text']}
            return

        if result['text']:
            yield {"type": "text", "content": result['text']}

        for call in result['tool_calls']:
            if call['name'] != 'run_query':
                result_str = f"Error: unknown tool '{call['name']}'"
                yield {"type": "tool_call", "name": call['name'], "sql": None}
                yield {"type": "tool_result", "content": result_str}
            else:
                sql = call['arguments'].get('sql', '')
                yield {"type": "tool_call", "name": 'run_query', "sql": sql}

                data = run_query_data(sql, database)
                result_str = _result_for_model(data)
                yield {"type": "tool_result", "content": result_str}

                if "error" not in data:
                    yield {
                        "type": "data",
                        "columns": data["columns"],
                        "rows": data["rows"][:DATA_EVENT_ROW_CAP],
                        "row_count": len(data["rows"]),
                        "sql": sql,
                    }

            provider.add_tool_result(call, result_str)

    yield {"type": "final", "answer": "Max iterations reached without a final answer."}


def run_agent(question, database=DATA, model='llama3.1:8b'):
    answer = ""
    for event in run_agent_events(question, database=database, model=model):
        if event["type"] == "final":
            answer = event["answer"]
    return answer


if __name__ == '__main__':
    question = input("Ask a question about the database: ")
    for event in run_agent_events(question):
        print(event)
