"""Following a video that was moved: its processing folder is named after the video's path (processor.asset_folder),
so a moved video loses its transcript, pictures and summaries until they are moved with it.

AutoSlides lays its output out flat, by course (`<课程>__c<id>/`) or by course and session
(`<课程>__c<id>/<课次>__s<id>/`, `__l<id>` for a live one), may switch between them and move what it saved, and finds a
file again by its name in the root and two levels of folders under it, past hidden folders and `slides_` folders
(its `outputScanner`). A moved video is looked for the same way: from the root its old folder belongs to, by name, and
taken only when exactly one file has it. Its processing folder is renamed for the new path, the old path is written as
the new one in the folder's files and in the collections, and the slide folder that lay beside it is followed too. A
summary's data still records the digest of its text (versions.py) when that text was the data's before.
"""

import json
import re
from pathlib import Path

from . import collection, contract, files, processor, versions, yanhekt

DEPTH = 2  # folders under the root a video may lie in (AutoSlides' MAX_OUTPUT_SCAN_DEPTH)
TEXT = ('*.json', '*.md')
COURSE = re.compile(r'__c\d+$')
SESSION = re.compile(r'__[sl]\d+$')


class RelocateError(ValueError):
  pass


def _key(path):
  return str(path).casefold()


def root(folder):
  """The folder a layout starts from: above a course folder, or above the course folder of a session folder."""
  if SESSION.search(folder.name) and COURSE.search(folder.parent.name):
    return folder.parent.parent
  return folder.parent if COURSE.search(folder.name) else folder


def find(old):
  """The video's file under the root its old folder belongs to, when exactly one file of its name is there."""
  old = Path(old).expanduser().resolve()
  start = root(old.parent)
  found, folders = [], [start]
  for depth in range(DEPTH + 1):
    found += [folder / old.name for folder in folders if (folder / old.name).is_file()]
    if depth < DEPTH:
      folders = [
        child
        for folder in folders
        for child in _children(folder)
        if not child.name.startswith('.') and not child.name.startswith('slides_') and child.name != 'slides'
      ]
  if not found:
    raise RelocateError(f'no file named {old.name} in {start} or two levels of folders under it')
  if len(found) > 1:
    raise RelocateError(f'{len(found)} files named {old.name} under {start}: ' + ', '.join(map(str, found)))
  return found[0].resolve()


def _children(folder):
  try:
    return [child for child in folder.iterdir() if child.is_dir()]
  except OSError:  # one unreadable folder does not stop the rest
    return []


def _spellings(path):
  """How a path is written in the folder's files: as it is, in JSON (with and without its other letters escaped), and
  with forward slashes (the summary's 「打开视频」 link)."""
  text = str(path)
  return [text, json.dumps(text, ensure_ascii=False)[1:-1], json.dumps(text)[1:-1], text.replace('\\', '/')]


def relocate(workspace, old, new=None) -> contract.Relocated:
  workspace = Path(workspace)
  old = Path(old).expanduser().resolve()
  if old.is_file():
    raise RelocateError(f'{old} is still there')
  new = Path(new).expanduser().resolve() if new else find(old)
  if not new.is_file():
    raise RelocateError(f'{new} does not exist')
  source, target = processor.asset_folder(workspace, old), processor.asset_folder(workspace, new)
  if target.exists() and source.exists():  # the moved video was processed again: two folders, not merged
    raise RelocateError(f'{new} already has a processing folder: {target}')
  pairs = [(old, new)]
  slides = (yanhekt.slide_folder(old), yanhekt.slide_folder(new))
  if not slides[0].exists() and slides[1].is_dir():
    pairs.append(slides)
  replaced = [(a, b) for before, after in pairs for a, b in zip(_spellings(before), _spellings(after), strict=True)]
  if source.is_dir():
    source.rename(target)
    kept = [path for path in target.rglob('*.md') if versions.data_of(path) is not None]
    for pattern in TEXT:
      for path in target.rglob(pattern):
        text = path.read_text(encoding='utf-8')
        changed = text
        for a, b in replaced:
          changed = changed.replace(a, b)
        if changed != text:
          files.write_text(path, changed)
    for path in kept:  # the text is still its data's: the same paths were written anew in both
      versions.restamp(path)
  moved = []
  for name in collection.names(workspace):
    data = collection.load(workspace, name)
    videos = [str(new) if _key(Path(video).expanduser().resolve()) == _key(old) else video for video in data['videos']]
    skipped = {
      (str(new) if _key(Path(video).expanduser().resolve()) == _key(old) else video): why
      for video, why in data['skipped'].items()
    }
    if videos != data['videos'] or skipped != data['skipped']:
      collection.save(workspace, {**data, 'videos': videos, 'skipped': skipped})
      moved.append(name)
  return {
    'video': str(new),
    'folder': str(target) if target.is_dir() else None,
    'collections': moved,
  }
