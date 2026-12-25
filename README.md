# autoSushiQL

An AI agent that turns language into SQL Queries.

Ask questions about a database in plain English. A model writes SQL, runs it against your database through a tool-calling loop, self-corrects on errors, and answers with real results. Models run locally through Ollama by default; Claude models are available if you set an API key. The web UI shows every query the agent runs, renders result tables and charts, lets you edit and rerun the SQL, and exports CSV.

[![The app turning a question into a table and a chart. Click to watch the demo.](demo/preview.jpg)](demo/autosushiql-demo.mp4)

[Watch the 90-second demo](demo/autosushiql-demo.mp4) (no sound). Waiting for the model is sped up, with the real time shown on screen.

## What it does

- Answers questions in plain English and shows every query it runs
- Turns results into bar, line or area charts, or a CSV file
- Lets you edit the SQL and run it again
- Takes follow-up questions, and stops when you tell it to
- Reads your database but never changes it: only `SELECT` queries run

## How it works

```
React frontend (frontend/)
        │  NDJSON stream of agent events
FastAPI (src/api.py)  ──  databases, models, /ask, /query
        │
Agent loop (src/agent.py)  ──  model + tools, with limits on steps, tool calls and time
        │
SQL guard (src/sql_guard.py)  ──  lets a single SELECT through, refuses the rest
        │
DB layer (src/db.py)  ──  read-only connections, timeouts, row limits
        │
SQLite file / Postgres / MySQL / MariaDB
```

- `src/agent.py`: the tool-calling loop. It yields events (`tool_call`, `tool_result`, `data`, then one `final` or `error`) so clients can watch it work. Big databases get `list_tables` and `get_schema` tools instead of the whole schema in the prompt.
- `src/providers.py`: adapters for Ollama and the Anthropic API
- `src/models.py`: lists the models you can pick
- `src/scoring.py`, `scripts/run_eval.py`, `tests/ground_truth.py`: the eval
- `progress.md`: build log, eval results, and a failure log of model mistakes

## Setup

Prereqs: Python 3.13+, Node 20.19+ or 22.12+, and [Ollama](https://ollama.com) running locally.

```bash
# models: the default, and a slower one that gets more answers right
ollama pull llama3.1:8b
ollama pull qwen3:8b

# backend deps
pip install -r requirements.txt

# sample database (Chinook, about 1 MB, checksum verified)
python scripts/get_sample_data.py

# frontend
cd frontend
npm ci
npm run build
cd ..
```

## Run

```bash
uvicorn api:app --app-dir src --port 8000   # from the repo root
```

Open http://localhost:8000. The Chinook sample is preloaded if you downloaded it. Upload your own SQLite file with the `+` button, or connect to Postgres/MySQL with a SQLAlchemy URL (requires the driver: `pip install psycopg2-binary` or `pip install pymysql`).

For frontend development with hot reload, run `npm run dev` in `frontend/` (serves on :5173, talks to the backend on :8000).

### Picking a model

The menu next to the database lists the installed Ollama models that can call tools.

| Model | Correct on the eval | Average time per question |
|---|---|---|
| `qwen3:8b` | 36 of 36 | 54s |
| `llama3.1:8b` (default) | 48 of 54 | 10s |

**Use `qwen3:8b` when the answer matters.** `llama3.1:8b` is quicker, but its wrong answers look just like right ones, so check the SQL it shows. The times come from one Mac and vary a lot. `progress.md` has the details.

To use Claude models, run `pip install anthropic` and set `ANTHROPIC_API_KEY` before starting the server. They haven't been tested with a real key yet. If Opus or Sonnet declines a request, another Claude model may answer it instead.

**Local models keep everything on your computer. Claude models, Ollama cloud models and an Ollama server on another machine receive your questions, your schema and query results.** The menu labels them, and the app never picks one for you.

### Follow-up questions

Each question stands alone unless you switch on **Follow up** next to the model menu, which sends the previous answer and its SQL along ("and in 2012?"). It turns itself off after each question on purpose: small models copy SQL they are shown and then get unrelated questions wrong.

## Tests and eval

```bash
pip install -r requirements-dev.txt
pytest
python scripts/run_eval.py --models llama3.1:8b qwen3:8b --repeat 3
```

The eval asks 18 questions about Chinook and compares each query's result, not its SQL text, with a hand-written reference. Ollama has to be running.

The Postgres and MySQL tests are skipped unless `TEST_POSTGRES_URL` or `TEST_MYSQL_URL` points at a throwaway database.

## API

| Endpoint | Description |
|---|---|
| `POST /ask` | `{question, database_id?, model?, history?}` → `{answer, grounded}`; 502 if the agent gives up |
| `POST /ask/stream` | Same body; streams NDJSON agent events. Closing the connection stops the agent |
| `POST /query` | `{sql, database_id?}` → columns and up to 500 rows |
| `POST /query/csv` | Same body → CSV of up to 100,000 rows or about 100 MB |
| `GET /models` | Models you can pick, the default, and a notice if there is a problem |
| `POST /databases/upload` | Multipart SQLite file (up to 500 MB) → `{database_id, label}` |
| `POST /databases/connect` | `{database_url}` (SQLAlchemy URL) → `{database_id, label}` |
| `GET /databases` | List registered databases |
| `GET /health` | Liveness check |

`grounded` is false when the model answered without a successful query, so the answer isn't based on your data.

## Safety

- Only a single `SELECT` runs, checked by a SQL parser and again by a read-only connection. The same goes for SQL you edit by hand.
- Queries stop after 15 seconds and return at most 500 rows. Pressing Stop interrupts the model and SQLite queries at once; a query on a database server runs until its own timeout.
- **Postgres, MySQL and MariaDB support has not been tested against live servers yet.** For those, connect with an account that only has `SELECT` rights.
- This is a local tool with no login, so don't expose it to a network. Uploads are deleted when the server shuts down normally, and the list of databases is forgotten on restart.
