"""LLM provider adapters for the agent loop.

Each provider keeps its own native conversation history internally, because the
formats aren't interchangeable: Anthropic requires echoing the assistant's
content blocks back verbatim and pairing every tool result to a tool_use_id,
while Ollama uses flat role/content messages with no call ids.

The agent loop only sees the normalized interface:
    provider.start(system, user)
    result = provider.chat(tools)   # {"text": str, "tool_calls": [{"id", "name", "arguments"}]}
    provider.add_tool_result(call, content_str)   # for each tool_call, before the next chat()

Tools are defined in the neutral (Anthropic-style) shape:
    {"name": ..., "description": ..., "input_schema": {JSON schema}}
"""

from ollama import chat as ollama_chat


class OllamaProvider:
    def __init__(self, model):
        self.model = model
        self.messages = []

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
        response = ollama_chat(
            model=self.model,
            messages=self.messages,
            tools=self._convert_tools(tools),
        )
        self.messages.append(response.message)
        tool_calls = [
            {'id': None, 'name': tc.function.name, 'arguments': dict(tc.function.arguments)}
            for tc in (response.message.tool_calls or [])
        ]
        return {'text': response.message.content or '', 'tool_calls': tool_calls}

    def add_tool_result(self, call, content):
        self.messages.append({'role': 'tool', 'name': call['name'], 'content': content})


class AnthropicProvider:
    # Models where we opt into server-side refusal fallbacks (re-runs a
    # safety-classifier decline on claude-opus-4-8 in the same request).
    FALLBACK_MODELS = {'claude-opus-5', 'claude-fable-5'}

    def __init__(self, model='claude-opus-5'):
        import anthropic  # deferred so the Ollama path works without the SDK installed

        try:
            self.client = anthropic.Anthropic()  # credentials resolved from the environment
        except TypeError as e:
            raise RuntimeError(
                "Anthropic credentials not found. Set the ANTHROPIC_API_KEY "
                "environment variable (or log in with `ant auth login`) before "
                "using a claude-* model."
            ) from e
        self.model = model
        self.system = ''
        self.messages = []
        self._pending_results = []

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
        if self.model in self.FALLBACK_MODELS:
            response = self.client.beta.messages.create(
                betas=['server-side-fallback-2026-06-01'],
                fallbacks=[{'model': 'claude-opus-4-8'}],
                **kwargs,
            )
        else:
            response = self.client.messages.create(**kwargs)

        if response.stop_reason == 'refusal':
            return {'text': 'The request was declined by the model’s safety classifiers.',
                    'tool_calls': []}

        # echo content blocks back unchanged (required for tool_use/thinking pairing)
        self.messages.append({'role': 'assistant', 'content': response.content})

        text = ''.join(b.text for b in response.content if b.type == 'text')
        tool_calls = [
            {'id': b.id, 'name': b.name, 'arguments': dict(b.input)}
            for b in response.content if b.type == 'tool_use'
        ]
        return {'text': text, 'tool_calls': tool_calls}

    def add_tool_result(self, call, content):
        self._pending_results.append({
            'type': 'tool_result',
            'tool_use_id': call['id'],
            'content': content,
        })


def make_provider(model):
    if model.startswith('claude'):
        return AnthropicProvider(model)
    return OllamaProvider(model)
