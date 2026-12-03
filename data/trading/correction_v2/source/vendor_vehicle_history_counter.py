"""Offline Qwen-template tool-history counter for historical vehicle exports."""

import json
from copy import deepcopy
from functools import lru_cache
from pathlib import Path

from jinja2 import nodes
from jinja2.ext import Extension
from jinja2.sandbox import ImmutableSandboxedEnvironment
from tokenizers import Tokenizer


class Generation(Extension):
    tags = {'generation'}

    def parse(self, parser):
        token = next(parser.stream)
        body = parser.parse_statements(['name:endgeneration'], drop_needle=True)
        return nodes.CallBlock(self.call_method('capture'), [], [], body).set_lineno(token.lineno)

    def capture(self, caller):
        return caller()


def text(content):
    if content is None:
        return ''
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return ''.join(part.get('text', '') for part in content if isinstance(part, dict))
    return json.dumps(content, ensure_ascii=False)


def normalize(items):
    """Convert saved Responses/Chat items to visible text chat messages.

    Private reasoning fields are never copied. Consecutive Responses function
    calls become one assistant batch, preserving argument/member order.
    """
    result = []
    for item in items:
        kind = item.get('type')
        if kind == 'reasoning':
            continue
        if kind == 'function_call':
            call = {'name': item['name'], 'arguments': parse_arguments(item.get('arguments', '{}'))}
            if result and result[-1].get('_function_batch'):
                result[-1]['tool_calls'].append(call)
            else:
                result.append({'role': 'assistant', 'content': '', 'tool_calls': [call], '_function_batch': True})
        elif kind == 'function_call_output':
            result.append({'role': 'tool', 'content': text(item.get('output'))})
        elif item.get('role'):
            role = item['role']
            if role == 'developer':
                role = 'system'
            message = {'role': role, 'content': text(item.get('content'))}
            if item.get('tool_calls'):
                if message['content']:
                    result.append(deepcopy(message))
                    message['content'] = ''
                message['tool_calls'] = []
                for call in item['tool_calls']:
                    function = call.get('function', call)
                    message['tool_calls'].append({'name': function['name'],
                                                  'arguments': parse_arguments(function.get('arguments', '{}'))})
            result.append(message)
    for message in result:
        message.pop('_function_batch', None)
    return result


def parse_arguments(value):
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {'__unparsed_arguments__': value}
        return parsed if isinstance(parsed, dict) else {'__non_object_arguments__': parsed}
    return deepcopy(value) if isinstance(value, dict) else {'__non_object_arguments__': value}


def without_tools(messages):
    result = []
    for message in messages:
        if message['role'] == 'tool':
            continue
        clean = {key: deepcopy(value) for key, value in message.items() if key != 'tool_calls'}
        if message.get('tool_calls') and not clean.get('content', '').strip():
            continue
        result.append(clean)
    return result


class Counter:
    def __init__(self, directory):
        directory = Path(directory)
        self.tokenizer = Tokenizer.from_file(str(directory / 'tokenizer.json'))
        environment = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True, extensions=[Generation])
        environment.filters['tojson'] = lambda value, **kwargs: json.dumps(value, ensure_ascii=False, **kwargs)
        environment.globals['raise_exception'] = lambda message: (_ for _ in ()).throw(ValueError(message))
        self.template = environment.from_string((directory / 'chat_template.jinja').read_text(encoding='utf-8'))

    @lru_cache(maxsize=2500)
    def encoded(self, payload):
        messages = json.loads(payload)
        rendered = self.template.render(messages=messages, tools=[], enable_thinking=False,
                                        preserve_thinking=False, add_generation_prompt=True,
                                        add_vision_id=False)
        return len(self.tokenizer.encode(rendered, add_special_tokens=False).ids)

    def count_messages(self, messages):
        full = self.encoded(json.dumps(messages, ensure_ascii=False))
        stripped = self.encoded(json.dumps(without_tools(messages), ensure_ascii=False))
        return full - stripped

    def count(self, native_items):
        return self.count_messages(normalize(native_items))
