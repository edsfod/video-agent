"""What the CLI prints with `--json` and what it keeps in `manifest.json` and `collection.json`: the contract between the
CLI and the programs that read it, the desktop app first (docs/design.md).

The types are checked three ways: mypy checks the functions that build them; the tests check every JSON value the CLI
prints against its type (`check`, switched on in tests/conftest.py); and `scripts/cli_types.py` writes them as
TypeScript for the app (`gui/src/cli-types.d.ts`), which a test keeps up to date. A field the app reads is added here
first. JSON_VERSION goes up when a field is removed or changes meaning, not when one is added; COLLECTION_VERSION when
collection.json changes so that an older CLI would misread it.
"""

import types
import typing
from typing import Any, Literal, NotRequired, TypedDict

JSON_VERSION = 2
COLLECTION_VERSION = 1

Region = list[int]  # x, y, width, height
Pair = list[str]  # wrong, right
CompressionState = Literal['compressed', 'efficient', 'not-smaller'] | None


class Tools(TypedDict):
  """`tools --json`: where each program comes from, None when missing, and the version of this contract."""

  json_version: int
  ffmpeg: str | None
  ffprobe: str | None
  yt_dlp: str | None
  slide_extractor: str | None
  writers: dict[str, str | None]  # by --channel name, the command lines besides agy that can write a summary


class Config(TypedDict):
  """`config --json`."""

  provider: str
  model: str | None
  base_url: str
  key: str | None  # where the key is: 'Credential Manager', an environment variable's name, or None
  settings: str


# manifest.json. Fields added after 0.1.0 are NotRequired: a video processed by an older version lacks them until it
# is processed again.


class Stream(TypedDict):
  index: int | None
  type: str | None
  codec: str | None
  language: str | None


class TranscriptEntry(TypedDict):
  source: str  # 'sidecar:<file>', 'embedded:<language>', 'file:<file>', 'bcut-remote' or 'unavailable'
  segments: int
  error: str | None
  srt: str | None
  clean: NotRequired[str | None]
  corrections: NotRequired[int]


class Picture(TypedDict):
  time_s: float
  path: str  # relative to the video's folder, with /


class PointedFrame(Picture):  # frames taken for pointing words, in manifests written by 1.1.0 and earlier
  text: str


class Layout(TypedDict):
  kind: Literal['screen', 'split', 'inset', 'projected', 'camera']
  size: list[int]
  screen: Region | None
  camera: Region | None
  activity: list[float]
  picture: str | None
  given: bool
  warning: str | None


class Options(TypedDict):
  frame_interval: float
  scene_threshold: float
  max_frames: int | None


class Limits(TypedDict):
  frames: int
  frames_found: int
  pages: int
  pages_found: int
  page_shown_at_least_s: float


class SlideExtraction(TypedDict):
  enabled: bool
  imported: NotRequired[str | None]
  output: str | None
  timeline: str | None
  error: str | None
  slides: list[Picture]


class Manifest(TypedDict):
  schema_version: int
  source_video: str
  updated_utc: str
  duration_s: float
  streams: list[Stream]
  transcript: TranscriptEntry
  representative_frame_run: str
  layout: NotRequired[Layout]
  pointed_frames: NotRequired[list[PointedFrame]]
  options: NotRequired[Options]
  screen_pages: NotRequired[list[Picture]]
  limits: NotRequired[Limits]
  representative_frames: list[Picture]
  slide_extraction: SlideExtraction
  summary_context: str
  summary_generated: bool


class Show(TypedDict):
  """`show`: a video's processing folder, without changing anything."""

  video: str
  duration_s: float
  folder: str
  processed: bool
  manifest: Manifest | None
  summary: str | None
  context: str | None
  transcript: str | None  # the transcript in use: the cleaned one when there are corrections
  transcript_original: str | None
  corrections: list[Pair]
  extra_frames: list[str]
  subtitles: str | None  # where processing would take subtitles from: a file's label, 'embedded', or None
  direct_import: bool  # material made for it is all processing needs, so it takes seconds (yanhekt.py)
  compression: CompressionState
  downloaded: bool  # this program downloaded it, so deleting it removes the file too (removal.py)
  chat_message: int | None  # which message a chat AI's run waits to have answered (1 is the first), or None


class Processed(TypedDict):
  """`process --json`, one line per video that was processed."""

  video: str
  asset: str
  rows: int
  frames: int
  slides: int
  transcript_error: str | None
  slide_error: str | None
  source: str
  reused: NotRequired[bool]  # processed before with the same settings, so used as it was


class Failed(TypedDict):
  """A line for a video that failed, from `process --json` and `compress --json`."""

  video: str
  error: str


class Saved(TypedDict):
  """`download --json` and `collection update --json`, one line per saved file; `new` is false for a file that was
  there already."""

  path: str
  new: bool


class Playlist(TypedDict):
  url: str
  title: str
  count: int
  titles: list[str]  # the first entries' titles; Bilibili's lists give none


class PlaylistFound(TypedDict):
  """`download --json` for a link that stands for a list, downloaded only with --playlist."""

  playlist: Playlist


class Change(TypedDict):
  time: str
  before: str
  after: str


class Fixed(TypedDict):
  """`fix --json`."""

  corrections: list[Pair]
  unmatched: list[str]
  changed_lines: int
  changes: list[Change]


class Checked(TypedDict):
  """`compress --check --json`, one line per video."""

  video: str
  state: CompressionState


class Compressed(TypedDict):
  """`compress --json`, one line per video; `skipped` says why it was left as it was."""

  video: str
  skipped: str | None
  before: int
  after: int
  still: bool | None


class Usage(TypedDict):
  """The model's tokens and calls that wrote a text, when the program ran the model itself (`summarize --staged`)."""

  calls: int
  input: int  # read, not from the cache
  cache_read: int
  output: int  # thinking included
  thinking: int


class Version(TypedDict):
  file: str
  created: str
  source: str
  note: str
  path: str
  pictures: str | None  # the set of pictures it was written with (`pictures --json`), None when not recorded
  id: str  # stays with the text when it is renamed
  based_on: str | None  # the id of the version it was written from
  origin: Literal[
    'fresh', 'revised', 'unknown'
  ]  # written afresh, from another version, or not recorded (before 2026-11-16)
  usage: Usage | None
  data: str | None  # the summary's data the text was written from (summary_data.py), None when it has none


class Versions(TypedDict):
  """`versions --json`: the current text and the others, newest first."""

  current: Version | None
  versions: list[Version]


class PictureNode(TypedDict):
  id: str
  parent: str | None
  created: str
  source: str
  note: str
  members: list[str]  # the pictures in this set, relative to the video's folder
  dropped: list[str]  # the video's other pictures


class Pictures(TypedDict):
  """`pictures --json`: the sets of a video's pictures, the root (every picture) first, and the one in use."""

  current: str
  nodes: list[PictureNode]


# collection.json and `collection ... --json`.


class Source(TypedDict):
  """The list a collection follows."""

  url: str
  folder: str
  auto: bool
  checked: str | None
  new: int


class CollectionData(TypedDict):
  """collection.json. Files written before 1.1.0 have no schema_version."""

  schema_version: NotRequired[int]
  name: str
  videos: list[str]
  terms: list[Pair]
  skipped: dict[str, str]
  source: NotRequired[Source | None]


class Member(TypedDict):
  index: int
  video: str
  name: str
  folder: str
  processed: bool
  summary: str | None
  duration_s: float | None
  speech_share: float | None
  maybe_empty: bool
  skipped: str | None
  compression: CompressionState


class Collection(TypedDict):
  """`collection NAME <action>` and `collection list` (a list of these)."""

  name: str
  folder: str
  terms: list[Pair]
  source: Source | None
  videos: list[Member]


class Deleted(TypedDict):
  """`delete`: one video, what went and what stayed."""

  video: str
  folders: list[str]
  collections: list[str]
  files: list[str]
  video_kept: bool


class Relocated(TypedDict):
  """`relocate`: where a moved video is now, its processing folder there, and the collections that now name it."""

  video: str
  folder: str | None  # None: it had no processing folder
  collections: list[str]


class Inspected(TypedDict):
  """`inspect`: ffprobe's streams as they come."""

  path: str
  duration_s: float
  streams: list[dict[str, Any]]


# What each command prints. A command that prints several lines lists the types a line may have.
# ---- a summary as data (summary_data.py, ADR-0014) and its two outlines --------------------------------------------


class ItemPicture(TypedDict):
  path: str
  caption: str
  time: NotRequired[float | None]  # absent in data written before pictures had times


class Item(TypedDict):
  id: str  # S0 is the unit's head
  parent: str | None
  edge: Literal['支撑', '反驳', '步骤', '展开'] | None
  time: int | None
  labels: list[str]
  text: str
  details: str
  pictures: list[ItemPicture]


class Side(TypedDict):
  unit: NotRequired[str]  # branches off a unit
  between: NotRequired[list[str]]  # between two units
  line: NotRequired[str]  # background for a whole mainline


class Attach(TypedDict):
  line: NotRequired[str]
  side: NotRequired[Side]


class Unit(TypedDict):
  id: str
  start: int
  end: int | float  # the last unit ends where the video does
  title: str
  kind: str
  attach: Attach | None
  items: list[Item]


class Conclusion(TypedDict):
  unit: NotRequired[str]  # the unit whose head it is
  id: NotRequired[str]  # K1…: drawn by the summarizer
  text: NotRequired[str]


class Line(TypedDict):
  id: str
  topic: str
  conclusions: list[Conclusion]


class EdgeSource(TypedDict):
  by: Literal['讲者', '总结者归纳']
  time: NotRequired[int]
  said: NotRequired[str]


Edge = TypedDict(
  'Edge',
  {
    'from': str,
    'to': str,
    'kind': Literal['支撑', '铺垫', '续'],
    'source': EdgeSource | None,
    'contribution': str,
  },
)


class NoticeGroup(TypedDict):
  kind: str  # 点名、签到、小测; 作业和截止时间; ...
  items: list[str]


class SummaryData(TypedDict):
  format: int
  title: str
  video: str
  meta: list[str]
  notices: list[NoticeGroup] | list[str]  # list[str]: data written before the notices were grouped by kind
  abstract: str
  unsure: list[str]
  model: NotRequired[str]  # the model that wrote it (data written before 2026-11-28 lacks it)
  units: list[Unit]
  lines: list[Line]
  edges: list[Edge]
  digest: NotRequired[str]  # of the 总结.md written from it, when kept with a version


class PointRow(TypedDict):
  unit: str
  depth: int
  side: Literal['unit', 'between', 'line'] | None
  conclusion: bool


class PointGroup(TypedDict):
  line: str | None  # None: the units whose attachment does not hold
  topic: str
  rows: list[PointRow]


class ArgumentRow(TypedDict):
  unit: str | None  # None: a conclusion the summarizer drew, in `text`
  text: str
  depth: int
  kind: Literal['支撑', '铺垫'] | None  # the edge to the row above; None for a root
  contribution: str
  source: EdgeSource | None
  repeat: bool  # reached again: expanded where it was first reached


class Placed(TypedDict):
  item: str
  depth: int


class UnitView(TypedDict):
  points: list[Placed]  # the items as the unit opens from the points outline
  argument: list[Placed]  # and from the argument outline
  points_more: list[str]  # the items one level down the points outline shows (展开)
  argument_more: list[str]  # and the argument outline (支撑, 反驳, 步骤)


class About(TypedDict):
  """What a summary says of itself, shown after its abstract."""

  model: str
  unsure: int  # places marked 需确认
  unchecked: int  # pieces read off pictures and marked AI 未核对


class View(TypedDict):
  points: list[PointGroup]
  argument: list[ArgumentRow]
  about: About
  units: dict[str, UnitView]


class Outlines(TypedDict):
  """`outlines --json`: a summary's data and its two outlines."""

  data: SummaryData
  view: View


OUTPUTS: dict[str, Any] = {
  'tools': Tools,
  'config': Config,
  'show': Show,
  'inspect': Inspected,
  'process': Processed | Failed,
  'download': Saved | PlaylistFound,
  'fix': Fixed,
  'compress': Compressed | Checked | Failed,
  'versions': Versions,
  'pictures': Pictures,
  'collection': Collection | list[Collection] | Saved,
  'models': list[str],
  'delete': list[Deleted],
  'relocate': Relocated,
  'outlines': Outlines,
}

CHECK = False  # set by the tests: every printed value is checked against its type


class ContractError(AssertionError):
  pass


def check(value, shape, where='value'):
  """Raises ContractError where `value` does not have the type `shape`. A TypedDict must have its required keys and
  no others."""
  if shape is Any:
    return
  if shape is None or shape is type(None):
    if value is not None:
      raise ContractError(f'{where}: expected null, got {value!r}')
    return
  origin = typing.get_origin(shape)
  if origin in (typing.Union, types.UnionType):
    errors = []
    for option in typing.get_args(shape):
      try:
        check(value, option, where)
        return
      except ContractError as error:
        errors.append(str(error))
    raise ContractError(' / '.join(errors))
  if origin is Literal:
    if value not in typing.get_args(shape):
      raise ContractError(f'{where}: {value!r} is not one of {typing.get_args(shape)}')
    return
  if origin is list:
    if not isinstance(value, list):
      raise ContractError(f'{where}: expected a list, got {value!r}')
    (item,) = typing.get_args(shape)
    for index, entry in enumerate(value):
      check(entry, item, f'{where}[{index}]')
    return
  if origin is dict:
    if not isinstance(value, dict):
      raise ContractError(f'{where}: expected an object, got {value!r}')
    _, item = typing.get_args(shape)
    for key, entry in value.items():
      check(entry, item, f'{where}.{key}')
    return
  if typing.is_typeddict(shape):
    if not isinstance(value, dict):
      raise ContractError(f'{where}: expected {shape.__name__}, got {value!r}')
    fields = typing.get_type_hints(shape)
    missing = shape.__required_keys__ - value.keys()
    extra = value.keys() - fields.keys()
    if missing or extra:
      raise ContractError(f'{where}: {shape.__name__} lacks {sorted(missing)}, has extra {sorted(extra)}')
    for key, entry in value.items():
      check(entry, fields[key], f'{where}.{key}')
    return
  if shape is float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
      raise ContractError(f'{where}: expected a number, got {value!r}')
    return
  if shape is int and isinstance(value, bool) or not isinstance(value, shape):
    raise ContractError(f'{where}: expected {shape.__name__}, got {value!r}')
