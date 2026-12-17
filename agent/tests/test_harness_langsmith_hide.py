import base64
import json
import os
import uuid

import langsmith
import pytest
from langchain_core.messages import ToolMessage
from langchain_core.tracers.langchain import LangChainTracer
from langsmith import run_trees
from langsmith import utils as ls_utils

from hazop_agent.harness.langsmith_hide import hide_images_in_langsmith, omit_images

RAW = os.urandom(300_000)
BIG = base64.b64encode(RAW).decode('ascii')  # 400,000 characters: what a rendered PNG looks like in a message
KB = round(len(BIG) * 3 / 4 / 1024)
TEXT = 'Region tk01 holds the tank farm and its pumps. ' * 200  # long, but ordinary text
SMALL = len(TEXT) + 2000  # the text and a few notes, against 1.2 MB of images


def size(value):
    return len(json.dumps(value, default=str))


def payload():
    return {'messages': [[
        {'type': 'human', 'content': [{'type': 'text', 'text': TEXT},
                                      {'type': 'image_url', 'image_url': {'url': f'data:image/png;base64,{BIG}', 'detail': 'high'}}]},
        {'type': 'human', 'content': [{'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg', 'data': BIG}}]},
        {'type': 'tool', 'content': [{'type': 'image', 'base64': BIG, 'mime_type': 'image/png'}, {'type': 'text', 'text': 'scratch/a.png: 9x9px'}]},
    ]], 'note': 'kept'}


def test_images_are_replaced_by_a_note_with_their_type_and_size_and_text_is_kept():
    data = payload()
    out = omit_images(data)
    assert size(out) < SMALL < 1_000_000 < size(data)
    first, second, third = out['messages'][0]
    assert first['content'][0]['text'] == TEXT and first['content'][1]['image_url'] == {'url': f'[image omitted: png {KB} KB]', 'detail': 'high'}
    assert second['content'][0]['source'] == {'type': 'base64', 'media_type': 'image/jpeg', 'data': f'[image omitted: jpeg {KB} KB]'}
    assert third['content'] == [{'type': 'image', 'base64': f'[image omitted: png {KB} KB]', 'mime_type': 'image/png'},
                                {'type': 'text', 'text': 'scratch/a.png: 9x9px'}]
    assert out['note'] == 'kept'


def test_the_argument_is_never_edited_and_a_payload_without_images_comes_back_as_it_is():
    data = payload()
    omit_images(data)
    assert data['messages'][0][0]['content'][1]['image_url']['url'].endswith(BIG)  # what the model sees is untouched
    plain = {'a': [1, 'two', {'b': TEXT}], 'c': ('x', 'y')}
    assert omit_images(plain) is plain


def test_a_langchain_message_with_image_content_is_hidden_without_changing_the_message():
    message = ToolMessage(content=[{'type': 'image', 'base64': BIG, 'mime_type': 'image/png'}, {'type': 'text', 'text': 'ok'}], tool_call_id='c1')
    out = omit_images({'output': message, 'messages': [message]})
    assert size(out) < 2000 and out['output']['content'][1] == {'type': 'text', 'text': 'ok'} and out['output']['tool_call_id'] == 'c1'
    assert out['output']['content'][0]['base64'] == f'[image omitted: png {KB} KB]'
    assert message.content[0]['base64'] == BIG
    text_only = ToolMessage(content='fine', tool_call_id='c2')
    assert omit_images({'output': text_only})['output'] is text_only


def test_other_long_base64_strings_and_bytes_are_replaced_but_short_ones_and_prose_are_not():
    assert omit_images({'blob': BIG})['blob'] == f'[base64 omitted: data {KB} KB]'
    assert omit_images({'png': 'iVBORw0KGgo' + BIG})['png'].startswith('[image omitted: png ')
    assert omit_images({'raw': RAW})['raw'].startswith('[bytes omitted: ')
    short = base64.b64encode(os.urandom(300)).decode('ascii')
    assert omit_images([short, TEXT, 'word ' + BIG]) == [short, TEXT, 'word ' + BIG]  # a space means prose, not a blob


def test_it_never_raises():
    class Bad:
        @property
        def content(self):
            raise RuntimeError('boom')

    class BadDump:
        content = [{'type': 'image', 'base64': BIG}]

        def model_dump(self):
            raise RuntimeError('boom')
    loop = {}
    loop['self'] = loop
    for value in (Bad(), BadDump(), loop, None, 3, {1: BIG, (2, 3): 'x'}):
        omit_images(value)
    assert omit_images(loop) is loop
    deep = cur = []
    for _ in range(500):
        cur.append([])
        cur = cur[0]
    assert omit_images(deep) is deep


def test_the_client_hook_is_applied_to_the_run_payload_before_it_is_sent():
    client = langsmith.Client(api_key='fake', api_url='http://127.0.0.1:9', hide_inputs=omit_images, hide_outputs=omit_images, auto_batch_tracing=False)
    data = payload()
    run = client._run_transform({'id': uuid.uuid4(), 'name': 'n', 'run_type': 'chain', 'inputs': data, 'outputs': payload(), 'start_time': None})
    assert size(run['inputs']) < SMALL and size(run['outputs']) < SMALL and run['inputs']['note'] == 'kept'
    assert data['messages'][0][0]['content'][1]['image_url']['url'].endswith(BIG)
    assert size(client._hide_run_outputs(payload())) < SMALL  # update_run takes this path for outputs, and _hide_run_inputs for inputs


def test_langsmith_tracing_uses_the_hiding_client_only_when_tracing_is_on(monkeypatch, request):
    request.addfinalizer(ls_utils.get_env_var.cache_clear)  # langsmith caches its environment lookups
    ls_utils.get_env_var.cache_clear()
    monkeypatch.setattr(run_trees, '_CLIENT', None)
    monkeypatch.setenv('LANGSMITH_API_KEY', 'fake')
    monkeypatch.setenv('LANGSMITH_TRACING', 'false')
    monkeypatch.delenv('LANGCHAIN_TRACING_V2', raising=False)
    assert hide_images_in_langsmith() is False and run_trees._CLIENT is None
    monkeypatch.setenv('LANGSMITH_TRACING', 'true')
    ls_utils.get_env_var.cache_clear()
    assert hide_images_in_langsmith() is True
    assert run_trees._CLIENT._hide_inputs is omit_images and run_trees._CLIENT._hide_outputs is omit_images
    assert LangChainTracer().client is run_trees._CLIENT  # what LangGraph's tracing picks up


def test_a_langchain_run_reaches_the_client_without_the_images(monkeypatch):
    from langchain_core.runnables import RunnableLambda
    client = langsmith.Client(api_key='fake', api_url='http://127.0.0.1:9', hide_inputs=omit_images, hide_outputs=omit_images, auto_batch_tracing=False)
    sent = []
    monkeypatch.setattr(langsmith.Client, '_create_run', lambda self, run_create, **kw: sent.append(('create', run_create)))  # Client has __slots__
    monkeypatch.setattr(langsmith.Client, 'request_with_retries', lambda self, method, url, **kw: sent.append(('update', kw)))
    message = ToolMessage(content=[{'type': 'image', 'base64': BIG, 'mime_type': 'image/png'}], tool_call_id='c1')
    tracer = LangChainTracer(client=client)
    RunnableLambda(lambda state: {'messages': [message], 'n': 1}).invoke({'messages': [message]}, config={'callbacks': [tracer]})
    tracer.wait_for_futures()
    assert sent and len(sent) >= 1
    assert all(BIG not in json.dumps(item, default=str) for item in sent)
    assert any('image omitted' in json.dumps(item, default=str) for item in sent)
