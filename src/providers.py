"""LLM provider adapters for the agent loop.

Each provider keeps its own native conversation history internally, because the
formats aren't interchangeable: Anthropic requires echoing the assistant's
content blocks back verbatim and pairing every tool result to a tool_use_id,
while Ollama uses flat role/content messages with no call ids.

The agent loop only sees the normalized interface:
    provider.start(system, user)
    result = provider.chat(tools)   # {"text": str, "tool_calls": [{"id", "name", "arguments"}], "truncated": bool}
                                                  # plus "refused": True if the model declined
    provider.add_tool_result(call, content_str)   # for each tool_call, before the next chat()
    provider.add_user_message(text)               # after a reply that had no tool calls

Replies are streamed inside a cancellable task. When should_stop() turns true the connection
is closed at once, even if the model hasn't said anything yet, and chat() raises Stopped.

Tools are defined in the neutral (Anthropic-style) shape:
    {"name": ..., "description": ..., "input_schema": {JSON schema}}
"""

import asyncio

import httpx
import ollama

TIMEOUT_SECONDS = 180

# Ollama's own default window is small, and it drops the start of the prompt (our schema)
# without an error when a conversation outgrows it.
OLLAMA_CONTEXT_TOKENS = 8192


class Stopped(Exception):
    """The user cancelled, or the question ran out of time."""


def _run_until_stopped(coroutine, should_stop):
    async def main():
        task = asyncio.ensure_future(coroutine)
        while not should_stop():
            if task.done():
                return task.result()
            await asyncio.wait({task}, timeout=0.25)
        task.cancel()
        await asyncio.wait({task}, timeout=5)
        raise Stopped

    return asyncio.run(main())


class OllamaProvider:
    def __init__(self, model, should_stop=lambda: False):
        self.model = model
        self.should_stop = should_stop
        self.messages = []

    @staticmethod
    def _make_client():  # one per call, because a client belongs to the event loop it ran in
        return ollama.AsyncClient(timeout=TIMEOUT_SECONDS)

    def start(self, system, user):
        self.messages = [
            {'role': 'system', 'content': system},
            {'role': 'user', 'content': user},
        ]

    @staticmethod
    def _convert_tools(tools):
        return [
            {
                'type': 'function',
                'function': {
                    'name': t['name'],
                    'description': t['description'],
                    'parameters': t['input_schema'],
                },
            }
            for t in tools
        ]

    def chat(self, tools):
        return _run_until_stopped(self._chat(tools), self.should_stop)

    async def _chat(self, tools):
        text, thinking, raw_calls, done_reason = '', '', [], None
        try:
            async with self._make_client() as client:
                async for chunk in await client.chat(
                    model=self.model,
                    messages=self.messages,
                    tools=self._convert_tools(tools),
                    options={'num_ctx': OLLAMA_CONTEXT_TOKENS},
                    stream=True,
                ):
                    text += chunk.message.content or ''
                    thinking += chunk.message.thinking or ''
                    raw_calls += chunk.message.tool_calls or []
                    done_reason = chunk.done_reason or done_reason
        except (ConnectionError, httpx.ConnectError) as e:
            raise RuntimeError("Could not reach Ollama. Is it running?") from e
        except httpx.TimeoutException as e:
            raise RuntimeError(f"Ollama sent nothing for {TIMEOUT_SECONDS} seconds.") from e

        self.messages.append(ollama.Message(
            role='assistant', content=text, thinking=thinking or None, tool_calls=raw_calls or None,
        ))
        return {
            'text': text,
            'tool_calls': [
                {'id': None, 'name': tc.function.name, 'arguments': dict(tc.function.arguments)}
                for tc in raw_calls
            ],
            # no done_reason at all means the connection ended early
            'truncated': done_reason in (None, 'length'),
        }

    def add_tool_result(self, call, content):
        self.messages.append({'role': 'tool', 'tool_name': call['name'], 'content': content})

    def add_user_message(self, text):
        self.messages.append({'role': 'user', 'content': text})


class AnthropicProvider:
    # Models with server-side refusal fallbacks: when a safety classifier declines, the API
    # re-runs the request on another model in the same call. Haiku doesn't support it.
    FALLBACK_MODELS = {
        'claude-opus-5-6', 'claude-opus-5-5', 'claude-opus-5',
        'claude-sonnet-5-6', 'claude-sonnet-5-5',
        'claude-fable-5-2', 'claude-fable-5-1', 'claude-fable-5',
    }

    def __init__(self, model='claude-opus-5-6', should_stop=lambda: False):
        try:
            import anthropic  # noqa: F401 (deferred so the Ollama path works without the SDK)
        except ImportError as e:
            raise RuntimeError("Claude models need the Anthropic SDK: pip install anthropic") from e
        self.model = model
        self.should_stop = should_stop
        self.system = ''
        self.messages = []
        self._pending_results = []

    @staticmethod
    def _make_client():  # one per call, because a client belongs to the event loop it ran in
        import anthropic
        return anthropic.AsyncAnthropic(timeout=TIMEOUT_SECONDS)  # credentials come from the environment

    def start(self, system, user):
        self.system = system
        self.messages = [{'role': 'user', 'content': user}]
        self._pending_results = []

    def chat(self, tools):
        # all tool results for a turn must go back in a single user message
        if self._pending_results:
            self.messages.append({'role': 'user', 'content': self._pending_results})
            self._pending_results = []

        anthropic_tools = [
            {'name': t['name'], 'description': t['description'], 'input_schema': t['input_schema']}
            for t in tools
        ]
        kwargs = dict(
            model=self.model,
            max_tokens=16000,
            system=self.system,
            tools=anthropic_tools,
            messages=self.messages,
        )
        try:
            response = _run_until_stopped(self._request(kwargs), self.should_stop)
        except TypeError as e:
            if 'authentication' not in str(e):
                raise
            raise RuntimeError(
                "Anthropic credentials not found. Set the ANTHROPIC_API_KEY "
                "environment variable (or log in with `ant auth login`) before "
                "using a claude-* model."
            ) from e

        if response.stop_reason == 'refusal':
            return {'text': '', 'tool_calls': [], 'truncated': False, 'refused': True}

        # echo content blocks back unchanged (required for tool_use/thinking pairing)
        if response.content:
            self.messages.append({'role': 'assistant', 'content': response.content})

        text = ''.join(b.text for b in response.content if b.type == 'text')
        tool_calls = [
            {'id': b.id, 'name': b.name, 'arguments': dict(b.input)}
            for b in response.content if b.type == 'tool_use'
        ]
        return {
            'text': text,
            'tool_calls': tool_calls,
            # no stop_reason at all means the connection ended early
            'truncated': response.stop_reason in (None, 'max_tokens', 'model_context_window_exceeded'),
        }

    async def _request(self, kwargs):
        async with self._make_client() as client:
            if self.model in self.FALLBACK_MODELS:
                request = client.beta.messages.stream(
                    betas=['server-side-fallback-2026-07-01'],
                    fallbacks='default',
                    **kwargs,
                )
            else:
                request = client.messages.stream(**kwargs)
            async with request as stream:
                return await stream.get_final_message()

    def add_tool_result(self, call, content):
        self._pending_results.append({
            'type': 'tool_result',
            'tool_use_id': call['id'],
            'content': content,
        })

    def add_user_message(self, text):
        self.messages.append({'role': 'user', 'content': text})


def make_provider(model, should_stop=lambda: False):
    # Ollama names carry a tag ("name:8b") and Anthropic ids never do, so a local model
    # that happens to be called "claude-something" stays local
    if model.startswith('claude') and ':' not in model:
        return AnthropicProvider(model, should_stop)
    return OllamaProvider(model, should_stop)
