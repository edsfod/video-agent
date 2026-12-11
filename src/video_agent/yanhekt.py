"""Yanhekt recordings downloaded by AutoSlides: an optional feature (`process --no-yanhekt` turns it off), kept
apart from processing, which knows nothing of the platform. AutoSlides saves a screen recording as `screen_<name>.mp4`
with the slides it made, and their times, in `slides_<name>/` beside it; its subtitles, `screen_<name>.srt`, are found
as any video's are."""

from pathlib import Path

from .processor import Prepared
from .slide_extractor import IMAGES


def prepared(video):
  """What AutoSlides made for this video, or None when it is not one of its screen recordings."""
  video = Path(video).expanduser()
  if not video.stem.startswith('screen_'):
    return None
  folder = video.with_name('slides_' + video.stem.removeprefix('screen_'))
  if not folder.is_dir() or not any(any(folder.glob(pattern)) for pattern in IMAGES):
    return None
  return Prepared(slides=folder, whole_screen=True)
