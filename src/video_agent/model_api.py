"""The model APIs a summary can be written with: Anthropic's Messages API and any OpenAI-compatible Chat Completions
API (a local Ollama, ModelScope, DeepSeek and the like). Each is a Provider: where its model list is, whether it needs
a key, its message format and one request; staged_api.py keeps the staged run's conversations with them. Adding a
provider is a class here and its defaults in settings.PROVIDERS.
"""

import base64
import json
from pathlib import Path
from typing import NamedTuple

import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry


class SummaryError(RuntimeError):
  pass


# How hard the model thinks, chosen per summary. OpenAI-compatible APIs take it as `reasoning_effort`; Anthropic's as
# an extended-thinking budget, in tokens, added to the output allowance; the budgets are rough values, not measured.
# Not sent when not chosen, so a model or server without it is not refused.
EFFORTS = ('low', 'medium', 'high')
THINKING_BUDGET = {'low': 2000, 'medium': 8000, 'high': 24000}


def _session():
  http = requests.Session()
  retry = Retry(
    4, backoff_factor=3, status_forcelist=[429, 500, 502, 503, 504, 529], allowed_methods=None, raise_on_status=False
  )
  for scheme in ('https://', 'http://'):
    http.mount(scheme, HTTPAdapter(max_retries=retry))
  return http


def _post(http, url, headers, body):
  try:
    reply = http.post(url, headers=headers, json=body, timeout=600)
  except requests.RequestException as error:
    raise SummaryError(f'{url}: request failed ({type(error).__name__})') from error
  if reply.status_code >= 400:
    raise SummaryError(f'{url}: HTTP {reply.status_code}: {reply.text[:500]}')
  try:
    return reply.json()
  except ValueError as error:
    raise SummaryError(f'{url}: response was not valid JSON') from error


def _stream(http, url, headers, body):
  """A streamed chat completion put back together in the shape of a whole one. A reply that takes minutes then arrives
  as it is written; asked for whole, the connection can drop before it is done."""
  body = body | {'stream': True, 'stream_options': {'include_usage': True}}
  content, reasoning, calls, finish, usage = [], [], {}, None, None
  try:
    with http.post(url, headers=headers, json=body, timeout=600, stream=True) as reply:
      if reply.status_code >= 400:
        raise SummaryError(f'{url}: HTTP {reply.status_code}: {reply.text[:500]}')
      for line in reply.iter_lines():
        if not line.startswith(b'data:') or line[5:].strip() == b'[DONE]':
          continue  # blank lines and keep-alive comments
        chunk = json.loads(line[5:])
        usage = chunk.get('usage') or usage
        for choice in chunk.get('choices') or []:
          delta = choice.get('delta') or {}
          content.append(delta.get('content') or '')
          reasoning.append(delta.get('reasoning_content') or '')
          for part in delta.get('tool_calls') or []:
            call = calls.setdefault(part.get('index', 0), {'type': 'function', 'function': {'arguments': ''}})
            if part.get('id'):
              call['id'] = part['id']
            function = part.get('function') or {}
            if function.get('name'):
              call['function']['name'] = function['name']
            call['function']['arguments'] += function.get('arguments') or ''
          finish = choice.get('finish_reason') or finish
  except requests.RequestException as error:
    raise SummaryError(f'{url}: request failed ({type(error).__name__})') from error
  except (ValueError, AttributeError) as error:
    raise SummaryError(f'{url}: response was not a stream of JSON chunks') from error
  if finish is None:
    raise SummaryError(f'{url}: the stream ended before the reply did')
  message = {
    'content': ''.join(content),
    'reasoning_content': ''.join(reasoning),
    'tool_calls': [calls[index] for index in sorted(calls)],
  }
  return {'choices': [{'message': message, 'finish_reason': finish}], 'usage': usage}


def _encode(path):
  return base64.b64encode(Path(path).read_bytes()).decode('ascii')


def _media_type(path):
  return 'image/png' if Path(path).suffix.lower() == '.png' else 'image/jpeg'


class Reply(NamedTuple):
  """One answer of the model, the same for every provider: its text; the tool calls it asked for, as (id, name,
  arguments), only when it stopped to have them run; the message to put in the history; the usage {input (not read
  from the cache), cache_read, output (thinking included), thinking}; and whether it stopped at the output limit."""

  text: str
  calls: list
  message: dict
  usage: dict
  cut: bool


class Provider:
  """One kind of model API: where its model list is, whether it needs a key, and its message format. `send` makes one
  request; `user` and `results` build the messages that go into the history, which the staged channel
  (staged_api.py) keeps."""

  name = ''
  needs_key = False

  def models_request(self, config, key):
    """The URL and headers of the provider's model list."""
    raise NotImplementedError

  def user(self, parts):
    """A user message from ('text', str) and ('image', path) parts."""
    raise NotImplementedError

  def results(self, outcomes):
    """The messages that carry the tool results, from (call id, text, image path or None, failed)."""
    raise NotImplementedError

  def send(self, http, config, key, system, messages, tools, *, max_tokens=16000, cache=False):
    """One request with the history `messages` and the tools ({'name', 'description', 'schema'}); a Reply. With
    `cache`, the history so far is marked for the provider's prompt cache where it has to be asked for."""
    raise NotImplementedError


class Anthropic(Provider):
  name = 'anthropic'
  needs_key = True

  def __init__(self):
    self.limits = {}

  def output_limit(self, http, config, key):
    """The most the model may write in one reply, from its entry in the model list; None where a server does not
    say."""
    url = f'{config["base_url"]}/v1/models/{config["model"]}'
    if url not in self.limits:
      try:
        reply = http.get(url, headers={'x-api-key': key or '', 'anthropic-version': '2023-06-01'}, timeout=30)
        limit = int(reply.json().get('max_tokens') or 0) or None
      except (requests.RequestException, ValueError, TypeError, AttributeError):
        return None
      if not reply.ok:
        return None
      self.limits[url] = limit
    return self.limits[url]

  def models_request(self, config, key):
    return f'{config["base_url"]}/v1/models?limit=1000', {'x-api-key': key or '', 'anthropic-version': '2023-06-01'}

  @staticmethod
  def _image(path):
    return {'type': 'image', 'source': {'type': 'base64', 'media_type': _media_type(path), 'data': _encode(path)}}

  def user(self, parts):
    return {
      'role': 'user',
      'content': [{'type': 'text', 'text': value} if kind == 'text' else self._image(value) for kind, value in parts],
    }

  def results(self, outcomes):
    content = []
    for call_id, text, path, failed in outcomes:
      result = [{'type': 'text', 'text': text}] + ([self._image(path)] if path else [])
      content.append({'type': 'tool_result', 'tool_use_id': call_id, 'content': result, 'is_error': failed})
    return [{'role': 'user', 'content': content}]

  def send(self, http, config, key, system, messages, tools, *, max_tokens=16000, cache=False):
    url = f'{config["base_url"]}/v1/messages'
    headers = {'x-api-key': key, 'anthropic-version': '2023-06-01'}
    if cache:  # one breakpoint on the newest block: everything before it is read from the cache next time
      last = messages[-1]
      blocks = [dict(block) for block in last['content']]
      blocks[-1]['cache_control'] = {'type': 'ephemeral'}
      messages = [*messages[:-1], {**last, 'content': blocks}]
    budget = THINKING_BUDGET[config['effort']] if config.get('effort') else 0
    allowance = self.output_limit(http, config, key) or max_tokens + budget
    body = {'model': config['model'], 'max_tokens': allowance, 'system': system, 'messages': messages}
    if budget:
      body['thinking'] = {'type': 'enabled', 'budget_tokens': budget}
    if tools:
      body['tools'] = [
        {'name': tool['name'], 'description': tool['description'], 'input_schema': tool['schema']} for tool in tools
      ]
    answer = _post(http, url, headers, body)
    blocks = answer.get('content') or []
    used = answer.get('usage') or {}
    calls = [(b['id'], b.get('name'), b.get('input') or {}) for b in blocks if b.get('type') == 'tool_use']
    return Reply(
      text=''.join(block.get('text', '') for block in blocks if block.get('type') == 'text'),
      calls=calls if answer.get('stop_reason') == 'tool_use' else [],
      message={'role': 'assistant', 'content': blocks},
      usage={
        'input': int(used.get('input_tokens') or 0) + int(used.get('cache_creation_input_tokens') or 0),
        'cache_read': int(used.get('cache_read_input_tokens') or 0),
        'output': int(used.get('output_tokens') or 0),
        'thinking': 0,  # counted in output_tokens, not apart
      },
      cut=answer.get('stop_reason') == 'max_tokens',
    )


class OpenAICompatible(Provider):
  name = 'openai'
  max_output: int | None = None  # max_tokens is not sent: the server's own limit applies
  streamed = False

  def models_request(self, config, key):
    return f'{config["base_url"]}/models', {'Authorization': f'Bearer {key}'} if key else {}

  @staticmethod
  def _image(path):
    return {'type': 'image_url', 'image_url': {'url': f'data:{_media_type(path)};base64,{_encode(path)}'}}

  def user(self, parts):
    return {
      'role': 'user',
      'content': [{'type': 'text', 'text': value} if kind == 'text' else self._image(value) for kind, value in parts],
    }

  def results(self, outcomes):
    # Tool messages carry text only here, so the images follow in one user message.
    messages, shown = [], []
    for call_id, text, path, _ in outcomes:
      messages.append({'role': 'tool', 'tool_call_id': call_id, 'content': text})
      if path:
        shown += [{'type': 'text', 'text': text}, self._image(path)]
    if shown:
      messages.append({'role': 'user', 'content': shown})
    return messages

  def send(self, http, config, key, system, messages, tools, *, max_tokens=16000, cache=False):
    # prompt caching is automatic where a server has it
    url = f'{config["base_url"]}/chat/completions'
    headers = {'Authorization': f'Bearer {key}'} if key else {}
    body = {'model': config['model'], 'messages': [{'role': 'system', 'content': system}, *messages]}
    if config.get('effort'):
      body['reasoning_effort'] = config['effort']
    if self.max_output:
      body['max_tokens'] = self.max_output
    if tools:
      body['tools'] = [
        {
          'type': 'function',
          'function': {'name': tool['name'], 'description': tool['description'], 'parameters': tool['schema']},
        }
        for tool in tools
      ]
    answer = (_stream if self.streamed else _post)(http, url, headers, body)
    try:
      choice = answer['choices'][0]
      message = choice['message']
    except (KeyError, IndexError, TypeError) as error:
      raise SummaryError(f'{url}: unexpected response shape') from error
    calls = []
    for call in message.get('tool_calls') or []:
      try:
        arguments = json.loads(call['function'].get('arguments') or '{}')
      except json.JSONDecodeError:
        arguments = {}
      calls.append((call['id'], call['function'].get('name'), arguments))
    kept = {'role': 'assistant', 'content': message.get('content')}
    if message.get('reasoning_content'):  # DeepSeek's thinking: with tools it must be sent back, or the request fails
      kept['reasoning_content'] = message['reasoning_content']
    if message.get('tool_calls'):
      kept['tool_calls'] = message['tool_calls']
    used = answer.get('usage') or {}
    prompt, output = int(used.get('prompt_tokens') or 0), int(used.get('completion_tokens') or 0)
    # OpenAI reports cached prompt tokens in prompt_tokens_details, DeepSeek as prompt_cache_hit_tokens
    cached = int(
      (used.get('prompt_tokens_details') or {}).get('cached_tokens') or used.get('prompt_cache_hit_tokens') or 0
    )
    return Reply(
      text=message.get('content') or '',
      calls=calls,
      message=kept,
      usage={
        'input': prompt - cached,
        'cache_read': cached,
        'output': output,
        'thinking': int((used.get('completion_tokens_details') or {}).get('reasoning_tokens') or 0),
      },
      cut=choice.get('finish_reason') == 'length',
    )


class DeepSeek(OpenAICompatible):
  """DeepSeek's API in the OpenAI format; deepseek-flash takes pictures and tool calls."""

  name = 'deepseek'
  needs_key = True
  max_output = 393216  # the model's maximum; unset, a thinking reply stops at 64K tokens, thinking included
  streamed = True


PROVIDERS = {provider.name: provider for provider in (Anthropic(), OpenAICompatible(), DeepSeek())}


def provider(config, key):
  """The provider `config` names, once it is known to have the key it needs."""
  found = PROVIDERS[config['provider']]
  if found.needs_key and not key:
    raise SummaryError(f'No API key for {found.name}; run: video-agent config --provider {found.name} --set-key')
  return found


def list_models(config, key):
  """The provider's model IDs from its model list (GET …/models), which costs no tokens."""
  url, headers = PROVIDERS[config['provider']].models_request(config, key)
  try:
    reply = requests.get(url, headers=headers, timeout=30)
  except requests.RequestException as error:
    raise SummaryError(f'{url}: request failed ({type(error).__name__})') from error
  if reply.status_code >= 400:
    raise SummaryError(f'{url}: HTTP {reply.status_code}: {reply.text[:300]}')
  try:
    entries = reply.json().get('data') or reply.json().get('models') or []
  except (ValueError, AttributeError) as error:
    raise SummaryError(f'{url}: the model list was not JSON with a data list') from error
  return sorted({entry.get('id') or entry.get('name') for entry in entries if isinstance(entry, dict)} - {None})
