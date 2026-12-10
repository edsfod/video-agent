"""A chat AI as the channel of a staged run in one conversation (docs/staged-design.md, ADR-0015): the messages are
carried by hand (自己交给网页 AI) or by the window (DeepSeek's web chat), so a turn does not answer at once. A turn whose
reply has been brought is answered from it; one without stops the run with Waiting, after saving the message to carry
(`pack` gives it, with its pictures). The run's files keep everything, so the next import goes on from there.

Paths in a message are the program's own (the pictures in the video's folder); `for_chat` gives a message as a chat AI
gets it, the pictures by the names of the files that go with it."""

import json
import re
from pathlib import Path

from . import files
from .importer import clean

NAME = '网页 AI'
PROMPT_NAME = '提示词.md'  # the message, beside its pictures
KIND = 'chat'
# What a message asks of a channel with view_file, as a chat AI that is given the files reads it.
FOR_CHAT = (
  ('先用 view_file 在同一步里打开这些总图', '先看附上的这些总图'),
  ('再打开画面清单里那一格的单张图', '再看画面清单里那一格的单张图（附上了的话）'),
  ('只用 view_file 打开上一条消息里列的图（不要运行命令、不要读别的文件），然后', '看上一条消息附上的图，然后'),
  ('用 view_file 打开', '看'),
)
FENCE = (
  '把整个回答放在一个 Markdown 代码块里：第一行写 ````markdown（四个反引号），最后一行写 ````，代码块外面不写别的。'
)
NOT_SENT = '（没有附上，看总图）'
TEXT_ONLY = (
  '这次只给文字，没有附任何图片，上面说到的图你都看不到：不要写画面上的内容，不要请求补截或放大；'
  '「## 画面」里的编号一律写「无用：没有附图」。'
)
# A later message in a conversation that may have been given pictures before.
TEXT_ONLY_LATER = '这条消息只给文字，它新提到的图没有附上，看不到的不要写；前面附过的图照旧。'


class Waiting(Exception):
  """The run waits for the reply to `key`; the message to carry is in the run's chat folder."""

  def __init__(self, key, prompt):
    super().__init__(f'waiting for the reply to {key}')
    self.key, self.prompt = key, prompt


class Channel:
  """The chat channel; `name` is who writes, kept as the source of the summary (网页 AI, DeepSeek 网页)."""

  KIND = KIND

  def __init__(self, name=NAME):
    self.NAME = name
    self.MODEL = self.FIX_MODEL = name

  def note(self, run_dir):
    """The note kept with the summary: how many messages went to and fro."""
    return f'{len(history(run_dir))} 轮'

  def turn(self, prompt, workspace, log, *, conversation=None, model=None):
    folder = Path(log).parent.parent / 'chat'
    key = Path(log).stem
    reply = folder / f'{key}.md'
    if not reply.is_file():
      folder.mkdir(parents=True, exist_ok=True)
      files.write_text(folder / 'waiting.json', json.dumps({'key': key, 'prompt': prompt}, ensure_ascii=False) + '\n')
      raise Waiting(key, prompt)
    return {
      'conversation': conversation or KIND,
      'response': clean(reply.read_text(encoding='utf-8')),
      'calls': 1,
      'failed': 0,
      'tools': 0,
      'tool_names': {},
      'denied': [],
      'usage': {'input': 0, 'cache_read': 0, 'output': 0, 'thinking': 0},
      'seconds': 0,
    }


def waiting(run_dir):
  """{'key', 'prompt'} of the message the run waits to have answered, or None."""
  path = Path(run_dir) / 'chat' / 'waiting.json'
  return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None


def answer(run_dir, text):
  """Brings the reply to the message the run waits for; returns its key."""
  pending = waiting(run_dir)
  if not pending:
    raise ValueError('nothing is waiting for a reply')
  folder = Path(run_dir) / 'chat'
  files.write_text(folder / f'{pending["key"]}.md', text)
  history = folder / 'history.jsonl'
  with open(history, 'a', encoding='utf-8', newline='\n') as out:
    out.write(
      json.dumps({'key': pending['key'], 'prompt': pending['prompt'], 'reply': text}, ensure_ascii=False) + '\n'
    )
  (folder / 'waiting.json').unlink()
  return pending['key']


def history(run_dir):
  """The turns answered so far: [{'key', 'prompt', 'reply'}]."""
  path = Path(run_dir) / 'chat' / 'history.jsonl'
  if not path.is_file():
    return []
  return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def message(run_dir, *, new_chat=False):
  """The message to carry: the one waited for, or with `new_chat`, for a conversation that has seen nothing, the
  conversation so far and then it. None when nothing is waiting."""
  pending = waiting(run_dir)
  if not pending:
    return None
  past = history(run_dir) if new_chat else []
  if not past:
    return pending['prompt']
  said = ['下面是之前一个对话里的全部消息和你的回答；那个对话已经关了，接着它回答最后一条消息。']
  for number, turn in enumerate(past, 1):
    said += [f'===== 第 {number} 条消息 =====', turn['prompt'], f'===== 你对第 {number} 条的回答 =====', turn['reply']]
  said += ['===== 最后一条消息，现在回答它 =====', pending['prompt']]
  return '\n\n'.join(said)


def for_chat(text, asset, max_files=None, *, attach=True, earlier=False):
  """The message as a chat AI is given it, and the pictures that go with it: [(name, path)]. The sheets go first, then
  the single pictures, up to `max_files` with the message itself as one file; a picture left out is named as not
  sent. Without `attach` the message goes as text alone and says so. Each picture is named by its order and its own name, so a chat AI that lists the files keeps them apart.
  The pictures are found as paths in the video's folder `asset`, which may have spaces in it."""
  for before, after in FOR_CHAT:
    text = text.replace(before, after)
  root = re.escape(Path(asset).resolve().as_posix())
  found = list(dict.fromkeys(re.findall(root + r'/[^\n、，。；`]*?\.(?:jpg|jpeg|png)', text, re.IGNORECASE)))
  ordered = [p for p in found if '/sheets/' in p] + [p for p in found if '/sheets/' not in p]
  room = len(ordered) if max_files is None else max(0, max_files - 1)
  if not attach:
    room = 0
  names = {}
  for number, path in enumerate(ordered, 1):
    if number <= room and Path(path).is_file():
      names[path] = f'{number:03d}-{Path(path).name}'
  for path in sorted(found, key=len, reverse=True):  # a longer path first, so no shorter one cuts into it
    text = text.replace(path, names.get(path, NOT_SENT if attach else '（没有附上）'))
  if not attach and found:
    text += '\n\n' + (TEXT_ONLY_LATER if earlier else TEXT_ONLY)
  return text + '\n\n' + FENCE, [(name, Path(path)) for path, name in names.items()]
