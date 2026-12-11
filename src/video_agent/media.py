"""FFmpeg and ffprobe operations for local video files."""

import itertools
import json
import math
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import files, page_rules


class MediaError(RuntimeError):
  pass


PTS_TIME = re.compile(r'pts_time:([0-9]+(?:\.[0-9]+)?)')


def parse_clock(value):
  """Seconds from `70`, `1:10` or `00:01:10`; ValueError otherwise."""
  try:
    parts = [float(part) for part in str(value).strip().split(':')]
  except ValueError:
    raise ValueError(f'not a time: {value!r}; use seconds, MM:SS or HH:MM:SS') from None
  if not 1 <= len(parts) <= 3 or any(part < 0 for part in parts):
    raise ValueError(f'not a time: {value!r}; use seconds, MM:SS or HH:MM:SS')
  seconds = 0.0
  for part in parts:
    seconds = seconds * 60 + part
  return seconds


def clock_name(second):
  total = round(second)
  return f'{total // 3600:02}-{total % 3600 // 60:02}-{total % 60:02}'


def save_frame(video, asset, second, length):
  """Save one frame into `<asset>/frames/extra/`, refusing times outside the video."""
  if second < 0 or (length and second >= length):
    raise MediaError(f'{second:g}s is outside the video (0-{length:.1f}s)')
  return frame_at(video, second, Path(asset) / 'frames' / 'extra' / f'frame-{clock_name(second)}.jpg')


def tool(name):
  """ffmpeg or ffprobe: from PATH first, then the LGPL build frozen into the desktop installer's CLI, then (ffmpeg
  only) the copy that comes with imageio-ffmpeg in a pip or uv install. ffprobe may be None."""
  found = shutil.which(name)
  if found:
    return found
  bundled = Path(getattr(sys, '_MEIPASS', '')) / 'ffmpeg' / f'{name}.exe'
  if getattr(sys, 'frozen', False) and bundled.is_file():
    return str(bundled)
  if name == 'ffprobe':
    return None
  try:
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()
  except (ImportError, RuntimeError) as error:
    raise MediaError(f'ffmpeg was not found on PATH and the bundled copy is unavailable ({error})') from error


STREAM = re.compile(
  r'^\s*Stream #0:(?P<index>\d+)(?:\[0x[0-9a-f]+\])?(?:\((?P<language>[^)]+)\))?: '
  r'(?P<type>Video|Audio|Subtitle|Data|Attachment): (?P<codec>[^\s,]+)',
  re.MULTILINE,
)
SIZE = re.compile(r', (?P<w>\d{2,5})x(?P<h>\d{2,5})[ ,]')
DURATION = re.compile(r'Duration: (?P<h>\d+):(?P<m>\d\d):(?P<s>\d\d(?:\.\d+)?)')


def _probe_with_ffmpeg(video):
  """The parts of ffprobe's JSON this package uses, read from ffmpeg's banner when ffprobe is missing."""
  result = subprocess.run(
    [tool('ffmpeg'), '-hide_banner', '-i', str(video)],
    capture_output=True,
    text=True,
    encoding='utf-8',
    errors='replace',
    check=False,
  )
  text = result.stderr
  if 'Input #0' not in text:
    raise MediaError(f'ffmpeg could not read {video.name}: {text.strip()[-500:]}')
  streams = []
  for match in STREAM.finditer(text):
    stream = {'index': int(match['index']), 'codec_type': match['type'].lower(), 'codec_name': match['codec']}
    if match['language']:
      stream['tags'] = {'language': match['language']}
    if stream['codec_type'] == 'video' and (size := SIZE.search(text, match.end(), text.find('\n', match.end()))):
      stream['width'], stream['height'] = int(size['w']), int(size['h'])
    streams.append(stream)
  info = {'streams': streams, 'format': {}}
  if found := DURATION.search(text):
    info['format']['duration'] = str(int(found['h']) * 3600 + int(found['m']) * 60 + float(found['s']))
  return info


def probe(video):
  video = Path(video).expanduser().resolve()
  if not video.is_file():
    raise MediaError(f'Video file does not exist: {video}')
  ffprobe = tool('ffprobe')
  if ffprobe is None:
    info = _probe_with_ffmpeg(video)
  else:
    result = subprocess.run(
      [ffprobe, '-v', 'error', '-show_format', '-show_streams', '-of', 'json', str(video)],
      capture_output=True,
      text=True,
      encoding='utf-8',
      errors='replace',
      check=False,
    )
    if result.returncode:
      raise MediaError(f'ffprobe could not read {video.name}: {result.stderr.strip() or result.returncode}')
    try:
      info = json.loads(result.stdout)
    except json.JSONDecodeError as error:
      raise MediaError(f'ffprobe returned invalid JSON for {video.name}') from error
  streams = info.get('streams') or []
  if not any(stream.get('codec_type') == 'video' for stream in streams):
    raise MediaError(f'No video stream found in {video.name}')
  return video, info


def frame_size(info):
  """Width and height of the first video stream, or (0, 0) when unknown."""
  stream = next((item for item in info.get('streams') or [] if item.get('codec_type') == 'video'), {})
  return int(stream.get('width') or 0), int(stream.get('height') or 0)


def duration(info):
  value = (info.get('format') or {}).get('duration')
  try:
    return max(0.0, float(value))
  except (TypeError, ValueError):
    return 0.0


def extract_audio(video, output):
  output = Path(output)
  output.parent.mkdir(parents=True, exist_ok=True)
  command = [
    tool('ffmpeg'),
    '-y',
    '-hide_banner',
    '-loglevel',
    'error',
    '-i',
    str(video),
    '-map',
    '0:a:0',
    '-vn',
    '-ac',
    '1',
    '-ar',
    '16000',
    '-c:a',
    'aac',
    '-b:a',
    '48k',
    str(output),
  ]
  result = subprocess.run(command, capture_output=True, text=True, encoding='utf-8', errors='replace', check=False)
  if result.returncode or not output.is_file():
    raise MediaError(f'Could not extract audio from {Path(video).name}: {result.stderr.strip() or result.returncode}')
  return output


def frame_at(video, second, output, video_filter=None):
  """Saves through a unique temporary file, so two runs asking for the same second do not write one file at once."""
  output = Path(output)
  output.parent.mkdir(parents=True, exist_ok=True)
  final, output = output, files.temporary_beside(output)
  command = [
    tool('ffmpeg'),
    '-y',
    '-hide_banner',
    '-loglevel',
    'error',
    '-ss',
    f'{second:.3f}',
    '-i',
    str(video),
    '-map',
    '0:v:0',
    '-frames:v',
    '1',
    '-vf',
    video_filter or 'scale=1280:-2',
    '-q:v',
    '3',
    str(output),
  ]
  try:
    result = subprocess.run(command, capture_output=True, text=True, encoding='utf-8', errors='replace', check=False)
    if result.returncode or not output.is_file():
      raise MediaError(
        f'Could not save a frame at {second:g}s from {Path(video).name}: {result.stderr.strip() or result.returncode}'
      )
    files.replace(output, final)
  finally:
    output.unlink(missing_ok=True)
  return final


# metadata=mode=print writes only frames that carry metadata, which plain frames do not; this gives each one an entry.
STAMP = 'metadata=mode=add:key=video_agent:value=1,'


def _times(path):
  return [float(value) for value in PTS_TIME.findall(path.read_text(encoding='utf-8'))] if path.is_file() else []


def _run_ffmpeg(command, cwd, stdout_reader=None):
  """Runs FFmpeg with stderr in a file (it can be long) and, when given, a reader for its stdout."""
  log = Path(cwd) / 'ffmpeg.log'
  with log.open('wb') as errors:
    process = subprocess.Popen(
      command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE if stdout_reader else None, stderr=errors
    )
    try:
      if stdout_reader:
        stdout_reader(process.stdout)
      code = process.wait()
    except BaseException:
      process.kill()
      process.wait()
      raise
  return code, log.read_text(encoding='utf-8', errors='replace').strip()


def sample_frames(video, output_dir, interval, scene_threshold, measure=None, sample_gap=30.0):
  """One decoding pass for the representative frames: one every `interval` seconds and the scene-change candidates,
  at 960 pixels wide. With `measure` (a layout.Measure), the same pass streams the grey copy the layout is read from:
  per second the changed share of each cell, and a plain frame every `sample_gap` seconds."""
  if interval <= 0:
    raise ValueError('Frame interval must be greater than zero')
  if not 0 < scene_threshold <= 1:
    raise ValueError('Scene threshold must be greater than 0 and at most 1')
  from . import layout

  output_dir = Path(output_dir)
  output_dir.mkdir(parents=True, exist_ok=True)
  # select, not fps=1/N: FFmpeg 9's MJPEG encoder fails to open with fps=1/N when the video is shorter than about
  # 2N seconds, and fps also drops the last partial interval. Frame 0 joins the scene candidates so that output is
  # never empty (FFmpeg 7 and 9 fail on an output without frames); it is the same image as the first regular sample
  # and is merged away.
  branches = [
    (
      f"[p]select='isnan(prev_selected_t)+gte(t-prev_selected_t\\,{interval:g})',"
      f'{STAMP}metadata=mode=print:file=periodic.txt,scale=960:-2[periodic]'
    ),
    f"[s]select='gt(scene\\,{scene_threshold:g})+eq(n\\,0)',{STAMP}metadata=mode=print:file=scene.txt,scale=960:-2[scene]",
  ]
  outputs = [
    *('-map', '[periodic]', '-fps_mode', 'vfr', '-q:v', '4', 'periodic-%05d.jpg'),
    *('-map', '[scene]', '-fps_mode', 'vfr', '-q:v', '4', 'scene-%05d.jpg'),
  ]
  if measure:
    grey = f'scale={measure.width}:{measure.height}:flags=area,format=gray'
    branches += [
      (
        f"[m]fps=1,{grey},tblend=all_mode=difference,lut=y='if(gte(val\\,{layout.MOTION_LEVEL})\\,255\\,0)',"
        f'scale={measure.columns}:{measure.rows}:flags=area[motion]'
      ),
      f'[a]fps=1/{sample_gap:g},{grey}[samples]',
    ]
    outputs += [
      *('-map', '[motion]', '-f', 'rawvideo', 'pipe:1'),
      *('-map', '[samples]', '-f', 'rawvideo', 'samples.raw'),
    ]
  graph = f'[0:v:0]split={len(branches)}' + ''.join(f'[{branch[1]}]' for branch in branches) + ';' + ';'.join(branches)
  command = [tool('ffmpeg'), '-y', '-hide_banner', '-loglevel', 'error', '-i', str(video)]
  command += ['-filter_complex', graph]

  def read(stream):
    while len(cells := stream.read(measure.cell_size)) == measure.cell_size:
      measure.feed(cells)

  code, errors = _run_ffmpeg([*command, *outputs], output_dir, read if measure else None)
  if code:
    raise MediaError(f'FFmpeg frame extraction failed for {Path(video).name}: {errors or code}')
  if measure and (samples := output_dir / 'samples.raw').is_file():
    data = samples.read_bytes()
    for start in range(0, len(data) - measure.size + 1, measure.size):
      measure.sample(data[start : start + measure.size])
  found = []
  for prefix in ('periodic', 'scene'):
    paths = sorted(output_dir.glob(f'{prefix}-*.jpg'))
    times = _times(output_dir / f'{prefix}.txt')
    if len(paths) != len(times):
      raise MediaError(f'FFmpeg returned {len(paths)} frames but {len(times)} timestamps for {Path(video).name}')
    found.append([{'time_s': second, 'path': path} for second, path in zip(times, paths)])
  return found[0], found[1]


# A screen page counts once the region stayed this long without a change: animations, scrolling and the transition
# between two slides settle first.
PAGE_STABLE_S = 2.0
# freezedetect's tolerance: the mean difference from the page's first frame over all colour planes, as a share of the
# largest possible. Measured with freezedetect itself (2026-10-28): a dark label covering 0.8 % of a white slide changes
# it by 0.003-0.004; on the first 400 s of a 97-minute lecture 0.004 found 10 stable periods, 0.003 12, 0.0025 14 and
# 0.002 17, where the quality jump at keyframes starts to count. Small extra candidates are merged or dropped later.
STILL = 0.0025
FREEZE_EVENT = re.compile(r'lavfi\.freezedetect\.freeze_(start|end)=([0-9.]+)')


# The screen samples a summary is written from: one picture of the screen region every SAMPLE_STEP_S seconds in
# original pixels (s-00001.jpg ...), and each shrunk to gray, in gray.raw, for telling whether the screen changed.
SAMPLE_STEP_S = 5
SAMPLE_GRAY = (64, 36)


def _sample_graph(source, crop):
  x, y, w, h = crop
  width, height = SAMPLE_GRAY
  return (
    f'[{source}]fps=1/{SAMPLE_STEP_S},crop={w}:{h}:{x}:{y},split=2[sample][small];'
    f'[small]scale={width}:{height},format=gray[gray]'
  )


def _sample_outputs(folder):
  return [
    *('-map', '[sample]', '-q:v', '3', str(folder / 's-%05d.jpg')),
    *('-map', '[gray]', '-f', 'rawvideo', str(folder / 'gray.part')),
  ]


def _sample_folder(folder):
  folder = Path(folder).resolve()
  folder.mkdir(parents=True, exist_ok=True)
  (folder / 'gray.raw').unlink(missing_ok=True)  # there once a set is complete
  return folder


def keyframe_gap(video):
  """The longest stretch of the video without a key frame, in seconds; None when that cannot be told."""
  ffprobe = tool('ffprobe')
  if ffprobe is None:
    return None
  command = [ffprobe, '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'packet=pts_time,flags']
  command += ['-of', 'csv=p=0', str(video)]
  result = subprocess.run(command, capture_output=True, encoding='utf-8', errors='replace', check=False)
  keys, end = [], 0.0
  for line in result.stdout.splitlines():
    time_s, _, flags = line.partition(',')
    try:
      second = float(time_s)
    except ValueError:
      continue
    end = max(end, second)
    if 'K' in flags:
      keys.append(second)
  if result.returncode or not keys:
    return None
  marks = [0.0, *sorted(keys), end]
  return max(after - before for before, after in itertools.pairwise(marks))


def screen_samples(video, folder, crop):
  """The screen samples in a pass of their own, from the key frames alone where one falls in every sample's stretch:
  many times faster, each picture then up to a key frame interval earlier."""
  folder = _sample_folder(folder)
  gap = keyframe_gap(video)
  decode = ['-discard', 'nokey', '-skip_frame', 'nokey'] if gap is not None and gap <= SAMPLE_STEP_S else []
  command = [tool('ffmpeg'), '-y', '-hide_banner', '-loglevel', 'error', *decode, '-i', str(video)]
  command += ['-filter_complex', _sample_graph('0:v:0', crop), *_sample_outputs(folder)]
  code, errors = _run_ffmpeg(command, folder)
  (folder / 'ffmpeg.log').unlink(missing_ok=True)
  if code:
    raise MediaError(f'FFmpeg could not sample the screen of {Path(video).name}: {errors or code}')
  (folder / 'gray.part').replace(folder / 'gray.raw')


def screen_pages(video, output_dir, region_filter, stable=PAGE_STABLE_S, duration_s=None, samples=None):
  """Pages of the screen region at the source resolution, from one frame per second. FFmpeg's freezedetect compares
  each frame with the first frame of the current page and marks the frame at which the region has stayed within STILL
  of it for `stable` seconds; only marked frames are kept, with the time the page first appeared, and then thinned by
  merge_similar. Returns the pages and the LONG_S that thinning used. (mpdecimate, which
  did this before, is GPL-only and not in the LGPL FFmpeg the installer ships.)

  `samples`, a folder and the screen region [x, y, w, h], takes the screen samples in the same decoding pass."""
  output_dir = Path(output_dir)
  output_dir.mkdir(parents=True, exist_ok=True)
  # The first print logs every start and end (only those frames carry metadata), for how long each page stayed.
  graph = (
    f'{region_filter},fps=1,freezedetect=n={STILL}:d={stable:g},metadata=mode=print:file=events.txt,'
    'metadata=mode=select:key=lavfi.freezedetect.freeze_start,metadata=mode=print:file=pages.txt'
  )
  command = [tool('ffmpeg'), '-y', '-hide_banner', '-loglevel', 'error', '-i', str(video)]
  pages_output = ['-map', '[pages]', '-fps_mode', 'vfr', '-q:v', '2', 'page-%05d.jpg']
  if samples:
    folder, crop = _sample_folder(samples[0]), samples[1]
    chains = f'[0:v:0]split=2[p][q];[p]{graph}[pages];' + _sample_graph('q', crop)
    command += ['-filter_complex', chains, *pages_output, *_sample_outputs(folder)]
  else:
    command += ['-filter_complex', f'[0:v:0]{graph}[pages]', *pages_output]
  code, errors = _run_ffmpeg(command, output_dir)
  paths = sorted(output_dir.glob('page-*.jpg'))
  log = output_dir / 'events.txt'
  events = (
    [(kind, float(value)) for kind, value in FREEZE_EVENT.findall(log.read_text(encoding='utf-8'))]
    if log.is_file()
    else []
  )
  starts = [value for kind, value in events if kind == 'start']
  # A region that never stays still (moving footage) selects no frame, and FFmpeg 7 and 9 fail on an empty output; the
  # events file, opened when the filters start, tells that apart from a video FFmpeg could not read.
  if code and not paths and not starts and log.is_file():
    code = 0
  if code or len(paths) != len(starts):
    raise MediaError(f'FFmpeg could not find screen pages in {Path(video).name}: {errors or code}')
  if samples:
    (folder / 'gray.part').replace(folder / 'gray.raw')
  # A page lasts until the next end event; the last one may run to the end of the video.
  ends = iter([value for kind, value in events if kind == 'end'] + [math.inf] * len(starts))
  pages = [{'time_s': start, 'path': path, 'stayed_s': next(ends) - start} for start, path in zip(starts, paths)]
  return merge_similar(pages, output_dir, duration_s)


def grey_frames(video, start, length):
  """One small grey copy (page_rules.THUMB) per second from `start` for `length` seconds."""
  width, height = page_rules.THUMB
  command = [tool('ffmpeg'), '-v', 'error', '-ss', f'{start:.3f}', '-t', f'{length:.3f}', '-i', str(video)]
  command += [
    '-map',
    '0:v:0',
    '-vf',
    f'fps=1,scale={width}:{height}:flags=area,format=gray',
    '-f',
    'rawvideo',
    'pipe:1',
  ]
  result = subprocess.run(command, capture_output=True, check=False)
  if result.returncode:
    raise MediaError(
      f'Could not read {Path(video).name} from {start:g}s: {result.stderr.decode(errors="replace").strip()}'
    )
  size = width * height
  return [result.stdout[index : index + size] for index in range(0, len(result.stdout) - size + 1, size)]


def thumbnails(pages, work_dir):
  """Small grey copies of the pages, or None when FFmpeg cannot make them (then nothing is merged)."""
  listing = Path(work_dir) / 'thumbs.txt'
  # concat reads a relative path against the listing's folder, not the working folder
  listing.write_text(''.join(f"file '{Path(page['path']).resolve().as_posix()}'\n" for page in pages), encoding='utf-8')
  width, height = page_rules.THUMB
  command = [tool('ffmpeg'), '-v', 'error', '-f', 'concat', '-safe', '0', '-i', str(listing)]
  command += ['-vf', f'scale={width}:{height}:flags=area,format=gray', '-f', 'rawvideo', 'pipe:1']
  result = subprocess.run(command, capture_output=True, check=False)
  size = width * height
  if result.returncode or len(result.stdout) != size * len(pages):
    return None
  return [result.stdout[index * size : (index + 1) * size] for index in range(len(pages))]


def merge_similar(pages, work_dir, duration_s=None):
  """Drops pages that add little to the ones kept, comparing small grey copies:
  - the same page with small changes (bullets that appear one by one, a finished line of typing, a pop-up), or with
    anything added to what it showed (page_rules.added: a slide built up step by step): the group keeps its first time and its
    last picture, which is the most complete;
  - the same text scrolled by less than SCROLL_NEW of the page, as a whole or in its left and right halves: the
    group keeps its picture;
  - a return to one of the last RECENT pages, as when switching between slides and a terminal: dropped;
  - a page shown for less than LONG_S that is not mostly new: dropped as a passing state. With `duration_s`, LONG_S is
    tuned so that the count falls within page_rules.PAGES_PER_HOUR (page_rules.tune_long).
  Comparing with the group's first page, not its latest, keeps slow typing and scrolling from drifting along.
  Returns the kept pages and the LONG_S used."""
  thumbs = thumbnails(pages, work_dir) if len(pages) > 1 else None
  if thumbs is None:
    return pages, page_rules.LONG_S  # keep them all rather than lose any
  if not duration_s:
    return page_rules.merge(pages, thumbs, page_rules.LONG_S), page_rules.LONG_S
  tried = {}

  def count_for(long_s):
    tried[long_s] = page_rules.merge(pages, thumbs, long_s)
    return len(tried[long_s])

  long_s = page_rules.tune_long(count_for, duration_s / 3600)
  return tried[long_s], long_s


# A label printed on each picture sent to a chat AI, so it reads which picture it is from the picture itself: with 48
# pictures attached, DeepSeek matched a stock shot to another picture's name (2026-10-29). The bundled FFmpeg has no
# drawtext (no font library), so the label is drawn here from a 5x7 bitmap font and laid over with `overlay`.
GLYPHS = {
  '0': '01110 10001 10011 10101 11001 10001 01110',
  '1': '00100 01100 00100 00100 00100 00100 01110',
  '2': '01110 10001 00001 00010 00100 01000 11111',
  '3': '11110 00001 00001 01110 00001 00001 11110',
  '4': '00010 00110 01010 10010 11111 00010 00010',
  '5': '11111 10000 11110 00001 00001 10001 01110',
  '6': '00110 01000 10000 11110 10001 10001 01110',
  '7': '11111 00001 00010 00100 01000 01000 01000',
  '8': '01110 10001 10001 01110 10001 10001 01110',
  '9': '01110 10001 10001 01111 00001 00010 01100',
  '#': '01010 01010 11111 01010 11111 01010 01010',
  ':': '00000 00100 00100 00000 00100 00100 00000',
  '-': '00000 00000 00000 11111 00000 00000 00000',
  ' ': '00000 00000 00000 00000 00000 00000 00000',
}


def label_bitmap(text, scale):
  """(width, height, grey bytes) of `text` in black on white, each font pixel `scale` pixels, with a margin."""
  rows = [[glyph.split()[row] for glyph in (GLYPHS[char] for char in text)] for row in range(7)]
  line = [' '.join(parts) for parts in rows]  # a blank column between characters
  pad = scale * 2
  width, height = len(line[0]) * scale + 2 * pad, 7 * scale + 2 * pad
  pixels = bytearray([255]) * (width * height)
  for row, bits in enumerate(line):
    for column, bit in enumerate(bits):
      if bit == '1':
        for y in range(pad + row * scale, pad + (row + 1) * scale):
          start = y * width + pad + column * scale
          pixels[start : start + scale] = bytes(scale)
  return width, height, bytes(pixels)


def label_picture(source, target, text, times=1):
  """Copies a picture at `times` its size with `text` (digits, '#', ':', '-', spaces) printed in its lower left
  corner."""
  width, height = (side * times // 2 * 2 for side in frame_size(probe(source)[1]))
  label_w, label_h, pixels = label_bitmap(text, max(3, width // 240))
  Path(target).parent.mkdir(parents=True, exist_ok=True)
  command = [tool('ffmpeg'), '-y', '-v', 'error', '-i', str(source)]
  command += ['-f', 'rawvideo', '-pix_fmt', 'gray', '-s', f'{label_w}x{label_h}', '-i', 'pipe:0']
  graph = f'[0:v]scale={width}:{height}:flags=lanczos[page];[page][1:v]overlay=0:main_h-overlay_h'
  command += ['-filter_complex', graph, '-frames:v', '1', '-q:v', '3', str(target)]
  result = subprocess.run(command, input=pixels, capture_output=True, check=False)
  if result.returncode or not Path(target).is_file():
    raise MediaError(f'Could not label {Path(source).name}: {result.stderr.decode(errors="replace").strip()}')
  return Path(target)


# Contact sheets of screen pages for models and chat AIs that take a limited number of images. Anthropic scales larger
# images down to about this width, so the tiles stay near the size of a typical screen region.
SHEET_WIDTH = 1568


def sheets(paths, side, output_dir, width=SHEET_WIDTH):
  """Pictures with `side` x `side` pages each, left to right then top to bottom; the last may have blank cells. Every
  cell has the shape of the first picture; one of another shape is fitted into it."""
  output_dir = Path(output_dir)
  output_dir.mkdir(parents=True, exist_ok=True)
  tile = (width - 6 * (side + 1)) // side // 2 * 2
  first_width, first_height = frame_size(probe(paths[0])[1])
  height = round(tile * first_height / first_width / 2) * 2
  fit = (
    f'scale={tile}:{height}:force_original_aspect_ratio=decrease,pad={tile}:{height}:(ow-iw)/2:(oh-ih)/2:white,setsar=1'
  )

  # One run for each sheet, with its pictures as separate inputs: read as one stream, a picture of another size would
  # make FFmpeg set its filters up again and lose the cells filled so far.
  def sheet(number, cells):
    graph = ''.join(f'[{i}:v]{fit}[c{i}];' for i in range(len(cells)))
    graph += ''.join(f'[c{i}]' for i in range(len(cells)))
    graph += f'concat=n={len(cells)}:v=1:a=0,tile={side}x{side}:padding=6:margin=6:color=white'
    command = [tool('ffmpeg'), '-y', '-v', 'error']
    command += [part for path in cells for part in ('-i', str(Path(path).resolve()))]
    target = output_dir / f'sheet-{number:03d}.jpg'
    result = subprocess.run(
      [*command, '-filter_complex', graph, '-frames:v', '1', '-q:v', '3', str(target)],
      capture_output=True,
      text=True,
      encoding='utf-8',
      errors='replace',
      check=False,
    )
    if result.returncode or not target.is_file():
      raise MediaError(f'FFmpeg could not make contact sheets: {result.stderr.strip() or result.returncode}')
    return target

  groups = [paths[start : start + side * side] for start in range(0, len(paths), side * side)]
  with ThreadPoolExecutor() as pool:
    return list(pool.map(sheet, range(1, len(groups) + 1), groups))


def layout_picture(video, second, layout, output):
  """A frame with the screen region outlined in green and the camera picture in red, to check the layout."""
  boxes = [(layout.screen, 'green'), (layout.camera, 'red')]
  drawn = ','.join(
    f'drawbox=x={x}:y={y}:w={w}:h={h}:color={colour}:t=4' for box, colour in boxes if box for x, y, w, h in [box]
  )
  return frame_at(video, second, output, video_filter=drawn or None)


def crop_video(video, output, region_filter):
  """The screen region as its own video, for AutoSlides Extractor, which looks at whole frames."""
  output = Path(output)
  command = [tool('ffmpeg'), '-y', '-hide_banner', '-loglevel', 'error', '-i', str(video), '-map', '0:v:0']
  # FFmpeg's own MPEG-4 encoder at high quality: the installer's LGPL FFmpeg has no x264.
  command += ['-vf', region_filter, '-c:v', 'mpeg4', '-q:v', '2', '-an', str(output)]
  result = subprocess.run(command, capture_output=True, text=True, encoding='utf-8', errors='replace', check=False)
  if result.returncode or not output.is_file():
    raise MediaError(
      f'Could not crop the screen region of {Path(video).name}: {result.stderr.strip() or result.returncode}'
    )
  return output
