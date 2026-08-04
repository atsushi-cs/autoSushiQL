import json
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.engine import make_url

from agent import DATA, run_agent, run_agent_events
from db import make_engine

app = FastAPI(title="autoSushiQL")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],  # Vite dev server
    allow_methods=["*"],
    allow_headers=["*"],
)

UPLOAD_DIR = Path("data/uploads")
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
ALLOWED_UPLOAD_SUFFIXES = {".sqlite", ".sqlite3", ".db"}

databases = {"default": {"target": DATA, "label": "Chinook (sample)"}}


def _validate_database(target):
    """Make sure `target` is actually connectable/inspectable before we register it.

    Caught broadly: a bad URL/missing driver can fail as ImportError or
    ValueError as easily as SQLAlchemyError, and all of those should come
    back to the client as a clean 400 rather than a 500.
    """
    engine = None
    try:
        engine = make_engine(target)
        with engine.connect():
            pass
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Could not connect to database: {e}")
    finally:
        if engine is not None:
            engine.dispose()


class ConnectRequest(BaseModel):
    database_url: str


class DatabaseResponse(BaseModel):
    database_id: str
    label: str


class AskRequest(BaseModel):
    question: str
    database_id: str = "default"
    model: str = "llama3.1:8b"


class AskResponse(BaseModel):
    answer: str


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/databases")
def list_databases():
    return [{"database_id": db_id, "label": entry["label"]} for db_id, entry in databases.items()]


@app.post("/databases/upload", response_model=DatabaseResponse)
def upload_database(file: UploadFile):
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_UPLOAD_SUFFIXES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{suffix}'. Allowed: {sorted(ALLOWED_UPLOAD_SUFFIXES)}",
        )

    database_id = uuid.uuid4().hex
    dest = UPLOAD_DIR / f"{database_id}{suffix}"
    with dest.open("wb") as out:
        out.write(file.file.read())

    try:
        _validate_database(str(dest))
    except HTTPException:
        dest.unlink(missing_ok=True)
        raise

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
    if entry is None:
        raise HTTPException(status_code=404, detail=f"Unknown database_id '{database_id}'")
    return entry["target"]


@app.post("/ask", response_model=AskResponse)
def ask(req: AskRequest):
    database = _resolve_database(req.database_id)
    answer = run_agent(req.question, database=database, model=req.model)
    return AskResponse(answer=answer)


@app.post("/ask/stream")
def ask_stream(req: AskRequest):
    """Stream agent events as NDJSON so the client can render the tool-call log live."""
    database = _resolve_database(req.database_id)

    def event_stream():
        try:
            for event in run_agent_events(req.question, database=database, model=req.model):
                yield json.dumps(event) + "\n"
        except Exception as e:
            yield json.dumps({"type": "error", "detail": str(e)}) + "\n"

    return StreamingResponse(event_stream(), media_type="application/x-ndjson")


# serve the built frontend (frontend/dist) if present; API routes above take precedence
_frontend_dist = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if _frontend_dist.is_dir():
    app.mount("/", StaticFiles(directory=_frontend_dist, html=True), name="frontend")
