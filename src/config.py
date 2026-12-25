from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DATABASE = str(ROOT / "data" / "Chinook_Sqlite.sqlite")
UPLOAD_DIR = ROOT / "data" / "uploads"
DEFAULT_MODEL = "llama3.1:8b"
