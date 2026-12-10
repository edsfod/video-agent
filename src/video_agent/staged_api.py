"""A model API as the channel of the staged summary (docs/staged-design.md): the program keeps each conversation's
history in the run's `conversations/` folder and gives the model one tool, view_file, which opens a picture or text
file inside the video's folder. One turn is the user's message and the requests it takes until the model answers
without calling the tool."""

import json
import os
import time
import uuid
from pathlib import Path

from . import files, model_api
from .model_api import SummaryError
from .staged_agy import REFUSAL, ChannelError, ModelError

SYSTEM = (
  '你按用户的指令读材料和图片，然后用中文回答。只用 view_file 打开文件；互不依赖的文件在同一步里一起打开。'
  '回答就是最终结果。'
)
VIEW_FILE = {
  'name': 'view_file',
  'description': 'Open a file by its absolute path: a picture (.jpg, .png) is shown, a text file is returned as text.',
  'schema': {
    'type': 'object',
    'properties': {'AbsolutePath': {'type': 'string', 'description': 'The absolute path of the file'}},
    'required': ['AbsolutePath'],
  },
}
MAX_TOKENS = 32000  # Anthropic asks for an output allowance; a unit or the whole summary in one reply fits in it
PICTURES = ('.jpg', '.jpeg', '.png')


class Channel:
  """The channel for one provider configuration (settings.resolve) and its key."""

  def __init__(self, config, key):
    self.config, self.key = config, key
    self.provider = model_api.provider(config, key)  # a missing key is said before the run starts
    self.NAME = '模型 API'
    self.MODEL = self.FIX_MODEL = config['model']

  def turn(self, prompt, workspace, log, *, conversation=None, model=None):
    """One turn, with the same result as staged_agy.turn. The history goes on from `conversation` and is saved only
    when the turn finishes, so a turn that fails leaves the conversation as it was."""
    began = time.time()
    folder = Path(log).parent.parent / 'conversations'
    if conversation:
      path = folder / f'{conversation}.json'
      try:
        messages = json.loads(path.read_text(encoding='utf-8'))['messages']
      except (OSError, ValueError, KeyError) as error:
        raise ChannelError(f'找不到对话 {conversation}') from error
    else:
      conversation, messages = uuid.uuid4().hex, []
    config = self.config | {'model': model or self.MODEL}
    messages.append(self.provider.user([('text', prompt)]))
    http = model_api._session()
    used = dict.fromkeys(('input', 'cache_read', 'output', 'thinking'), 0)
    calls, tools, names, denied = 0, 0, {}, []
    with _Log(log, config) as out:
      out.write('user', prompt)
      while True:
        try:
          reply = self.provider.send(
            http, config, self.key, SYSTEM, messages, [VIEW_FILE], max_tokens=MAX_TOKENS, cache=True
          )
        except SummaryError as error:
          out.write('error', str(error))
          if calls == 0 and _unknown_model(str(error)):
            raise ModelError(f'模型 {config["model"]} 用不了（服务商的模型见 video-agent models）：{error}') from error
          raise ChannelError(str(error)) from error
        calls += 1
        for field in used:
          used[field] += reply.usage[field]
        messages.append(reply.message)
        out.write('assistant', reply.text, reply.usage)
        if reply.cut:
          raise ChannelError('回答超出了输出上限，没有写完')
        if not reply.calls:
          break
        outcomes = []
        for call_id, name, arguments in reply.calls:
          tools += 1
          names[name] = names.get(name, 0) + 1
          text, picture, failed = _view(workspace, name, arguments)
          if text == REFUSAL:
            denied.append(f'{name} {json.dumps(arguments, ensure_ascii=False)}')
          out.write('tool', f'{name} {json.dumps(arguments, ensure_ascii=False)} → {text[:200]}')
          outcomes.append((call_id, text, picture, failed))
        messages += self.provider.results(outcomes)
    folder.mkdir(parents=True, exist_ok=True)
    files.write_text(
      folder / f'{conversation}.json',
      json.dumps({'provider': self.config['provider'], 'messages': messages}, ensure_ascii=False) + '\n',
    )
    return {
      'conversation': conversation,
      'response': reply.text,
      'calls': calls,
      'failed': 0,
      'tools': tools,
      'tool_names': names,
      'denied': denied,
      'usage': used,
      'seconds': round(time.time() - began, 1),
    }


def _unknown_model(said):
  return ('HTTP 404' in said or 'HTTP 400' in said) and 'model' in said.lower()


def _view(root, name, arguments):
  """The tool's result: (text, picture path or None, failed). Files inside `root` only, as staged_agy.gate allows."""
  raw = str((arguments or {}).get('AbsolutePath') or (arguments or {}).get('path') or '')
  root = os.path.normcase(os.path.abspath(root))
  path = os.path.abspath(raw) if raw else ''
  if name != VIEW_FILE['name'] or not (os.path.normcase(path) + os.sep).startswith(root + os.sep):
    return REFUSAL, None, True
  if not os.path.isfile(path):
    return f'没有这个文件：{raw}', None, True
  if Path(path).suffix.lower() in PICTURES:
    return raw, Path(path), False
  try:
    return Path(path).read_text(encoding='utf-8'), None, False
  except (OSError, UnicodeDecodeError) as error:
    return f'打不开 {raw}：{error}', None, True


class _Log:
  """The turn's log: each message's text, the tool calls and each request's usage, without the pictures."""

  def __init__(self, path, config):
    self.path, self.config = Path(path), config

  def __enter__(self):
    self.path.parent.mkdir(parents=True, exist_ok=True)
    self.file = open(self.path, 'a', encoding='utf-8', newline='\n')
    self.file.write(f'===== {time.strftime("%H:%M:%S")} {self.config["provider"]} {self.config["model"]}\n')
    return self

  def write(self, role, text, usage=None):
    self.file.write(f'--- {role}' + (f' {json.dumps(usage)}' if usage else '') + f'\n{text}\n')
    self.file.flush()

  def __exit__(self, *_):
    self.file.close()
