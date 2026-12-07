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
