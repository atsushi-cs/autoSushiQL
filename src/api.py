import asyncio
import io
import json
import tempfile
import threading
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.engine import make_url

from agent import MAX_HISTORY_TURNS, AgentError, run_agent, run_agent_events
from config import DEFAULT_MODEL, SAMPLE_DATABASE, UPLOAD_DIR
from db import DatabaseError, run_query_data, validate_database, write_csv
from models import list_models

ALLOWED_UPLOAD_SUFFIXES = {".sqlite", ".sqlite3", ".db"}
MAX_UPLOAD_BYTES = 500 * 1024 * 1024
UPLOAD_CHUNK_BYTES = 1024 * 1024
EXPORT_MAX_ROWS = 100_000
EXPORT_MAX_CHARS = 100_000_000
EXPORT_TIMEOUT_SECONDS = 60
SQLITE_HEADER = b"SQLite format 3\x00"

databases = {}
uploaded_files = set()  # files this process saved; the registry is in-memory, so they die with it


def register_sample_database():
    """List the sample only when it is really installed, not as an empty stand-in."""
    try:
        validate_database(SAMPLE_DATABASE)
    except DatabaseError:
        print("Sample database not installed. Run: python scripts/get_sample_data.py")
        return
    databases["default"] = {"target": SAMPLE_DATABASE, "label": "Chinook (sample)"}


@asynccontextmanager
async def lifespan(app):
    register_sample_database()
    yield
    for path in uploaded_files:
        path.unlink(missing_ok=True)
    uploaded_files.clear()


app = FastAPI(title="autoSushiQL", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],  # Vite dev server
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Row-Count", "X-Truncated"],
)


class LimitUploadSize:
    """Stops an oversized upload while it arrives. By the time an endpoint runs, FastAPI
    has already written the whole request body to temporary storage."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].endswith("/databases/upload"):
            return await self.app(scope, receive, send)
        received = 0
        limit = MAX_UPLOAD_BYTES + UPLOAD_CHUNK_BYTES  # room for the multipart wrapping

        async def limited_receive():
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise _too_large()
            return message

        await self.app(scope, limited_receive, send)


app.add_middleware(LimitUploadSize)


def _too_large():
    limit_mb = MAX_UPLOAD_BYTES // (1024 * 1024)
    return HTTPException(status_code=413, detail=f"The file is larger than {limit_mb} MB.")


def _validate_database(target):
    """Make sure `target` is actually usable before we register it."""
    try:
        validate_database(target)
    except DatabaseError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


class ConnectRequest(BaseModel):
    database_url: str


class DatabaseResponse(BaseModel):
    database_id: str
    label: str


class HistoryTurn(BaseModel):
    question: str = Field(max_length=10_000)
    sql: str | None = None
    answer: str | None = None


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=10_000)
    database_id: str = "default"
    model: str = DEFAULT_MODEL
    history: list[HistoryTurn] = Field(default=[], max_length=MAX_HISTORY_TURNS)

    def agent_arguments(self):
        return {"model": self.model, "history": [turn.model_dump() for turn in self.history]}


class QueryRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=100_000)
    database_id: str = "default"


class AskResponse(BaseModel):
    answer: str
    grounded: bool  # False when no query succeeded, so the answer isn't backed by data


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/models")
def models():
    return list_models()


@app.get("/databases")
def list_databases():
    return [{"database_id": db_id, "label": entry["label"]} for db_id, entry in databases.items()]


def _save_upload(file, dest):
    size = 0
    with dest.open("wb") as out:
        while chunk := file.file.read(UPLOAD_CHUNK_BYTES):
            if size == 0 and not chunk.startswith(SQLITE_HEADER):
                raise HTTPException(status_code=400, detail="That file is not a SQLite database.")
            size += len(chunk)
            if size > MAX_UPLOAD_BYTES:
                raise _too_large()
            out.write(chunk)
    if size == 0:
        raise HTTPException(status_code=400, detail="The file is empty.")


@app.post("/databases/upload", response_model=DatabaseResponse)
def upload_database(file: UploadFile):
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_UPLOAD_SUFFIXES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{suffix}'. Allowed: {sorted(ALLOWED_UPLOAD_SUFFIXES)}",
        )

    database_id = uuid.uuid4().hex
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    dest = UPLOAD_DIR / f"{database_id}{suffix}"
    try:
        _save_upload(file, dest)
        _validate_database(str(dest))
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    uploaded_files.add(dest)

    label = Path(file.filename or "uploaded database").name
    databases[database_id] = {"target": str(dest), "label": label}
    return DatabaseResponse(database_id=database_id, label=label)


@app.post("/databases/connect", response_model=DatabaseResponse)
def connect_database(req: ConnectRequest):
    _validate_database(req.database_url)
    database_id = uuid.uuid4().hex
    try:
        url = make_url(req.database_url)
        label = f"{url.drivername.split('+')[0]}://{url.host or ''}/{url.database or ''}"  # no credentials
    except Exception:
        label = "connected database"
    databases[database_id] = {"target": req.database_url, "label": label}
    return DatabaseResponse(database_id=database_id, label=label)


def _resolve_database(database_id):
    entry = databases.get(database_id)
    if entry is None and database_id == "default":
        raise HTTPException(
            status_code=404,
            detail="The sample database isn't installed. Run: python scripts/get_sample_data.py",
        )
    if entry is None:
        raise HTTPException(status_code=404, detail=f"Unknown database_id '{database_id}'")
    return entry["target"]


@app.post("/ask", response_model=AskResponse)
def ask(req: AskRequest):
    database = _resolve_database(req.database_id)
    try:
        final = run_agent(req.question, database=database, **req.agent_arguments())
    except AgentError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    return AskResponse(answer=final["answer"], grounded=final["grounded"])


@app.post("/ask/stream")
def ask_stream(req: AskRequest, request: Request):
    """Stream agent events as NDJSON so the client can render the tool-call log live.

    The stream always ends with one `final` or `error` event.
    """
    database = _resolve_database(req.database_id)

    stop = threading.Event()
    events = run_agent_events(
        req.question, database=database, should_stop=stop.is_set, **req.agent_arguments()
    )

    async def event_stream():
        # A model call can take a minute without producing an event, so watch for the client
        # leaving (Stop button, closed tab) while waiting for the next one.
        try:
            while True:
                step = asyncio.ensure_future(run_in_threadpool(next, events, None))
                while not step.done():
                    await asyncio.wait({step}, timeout=0.5)
                    if not step.done() and await request.is_disconnected():
                        return
                event = step.result()
                if event is None:
                    return
                yield json.dumps(event, allow_nan=False) + "\n"
        finally:
            stop.set()

    return StreamingResponse(event_stream(), media_type="application/x-ndjson")


@app.post("/query")
def query(req: QueryRequest):
    """Run SQL the user edited, under the same read-only rules as the model's."""
    data = run_query_data(req.sql, _resolve_database(req.database_id))
    if "error" in data:
        raise HTTPException(status_code=400, detail=data["error"])
    return {"type": "data", "row_count": len(data["rows"]), "sql": req.sql, **data}


@app.post("/query/csv")
def query_csv(req: QueryRequest):
    """The full result as CSV, not just the rows shown in the UI."""
    database = _resolve_database(req.database_id)
    file = tempfile.TemporaryFile()  # on disk, because results can be bigger than memory allows
    # utf-8-sig: Excel needs the byte order mark to read accents correctly
    text = io.TextIOWrapper(file, encoding="utf-8-sig", newline="")
    summary = write_csv(
        req.sql, database, text, EXPORT_MAX_ROWS, EXPORT_MAX_CHARS, EXPORT_TIMEOUT_SECONDS,
    )
    if "error" in summary:
        text.close()
        raise HTTPException(status_code=400, detail=summary["error"])
    text.detach()  # flushes, and leaves the file open
    file.seek(0)

    def chunks():
        with file:
            while chunk := file.read(UPLOAD_CHUNK_BYTES):
                yield chunk

    return StreamingResponse(
        chunks(),
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="result.csv"',
            "X-Row-Count": str(summary["row_count"]),
            "X-Truncated": "true" if summary["truncated"] else "false",
        },
    )


# serve the built frontend (frontend/dist) if present; API routes above take precedence
_frontend_dist = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if _frontend_dist.is_dir():
    app.mount("/", StaticFiles(directory=_frontend_dist, html=True), name="frontend")
