import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import run_eval
from config import SAMPLE_DATABASE
from ground_truth import GROUND_TRUTH
from scoring import results_match

needs_sample = pytest.mark.skipif(
    not Path(SAMPLE_DATABASE).exists(), reason="run scripts/get_sample_data.py first"
)

A = [["Rock", 10], ["Jazz", 5]]


@pytest.mark.parametrize("actual, ordered, same", [
    ([["Rock", 10], ["Jazz", 5]], True, True),
    ([["Jazz", 5], ["Rock", 10]], False, True),
    ([["Jazz", 5], ["Rock", 10]], True, False),                    # order asked for
    ([[10, "Rock"], [5, "Jazz"]], True, True),                     # column order
    ([[1, "Rock", 10], [2, "Jazz", 5]], True, True),               # extra column
    ([["Rock"], ["Jazz"]], False, False),                          # missing column
    ([["Rock", 5], ["Jazz", 10]], False, False),                   # columns match, rows don't
    ([["Rock", 10], ["Jazz", 5], ["Jazz", 5]], False, False),      # duplicate row
    ([["Rock", "10"], ["Jazz", 5.001]], True, True),               # number formats
    ([[1, 10], [2, 5]], True, False),                              # ids instead of names
    ([], False, False),
])
def test_results_match(actual, ordered, same):
    assert results_match(A, actual, ordered) is same


def test_leading_zeros_and_empty_results():
    assert not results_match([["007"]], [[7]])
    assert results_match([], [])


def test_repeated_values_need_distinct_columns():
    assert not results_match([[1, 1]], [[1]])
    assert results_match([[1, 1]], [[1, 1]])


@needs_sample
@pytest.mark.parametrize("item", GROUND_TRUTH, ids=lambda q: q["id"])
def test_reference_queries_give_the_recorded_result(item):
    for rows in run_eval.reference_results(item):
        assert len(rows) == item["rows"]
    first = item.get("first")
    if first:
        assert results_match([first], run_eval.reference_results(item)[0][:1])


def data(sql):
    return {"type": "data", "sql": sql}


@needs_sample
def test_score_uses_the_last_query_and_separates_failure_kinds():
    item = next(q for q in GROUND_TRUTH if q["id"] == "track_count")
    final = {"type": "final", "answer": "x", "grounded": True}
    right, wrong = data("SELECT COUNT(*) FROM Track"), data("SELECT COUNT(*) FROM Album")
    assert run_eval.score(item, [wrong, right, final])[0] == run_eval.CORRECT
    assert run_eval.score(item, [right, wrong, final])[0] == run_eval.WRONG
    assert run_eval.score(item, [final])[0] == run_eval.NO_ANSWER
    assert run_eval.score(item, [{"type": "error", "kind": "agent", "detail": "d"}])[0] == run_eval.NO_ANSWER
    assert run_eval.score(item, [{"type": "error", "kind": "system", "detail": "d"}])[0] == run_eval.SYSTEM


def test_summary_leaves_system_errors_out_of_the_score():
    def run(status, model="m", question="q"):
        return {"model": model, "id": question, "status": status, "seconds": 2, "failed_queries": 0}

    text = run_eval.summarize([run("correct"), run("wrong"), run("system error"), run("system error", "down")])
    assert "1/2 (50%)" in text and "| down | not scored" in text and "2 runs hit a system error" in text
