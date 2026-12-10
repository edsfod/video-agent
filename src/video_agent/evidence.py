"""A processed video's evidence as the summary routes use it: its folder and manifest, its name and the 视频 line."""

import json
from pathlib import Path

from . import media, pictures, processor
from .model_api import SummaryError
from .processor import asset_folder

SUMMARY_NAME = '总结.md'

# yt-dlp puts look-alike characters into file names for those Windows forbids; these two read as odd in a title.
FILENAME_LOOKALIKES = str.maketrans({'⧸': '/', '⧹': '\\'})


def video_name(video):
  """The title shown for a video: its file name without the extension, with `⧸` and `⧹` turned back into slashes."""
  return Path(video).stem.translate(FILENAME_LOOKALIKES)


def length_text(seconds):
  total = round(seconds)
  hours, rest = divmod(total, 3600)
  return f'{hours}:{rest // 60:02}:{rest % 60:02}' if hours else f'{rest // 60}:{rest % 60:02}'


def video_line(video, seconds):
  """The start of the summary's 视频 line; the name is plain text, so its brackets need no escaping."""
  return f'视频：{video_name(video)} · [打开视频](<{Path(video).as_posix()}>) · 时长：{length_text(seconds)}'


def clock(second):
  return media.clock_name(second).replace('-', ':')


def processed(video, workspace):
  """(video, probe info, folder, manifest) of a processed video, with its summary-context.md brought up to date."""
  video, info = media.probe(video)
  asset = asset_folder(workspace, video)
  manifest_path, context_path = asset / 'manifest.json', asset / 'summary-context.md'
  if not manifest_path.is_file() or not context_path.is_file():
    raise SummaryError(f'{video.name} has not been processed in {workspace}; run process with the same --output first')
  processor.update_context(asset)
  return video, info, asset, pictures.filtered(asset, json.loads(manifest_path.read_text(encoding='utf-8')))
