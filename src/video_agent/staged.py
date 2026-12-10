"""`summarize`: a video's summary written in stages (docs/staged-design.md). One main conversation that never
sees pictures marks the transcript and cuts it into units (M1), weighs the writers' objections to the cut (M2) and
writes the parts about the whole (M3); a conversation writes a unit, or a few short neighbouring ones one after another,
from their transcript and pictures and is told in later turns what the program's checks found. The program checks, merges and reads it all into the summary's
data (summary_data.py); the model only fixes what it is told. State is the files in <video folder>/staged/<run>/, so a run cut short goes on where it stopped."""

import json
import re
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from importlib import resources
from pathlib import Path

from . import evidence, files, importer, media, processor, staged_agy, summary_data
from . import staged_prompts as prompts
from .summary_data import blocks, clock, seconds

FOLDER = 'staged'
STEP_S = 5  # one sample of the screen region every STEP_S seconds
GRAY = (64, 36)  # samples shrunk to this, in gray, for telling whether the screen changed
CHANGED = 0.03  # share of gray pixels that differ by more than 16 above which a sample is a new picture
MARGIN_S = 60  # transcript shown around a unit, and how far outside it a proposition's time may be
GAP_S = 30  # a stretch of transcript this long with no proposition time near it is reported
MAX_FIXES = 2
SHORT_S = 20 * 60  # up to this long one conversation is suggested, longer the staged run
GROUP_S = 300  # neighbouring units are written in one conversation while together they last no longer than this
DUPLICATE = 0.5  # share of shared 4-character pieces above which two propositions of different units count as one
SCALE = 2  # single pictures are given at this many times their size: the screen region of a lecture can be 726×410
OVERLAP = 0.08  # share of the picture a zoomed region reaches past its edges
REGIONS = {
  '全图': (0, 0, 1, 1),
  '上半': (0, 0, 1, 0.5),
  '下半': (0, 0.5, 1, 1),
  '左半': (0, 0, 0.5, 1),
  '右半': (0.5, 0, 1, 1),
  '左上': (0, 0, 0.5, 0.5),
  '右上': (0.5, 0, 1, 0.5),
  '左下': (0, 0.5, 0.5, 1),
  '右下': (0.5, 0.5, 1, 1),
}
# A proposition line that only says what was shown; 「讲者展示了……」 followed by what it shows is content, so only a
# short line is reported.
POINTER = re.compile(r'(讲者|视频|老师)?(展示了|介绍了|讲解了|演示了|讲了|谈到|提到了|说明了一个)')
LEAD = re.compile(r'^(?:讲者|视频|老师)?(?:演示|展示|介绍|讲解|阐明|阐述|细化|归纳|探讨|梳理|说明|分析)(?!了)')
POINTER_LEN = 40
# A formula read off a picture and not checked on an enlarged crop is marked for the reader: the writer does not
# see which small characters it misread. Paths, commands and messages are mostly read right.
UNCHECKED = '（AI 未核对）'
UNCHECKED_LEN = 20
FORMULA = re.compile(r'^=|[A-Z]{2,}\(|\$[A-Z]{1,3}\$?\d|[A-Z]{1,3}\$\d')
COMMAND = re.compile(
  r'^(\$\s|>\s|(ls|cd|cat|git|fd|find|eza|sudo|for|echo|lsusb|xdg-open|vi|vim|nvim|make|python3?|pip|curl|head|tail|'
  r'grep|sleep|dmesg)\b)'
)
CLOCK = r'(\d{1,2}:\d{2}:\d{2})'
SPAN = re.compile(rf'`?{CLOCK}`?\s*[-–—~至]+\s*`?{CLOCK}`?\s*(.*)')
LABEL = re.compile(r'^- (?:#\d+(?:\s*[–\-~]\s*#?\d+)?\s*[、,，]?\s*)+')
LOCK = threading.Lock()


class StagedError(RuntimeError):
  pass


# ---- text ------------------------------------------------------------------------------------------------------------


def section(text, name):
  found = re.search(rf'^##\s*{re.escape(name)}\s*\n(.*?)(?=^##\s|\Z)', text or '', re.MULTILINE | re.DOTALL)
  return found[1].strip() if found else None


def replace_section(text, name, body):
  return re.sub(
    rf'(^##\s*{re.escape(name)}\s*\n).*?(?=^##\s|\Z)',
    lambda m: m[1] + body + '\n\n',
    text,
    count=1,
    flags=re.MULTILINE | re.DOTALL,
  )


def items(body):
  """The bullet lines of a section, without 「无」."""
  lines = [line.strip()[2:].strip() for line in (body or '').splitlines() if line.strip().startswith(('- ', '* '))]
  return [line for line in lines if line.strip('。 ') not in ('无', '没有')]


def read(path):
  return Path(path).read_text(encoding='utf-8') if Path(path).is_file() else None


def write(path, text):
  Path(path).parent.mkdir(parents=True, exist_ok=True)
  files.write_text(Path(path), text)


def posix(path):
  return Path(path).as_posix()


def numbers(line):
  """The picture numbers a 「## 画面」 line starts with: #3, #3–#5, #3、#7."""
  found = set()
  for match in re.finditer(r'#(\d+)(?:\s*[–\-~]\s*#?(\d+))?', (LABEL.match(line) or [''])[0]):
    found |= set(range(int(match[1]), int(match[2] or match[1]) + 1))
  return found


def pieces(text):
  plain = re.sub(r'`[^`]*`|\[[^\]]*\]\([^)]*\)|\*\*S\d+\*\*|[\s，。、；：:（）()「」"“”]', '', text)
  return {plain[i : i + 4] for i in range(len(plain) - 3)}


def unreadable(reply):
  """A fix reply whose 正文 has content but no proposition the merge can read."""
  body = (section(reply, '正文') or '').strip()
  return bool(body) and body != '无' and not blocks(body)


def parse_regular(text):
  """{'fixes': [(wrong, right)], 'anchors': [...], 'empty': [...]} from M1's marks."""
  fixes = []
  for line in items(section(text, '改正')):
    if (found := re.match(r'(.+?)\s*(?:→|->|=>)\s*(.+)', line)) and found[1].strip() != found[2].strip():
      fixes.append((found[1].strip().strip('`「」'), found[2].strip().strip('`「」')))
  anchors, empty = [], []
  for line in items(section(text, '锚点')):
    if found := SPAN.search(line):
      kind = '必看' if '必看' in found[3][:6] else '细节'
      what = re.sub(r'^(必看|细节)\s*[:：]?\s*', '', found[3]).strip()
      anchors.append({'start': seconds(found[1]), 'end': seconds(found[2]), 'kind': kind, 'what': what})
  for line in items(section(text, '无内容')):
    if found := SPAN.search(line):
      empty.append({'start': seconds(found[1]), 'end': seconds(found[2]), 'why': found[3].strip()})
  anchors.sort(key=lambda a: a['start'])
  for number, anchor in enumerate(anchors, 1):
    anchor['id'] = f'A{number}'
  return {'fixes': fixes, 'anchors': anchors, 'empty': empty}


def parse_units(text, length):
  """The unit table: each unit runs from its start to the next one's. A unit's id is its start (U004027), so a unit
  whose start stays keeps its folder and turns when the table changes around it."""
  found = []
  for line in items(section(text, '单元')):
    if not (match := re.match(rf'`?{CLOCK}`?\s*(.*)', line)):
      continue
    parts = [part.strip() for part in match[2].split('|')] + ['', '', '']
    found.append(
      {'start': seconds(match[1]), 'title': parts[0], 'kind': parts[1] or '论证', 'line': parts[2], 'attach': parts[3]}
    )
  found.sort(key=lambda u: u['start'])
  for number, unit in enumerate(found):
    unit['id'] = 'U' + clock(unit['start']).replace(':', '')
    unit['end'] = found[number + 1]['start'] if number + 1 < len(found) else length
    unit['skip'] = '略过' in unit['kind']
  return found


def groups(units):
  """The units to write, cut into runs written one after another in one conversation: a unit joins the run before it
  when it starts where the last one ends and the run stays within GROUP_S seconds. A conversation's thinking over the
  rules and the form is most of what writing a unit costs, whatever its length, so short units share it."""
  found = []
  for unit in units:
    run = found[-1] if found else []
    if run and run[-1]['end'] == unit['start'] and unit['end'] - run[0]['start'] <= GROUP_S:
      run.append(unit)
    else:
      found.append([unit])
  return found


def suggested(length):
  """The way suggested for a video this long: 'one' (one conversation) or 'staged'. Only a suggestion: the user
  chooses."""
  return 'one' if length <= SHORT_S else 'staged'


def unit_problems(units, length):
  if not units:
    return ['单元表是空的，或格式不对']
  problems = []
  if units[0]['start'] > 60:
    problems.append('第一个单元没有从视频开头开始')
  if any(not 0 <= u['start'] < length for u in units):
    problems.append('有单元的起点不在视频里')
  return problems


def merge(text, patch):
  """A unit's draft with a fix reply merged in: (text, propositions changed). A proposition replaces the one of its
  number; one given without its sub-lines replaces only the proposition line. A picture line replaces the numbers it
  names, and an old line that covered more (#5–#6) keeps the rest (#6). A section the reply writes again replaces the
  old one. A draft with no 正文 (a unit the one reply left out) is the reply itself."""
  if section(text, '正文') is None:
    return patch.strip() + '\n', len(blocks(section(patch, '正文')))
  old, new = blocks(section(text, '正文')), blocks(section(patch, '正文'))
  for key, block in new.items():
    if key in old and '\n' not in block.strip() and '\n' in old[key]:
      new[key] = block.strip() + '\n' + old[key].split('\n', 1)[1]
  merged = {**old, **new}
  shown = [(numbers(line), line) for line in (section(text, '画面') or '').splitlines() if line.strip()]
  for line in (section(patch, '画面') or '').splitlines():
    line = re.sub(r'^\s*(?=#\d)', '- ', line)
    if mine := numbers(line):
      kept = []
      for theirs, old_line in shown:
        if theirs & mine:
          if left := sorted(theirs - mine):
            kept.append((set(left), LABEL.sub('- ' + '、'.join(f'#{n}' for n in left) + ' ', old_line, count=1)))
        else:
          kept.append((theirs, old_line))
      shown = kept + [(mine, line)]
  shown.sort(key=lambda item: min(item[0]) if item[0] else 0)
  text = replace_section(text, '正文', '\n'.join(merged[k] for k in sorted(merged, key=lambda k: int(k[1:]))))
  if shown:
    text = replace_section(text, '画面', '\n'.join(line for _, line in shown))
  for name in ('事项', '预设', '需确认', '归属意见', '边界', '补截'):
    if (replaced := section(patch, name)) is not None and section(text, name) is not None:
      text = replace_section(text, name, replaced)
  return text, len(new)


def pointer(head):
  """A proposition line that only names what the video did there."""
  plain = re.sub(r'\[[^\]]*\]\([^)]*\)', '', head)
  plain = re.sub(r'^-\s*\*\*S\d+\*\*\s*|(?:支撑|反驳|步骤|展开)\s*S\d+\s*|`[^`]*`\s*|←.*$', '', plain).strip()
  return bool(POINTER.search(plain) or LEAD.match(plain)) and len(plain) <= POINTER_LEN


def mark_unchecked(text, checked=()):
  """(text, how many marked): in 「## 正文」, each formula of UNCHECKED_LEN characters or more that is not in `checked`
  (read again on an enlarged crop) and not marked already gets UNCHECKED after it."""
  marked = 0

  def mark(match):
    nonlocal marked
    code = match[1]
    if len(code) < UNCHECKED_LEN or code in checked or not FORMULA.search(code) or COMMAND.match(code):
      return match[0]
    after = match.string[match.end() : match.end() + 12].lstrip()
    if after.startswith(('（AI 未核对', '(AI 未核对', 'AI 未核对', '（看不清', '看不清')):
      return match[0]
    marked += 1
    return match[0] + UNCHECKED

  head, heading, tail = text.partition('## 正文')
  if not heading:
    return text, 0
  rest = re.split(r'(?m)^(?=## )', tail, maxsplit=1)
  rest[0] = re.sub(r'`([^`\n]+)`', mark, rest[0])
  return head + heading + ''.join(rest), marked


def clean(text):
  """A unit's draft without what the model copied from the prompt into 「## 正文」: a 「子行：」 label at the start of a
  sub-line, and 「画面读出（上半）：」, whose position is for the program's crops and belongs in 「## 画面」; an 「AI 未核对」
  the model wrote in brackets takes the program's form, so the program does not mark it a second time."""
  head, heading, tail = text.partition('## 正文')
  if not heading:
    return text
  rest = re.split(r'(?m)^(?=## )', tail, maxsplit=1)
  rest[0] = re.sub(r'(?m)^(\s+- )子行\s*[:：]\s*', r'\1', rest[0])
  rest[0] = re.sub(r'(?:画面)?读出\s*[（(][^）)\n]{1,20}[）)]\s*[:：]\s*', '画面：', rest[0])
  rest[0] = re.sub(
    r'\s*[\[【]AI 未核对[\]】]', UNCHECKED, rest[0]
  )  # the model's own mark, written as the program writes it
  return head + heading + ''.join(rest)


def objections(texts):
  """{unit id: its writer's 「## 边界」} for the units whose writer objected to the table; `texts` is {id: draft}."""
  found = {}
  for uid, text in texts.items():
    said = (section(text or '', '边界') or '').strip()
    if said and not re.match(r'^[-\s]*无\s*[。.]?$', said):
      found[uid] = said
  return found


def duplicates(drafts):
  """Proposition pairs of different units that say the same thing: {later unit id: [what to tell it]}. `drafts` is
  [(unit id, draft)] in order."""
  found, seen = {}, []
  for uid, text in drafts:
    for key, block in blocks(section(text or '', '正文')).items():
      head = block.splitlines()[0]
      mine = pieces(head)
      for other, other_key, other_head, theirs in seen:
        if other != uid and mine and theirs and len(mine & theirs) / len(mine | theirs) > DUPLICATE:
          found.setdefault(uid, []).append(
            f'{key} 和 {other} 的 {other_key} 说的是同一件事：{other_head[:80]}——删掉，或只留本单元特有的部分'
          )
      seen.append((uid, key, head, mine))
  return found


RULES = {
  'M1': '三七八',
  'W': '一二三四五六七',
  'M3': '七八',
  'ONE': '一二三四五六七八',
}  # the sections of prompts/staged.md each step takes


def rules(step, text=None):
  """The sections of the staged rules (prompts/staged.md) that `step` needs."""
  text = text if text is not None else resources.files('video_agent').joinpath('prompts/staged.md').read_text('utf-8')
  chunks = re.split(r'^(?=## )', text, flags=re.MULTILINE)
  named = {chunk[3]: chunk.rstrip() + '\n\n' for chunk in chunks if re.match(r'## [一二三四五六七八九十]、', chunk)}
  return ''.join(named.get(key, '') for key in RULES[step]).rstrip()


def usage_text(used):
  return (
    f'{used["calls"]} 次调用；读入（未命中缓存）{used["input"]:,}；缓存命中 {used["cache_read"]:,}；'
    f'输出 {used["output"]:,}（思考 {used["thinking"]:,}）'
  )


def _own_pictures(manifest):
  """[(second, kind, path in the video folder)] in time order: what was on screen (processor.shown_pictures, without
  the representative frames, which the samples stand for) and the pictures captured by time."""
  kind, shown = processor.shown_pictures(manifest)
  named = {'slide': '课件', 'screen page': '屏幕页'}.get(kind)
  found = [(item['time_s'], named, item['path']) for item in shown] if named else []
  extras = manifest.get('extra_frames')
  for path in extras or []:
    if stamp := re.search(r'frame-(\d\d)-(\d\d)-(\d\d)\.jpg$', path):
      hours, minutes, secs = map(int, stamp.groups())
      found.append((hours * 3600 + minutes * 60 + secs, '补截', path))
  return sorted(found)


def open_run(asset, mode, channel):
  """The folder of the video's latest run in `mode` ('one' or 'staged') through `channel` (its KIND, or NAME), when it
  was cut short, or None: such a run is gone on with in the way and through the channel it was begun with. A run begun
  after another takes its place, so one left for starting over does not come back once the new one is saved."""
  root = Path(asset) / FOLDER
  runs = sorted(p for p in root.glob('2*') if p.is_dir()) if root.is_dir() else []
  for run in reversed(runs):
    begun = json.loads(read(run / 'run.json') or '{}')
    if begun.get('mode', 'staged') == mode and begun.get('channel', staged_agy.NAME) == channel:
      return None if (run / 'imported').is_file() else run
  return None


# ---- a run -----------------------------------------------------------------------------------------------------------


class Run:
  """One staged summary of a video. Everything it has done is in its folder; `go` reads what is there and does what is
  left."""

  def __init__(
    self, video, workspace, *, model=None, fix_model=None, restart=False, one=False, status=print, channel=staged_agy
  ):
    # absolute: the paths in the prompts are opened by the channel's view_file, which takes only absolute ones
    video, workspace = Path(video).resolve(), Path(workspace).resolve()
    self.video, info, self.asset, self.manifest = evidence.processed(video, workspace)
    self.workspace = Path(workspace)
    self.length = self.manifest.get('duration_s') or media.duration(info)
    self.channel, self.status = channel, status
    root = self.asset / FOLDER
    mode = 'one' if one else 'staged'
    found = open_run(self.asset, mode, getattr(channel, 'KIND', channel.NAME))
    if found and not restart:
      self.dir = found
    else:
      stamp, number = datetime.now().strftime('%Y%m%d-%H%M%S'), 1
      self.dir = root / stamp
      while self.dir.exists():  # a run started within the same second as the last one
        number += 1
        self.dir = root / f'{stamp}-{number}'
    self.dir.mkdir(parents=True, exist_ok=True)
    self.samples = root / 'samples'  # shared by the video's runs
    self.record = json.loads(read(self.dir / 'run.json') or '{}')
    self.record.setdefault('turns', {})
    self.record.setdefault('mode', mode)
    self.record.setdefault('channel', getattr(channel, 'KIND', channel.NAME))  # the chat channel has several names
    self.record.setdefault('model', model or channel.MODEL)
    self.record.setdefault('fix_model', fix_model or channel.FIX_MODEL)
    self.save()
    self.talks = {}  # a lock per unit conversation: neighbours written in one conversation are fixed one at a time

  def say(self, text):
    line = f'[{time.strftime("%H:%M:%S")}] {text}'
    self.status(line)
    with LOCK, open(self.dir / 'progress.log', 'a', encoding='utf-8', newline='\n') as out:
      out.write(line + '\n')

  def save(self):
    with LOCK:
      write(self.dir / 'run.json', json.dumps(self.record, ensure_ascii=False, indent=1) + '\n')

  # ---- one turn ------------------------------------------------------------------------------------------------------

  def turn(self, key, prompt, conversation=None):
    self.say(f'开始 {key}' + ('（接着原对话）' if conversation else ''))
    model = self.record['fix_model'] if re.match(r'W-.*-(fix|dup)', key) else self.record['model']
    try:
      found = self.channel.turn(
        prompt, self.asset, self.dir / 'log' / f'{key}.log', conversation=conversation, model=model
      )
    except staged_agy.ModelError as error:
      raise StagedError(str(error)) from error
    except staged_agy.ChannelError as error:
      self.say(f'{key} 失败：{error}')
      return None
    with LOCK:
      self.record['turns'][key] = {
        k: found[k] for k in ('conversation', 'calls', 'failed', 'tools', 'tool_names', 'denied', 'usage', 'seconds')
      } | {'model': model}
    self.save()
    self.say(f'{key} 完成，{found["seconds"]:.0f} 秒，' + usage_text(found['usage'] | {'calls': found['calls']}))
    return found

  def total(self):
    total = {'calls': 0, 'input': 0, 'cache_read': 0, 'output': 0, 'thinking': 0}
    for found in self.record['turns'].values():
      total['calls'] += found['calls'] + found.get('failed', 0)
      for field in ('input', 'cache_read', 'output', 'thinking'):
        total[field] += found['usage'][field]
    return total

  # ---- material ------------------------------------------------------------------------------------------------------

  def raw_lines(self):
    path = self.asset / 'transcript.clean.txt'
    if not path.is_file():
      path = self.asset / 'transcript.txt'
    return [line for line in (read(path) or '').splitlines() if re.match(rf'\[{CLOCK}\]', line)]

  def regular(self):
    text = read(self.dir / 'regular.md')
    return parse_regular(text) if text is not None else None

  def units(self):
    text = read(self.dir / 'units.md')
    return parse_units(text, self.length) if text is not None else None

  def transcript(self):
    """The transcript with M1's corrections and its marks (anchors, stretches with no content) between the lines."""
    found = self.regular() or {'fixes': [], 'anchors': [], 'empty': []}
    marks = [
      (a['start'], f'⟨锚点 {a["id"]} {a["kind"]} {clock(a["start"])}–{clock(a["end"])}：{a["what"]}⟩')
      for a in found['anchors']
    ]
    marks += [(e['start'], f'⟨无内容 {clock(e["start"])}–{clock(e["end"])}：{e["why"]}⟩') for e in found['empty']]
    marks.sort(key=lambda m: m[0])
    out, index = [], 0
    for line in self.raw_lines():
      second = seconds(re.match(rf'\[{CLOCK}\]', line)[1])
      while index < len(marks) and marks[index][0] <= second:
        out.append(marks[index][1])
        index += 1
      for wrong, right in found['fixes']:
        line = line.replace(wrong, right)
      out.append(line)
    out += [mark for _, mark in marks[index:]]
    write(self.dir / 'transcript.md', '\n'.join(out) + '\n')
    return out

  def screen(self):
    """The screen region (x, y, w, h), or the whole picture."""
    layout = self.manifest.get('layout') or {}
    if layout.get('screen'):
      return layout['screen']
    width, height = layout.get('size') or media.frame_size(media.probe(self.video)[1])
    return [0, 0, width, height]

  def take_samples(self):
    """The screen region every STEP_S seconds in original pixels, and each sample shrunk to gray for telling whether
    the screen changed."""
    if (self.samples / 'gray.raw').is_file():
      return
    x, y, w, h = self.screen()
    self.samples.mkdir(parents=True, exist_ok=True)
    self.say(f'取样：每 {STEP_S} 秒一帧屏幕区域')
    graph = f'[0:v]fps=1/{STEP_S},crop={w}:{h}:{x}:{y},split=2[a][b];[b]scale={GRAY[0]}:{GRAY[1]},format=gray[g]'
    command = [media.tool('ffmpeg'), '-v', 'error', '-y', '-i', str(self.video), '-filter_complex', graph]
    command += ['-map', '[a]', '-q:v', '3', str(self.samples / 's-%05d.jpg')]
    command += ['-map', '[g]', '-f', 'rawvideo', str(self.samples / 'gray.part')]
    subprocess.run(command, check=True, capture_output=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    (self.samples / 'gray.part').replace(self.samples / 'gray.raw')

  def grays(self):
    data = (self.samples / 'gray.raw').read_bytes()
    size = GRAY[0] * GRAY[1]
    return [data[i : i + size] for i in range(0, len(data) - size + 1, size)]

  def dropped(self):
    """{picture path in the video folder: why}, from every unit's 「## 画面」 lines marked 无用."""
    return json.loads(read(self.dir / 'dropped.json') or '{}')

  def pictures_in(self, start, end):
    """[(second, kind, path)] in [start, end): the video's pictures of the set in use (the slides or else the screen
    pages, and those captured since), and between them the samples that differ from the picture kept before them. A
    sample at the time of a slide or screen page left out of the set is left out too."""
    grays = self.grays()
    near = lambda second: min(len(grays) - 1, max(0, round((second + 2) / STEP_S)))
    indices = range(max(0, int(start // STEP_S)), min(len(grays), int(-(-end // STEP_S))))
    own = {}
    for second, kind, path in _own_pictures(self.manifest):
      if indices and start <= second < end:
        own.setdefault(min(indices[-1], max(indices[0], near(second))), []).append((second, kind, path))
    every = json.loads((self.asset / 'manifest.json').read_text(encoding='utf-8'))
    left_out = {near(second) for second, _, _ in _own_pictures(every)} - own.keys()
    dropped = self.dropped()
    chosen, last = [], None
    for index in indices:
      if index in own:
        for second, kind, path in own[index]:
          if path not in dropped:
            chosen.append((second, kind, self.asset / path))
            last = grays[index]
        continue
      sample = self.samples / f's-{index + 1:05d}.jpg'
      if index in left_out or posix(sample.relative_to(self.asset)) in dropped:
        continue
      if last is None or sum(1 for p, q in zip(last, grays[index]) if abs(p - q) > 16) / len(last) > CHANGED:
        chosen.append((index * STEP_S, '补帧', sample))
        last = grays[index]
    return chosen

  def label_picture(self, source, target, text):
    """The single picture a writer opens: the original at SCALE times its size, labelled."""
    width, height = media.frame_size(media.probe(source)[1])
    bigger = Path(target).with_suffix('.x2.png')
    bigger.parent.mkdir(parents=True, exist_ok=True)
    graph = f'scale={width * SCALE // 2 * 2}:{height * SCALE // 2 * 2}:flags=lanczos'
    subprocess.run(
      [media.tool('ffmpeg'), '-y', '-v', 'error', '-i', str(source), '-vf', graph, str(bigger)],
      check=True,
      capture_output=True,
      creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    media.label_picture(bigger, target, text)
    bigger.unlink()

  def prepare(self, unit, lines, folder=None):
    """A unit's folder: its transcript with a margin, its picture list, the labelled pictures and the sheets of four."""
    folder = folder or self.dir / 'units' / unit['id']
    if (folder / 'frames.md').is_file():
      return folder
    folder.mkdir(parents=True, exist_ok=True)
    start, end = unit['start'], unit['end']
    excerpt, began, ended = [], False, False
    for line in lines:
      stamp = re.match(rf'\[{CLOCK}\]', line) or re.search(rf'⟨\S+ (?:A\d+ \S+ )?{CLOCK}', line)
      second = seconds(stamp[1]) if stamp else None
      if second is None or second < start - MARGIN_S or second > end + MARGIN_S:
        continue
      if not began and second >= start:
        excerpt.append(f'—— 本单元从这里开始（`{clock(start)}`）——')
        began = True
      if not ended and second >= end:
        excerpt.append(f'—— 本单元到这里结束（`{clock(end)}`）——')
        ended = True
      excerpt.append(line)
    write(folder / 'excerpt.md', '\n'.join(excerpt) + '\n')
    shown = self.pictures_in(start, end)
    listing, labelled = [], []
    for number, (second, kind, path) in enumerate(shown, 1):
      target = folder / 'labelled' / f'{number:03d}.jpg'
      self.label_picture(path, target, f'#{number} {clock(second)}')
      labelled.append(target)
      listing.append(f'- #{number} `{clock(second)}` {kind} {posix(path.relative_to(self.asset))}')
    sheets = media.sheets(labelled, 2, folder / 'sheets') if labelled else []
    write(folder / 'sheets.txt', '\n'.join(posix(sheet) for sheet in sheets) + '\n')
    write(folder / 'frames.md', '\n'.join(listing or ['（这个单元没有画面）']) + '\n')
    self.say(f'{unit["id"]}：{len(shown)} 张图，{len(sheets)} 张总图')
    return folder

  def paths(self, folder):
    """{number: picture path in the video folder} of a unit's list."""
    found = {}
    for line in (read(folder / 'frames.md') or '').splitlines():
      if match := re.match(r'- #(\d+) `[^`]+` \S+ (\S+)', line):
        found[int(match[1])] = match[2]
    return found

  def times(self, folder):
    """{number: second in the video} of a unit's list."""
    found = {}
    for line in (read(folder / 'frames.md') or '').splitlines():
      if match := re.match(rf'- #(\d+) `{CLOCK}`', line):
        found[int(match[1])] = seconds(match[2])
    return found

  # ---- the main conversation -----------------------------------------------------------------------------------------

  def main_conversation(self):
    return (self.record['turns'].get('M1') or {}).get('conversation') or self.record.get('conversation')

  def m1(self):
    """Marks (regular.md) and the units with the draft of the whole (units.md), in one turn on the transcript."""
    prompt = prompts.M1.format(
      start=clock(0), end=clock(self.length), rules=rules('M1'), transcript='\n'.join(self.raw_lines())
    )
    if found := self.turn('M1', prompt):
      text = found['response']
      pick = lambda names: '\n\n'.join(f'## {n}\n{section(text, n) or "无"}' for n in names) + '\n'
      write(self.dir / 'regular.md', pick(('改正', '锚点', '无内容')))
      write(self.dir / 'units.md', pick(('单元', '主线', '推进', '事项', '元信息', '连接处')))

  def m1_fix(self, problems):
    prompt = prompts.M1FIX.format(problems='\n'.join(f'- {p}' for p in problems))
    if (found := self.turn('M1-fix', prompt, self.main_conversation())) and (
      table := section(found['response'], '单元')
    ):
      write(self.dir / 'units.md', replace_section(read(self.dir / 'units.md'), '单元', table))

  def bounds(self, units, notes):
    """The writers' objections go to the main conversation, which may move unit starts next to them. Only the units
    in `notes` and their neighbours may change (the others are being fixed meanwhile); a table that changes others is
    not taken. A unit whose start or end moved is written again; its old folder and turns are kept as v1."""
    if 'M2-bounds' in self.record['turns'] or not notes:
      return units
    order = [u['id'] for u in units]
    touchable = {
      order[i + d] for i, uid in enumerate(order) if uid in notes for d in (-1, 0, 1) if 0 <= i + d < len(order)
    }
    text = '\n\n'.join(
      f'### {u["title"]}（`{clock(u["start"])}`–`{clock(u["end"])}`）\n{notes[u["id"]]}'
      for u in units
      if u['id'] in notes
    )
    found = self.turn('M2-bounds', prompts.BOUNDS.format(notes=text), self.main_conversation())
    table = section(found['response'], '单元') if found else None
    if not table or not re.search(rf'^\s*-\s*`?{CLOCK}', table, re.MULTILINE):  # 「无」: nothing to change
      return units
    before = read(self.dir / 'units.md')
    write(self.dir / 'units.v1.md', before)
    write(self.dir / 'units.md', replace_section(before, '单元', table))
    new = self.units()
    ranges = {(u['start'], u['end']) for u in new}
    moved = [u for u in units if (u['start'], u['end']) not in ranges]
    problems = unit_problems(new, self.length) + [
      f'{u["title"]} 没有意见却被改了范围' for u in moved if u['id'] not in touchable
    ]
    if problems:
      write(self.dir / 'units.md', before)
      self.say('改过的单元表不用，照旧：' + '；'.join(problems))
      return units
    with LOCK:
      for unit in moved:
        if (self.dir / 'units' / unit['id']).is_dir():
          (self.dir / 'units-v1').mkdir(exist_ok=True)
          (self.dir / 'units' / unit['id']).rename(self.dir / 'units-v1' / unit['id'])
        for key in [k for k in self.record['turns'] if k == f'W-{unit["id"]}' or k.startswith(f'W-{unit["id"]}-')]:
          self.record['turns'][f'v1-{key}'] = self.record['turns'].pop(key)
      kept = {(u['start'], u['end']) for u in units}
      again = [u['id'] for u in new if not u['skip'] and (u['start'], u['end']) not in kept]
      self.record['bounds'] = {'moved': [u['id'] for u in moved], 'written_again': again}
    self.save()
    self.say(f'单元表改了：{len(moved)} 个单元的范围变了，重写 {len(again)} 个')
    return new

  def m3(self, units):
    """The parts about the whole: the mainlines, each unit's attachment, the edges between units, and the front. What
    does not hold together goes back to the main conversation once (summary_data.whole_problems)."""
    writing = [u for u in units if not u['skip']]
    drafts, parts = self.drafts(writing), []
    for unit in writing:
      data, _ = self.unit_data(unit, drafts[unit['id']])
      found = '\n'.join(
        f'{name}：{section(drafts[unit["id"]], name) or "无"}' for name in ('事项', '预设', '需确认', '归属意见')
      )
      parts.append(
        f'### {unit["id"]} {unit["title"]}（`{clock(unit["start"])}`–`{clock(unit["end"])}`，{unit["kind"]}；'
        f'第一轮的归属：{unit["attach"] or "无"}）\n'
        + '\n'.join(summary_data.item_line(item, depth) for depth, item in summary_data.tree(data))
        + '\n\n'
        + found
      )
    table = read(self.dir / 'units.md')
    drafted = '\n\n'.join(f'## {name}\n{section(table, name) or "无"}' for name in ('主线', '推进', '连接处'))
    if 'M3' not in self.record['turns'] and self.record['mode'] != 'one':  # one conversation wrote it already
      prompt = prompts.M3.format(units='\n\n'.join(parts), drafts=drafted, rules=rules('M3'))
      if found := self.turn('M3', prompt, self.main_conversation()):
        write(self.dir / 'global.md', found['response'])
    whole = read(self.dir / 'global.md')
    if whole is None or 'M3-fix' in self.record['turns']:
      return
    problems = self.whole_problems(writing, whole)
    if problems and (
      found := self.turn(
        'M3-fix', prompts.M3FIX.format(problems='\n'.join(f'- {p}' for p in problems)), self.main_conversation()
      )
    ):
      for name in ('主线', '归属', '推进'):
        if (again := section(found['response'], name)) is not None:
          whole = (
            replace_section(whole, name, again)
            if section(whole, name) is not None
            else f'{whole.rstrip()}\n\n## {name}\n{again}\n'
          )
      write(self.dir / 'global.md', whole)

  def whole_problems(self, writing, whole):
    problems, _ = summary_data.whole_problems(
      [u['id'] for u in writing],
      section(whole, '归属'),
      summary_data.read_lines(section(whole, '主线')),
      summary_data.read_edges(section(whole, '推进')),
    )
    return problems

  def unit_data(self, unit, draft):
    folder = self.dir / 'units' / unit['id']
    return summary_data.unit_data(unit, draft or '', self.paths(folder), section, self.times(folder))

  def data(self, units):
    """The summary as data, from the units' drafts and the main conversation's last turn."""
    writing = [u for u in units if not u['skip']]
    drafts, whole = self.drafts(writing), read(self.dir / 'global.md')
    lines = summary_data.read_lines(section(whole, '主线'))
    edges = summary_data.read_edges(section(whole, '推进'))
    problems, attach = summary_data.whole_problems([u['id'] for u in writing], section(whole, '归属'), lines, edges)
    found = []
    for unit in writing:
      data, _ = self.unit_data(unit, drafts[unit['id']])
      data['attach'] = attach.get(unit['id'])
      found.append(data)
    with LOCK:
      self.record['whole_problems'] = problems
    self.save()
    if problems:
      self.say(f'主线和归属剩下 {len(problems)} 处：' + '；'.join(problems)[:400])
    return {
      'format': summary_data.FORMAT,
      'title': evidence.video_name(self.video),
      'video': evidence.video_line(self.video, self.length),
      'meta': summary_data.bullets(section(whole, '元信息')),
      'notices': summary_data.bullets(section(whole, '须知') or section(whole, '需留意')),  # 需留意: runs begun before
      'abstract': section(whole, '概要') or '',
      'unsure': summary_data.bullets(section(whole, '需确认')),
      'model': self.record['model']
      + (f'，修改轮 {self.record["fix_model"]}' if self.record['fix_model'] != self.record['model'] else ''),
      'units': found,
      'lines': lines,
      'edges': edges,
    }

  # ---- a unit --------------------------------------------------------------------------------------------------------

  def drafts(self, units):
    return {u['id']: read(self.dir / 'units' / u['id'] / 'body.md') or '' for u in units}

  def unit_prompt(self, unit, folder, run=(), follow=False):
    """The task of writing a unit: the whole of it, with the rules, at the start of a conversation that writes `run`
    (the unit and the neighbours after it); only the unit's own material when it `follow`s the one before."""
    listing = []
    for line in read(folder / 'frames.md').splitlines():
      if match := re.match(r'- #(\d+) (`[^`]+`) (\S+) (\S+)', line):
        single = folder / 'labelled' / f'{int(match[1]):03d}.jpg'
        listing.append(f'- #{match[1]} {match[2]} {match[3]} 单张图：{posix(single)}')
    own = {
      'title': unit['title'],
      'start': clock(unit['start']),
      'end': clock(unit['end']),
      'kind': unit['kind'],
      'line': unit['line'],
      'gap': GAP_S,
      'sheets': '、'.join((read(folder / 'sheets.txt') or '').splitlines()) or '（没有）',
      'frames': '\n'.join(listing) or '（这个单元没有画面）',
      'excerpt': read(folder / 'excerpt.md'),
    }
    if follow:
      return prompts.NEXT.format(**own)
    names = '、'.join(f'「{u["title"]}」（`{clock(u["start"])}`–`{clock(u["end"])}`）' for u in run)
    return prompts.W.format(
      **own,
      order=prompts.GROUP.format(names=names) if len(run) > 1 else prompts.ALONE,
      rules=rules('W'),
      units='## 单元\n' + (section(read(self.dir / 'units.md'), '单元') or ''),
      lines='## 主线\n' + (section(read(self.dir / 'units.md'), '主线') or '无'),
    )

  def first(self, unit):
    """The unit's first draft (body.md), unless it is there already; one its run left unwritten is written alone."""
    return self.first_run([unit])

  def first_run(self, run):
    """The first drafts of a run of neighbours (groups), one after another in one conversation; the drafts already
    there are kept. Only a conversation begun here is gone on with: an earlier one may be busy with a neighbour's
    fixes. Returns the last unit's draft."""
    conversation, last = None, None
    for index, unit in enumerate(run):
      folder = self.dir / 'units' / unit['id']
      if (last := read(folder / 'body.md')) is not None:
        conversation = None
        continue
      prompt = self.unit_prompt(unit, folder, run[index:], follow=conversation is not None)
      if found := self.turn(f'W-{unit["id"]}', prompt, conversation):
        last = found['response']
        write(folder / 'body.md', last)
      conversation = found and found['conversation']  # a turn that failed leaves the next unit a fresh conversation
    return last

  def conversation_of(self, unit):
    return (self.record['turns'].get(f'W-{unit["id"]}') or {}).get('conversation') or self.record.get('conversation')

  def by_conversation(self, units):
    """The units cut by the conversation that wrote them, in order; a unit not written yet is on its own."""
    found = {}
    for unit in units:
      found.setdefault(self.conversation_of(unit) or unit['id'], []).append(unit)
    return list(found.values())

  def talk(self, conversation):
    with LOCK:
      return self.talks.setdefault(conversation, threading.Lock())

  def candidates(self, unit, folder):
    """What the program finds but the writer judges: transcript with no proposition time near it, anchors no
    proposition meets, propositions that only name what was shown."""
    body = section(read(folder / 'body.md') or '', '正文') or ''
    times = [seconds(t) for t in re.findall(rf'`{CLOCK}`', body)]
    found = self.regular() or {'anchors': [], 'empty': []}
    empty = [(e['start'], e['end']) for e in found['empty']]
    problems, run = [], []

    def close(run):
      if run and run[-1][0] - run[0][0] >= GAP_S:
        first = run[0][1].split(']', 1)[1].strip()[:40]
        problems.append(
          f'`{clock(run[0][0])}`–`{clock(run[-1][0])}` 这段字幕附近没有命题（开头是「{first}」），看是否漏写'
        )

    for line in self.raw_lines():
      second = seconds(re.match(rf'\[{CLOCK}\]', line)[1])
      if not unit['start'] <= second < unit['end'] or any(a <= second <= b for a, b in empty):
        continue
      if any(t - 10 <= second <= t + GAP_S for t in times):
        close(run)
        run = []
      else:
        run.append((second, line))
    close(run)
    for anchor in found['anchors']:
      if unit['start'] <= anchor['start'] < unit['end'] and not any(
        anchor['start'] - 15 <= t <= anchor['end'] + 15 for t in times
      ):
        problems.append(
          f'锚点 {anchor["id"]} `{clock(anchor["start"])}`–`{clock(anchor["end"])}` {anchor["kind"]}：{anchor["what"]}——没有命题对上'
        )
    for key, block in blocks(body).items():
      if pointer(block.splitlines()[0]):
        problems.append(f'{key} 可能是路标句（只说讲了什么）：{block.splitlines()[0][:80]}')
    return problems

  def body_problems(self, unit, folder, new=()):
    """Errors in the draft the writer fixes: no items, items off the unit's tree, times outside the unit, picture
    numbers with no line in 「## 画面」 (but `new` ones, just captured, the writer has not seen yet), pictures hung on
    items that are not there, links in 正文."""
    text = read(folder / 'body.md')
    if not text or not blocks(section(text, '正文')):
      return ['没有「## 正文」或没有条目']
    _, problems = self.unit_data(unit, text)
    for match in re.finditer(rf'^- \*\*S(\d+)\*\*[^\n]*?`{CLOCK}`', section(text, '正文'), re.MULTILINE):
      if not unit['start'] - MARGIN_S <= seconds(match[2]) <= unit['end'] + MARGIN_S:
        problems.append(f'S{match[1]} 的时间 {match[2]} 不在本单元 {clock(unit["start"])}–{clock(unit["end"])} 里')
    covered = set()
    for match in re.finditer(r'#(\d+)(?:\s*[–\-~]\s*#?(\d+))?', section(text, '画面') or ''):
      covered |= set(range(int(match[1]), int(match[2] or match[1]) + 1))
    if missing := sorted(set(self.paths(folder)) - covered - set(new)):
      problems.append('「## 画面」缺这些编号：' + '、'.join(f'#{n}' for n in missing))
    return problems

  def own_dropped(self, folder):
    """{path: why} of the pictures the unit's own 「## 画面」 marks 无用."""
    paths, found = self.paths(folder), {}
    for line in (section(read(folder / 'body.md') or '', '画面') or '').splitlines():
      if (match := LABEL.match(line)) and (why := re.match(r'无用\s*[:：]?\s*(.*)', line[match.end() :])):
        for number in numbers(line):
          if number in paths:
            found[paths[number]] = why[1].strip()[:80] or '无用'
    return found

  def tidy(self, unit, folder):
    """Notes the pictures the unit marks 无用, so later lists leave them out."""
    if own := self.own_dropped(folder):
      with LOCK:
        write(self.dir / 'dropped.json', json.dumps(self.dropped() | own, ensure_ascii=False, indent=1) + '\n')

  def requests(self, unit, folder, text):
    """[(second, what)] to capture: the writer's 「## 补截」, and anchors with no picture near them."""
    done = {round(s) for s in self.record.setdefault('captured', {}).get(unit['id'], [])}
    wanted = []
    for line in items(section(text or '', '补截')):
      if (match := re.match(rf'`?{CLOCK}`?\s*(.*)', line)) and unit['start'] - MARGIN_S <= seconds(match[1]) <= unit[
        'end'
      ] + MARGIN_S:
        wanted.append((seconds(match[1]), match[2].strip(' ：:')))
    times = [seconds(t) for t in re.findall(rf'`{CLOCK}`', read(folder / 'frames.md') or '')]
    for anchor in (self.regular() or {'anchors': []})['anchors']:
      if unit['start'] <= anchor['start'] < unit['end'] and not any(
        anchor['start'] - 5 <= t <= anchor['end'] + 5 for t in times
      ):
        wanted.append(((anchor['start'] + anchor['end']) // 2, f'锚点 {anchor["id"]}：{anchor["what"]}'))
    return [(s, w) for s, w in dict(wanted).items() if s not in done]

  def capture(self, unit, folder, wanted):
    """Captures the screen region at each second, numbers and labels the pictures after the unit's list and puts them
    on sheets; returns the text that tells the writer."""
    x, y, w, h = self.screen()
    lines = (read(folder / 'frames.md') or '').splitlines()
    lines = [line for line in lines if line.startswith('- #')]
    number, labelled, told = max(self.paths(folder), default=0), [], []
    if self.record['mode'] == 'one':  # numbers run across the whole video there, so a new one is new to every unit
      for other in [self.dir / 'all', *(self.dir / 'units').glob('U*')]:
        number = max(number, max(self.paths(other), default=0))
    for second, what in sorted(wanted):
      number += 1
      raw = folder / 'captured' / f'c-{clock(second).replace(":", "-")}.jpg'
      media.frame_at(self.video, second, raw, video_filter=f'crop={w}:{h}:{x}:{y}')
      target = folder / 'labelled' / f'{number:03d}.jpg'
      self.label_picture(raw, target, f'#{number} {clock(second)}')
      labelled.append(target)
      lines.append(f'- #{number} `{clock(second)}` 补截 {posix(raw.relative_to(self.asset))}')
      told.append(f'- #{number} `{clock(second)}` 补截 单张图：{posix(target)}（要看：{what}）')
    write(folder / 'frames.md', '\n'.join(lines) + '\n')
    count = len(list((folder / 'sheets').glob('extra-*')))
    sheets = media.sheets(labelled, 2, folder / 'sheets' / f'extra-{count + 1}')
    with LOCK:
      self.record['captured'].setdefault(unit['id'], []).extend(s for s, _ in wanted)
    self.save()
    self.say(f'{unit["id"]}：补截 {len(wanted)} 张')
    return (
      f'\n\n按你的要求和锚点补截了 {len(wanted)} 张图，拼成了总图：{"、".join(posix(s) for s in sheets)}。'
      '先用 view_file 在同一步里把总图打开；看不清的格子再打开单张图：\n' + '\n'.join(told)
    )

  def zooms(self, unit, text):
    """([(number, region, what)] to enlarge, [numbers asked again]): the writer's 「#n 放大 区域」 requests. Nothing is
    enlarged unasked, and a picture once: the crop is the original pixels, so a second one shows
    nothing more."""
    done = {int(key.split(':')[0]) for key in self.record.setdefault('zoomed', {}).get(unit['id'], [])}
    wanted = []
    for line in items(section(text or '', '补截')):
      if (match := re.match(r'#(\d+)\s*放大\s*(\S{2})\S*\s*[:：]?\s*(.*)', line)) and match[2] in REGIONS:
        wanted.append((int(match[1]), match[2], match[3].strip()))
    return [z for z in wanted if z[0] not in done], sorted({n for n, _, _ in wanted if n in done})

  def zoom(self, unit, folder, wanted):
    """Crops each region from the picture's original file and enlarges it; returns the text that tells the writer."""
    paths, told, size = self.paths(folder), [], ''
    for number, region, what in wanted:
      if number not in paths:
        continue
      source = self.asset / paths[number]
      width, height = media.frame_size(media.probe(source)[1])
      left, top, right, bottom = REGIONS[region]
      # widened a little past the halves, so a line of text cut by the middle shows whole in one of the two pieces
      left, top = max(0, left - OVERLAP), max(0, top - OVERLAP)
      right, bottom = min(1, right + OVERLAP), min(1, bottom + OVERLAP)
      w, h = int(width * (right - left)) // 2 * 2, int(height * (bottom - top)) // 2 * 2
      scale = min(4, 1400 / w)
      target = folder / 'zoomed' / f'{number:03d}-{region}.png'
      target.parent.mkdir(parents=True, exist_ok=True)
      graph = f'crop={w}:{h}:{int(width * left)}:{int(height * top)},scale={int(w * scale) // 2 * 2}:-2:flags=lanczos'
      subprocess.run(
        [media.tool('ffmpeg'), '-y', '-v', 'error', '-i', str(source), '-vf', graph, str(target)],
        check=True,
        capture_output=True,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
      )
      told.append(f'- #{number} {region}放大：{posix(target)}（要读：{what}）')
      size = f'{width}×{height}'
    with LOCK:
      self.record['zoomed'].setdefault(unit['id'], []).extend(f'{n}:{r}' for n, r, _ in wanted)
    self.save()
    if not told:
      return ''
    self.say(f'{unit["id"]}：放大 {len(told)} 块')
    return (
      f'\n\n放大了 {len(told)} 块区域：从原图（{size} 像素）按原始像素截出再放大，不拼总图；放大不会多出原图没有的细节，'
      '每张图只放大这一次。先用 view_file 在同一步里把它们全部打开，对照核对你转写过的代码、公式、表格：\n'
      + '\n'.join(told)
    )

  def fix(self, unit, folder, key, problems, pictures=''):
    """One fix turn in the unit's conversation: the problems and new pictures go in, the reply is merged. Units that
    share a conversation take their turns in it one at a time."""
    with self.talk(self.conversation_of(unit)):
      return self._fix(unit, folder, key, problems, pictures)

  def _fix(self, unit, folder, key, problems, pictures):
    number = len(list(folder.glob('body.v*.md'))) + 1
    shutil.copy(folder / 'body.md', folder / f'body.v{number}.md')
    told = ''
    if problems:
      told = '\n\n查出下面这些地方。逐条看：确实有问题的改；查错了的（例如那段字幕确实没有内容）不改，在「## 不改」里说明。\n'
      told += '\n'.join(f'- {p}' for p in problems)
    conversation = self.conversation_of(unit)
    named = {'title': unit['title'], 'start': clock(unit['start']), 'end': clock(unit['end'])}
    found = self.turn(key, prompts.FIX.format(pictures=pictures, problems=told, **named), conversation)
    if found is None or not re.search(r'^##\s', found['response'], re.MULTILINE):  # stopped or empty: ask once more
      again = self.turn(f'{key}-again', prompts.AGAIN, conversation)
      found = again if again and re.search(r'^##\s', again['response'], re.MULTILINE) else None
    if found and unreadable(found['response']):
      self.say(f'{key} 的正文格式读不进来，要它照格式重写')
      if (again := self.turn(f'{key}-format', prompts.REFORMAT, conversation)) and not unreadable(again['response']):
        found = again
    if found:
      self.take_fix(folder, key, found['response'], problems, pictures, number)
    return found

  def take_fix(self, folder, key, reply, problems, pictures, number=None):
    """Merges a unit's fix reply into its draft, keeping the draft before it as body.v<n>.md."""
    if number is None:
      number = len(list(folder.glob('body.v*.md'))) + 1
      shutil.copy(folder / 'body.md', folder / f'body.v{number}.md')
    write(folder / f'fix-{number}.md', reply)
    text, changed = merge(read(folder / 'body.md'), reply)
    write(folder / 'body.md', text)
    with LOCK:
      self.record.setdefault('fixes', {})[key] = {
        'problems': len(problems),
        'pictures': pictures.count('\n- #'),
        'changed': changed,
      }
    self.save()

  def fix_many(self, due, round_):
    """One fix turn for several units of one conversation: {unit id: its part of the reply}. A unit whose part is
    missing or unreadable is left as it was."""
    if len(due) == 1:
      unit, folder, problems, pictures = due[0]
      found = self.fix(unit, folder, f'W-{unit["id"]}-fix{round_}', problems, pictures)
      return {unit['id']: found['response']} if found else {}
    conversation = self.conversation_of(due[0][0])
    key = 'W-' + '+'.join(unit['id'] for unit, *_ in due) + f'-fix{round_}'
    parts = []
    for unit, _, problems, pictures in due:
      told = ''
      if problems:
        told = '\n查出下面这些地方。逐条看：确实有问题的改；查错了的不改，在「## 不改」里说明。\n'
        told += '\n'.join(f'- {p}' for p in problems)
      parts.append(
        prompts.FIXES_UNIT.format(
          id=unit['id'],
          title=unit['title'],
          start=clock(unit['start']),
          end=clock(unit['end']),
          pictures=pictures,
          problems=told,
        )
      )
    with self.talk(conversation):
      found = self.turn(key, prompts.FIXES.format(units='\n\n'.join(parts)), conversation)
      if found is None or not re.search(r'^##\s', found['response'], re.MULTILINE):  # stopped or empty
        again = self.turn(f'{key}-again', prompts.AGAIN, conversation)
        found = again if again and re.search(r'^##\s', again['response'], re.MULTILINE) else None
    if not found:
      return {}
    cut = re.split(r'(?m)^\s*=+\s*(U\d{6})\b[^\n]*$', found['response'])
    replies = {cut[i]: cut[i + 1] for i in range(1, len(cut) - 1, 2)}
    taken = {}
    for unit, folder, problems, pictures in due:
      reply = replies.get(unit['id'], '')
      if not re.search(r'^##\s', reply, re.MULTILINE) or unreadable(reply):
        self.say(f'{key}：{unit["id"]} 的改动没有交回或读不进来，这一轮不改')
        continue
      self.take_fix(folder, f'W-{unit["id"]}-fix{round_}', reply, problems, pictures)
      taken[unit['id']] = reply
    return taken

  def check(self, unit, folder, round_, last):
    """(problems, pictures) of a unit before fix round `round_`: what the checks find, and the pictures captured and
    enlarged for it."""
    key = f'W-{unit["id"]}'
    self.tidy(unit, folder)
    # Checked once a round: what was found and captured is kept, so a run gone on with sends what it found before
    # (a chat AI's run stops at every turn until the reply is brought).
    if 'pictures' in (done := self.record.get('checks', {}).get(f'{key}-{round_}', {})):
      return done['problems'], done['pictures']
    wanted = self.requests(unit, folder, last)
    enlarge, again = self.zooms(unit, last)
    before = set(self.paths(folder))
    pictures = self.capture(unit, folder, wanted) if wanted else ''
    pictures += self.zoom(unit, folder, enlarge) if enlarge else ''
    new = set(self.paths(folder)) - before
    raised = self.record.setdefault('raised', {}).setdefault(unit['id'], [])
    fresh = [
      c for c in self.candidates(unit, folder) if c not in raised
    ]  # one answered in 「## 不改」 is not raised again
    raised += fresh
    problems = self.body_problems(unit, folder, new) + fresh
    problems += [
      f'#{n} 已经按原始像素放大过一次，不再放大（原片分辨率是上限）：不能逐字确认的字符删掉，只写结构和大意，标「看不清（原片分辨率不够）」'
      for n in again
    ]
    with LOCK:
      self.record.setdefault('checks', {})[f'{key}-{round_}'] = {
        'problems': problems,
        'pictures': pictures,
        'captures': len(wanted),
        'zooms': len(enlarge),
      }
    self.save()
    return problems, pictures

  def write_unit(self, unit):
    """The first draft and up to MAX_FIXES fix turns, each for what the checks find and the pictures asked for."""
    self.fix_run([unit])

  def fix_run(self, shared):
    """Up to MAX_FIXES fix rounds for units written in one conversation: in each round, what the checks find in all of
    them goes in one turn, so the conversation is read once a round, not once a unit."""
    lasts = {}
    for unit in shared:
      if (last := self.first(unit)) is not None:
        lasts[unit['id']] = last
    going = [u for u in shared if u['id'] in lasts]
    for round_ in range(1, MAX_FIXES + 1):
      due, kept = [], []
      for unit in going:
        folder = self.dir / 'units' / unit['id']
        name = f'W-{unit["id"]}-fix{round_}'
        if name in self.record['turns'] or name in self.record.get('fixes', {}):  # done before the run stopped
          lasts[unit['id']] = read(folder / f'fix-{round_}.md') or lasts[unit['id']]
          kept.append(unit)
          continue
        problems, pictures = self.check(unit, folder, round_, lasts[unit['id']])
        if problems or pictures:
          due.append((unit, folder, problems, pictures))
      if due:
        taken = self.fix_many(due, round_)
        lasts |= taken
        kept += [unit for unit, *_ in due if unit['id'] in taken]
      going = [u for u in going if u in kept]
      if not going:
        break
    for unit in shared:
      folder = self.dir / 'units' / unit['id']
      if unit['id'] not in lasts:
        continue
      self.tidy(unit, folder)
      if left := self.body_problems(unit, folder) + self.candidates(unit, folder):
        self.say(f'{unit["id"]} 剩下 {len(left)} 处：' + '；'.join(left)[:400])

  def write_run(self, run):
    """A run of units written again after the table changed (or waiting for it): first drafts, then fixes."""
    self.first_run(run)
    for shared in self.by_conversation(run):
      self.fix_run(shared)

  def mark(self, unit):
    """Cleans what the model copied from the prompt into the draft, and marks the formulas read off pictures and not
    checked on an enlarged crop."""
    folder = self.dir / 'units' / unit['id']
    text = read(folder / 'body.md') or ''
    zoomed = {int(z.split(':')[0]) for z in self.record.get('zoomed', {}).get(unit['id'], [])}
    checked = set()
    for line in (section(text, '画面') or '').splitlines():
      if numbers(line) & zoomed:
        checked |= set(re.findall(r'`([^`]+)`', line))
    cleaned, _ = mark_unchecked(clean(text), checked)
    if cleaned != text:
      write(folder / 'body.md', cleaned)

  # ---- one conversation ----------------------------------------------------------------------------------------------

  def go_one(self, overwrite=False):
    """The whole summary in one conversation, for short videos: it sees the whole transcript and every picture and
    writes the unit table, each unit and the parts about the whole in one reply. The program checks it as it checks
    the staged run; the fixes of all units go back to that conversation together, a round at a time."""
    lines = self.raw_lines()
    every = self.dir / 'all'
    self.prepare({'id': '全片', 'start': 0, 'end': self.length}, lines, every)
    if read(self.dir / 'one.md') is None:
      prompt = prompts.ONE.format(
        start=clock(0),
        end=clock(self.length),
        gap=GAP_S,
        sheets='、'.join((read(every / 'sheets.txt') or '').splitlines()) or '（没有）',
        rules=rules('ONE'),
        frames='\n'.join(self.listing(every)) or '（没有画面）',
        transcript='\n'.join(lines),
      )
      if not (found := self.turn('ONE', prompt)):
        raise StagedError('那个对话没有交出总结；再运行同一条命令接着写')
      with LOCK:
        self.record['conversation'] = found['conversation']
      self.save()
      write(self.dir / 'one.md', found['response'])
    if self.units() is None:
      self.split_one(read(self.dir / 'one.md'), every)
    units = self.units()
    if problems := unit_problems(units, self.length):
      raise StagedError('单元表不对：' + '；'.join(problems))
    writing = [u for u in units if not u['skip']]
    self.say(f'{len(units)} 个单元，要写 {len(writing)} 个')
    self.fix_run(writing)
    return self.finish(units, writing, overwrite)

  def listing(self, folder):
    """A picture list as the writer is given it: number, time, kind and the labelled single picture."""
    found = []
    for line in (read(folder / 'frames.md') or '').splitlines():
      if match := re.match(r'- #(\d+) (`[^`]+`) (\S+) (\S+)', line):
        single = folder / 'labelled' / f'{int(match[1]):03d}.jpg'
        found.append(f'- #{match[1]} {match[2]} {match[3]} 单张图：{posix(single)}')
    return found

  def split_one(self, text, every):
    """The one reply cut into the files of a staged run: the unit table, each unit's draft with its share of the
    picture list (numbers kept), the parts about the whole. A unit the reply left out gets an empty draft, which the
    checks send back."""
    parts, name = {}, None
    for line in text.splitlines():
      if marker := re.match(r'^\s*=+\s*(单元表|全局|U\d{6})\b[^\n]*?=+\s*$', line):
        name = marker[1]
        parts[name] = []
      elif name:
        parts[name].append(line)
    parts = {k: '\n'.join(v).strip() + '\n' for k, v in parts.items()}
    write(self.dir / 'regular.md', '## 改正\n无\n\n## 锚点\n无\n\n## 无内容\n无\n')
    write(self.dir / 'global.md', parts.get('全局', ''))
    write(self.dir / 'units.md', '## 单元\n' + (section(parts.get('单元表', ''), '单元') or '') + '\n')
    pictures = (read(every / 'frames.md') or '').splitlines()
    for unit in self.units() or []:
      if unit['skip']:
        continue
      folder = self.dir / 'units' / unit['id']
      own = [
        line
        for line in pictures
        if (match := re.match(rf'- #\d+ `{CLOCK}`', line)) and unit['start'] <= seconds(match[1]) < unit['end']
      ]
      write(folder / 'frames.md', '\n'.join(own or ['（这个单元没有画面）']) + '\n')
      write(folder / 'body.md', parts.get(unit['id'], ''))

  # ---- the loop ------------------------------------------------------------------------------------------------------

  def go(self, parallel=0, overwrite=False):
    """Does what is left and saves the summary. Returns the path written."""
    if not self.raw_lines():
      raise StagedError('这个视频没有字幕，写不了总结')
    self.take_samples()
    if self.record['mode'] == 'one':
      return self.go_one(overwrite)
    if self.regular() is None or self.units() is None:
      self.m1()
    if self.regular() is None or self.units() is None:
      raise StagedError('主对话第一轮没有交出标记和单元表')
    lines = self.transcript()
    if (problems := unit_problems(self.units(), self.length)) and 'M1-fix' not in self.record['turns']:
      self.m1_fix(problems)
    units = self.units()
    if problems := unit_problems(units, self.length):
      raise StagedError('单元表不对：' + '；'.join(problems))
    writing = [u for u in units if not u['skip']]
    self.say(f'{len(units)} 个单元，要写 {len(writing)} 个')
    for unit in writing:
      self.prepare(unit, lines)
    with ThreadPoolExecutor(
      max_workers=parallel or 2 * len(writing) or 1
    ) as pool:  # units are independent: all at once
      list(pool.map(self.first_run, groups(writing)))
      # The units no objection can touch go on to their fix rounds while the main conversation weighs the objections;
      # the others wait for its table, so a unit written again has not been fixed for nothing.
      notes = objections({u['id']: read(self.dir / 'units' / u['id'] / 'body.md') for u in writing})
      order = [u['id'] for u in units]
      waiting = {
        order[i + d] for i, uid in enumerate(order) if uid in notes for d in (-1, 0, 1) if 0 <= i + d < len(order)
      }
      if 'M2-bounds' in self.record['turns']:
        waiting = set()
      # units written in one conversation are fixed together, so they wait together
      shared = self.by_conversation(writing)
      held = {u['id'] for run in shared if any(u['id'] in waiting for u in run) for u in run}
      going = [pool.submit(self.fix_run, run) for run in shared if not any(u['id'] in held for u in run)]
      units = self.bounds(units, notes)
      writing = [u for u in units if not u['skip']]
      for unit in (fresh := [u for u in writing if u['id'] in held or u['id'] not in order]):
        self.prepare(unit, lines)
      going += [pool.submit(self.write_run, run) for run in groups(fresh)]
      for future in going:
        future.result()
      drafts = self.drafts(writing)
      repeated = {
        u: p
        for u, p in duplicates([(u['id'], drafts[u['id']]) for u in writing]).items()
        if f'W-{u}-dup' not in self.record['turns']
      }
      by_id = {u['id']: u for u in writing}
      list(
        pool.map(
          lambda item: self.fix(by_id[item[0]], self.dir / 'units' / item[0], f'W-{item[0]}-dup', item[1]),
          repeated.items(),
        )
      )
    return self.finish(units, writing, overwrite)

  def finish(self, units, writing, overwrite):
    """The parts about the whole, then the data and the summary saved as a version."""
    missing = [u['id'] for u in writing if not (self.dir / 'units' / u['id'] / 'body.md').is_file()]
    if missing:
      raise StagedError(f'{len(missing)} 个单元没有写成（{"、".join(missing)}）；再运行同一条命令接着写')
    for unit in writing:
      self.mark(unit)
    self.m3(units)
    if not (self.dir / 'global.md').is_file():
      raise StagedError('主对话最后一轮没有交出全局部分；再运行同一条命令接着写')
    data = self.data(units)
    write(self.dir / 'summary.json', json.dumps(data, ensure_ascii=False, indent=1) + '\n')
    text = summary_data.markdown(data)
    write(self.dir / 'summary.md', text)
    total = self.total()
    model = self.record['model'] + (
      f'，修改轮 {self.record["fix_model"]}' if self.record['fix_model'] != self.record['model'] else ''
    )
    note = self.channel.note(self.dir) if hasattr(self.channel, 'note') else f'{model}；{usage_text(total)}'
    target, _ = importer.import_summary(
      self.video,
      self.workspace,
      text,
      overwrite=overwrite,
      source=f'{self.channel.NAME} {"一个对话" if self.record["mode"] == "one" else "分阶段"}',
      note=note,
      usage=total,
      data=data,
      status=self.say,
    )
    write(self.dir / 'imported', datetime.now().isoformat(timespec='seconds') + '\n')
    self.say(f'完成：{target}；{usage_text(total)}')
    return target


def summarize(
  video,
  workspace,
  *,
  model=None,
  fix_model=None,
  restart=False,
  one=False,
  overwrite=False,
  status=print,
  channel=staged_agy,
):
  """`summarize --staged`: goes on with the video's unfinished staged run, or starts one; returns the path written.
  `one`: the whole summary in one conversation (Run.go_one). `channel`: staged_agy, or a staged_api.Channel."""
  if channel is staged_agy:
    staged_agy.prepare(evidence.processed(video, workspace)[2])
  run = Run(
    video, workspace, model=model, fix_model=fix_model, restart=restart, one=one, status=status, channel=channel
  )
  minutes = round(run.length / 60)
  if not one and suggested(run.length) == 'one':
    status(f'这个视频 {minutes} 分钟，算短：可以加 --one-conversation 一个对话写完，用量约为分阶段的四分之一')
  elif one and suggested(run.length) == 'staged':
    status(f'这个视频 {minutes} 分钟，算长：一个对话写完时细节容易压成一句，建议分阶段')
  return run.go(overwrite=overwrite)
