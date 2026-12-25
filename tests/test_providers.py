import asyncio
from types import SimpleNamespace

import ollama
import pytest

from providers import AnthropicProvider, OllamaProvider, Stopped


def test_ollama_keeps_the_tool_name_when_serialized():
    provider = OllamaProvider("m")
    provider.start("s", "u")
    provider.add_tool_result({"id": None, "name": "run_query"}, "result")
    sent = ollama.Message(**provider.messages[-1]).model_dump(exclude_none=True)
    assert sent == {"role": "tool", "tool_name": "run_query", "content": "result"}


def stop_on_second_check():
    """Lets the request start before the user presses Stop."""
    checks = iter([False])
    return lambda: next(checks, True)


class FakeClient(SimpleNamespace):
    async def __aenter__(self):
        return self

    async def __aexit__(self, *error):
        pass


def anthropic_provider(response):
    provider = AnthropicProvider.__new__(AnthropicProvider)
    provider.model = "claude-test"
    provider.sent = []

    provider.should_stop = lambda: False

    class Stream:
        def __init__(self, **kwargs):
            provider.sent.append(kwargs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *error):
            provider.closed = True

        async def get_final_message(self):
            if response is None:
                await asyncio.sleep(60)  # a connection that says nothing
            return response

    messages = SimpleNamespace(stream=Stream)
    provider._make_client = lambda: FakeClient(messages=messages, beta=SimpleNamespace(messages=messages))
    provider.start("s", "u")
    return provider


@pytest.mark.parametrize("stop_reason, truncated", [
    ("max_tokens", True), ("model_context_window_exceeded", True), ("end_turn", False), (None, True),
])
def test_anthropic_reports_truncation(stop_reason, truncated):
    block = SimpleNamespace(type="text", text="There are")
    provider = anthropic_provider(SimpleNamespace(stop_reason=stop_reason, content=[block]))
    assert provider.chat([])["truncated"] is truncated


def test_anthropic_sends_all_tool_results_in_one_message():
    provider = anthropic_provider(SimpleNamespace(stop_reason="end_turn", content=[]))
    for call_id in ("a", "b"):
        provider.add_tool_result({"id": call_id, "name": "run_query"}, "r")
    provider.chat([])
    last = provider.sent[0]["messages"][-1]
    assert [r["tool_use_id"] for r in last["content"]] == ["a", "b"]


@pytest.mark.parametrize("model, uses_fallback", [("claude-opus-5-6", True), ("claude-haiku-5-5", False)])
def test_anthropic_refusal_fallback_is_only_sent_where_supported(model, uses_fallback):
    response = SimpleNamespace(stop_reason="refusal", content=[])
    provider = anthropic_provider(response)
    provider.model = model
    assert provider.chat([])["refused"]
    assert (provider.sent[0].get("fallbacks") == "default") is uses_fallback


def test_anthropic_stop_closes_a_silent_connection():
    provider = anthropic_provider(None)
    provider.should_stop = stop_on_second_check()
    with pytest.raises(Stopped):
        provider.chat([])
    assert provider.closed


def chunk(content="", calls=None, done_reason=None):
    message = ollama.Message(role="assistant", content=content, tool_calls=calls)
    return ollama.ChatResponse(message=message, done_reason=done_reason)


def ollama_provider(chunks, should_stop=lambda: False):
    provider = OllamaProvider("m", should_stop)
    provider.closed = False

    async def stream():
        try:
            for item in chunks:
                if item is None:
                    await asyncio.sleep(60)  # a connection that says nothing
                yield item
        finally:
            provider.closed = True

    async def chat(**kwargs):
        return stream()

    provider._make_client = lambda: FakeClient(chat=chat)
    provider.start("s", "u")
    return provider


def test_ollama_joins_streamed_text_and_tool_calls():
    call = ollama.Message.ToolCall(function=ollama.Message.ToolCall.Function(name="run_query", arguments={"sql": "S"}))
    provider = ollama_provider([chunk("Let "), chunk("me look"), chunk(calls=[call]), chunk(done_reason="stop")])
    assert provider.chat([]) == {
        "text": "Let me look",
        "tool_calls": [{"id": None, "name": "run_query", "arguments": {"sql": "S"}}],
        "truncated": False,
    }
    assert provider.messages[-1].content == "Let me look" and provider.messages[-1].tool_calls == [call]


@pytest.mark.parametrize("done_reason", ["length", None])
def test_ollama_reports_an_unfinished_reply(done_reason):
    assert ollama_provider([chunk("There are", done_reason=done_reason)]).chat([])["truncated"]


def test_ollama_stop_closes_a_silent_connection():
    provider = ollama_provider([chunk("a"), None], should_stop=stop_on_second_check())
    with pytest.raises(Stopped):
        provider.chat([])
    assert provider.closed


@pytest.mark.parametrize("should_stop", [lambda: True, stop_on_second_check()], ids=["before", "during"])
def test_a_reply_that_arrives_after_stop_is_not_used(should_stop):
    provider = ollama_provider([chunk("done", done_reason="stop")], should_stop=should_stop)
    with pytest.raises(Stopped):
        provider.chat([])
