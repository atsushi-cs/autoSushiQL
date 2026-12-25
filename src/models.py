"""Which models the user can pick from right now."""

import os
from urllib.parse import urlsplit

import ollama

from config import DEFAULT_MODEL

# Shown only when a key is set. Any other claude-* id still works through the API.
CLAUDE_MODELS = [
    ("claude-opus-5-6", "Claude Opus 5.6"),
    ("claude-sonnet-5-6", "Claude Sonnet 5.6"),
    ("claude-haiku-5-5", "Claude Haiku 5.5"),
]


LOCAL_GROUP = "On this computer"
REMOTE_OLLAMA_GROUP = "Ollama on another computer: your schema and results are sent there"
CLAUDE_GROUP = "Anthropic: your schema and results are sent there"


def _ollama_is_local():
    host = os.environ.get("OLLAMA_HOST", "").strip()
    if not host:
        return True
    name = urlsplit(host if "://" in host else f"//{host}").hostname
    return name in (None, "localhost", "127.0.0.1", "::1", "0.0.0.0")


def _runs_elsewhere(entry):
    """Ollama lists its cloud models next to local ones. They have "cloud" in the tag, and
    what is installed is only a small pointer instead of the weights."""
    return entry.model.endswith(("-cloud", ":cloud")) or (entry.size or 0) < 1_000_000


def _ollama_models():
    """Installed models that can call tools; the agent can't work with the others."""
    client = ollama.Client(timeout=5)
    found = []
    for entry in client.list().models:
        try:
            capabilities = client.show(entry.model).capabilities or []
        except Exception:  # one broken or just-deleted model shouldn't hide the rest
            continue
        if "tools" in capabilities:
            local = _ollama_is_local() and not _runs_elsewhere(entry)
            found.append({
                "id": entry.model, "label": entry.model, "local": local,
                "group": LOCAL_GROUP if local else REMOTE_OLLAMA_GROUP,
            })
    return sorted(found, key=lambda m: (not m["local"], m["id"]))


def list_models():
    """Return {"models": [{"id", "label", "local", "group"}], "default": id or None, "notice": str or None}."""
    notice = None
    try:
        models = _ollama_models()
        if not models:
            notice = f"Ollama has no model that can call tools. Run: ollama pull {DEFAULT_MODEL}"
    except Exception:  # not installed, not running, or too slow to answer
        models = []
        notice = "Ollama isn't running, so local models are unavailable."

    # only ever pick a local model on our own: any other would send data off this machine
    local = [m["id"] for m in models if m["local"]]
    default = DEFAULT_MODEL if DEFAULT_MODEL in local else (local[0] if local else None)

    if os.environ.get("ANTHROPIC_API_KEY"):
        models += [{"id": model_id, "label": label, "local": False, "group": CLAUDE_GROUP}
                   for model_id, label in CLAUDE_MODELS]
    return {"models": models, "default": default, "notice": notice}
