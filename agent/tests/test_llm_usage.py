from types import SimpleNamespace

from hazop_agent.pipeline import llm

SCHEMA = {'type': 'object', 'properties': {'a': {'type': 'integer'}}, 'required': ['a'], 'additionalProperties': False}


def fake_client(response):
    async def create(**kwargs):
        return response

    return SimpleNamespace(responses=SimpleNamespace(create=create))


def response_with_usage():
    usage = SimpleNamespace(input_tokens=100, input_tokens_details=SimpleNamespace(cached_tokens=40), output_tokens=7)
    return SimpleNamespace(output_text='{"a": 1}', usage=usage)


async def test_structured_call_returns_usage_when_asked(monkeypatch):
    monkeypatch.setattr(llm, 'get_client', lambda: fake_client(response_with_usage()))
    result = await llm.structured_call(system='s', content='c', schema=SCHEMA, schema_name='t', with_usage=True)
    assert result == ({'a': 1}, {'input': 100, 'cached': 40, 'output': 7})


async def test_structured_call_default_unchanged(monkeypatch):
    monkeypatch.setattr(llm, 'get_client', lambda: fake_client(response_with_usage()))
    result = await llm.structured_call(system='s', content='c', schema=SCHEMA, schema_name='t')
    assert result == {'a': 1}


async def test_structured_call_usage_zero_when_missing(monkeypatch):
    monkeypatch.setattr(llm, 'get_client', lambda: fake_client(SimpleNamespace(output_text='{"a": 1}')))
    result = await llm.structured_call(system='s', content='c', schema=SCHEMA, schema_name='t', with_usage=True)
    assert result == ({'a': 1}, {'input': 0, 'cached': 0, 'output': 0})


async def test_claude_usage_is_summed_over_the_repair_turn(monkeypatch):
    monkeypatch.setenv('PIPELINE_PROVIDER', 'anthropic')
    monkeypatch.setattr(llm, '_uncompilable_schemas', {'t'})  # straight to the unconstrained path, with its repair turn
    answers = iter(['{"b": 1}', '{"a": 1}'])

    def message():
        usage = SimpleNamespace(input_tokens=10, cache_read_input_tokens=30, cache_creation_input_tokens=0, output_tokens=7)
        return SimpleNamespace(stop_reason='end_turn', stop_details=None, usage=usage,
                               content=[SimpleNamespace(type='text', text=next(answers))])

    class Stream:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get_final_message(self):
            return message()

    monkeypatch.setattr(llm, 'get_anthropic_client', lambda: SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(stream=lambda **kw: Stream()))))
    result = await llm.structured_call(system='s', content=[llm.text_part('c')], schema=SCHEMA, schema_name='t', with_usage=True)
    assert result == ({'a': 1}, {'input': 80, 'cached': 60, 'output': 14})
