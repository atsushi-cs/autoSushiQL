# autoSushiQL

An AI agent that turns language into SQL Queries.

Ask questions about a database in plain English. A local Llama model (via Ollama) writes SQL, runs it against your database through a tool-calling loop, self-corrects on errors, and answers with real results — with a web UI that shows the agent's "thinking" (every query it runs), renders result tables, and builds customizable charts.

## How it works

```
React frontend (frontend/)
        │  NDJSON stream of agent events
FastAPI (src/api.py)  ──  upload/connect databases, /ask endpoints
        │
Agent loop (src/agent.py)  ──  Ollama chat + run_query tool, max 10 iterations
        │
DB layer (src/db.py)  ──  SQLAlchemy: schema extraction + query execution
        │
SQLite file / Postgres / MySQL
```

- `src/db.py` — dialect-agnostic schema extraction and query execution (SQLite file path or any SQLAlchemy URL)
- `src/agent.py` — the tool-calling loop; yields events (`tool_call`, `tool_result`, `data`, `final`) so clients can watch it work
- `src/api.py` — FastAPI wrapper: database upload/connect, blocking `/ask`, streaming `/ask/stream`, serves the built frontend
- `frontend/` — React + Vite chat UI with live tool-call log, result tables, and a chart builder
- `tests/ground_truth.py` — hand-checked question/SQL pairs for eval
- `progress.md` — build log, gotchas, and a failure log of model mistakes

## Setup

Prereqs: Python 3.13+, Node 20+, and [Ollama](https://ollama.com) running locally.

```bash
# model
ollama pull llama3.1:8b

# backend deps
pip install -r requirements.txt

# frontend
cd frontend
npm install
npm run build
cd ..
```

## Run

```bash
uvicorn api:app --app-dir src --port 8000   # from the repo root
```

Open http://localhost:8000. The bundled Chinook sample database is preloaded; upload your own SQLite file with the `+` button, or connect to Postgres/MySQL with a SQLAlchemy URL (requires the driver: `pip install psycopg2-binary` or `pip install pymysql`).

For frontend development with hot reload, run `npm run dev` in `frontend/` (serves on :5173, talks to the backend on :8000).

## API

| Endpoint | Description |
|---|---|
| `POST /ask` | `{question, database_id?, model?}` → `{answer}` |
| `POST /ask/stream` | Same body; streams NDJSON agent events |
| `POST /databases/upload` | Multipart SQLite file → `{database_id, label}` |
| `POST /databases/connect` | `{database_url}` (SQLAlchemy URL) → `{database_id, label}` |
| `GET /databases` | List registered databases |
| `GET /health` | Liveness check |

## Notes

- Local/dev tool: no auth, uploads are kept in `data/uploads/` for the server's lifetime with no cleanup, and the database registry is in-memory (resets on restart).
- The agent runs whatever SQL the model writes — point it at read-only data or a copy, not anything precious.
