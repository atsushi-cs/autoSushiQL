import agent
from agent import MAX_TOOL_CALLS, AgentError, run_agent, run_agent_events
from conftest import query

import sqlite3

import pytest

COUNT = {"tool_calls": [query("SELECT count(*) FROM orders")]}
BAD = {"tool_calls": [query("SELECT nope FROM orders")]}


def events(question, database):
    result = list(run_agent_events(question, database=database))
    assert [e["type"] in ("final", "error") for e in result].count(True) == 1
    assert result[-1]["type"] in ("final", "error")
    return result


def test_answers_from_a_successful_query(shop, scripted):
    provider = scripted([COUNT, {"text": "There are 1200 orders."}])
    result = events("How many orders?", shop)
    assert [e["type"] for e in result] == ["tool_call", "tool_result", "data", "final"]
    assert result[-1] == {"type": "final", "answer": "There are 1200 orders.", "grounded": True}
    assert "SQLite" in provider.system and "Table:orders" in provider.system
    assert "[(1200,)]" in provider.tool_results[0]


def test_recovers_from_a_failed_query(shop, scripted):
    provider = scripted([BAD, COUNT, {"text": "1200"}])
    assert events("q", shop)[-1]["grounded"]
    assert "no such column: nope" in provider.tool_results[0]


def test_invented_answer_after_failed_queries_is_not_shown_as_final(shop, scripted):
    scripted([BAD, {"text": "There are 10."}, {"text": "There are 10."}])
    result = events("q", shop)
    assert result[-1]["type"] == "error" and "no data" in result[-1]["detail"]


def test_answer_without_any_query_is_nudged_then_marked(shop, scripted):
    provider = scripted([{"text": "Hello!"}, {"text": "I answer questions about data."}])
    assert events("hi", shop)[-1]["grounded"] is False
    assert agent.NUDGE in provider.user_messages


def test_query_budget_covers_one_huge_turn(shop, scripted):
    scripted([{"tool_calls": [query("SELECT 1")] * (MAX_TOOL_CALLS + 5)}])
    result = events("q", shop)
    assert sum(e["type"] == "tool_call" for e in result) == MAX_TOOL_CALLS
    assert result[-1]["type"] == "error"


@pytest.mark.parametrize("arguments", [{}, {"sql": {"a": 1}}, {"sql": None}, "SELECT 1", None])
def test_malformed_arguments_go_back_to_the_model(shop, scripted, arguments):
    provider = scripted([{"tool_calls": [{"id": "x", "name": "run_query", "arguments": arguments}]},
                         COUNT, {"text": "1200"}])
    assert events("q", shop)[-1]["type"] == "final"
    assert "needs a 'sql' argument" in provider.tool_results[0]


def test_unknown_tool_goes_back_to_the_model(shop, scripted):
    provider = scripted([{"tool_calls": [query("x", name="drop_everything")]}, COUNT, {"text": "ok"}])
    assert events("q", shop)[-1]["type"] == "final"
    assert "unknown tool" in provider.tool_results[0]


def test_cut_off_reply_is_an_error_and_its_queries_do_not_run(shop, scripted):
    scripted([{**COUNT, "text": "There are", "truncated": True}])
    result = events("q", shop)
    assert len(result) == 1 and "cut off" in result[0]["detail"]


def test_provider_failure_is_an_error_event_and_an_exception(shop, scripted):
    scripted([RuntimeError("Could not reach Ollama.")])
    assert events("q", shop)[-1]["detail"] == "Could not reach Ollama."
    scripted([RuntimeError("Could not reach Ollama.")])
    with pytest.raises(AgentError, match="Ollama"):
        run_agent("q", database=shop)


def test_model_is_told_when_rows_are_missing(shop, scripted):
    provider = scripted([{"tool_calls": [query("SELECT * FROM orders")]}, {"text": "ok"}])
    events("q", shop)
    assert "Only the first 50 rows are shown" in provider.tool_results[0]


def test_refusal_ends_the_run_without_a_second_request(shop, scripted):
    provider = scripted([{"refused": True}])
    assert "declined" in events("q", shop)[-1]["detail"]
    assert len(provider.user_messages) == 1


def test_wide_rows_report_how_many_were_really_shown():
    rows = [["x" * 5000] for _ in range(10)]
    text = agent._result_for_model({"columns": ["a"], "rows": rows, "truncated": False})
    assert "Only the first 2 of 10 rows are shown" in text and "select fewer columns" in text


def call_tool(name, **arguments):
    return {"tool_calls": [{"id": "x", "name": name, "arguments": arguments}]}


def test_small_schema_goes_in_the_prompt_without_extra_tools(shop, scripted):
    provider = scripted([COUNT, {"text": "ok"}])
    events("q", shop)
    assert provider.tools == ["run_query"] and "customer_id" in provider.system


def test_large_schema_is_looked_up_with_tools(shop, scripted, monkeypatch):
    monkeypatch.setattr(agent, "FULL_SCHEMA_MAX_TABLES", 1)
    provider = scripted([
        call_tool("list_tables", search="ORD"),
        call_tool("get_schema", tables=["Orders"]),
        COUNT, {"text": "1200"},
    ])
    result = events("q", shop)
    assert result[-1] == {"type": "final", "answer": "1200", "grounded": True}
    assert provider.tools == ["run_query", "list_tables", "get_schema"]
    assert "customer_id" not in provider.system and "customer, orders" in provider.system
    assert provider.tool_results[0] == "orders"
    assert "customer_id" in provider.tool_results[1] and "Table:customer " not in provider.tool_results[1]


def test_wide_schema_also_switches_to_tools(shop, scripted, monkeypatch):
    monkeypatch.setattr(agent, "FULL_SCHEMA_MAX_CHARS", 10)
    provider = scripted([COUNT, {"text": "ok"}])
    events("q", shop)
    assert "get_schema" in provider.tools


@pytest.mark.parametrize("name, arguments, message", [
    ("get_schema", {"tables": ["order"]}, "Did you mean orders?"),
    ("get_schema", {"tables": []}, "must be a list"),
    ("get_schema", {"tables": [1]}, "must be a list"),
    ("get_schema", {"tables": ["orders"] * 11}, "at most 10"),
    ("list_tables", {"search": "zzz"}, "No table name contains"),
    ("list_tables", {"search": 5}, "must be text"),
])
def test_schema_tool_mistakes_go_back_to_the_model(shop, scripted, monkeypatch, name, arguments, message):
    monkeypatch.setattr(agent, "FULL_SCHEMA_MAX_TABLES", 1)
    provider = scripted([call_tool(name, **arguments), COUNT, {"text": "ok"}])
    assert events("q", shop)[-1]["type"] == "final"
    assert provider.tool_results[0].startswith("Error:") and message in provider.tool_results[0]


def test_looking_up_the_schema_does_not_count_as_evidence(shop, scripted, monkeypatch):
    monkeypatch.setattr(agent, "FULL_SCHEMA_MAX_TABLES", 1)
    scripted([call_tool("list_tables"), {"text": "Two tables."}, {"text": "Two tables."}])
    assert events("Which tables are there?", shop)[-1]["grounded"] is False


def test_follow_up_carries_earlier_turns_in_the_question(shop, scripted):
    provider = scripted([COUNT, {"text": "ok"}])
    history = [{"question": f"old {i}", "sql": f"SELECT {i}", "answer": "x" * 5000} for i in range(7)]
    list(run_agent_events("only for 2012", database=shop, history=history))
    sent = provider.user_messages[0]
    assert "old 1" not in sent and "SELECT 6" in sent and sent.endswith("New question: only for 2012")
    assert len(sent) < 10_000


def test_no_history_leaves_the_question_alone(shop, scripted):
    provider = scripted([COUNT, {"text": "ok"}])
    events("plain", shop)
    assert provider.user_messages == ["plain"]


def test_stop_interrupts_a_running_query(shop, scripted):
    endless = "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r) SELECT count(*) FROM r"
    scripted([{"tool_calls": [query(endless)]}])
    stopped = []
    result = []
    for event in run_agent_events("q", database=shop, should_stop=lambda: bool(stopped)):
        result.append(event)
        if event["type"] == "tool_call":
            stopped.append(True)
    assert result[-1]["detail"] == "Stopped." and len(result) == 2


def test_running_out_of_time_mid_reply_is_reported_as_such(shop, scripted):
    from providers import Stopped
    scripted([Stopped()])
    assert "300 seconds" in events("q", shop)[-1]["detail"]


def test_table_names_that_differ_only_in_case_stay_apart():
    names = ["Orders", "orders", "Track"]
    assert agent._find_table("Orders", names) == "Orders"
    assert agent._find_table("orders", names) == "orders"
    assert agent._find_table("ORDERS", names) is None
    assert agent._find_table("track", names) == "Track"


def test_long_schema_can_be_read_to_the_end(tmp_path):
    path = tmp_path / "wide.sqlite"
    conn = sqlite3.connect(path)
    conn.execute(f"CREATE TABLE wide ({', '.join(f'column_number_{i} INTEGER' for i in range(900))})")
    conn.close()
    pages, page = [], 1
    while True:
        text = agent._get_schema_result(str(path), ["wide"], {"tables": ["wide"], "page": page})["text"]
        assert text.startswith("Table:wide") and len(text) < agent.MODEL_RESULT_CHAR_CAP + 200
        pages.append(text)
        if "for the rest" not in text:
            break
        page += 1
    assert len(pages) > 1 and all(f"column_number_{i} " in "".join(pages) for i in range(900))
    assert "from 1 to" in agent._get_schema_result(str(path), ["wide"], {"tables": ["wide"], "page": 99})["error"]


def test_table_listing_is_bounded_by_size():
    text = agent._list_tables_result([f"{i:0100}" for i in range(200)], {})["text"]
    assert len(text) < agent.LISTING_CHAR_CAP + 200 and "of 200 names" in text


def test_failed_query_on_a_large_schema_shows_the_real_columns(shop, scripted, monkeypatch):
    monkeypatch.setattr(agent, "FULL_SCHEMA_MAX_TABLES", 1)
    provider = scripted([
        {"tool_calls": [query("SELECT buyer FROM Orders")]},
        {"tool_calls": [query("SELECT a FROM purchases")]},
        COUNT, {"text": "ok"},
    ])
    events("q", shop)
    assert "no such column" in provider.tool_results[0] and "customer_id" in provider.tool_results[0]
    assert "list_tables" in provider.tool_results[1]


def test_failed_query_on_a_small_schema_gets_no_hint(shop, scripted):
    provider = scripted([{"tool_calls": [query("SELECT buyer FROM orders")]}, COUNT, {"text": "ok"}])
    events("q", shop)
    assert "real columns" not in provider.tool_results[0]


def test_schema_hint_reads_table_names_from_the_sql(tmp_path):
    path = str(tmp_path / "hint.sqlite")
    conn = sqlite3.connect(path)
    conn.execute('CREATE TABLE "Order Details" (quantity INTEGER)')
    conn.execute("CREATE TABLE status (label TEXT)")
    conn.execute(f"CREATE TABLE wide ({', '.join(f'column_number_{i} INTEGER' for i in range(900))})")
    conn.close()
    names = ["Order Details", "status", "wide"]
    hint = agent._schema_hint(path, names, """SELECT status FROM "Order Details" WHERE x = 'wide'""")
    assert "quantity" in hint and "label" not in hint and "column_number" not in hint
    assert "page 2" in agent._schema_hint(path, names, "SELECT nope FROM wide")
