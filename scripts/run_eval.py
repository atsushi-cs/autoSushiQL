"""Score models on the ground-truth questions.

    python scripts/run_eval.py --models llama3.1:8b qwen3:8b --repeat 3

Every question is asked `--repeat` times, because the same model can get it right
once and wrong the next time. The model's last successful query is run again in
full and its result is compared with the reference result (see src/scoring.py).
Each run is saved to eval_results/ as it goes, so stopping early loses nothing.
"""

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]

from agent import run_agent_events  # noqa: E402
from config import DEFAULT_MODEL, SAMPLE_DATABASE  # noqa: E402
from db import run_query_data, validate_database  # noqa: E402
from ground_truth import GROUND_TRUTH  # noqa: E402
from scoring import results_match  # noqa: E402

FULL_RESULT_ROWS = 20_000

CORRECT = "correct"
WRONG = "wrong"           # a query worked but answers a different question
NO_ANSWER = "no answer"   # the model never got a query to work, or ran out of steps
SYSTEM = "system error"   # Ollama down, missing key...; not the model's fault, not scored


def fetch(sql):
    return run_query_data(sql, SAMPLE_DATABASE, max_rows=FULL_RESULT_ROWS)


def reference_results(item):
    results = []
    for sql in [item["sql"], *item.get("also", [])]:
        data = fetch(sql)
        if "error" in data or data["truncated"]:
            raise RuntimeError(f"Reference SQL for {item['id']} failed: {data.get('error', 'too many rows')}")
        results.append(data["rows"])
    return results


def score(item, events):
    """Return (status, sql, note) for one run of the agent."""
    last = events[-1]
    queries = [e["sql"] for e in events if e["type"] == "data"]
    sql = queries[-1] if queries else None
    if last["type"] == "error":
        return (SYSTEM if last["kind"] == "system" else NO_ANSWER), sql, last["detail"]
    if sql is None:
        return NO_ANSWER, None, "answered without a query"
    data = fetch(sql)
    if "error" in data:
        return WRONG, sql, data["error"]
    ordered = item.get("ordered", False)
    if any(results_match(rows, data["rows"], ordered) for rows in reference_results(item)):
        return CORRECT, sql, ""
    return WRONG, sql, f"returned {len(data['rows'])} rows, starting {data['rows'][:1]}"[:200]


def run_model(model, items, repeat, save):
    runs = []
    system_errors_in_a_row = 0
    for attempt in range(repeat):
        for item in items:
            started = time.monotonic()
            events = list(run_agent_events(item["question"], database=SAMPLE_DATABASE, model=model))
            seconds = time.monotonic() - started
            status, sql, note = score(item, events)
            failed = sum(e["type"] == "tool_result" and e["content"].startswith("Error:") for e in events)
            run = {"model": model, "id": item["id"], "attempt": attempt + 1, "status": status,
                   "seconds": round(seconds, 1), "failed_queries": failed, "sql": sql, "note": note,
                   "answer": events[-1].get("answer")}
            runs.append(run)
            save(run)
            print(f"{model:<16} {attempt + 1}/{repeat} {item['id']:<24} {status:<13} {seconds:5.1f}s  {note}",
                  flush=True)
            system_errors_in_a_row = system_errors_in_a_row + 1 if status == SYSTEM else 0
            if system_errors_in_a_row == 2:
                print(f"Skipping the rest of {model}: {note}")
                return runs
    return runs


def summarize(runs):
    """Markdown tables: one line per model, then one line per question."""
    models = list(dict.fromkeys(r["model"] for r in runs))
    lines = ["| Model | Correct | Wrong | No answer | Always right | Avg time | Failed queries per question |",
             "|---|---|---|---|---|---|---|"]
    by_question = {}
    for model in models:
        scored = [r for r in runs if r["model"] == model and r["status"] != SYSTEM]
        if not scored:
            lines.append(f"| {model} | not scored | | | | | |")
            continue
        grouped = {}
        for r in scored:
            grouped.setdefault(r["id"], []).append(r["status"] == CORRECT)
        by_question[model] = grouped
        n = len(scored)
        count = {s: sum(r["status"] == s for r in scored) for s in (CORRECT, WRONG, NO_ANSWER)}
        lines.append(
            f"| {model} | {count[CORRECT]}/{n} ({count[CORRECT] / n:.0%}) | {count[WRONG]} | {count[NO_ANSWER]} "
            f"| {sum(all(v) for v in grouped.values())}/{len(grouped)} questions "
            f"| {sum(r['seconds'] for r in scored) / n:.0f}s | {sum(r['failed_queries'] for r in scored) / n:.1f} |"
        )
    lines += ["", "| Question | " + " | ".join(models) + " |", "|---|" + "---|" * len(models)]
    for question in dict.fromkeys(r["id"] for r in runs):
        cells = [by_question.get(m, {}).get(question, []) for m in models]
        lines.append(f"| {question} | " + " | ".join(f"{sum(c)}/{len(c)}" if c else "–" for c in cells) + " |")
    skipped = sum(r["status"] == SYSTEM for r in runs)
    if skipped:
        lines += ["", f"{skipped} runs hit a system error and were not scored."]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Score models on the ground-truth questions.")
    parser.add_argument("--models", nargs="+", default=[DEFAULT_MODEL])
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--only", nargs="+", metavar="ID", help="run just these question ids")
    args = parser.parse_args()

    ids = [q["id"] for q in GROUND_TRUTH]
    unknown = set(args.only or []) - set(ids)
    if unknown:
        parser.error(f"unknown question ids: {', '.join(sorted(unknown))}. Known: {', '.join(ids)}")
    if args.repeat < 1:
        parser.error("--repeat must be at least 1")
    try:
        validate_database(SAMPLE_DATABASE)
    except ValueError as e:
        parser.error(f"{e} Run: python scripts/get_sample_data.py")

    items = [q for q in GROUND_TRUTH if not args.only or q["id"] in args.only]
    out = ROOT / "eval_results" / f"{datetime.now():%Y%m%d-%H%M%S-%f}.jsonl"
    out.parent.mkdir(exist_ok=True)

    def save(run):
        with out.open("a") as f:
            f.write(json.dumps(run) + "\n")

    runs = []
    for model in args.models:
        runs += run_model(model, items, args.repeat, save)
    print("\n" + summarize(runs) + f"\n\nSaved to {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
