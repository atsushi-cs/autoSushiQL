from types import SimpleNamespace

import pytest

import models


@pytest.fixture
def ollama_with(monkeypatch):
    def install(capabilities):
        class Client:
            def __init__(self, **kwargs):
                if capabilities is None:
                    raise ConnectionError("down")

            def list(self):
                return SimpleNamespace(models=[SimpleNamespace(model=name, size=5_000_000_000) for name in capabilities])

            def show(self, name):
                if capabilities[name] is None:
                    raise ConnectionError("deleted")
                return SimpleNamespace(capabilities=capabilities[name])

        monkeypatch.setattr(models.ollama, "Client", Client)
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        monkeypatch.delenv("OLLAMA_HOST", raising=False)

    return install


def test_lists_only_models_that_can_call_tools(ollama_with):
    ollama_with({"qwen3:8b": ["tools"], "llama3.1:8b": ["completion", "tools"], "embedder": ["embedding"]})
    result = models.list_models()
    assert [m["id"] for m in result["models"]] == ["llama3.1:8b", "qwen3:8b"]
    assert result["default"] == "llama3.1:8b" and result["notice"] is None


def test_default_falls_back_to_an_installed_model(ollama_with):
    ollama_with({"qwen3:8b": ["tools"]})
    assert models.list_models()["default"] == "qwen3:8b"


def test_claude_is_listed_with_a_key_but_never_chosen_automatically(ollama_with, monkeypatch):
    ollama_with(None)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    result = models.list_models()
    assert result["models"] and not any(m["local"] for m in result["models"])
    assert result["default"] is None and "Ollama isn't running" in result["notice"]


def test_ollama_cloud_models_are_labelled_and_never_the_default(ollama_with):
    ollama_with({"gpt-oss:120b-cloud": ["tools"]})
    result = models.list_models()
    assert result["default"] is None
    assert not result["models"][0]["local"] and "are sent there" in result["models"][0]["group"]


@pytest.mark.parametrize("host, local", [
    ("127.0.0.1:11434", True), ("http://localhost:11434", True), ("0.0.0.0", True),
    ("192.168.1.5:11434", False), ("https://gpu.example.com", False),
])
def test_ollama_on_another_computer_is_not_local(ollama_with, monkeypatch, host, local):
    ollama_with({"qwen3:8b": ["tools"]})
    monkeypatch.setenv("OLLAMA_HOST", host)
    result = models.list_models()
    assert result["models"][0]["local"] is local and result["default"] == ("qwen3:8b" if local else None)


def test_one_unreadable_model_does_not_hide_the_rest(ollama_with):
    ollama_with({"deleted:1b": None, "qwen3:8b": ["tools"]})
    assert [m["id"] for m in models.list_models()["models"]] == ["qwen3:8b"]


def test_a_local_model_named_claude_stays_local():
    from providers import OllamaProvider, make_provider
    assert isinstance(make_provider("claude-local:latest"), OllamaProvider)
