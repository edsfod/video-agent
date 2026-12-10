"""Saving a text as a video's summary: the staged run's (with its data), or one written elsewhere, such as the
user's own. On the way it repairs what chat AIs do to a text: a code fence around it, links rewritten into searches or
a sandbox, a 字幕改正 section.
"""

import re
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import files, media, pictures, processor, versions
from .evidence import SUMMARY_NAME, processed, video_line
from .model_api import SummaryError


def clean(text):
  """The text with Windows line ends made plain and a fence around the whole of it (```markdown) taken off."""
  text = text.replace('\r\n', '\n').replace('\r', '\n').strip()
  fenced = re.fullmatch(r'(`{3,}|~{3,})(?:markdown|md)?[ \t]*\n(.*)\n\1', text, re.DOTALL)
  return (fenced.group(2) if fenced else text).strip() + '\n'


# Chat AIs rewrite links they cannot resolve: Gemini wraps a relative path in a search
# (https://www.google.com/search?q=frames/…), ChatGPT puts it under its sandbox (sandbox:/mnt/data/<zip>/frames/…).
LINK = re.compile(r'(\]\(<?)([^()<>\s]+)(>?\))')
LOCAL_ROOTS = ('frames/', 'transcript', 'summary-context.md', '../')


def _local_target(target, base):
  """The relative path a rewritten link stands for, when that file is in `base`; None for a link to leave alone."""
  candidates = []
  parsed = urlparse(target)
  if parsed.scheme in ('http', 'https'):
    for values in parse_qs(parsed.query).values():
      candidates += values
  if parsed.scheme in ('http', 'https', 'sandbox', 'file') or target.startswith('/'):
    path = unquote(parsed.path if parsed.scheme else target)
    for root in LOCAL_ROOTS:
      if root in path:
        candidates.append(path[path.index(root) :])
  for candidate in candidates:
    candidate = unquote(candidate).strip()
    if candidate.startswith(LOCAL_ROOTS) and (Path(base) / candidate).exists():
      return candidate
  return None


def repair_links(text, base):
  """Puts back the relative links a chat AI turned into search or sandbox links."""
  return LINK.sub(lambda m: m[1] + (_local_target(m[2], base) or m[2]) + m[3], text)


# A chat AI cannot run `video-agent fix`; the prompt asks it to list recurring mishearings in this section instead.
CORRECTIONS_HEADING = '字幕改正'
CORRECTIONS = re.compile(rf'^##\s*{CORRECTIONS_HEADING}\s*\n(.*?)(?=^##\s|\Z)', re.MULTILINE | re.DOTALL)
PAIR = re.compile(r'^\s*(?:[-*]\s*)?`?(.+?)`?\s*(?:→|->|=>)\s*`?(.+?)`?\s*$')


def take_corrections(text):
  """(summary without the 字幕改正 section, [(wrong, right)] it listed)."""
  found = CORRECTIONS.search(text)
  if not found:
    return text, []
  pairs = [(m[1], m[2]) for line in found[1].splitlines() if (m := PAIR.match(line)) and m[1] != m[2]]
  return (text[: found.start()] + text[found.end() :]).rstrip() + '\n', pairs


def import_summary(
  video,
  workspace,
  text,
  *,
  overwrite=False,
  source='',
  note='',
  usage=None,
  data=None,
  status=lambda message: None,
):
  """Saves a text as 总结.md: a ```markdown fence is removed, rewritten links point at the video's files again, the
  视频 line is the one this program writes and a 字幕改正 section goes into the cleaned transcript. With a summary
  there already, the new one is kept as a version unless `overwrite` makes it current (versions.py). `usage` (tokens
  and calls) goes into the version record; `data`, the summary's data the staged run wrote the text from
  (summary_data.py), is kept with it. Returns (path written, corrections applied)."""
  video, info, asset, manifest = processed(video, workspace)
  text, pairs = take_corrections(clean(text))
  if len(text.strip()) < 40:
    raise SummaryError('The summary to import is empty or too short')
  text = repair_links(text, asset)
  length = manifest.get('duration_s') or media.duration(info)
  line = video_line(video, length)
  text = re.sub(r'^视频：.*?时长：[0-9:]+', lambda _: line, text, count=1, flags=re.MULTILINE)
  with files.video_lock(asset, 'import the summary'):
    written = {'source': source or '导入', 'note': note, 'make_current': overwrite, 'usage': usage, 'data': data}
    written['pictures'] = pictures.current(asset)
    written['based_on'] = _based_on(asset / SUMMARY_NAME, text, line, status)
    target, _ = versions.save(asset / SUMMARY_NAME, text, **written)
    if pairs:
      from . import corrections

      known = [pair for pair in corrections.load(asset) if pair[0] not in {wrong for wrong, _ in pairs}]
      corrections.save(asset, known + pairs)
      processor.refresh_transcript(asset)
  return target, pairs


def _based_on(target, text, line, status):
  """The id of the version a text was written from, said when there is one; None when it was written afresh
  (versions.closest). The 视频 line, which every text has, does not count."""
  found = versions.closest(target, text, ignore=[line or ''])
  if not found:
    return None
  status(f'这一稿有 {found[2]:.0%} 的内容行和「{found[1]}」一字不差，记为在那一版上改的')
  return found[0]
