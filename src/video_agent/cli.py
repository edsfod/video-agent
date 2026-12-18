"""Command-line interface for local video evidence preparation and optional downloads."""

import argparse
import getpass
import json
import shutil
import sys
import zipfile
from pathlib import Path

from . import (
  collection,
  contract,
  corrections,
  evidence,
  files,
  pictures,
  processor,
  relocation,
  removal,
  settings,
  staged,
  staged_agy,
  staged_api,
  staged_chat,
  staged_cli,
  summary_data,
  transcript,
  versions,
  yanhekt,
)
from . import compress as compression
from .download import DownloadError, clean_url, download_urls
from .evidence import SUMMARY_NAME
from .importer import import_summary
from .media import MediaError, duration, parse_clock, probe, save_frame
from .model_api import EFFORTS, list_models
from .processor import asset_folder, process_video
from .transcript import format_clock as transcript_clock

# Where the window saves downloads in a workspace, and so where a followed list's new videos go by default.
DOWNLOADS = '下载'


def positive_float(value):
  number = float(value)
  if number <= 0:
    raise argparse.ArgumentTypeError('must be greater than zero')
  return number


def positive_int(value):
  number = int(value)
  if number < 1:
    raise argparse.ArgumentTypeError('must be at least 1')
  return number


def threshold_value(value):
  number = float(value)
  if not 0 < number <= 1:
    raise argparse.ArgumentTypeError('must be greater than 0 and at most 1')
  return number


def clock_value(value):
  try:
    return parse_clock(value)
  except ValueError:
    raise argparse.ArgumentTypeError('use seconds, MM:SS or HH:MM:SS') from None


def build_parser():
  parser = argparse.ArgumentParser(
    prog='video-agent',
    description='Prepare local videos for transcription and summarization; downloading is optional.',
  )
  commands = parser.add_subparsers(dest='command', required=True)

  download = commands.add_parser('download', help='optionally download URLs to local video files with yt-dlp')
  download.add_argument('urls', nargs='+', help='URL(s) supported by yt-dlp')
  download.add_argument('-o', '--output', type=Path, default=Path.cwd() / 'video-agent-downloads')
  download.add_argument(
    '--format', dest='format_selector', default='bv*+ba/b', help='yt-dlp format selector (default: bv*+ba/b)'
  )
  download.add_argument('--playlist', action='store_true', help='download playlists; default is one video only')
  download.add_argument(
    '--no-subs', action='store_true', help="don't save the site's subtitle tracks beside the video (saved by default)"
  )
  download.add_argument(
    '--cookies', type=Path, help='Netscape cookies file for yt-dlp; Bilibili shows subtitles only to logged-in users'
  )
  download.add_argument('--yt-dlp', type=Path, help='path to yt-dlp executable')
  download.add_argument('--yt-dlp-config', type=Path, help='explicit yt-dlp config file; other configs are ignored')
  download.add_argument('--json', action='store_true', help='print one JSON object per saved file; progress to stderr')
  download.add_argument(
    '--collection',
    metavar='NAME',
    help='add the saved files, in order, to this collection of --workspace (made if missing); for playlists and series',
  )
  download.add_argument(
    '--workspace',
    type=Path,
    default=Path.cwd() / 'video-agent-output',
    help='the workspace that holds --collection (default: video-agent-output)',
  )
  download.add_argument(
    '--follow',
    action='store_true',
    help='with --playlist and --collection: remember the list, so `collection update` fetches its new videos later',
  )
  download.add_argument('--auto', action='store_true', help='with --follow: let the window check the list on its own')

  tools = commands.add_parser(
    'tools',
    help='the external programs this would use: FFmpeg, ffprobe, yt-dlp, AutoSlides Extractor and the command lines '
    'that can write summaries (null: none)',
  )
  tools.add_argument('--json', action='store_true', help='print them as one JSON object')

  inspect = commands.add_parser('inspect', help='inspect streams and duration without changing the video')
  inspect.add_argument('video', type=Path)

  process = commands.add_parser('process', help='prepare subtitles, representative frames, and Agent-ready context')
  process.add_argument('videos', nargs='+', type=Path)
  process.add_argument('--json', action='store_true', help='print one JSON object per video; progress to stderr')
  process.add_argument('-o', '--output', type=Path, default=Path.cwd() / 'video-agent-output')
  process.add_argument(
    '--frame-interval', type=positive_float, default=60, help='seconds between regular visual samples (default: 60)'
  )
  process.add_argument(
    '--scene-threshold', type=threshold_value, default=0.35, help='scene-change sensitivity from 0 to 1 (default: 0.35)'
  )
  process.add_argument(
    '--max-frames',
    type=positive_int,
    help='at most this many representative frames per video (default: as many as the video has, up to 500)',
  )
  process.add_argument(
    '--screen-region',
    metavar='X,Y,W,H',
    help='the screen part of the frame, in pixels, when the detected layout is wrong (see layout.jpg)',
  )
  process.add_argument(
    '--extract-slides',
    action=argparse.BooleanOptionalAction,
    help='find the screen pages with AutoSlides Extractor (default: when it is installed and the video has a screen '
    "region; otherwise with this program's own rules)",
  )
  process.add_argument(
    '--slide-extractor',
    type=Path,
    help='path to AutoSlidesExtractor.exe; otherwise search PATH and standard install locations',
  )
  process.add_argument(
    '--asr',
    choices=('none', 'bcut'),
    default='none',
    help='transcription provider when no local subtitle exists (default: none)',
  )
  process.add_argument(
    '--allow-remote-asr',
    action='store_true',
    help='allow sending extracted audio to Bilibili BCut; requires --asr bcut',
  )
  process.add_argument(
    '--force',
    action='store_true',
    help='process again a video processed before with the same settings (by default that run is used as it is)',
  )
  process.add_argument(
    '--overwrite-transcript', action='store_true', help='replace an existing transcript with newly selected source data'
  )
  process.add_argument(
    '--slides',
    type=Path,
    metavar='FOLDER',
    help="take the slide images in FOLDER (with AutoSlides' timeline.json, or placed by matching the screen pages)",
  )
  process.add_argument(
    '--yanhekt',
    action=argparse.BooleanOptionalAction,
    default=True,
    help='a Yanhekt screen recording AutoSlides downloaded (screen_<name> beside slides_<name>/) takes those slides '
    'and is not read through (an optional feature, on unless turned off)',
  )
  process.add_argument(
    '--subtitles',
    type=Path,
    metavar='FILE',
    help='use this SRT or WebVTT file as the transcript, whatever its name; replaces an existing transcript',
  )
  shrink = commands.add_parser(
    'compress',
    help='re-encode videos in place with AV1 at the source resolution to save space; replaces each file only after '
    'checking the new one (a mostly still picture goes to 10 frames a second; AV1, HEVC and VP9 are left alone)',
  )
  shrink.add_argument('videos', nargs='+', type=Path)
  shrink.add_argument('--json', action='store_true', help='print one JSON object per video; progress to stderr')
  shrink.add_argument(
    '--check',
    action='store_true',
    help="only tell each video's state without compressing: compressed, efficient (already AV1, HEVC or VP9), "
    'not-smaller (tried before) or null (worth compressing)',
  )
  frame = commands.add_parser('frame', help="save frames at chosen times into the video's processing workspace")
  frame.add_argument('video', type=Path)
  frame.add_argument('times', nargs='+', type=clock_value, help='seconds, MM:SS or HH:MM:SS')
  frame.add_argument(
    '-o',
    '--output',
    type=Path,
    default=Path.cwd() / 'video-agent-output',
    help='the workspace passed to process (default: video-agent-output)',
  )

  summarize = commands.add_parser(
    'summarize',
    help='write 总结.md in stages through agy or a model API (units written at once, each in a conversation of its '
    'own, or the whole in one conversation; checked and fixed by the program), or save a text written elsewhere',
  )
  summarize.add_argument('video', type=Path, help='the video')
  summarize.add_argument(
    '-o',
    '--output',
    type=Path,
    default=Path.cwd() / 'video-agent-output',
    help='the workspace passed to process (default: video-agent-output)',
  )
  summarize.add_argument('--provider', choices=tuple(settings.PROVIDERS), help='default: the one set with config')
  summarize.add_argument(
    '--model',
    help=f'through agy, default {staged_agy.MODEL}; through the API, the one set with config; through another command '
    'line, its own default',
  )
  # Every summary is written in stages now; the flag that once chose it is still taken.
  summarize.add_argument('--staged', action='store_true', help=argparse.SUPPRESS)
  summarize.add_argument(
    '--channel',
    choices=('agy', 'api', *staged_cli.CHANNELS),
    default='agy',
    help='the agy command line (Antigravity, the default), the model API set with config (--provider, --model, '
    '--base-url and --effort apply) or another command line, with its own login; goes on with an unfinished run of the '
    'video begun the same way and channel',
  )
  summarize.add_argument(
    '--fix-model',
    help=f"the model of the units' fix turns (default: {staged_agy.FIX_MODEL} through agy, the same model through "
    'the other channels)',
  )
  summarize.add_argument('--restart', action='store_true', help='start afresh instead of going on')
  summarize.add_argument(
    '--one-conversation',
    action='store_true',
    help='write the whole summary in one conversation, checked and fixed the same way (short videos)',
  )
  summarize.add_argument('--base-url', help='API base URL, such as http://127.0.0.1:11434/v1 for Ollama')
  summarize.add_argument(
    '--effort',
    metavar='LEVEL',
    help='how hard the model thinks. api: low, medium or high (reasoning_effort for OpenAI-compatible APIs, a thinking '
    "budget for Anthropic's); claude, codex, pi, grok, hermes: that program's own levels; not sent when not given",
  )
  summarize.add_argument(
    '--make-current',
    '--overwrite',
    dest='overwrite',
    action='store_true',
    help='make the new text the current one; the one it replaces is kept as a version (without this, a new text is '
    'kept as a version beside an existing one; see the versions command)',
  )
  summarize.add_argument(
    '--import',
    dest='import_from',
    metavar='FILE',
    help='save a summary written elsewhere (a file, or - for stdin) instead of writing one',
  )
  summarize.add_argument(
    '--chat',
    action='store_true',
    help='with --import: the reply of the chat AI to the message pack gave; checked, and either saved or answered '
    'with the next message (pack gives it)',
  )
  summarize.add_argument('--note', default='', help='with --import: a note kept with this version, such as the model')
  summarize.add_argument('--source', default='', help='with --import: what wrote it, such as 网页 AI (default: 导入)')

  history = commands.add_parser(
    'versions',
    help='the versions of a summary: list, make current, note, delete',
  )
  history.add_argument('video', type=Path, help='the video')
  history.add_argument(
    '-o',
    '--output',
    type=Path,
    default=Path.cwd() / 'video-agent-output',
    help='the workspace passed to process (default: video-agent-output)',
  )
  history.add_argument('--use', metavar='FILE', help='make this version current; the current text becomes a version')
  history.add_argument('--delete', metavar='FILE', help='delete this version (never the current text)')
  history.add_argument('--note', nargs=2, metavar=('FILE', 'TEXT'), help="set a version's note (FILE may be 总结.md)")
  history.add_argument('--json', action='store_true', help='print the versions as JSON')

  sets = commands.add_parser(
    'pictures',
    help="the sets of a video's pictures a summary is given: list them, choose one, drop or restore pictures",
  )
  sets.add_argument('video', type=Path)
  sets.add_argument(
    '-o',
    '--output',
    type=Path,
    default=Path.cwd() / 'video-agent-output',
    help='the workspace passed to process (default: video-agent-output)',
  )
  sets.add_argument('--use', metavar='SET', help='give later summaries this set (0 is every picture)')
  sets.add_argument('--drop', nargs='+', default=[], metavar='PATH', help='a new set without these pictures')
  sets.add_argument('--restore', nargs='+', default=[], metavar='PATH', help='a new set with these pictures again')
  sets.add_argument('--from', dest='base', metavar='SET', help='with --drop or --restore: start from this set')
  sets.add_argument('--json', action='store_true', help='print the sets as JSON')

  packing = commands.add_parser(
    'pack',
    help='the message for a chat AI that writes the summary in one conversation: print it, or with its pictures '
    '(--zip, --folder); the first time the whole task, after an imported reply (summarize --import --chat) what the '
    'checks found, to send back to the same conversation',
  )
  packing.add_argument('video', type=Path, help='the video')
  packing.add_argument(
    '-o',
    '--output',
    type=Path,
    default=Path.cwd() / 'video-agent-output',
    help='the workspace passed to process (default: video-agent-output)',
  )
  packing.add_argument('--zip', type=Path, help='write 提示词.md and the pictures into this zip file')
  packing.add_argument(
    '--folder',
    type=Path,
    metavar='PARENT',
    help='write 提示词.md and the pictures into a new folder in PARENT, for chat AIs that take no zip',
  )
  packing.add_argument(
    '--max-files',
    type=positive_int,
    help='with --folder: files in all, the prompt included; the sheets go first, then single pictures while there is '
    'room (default: all)',
  )
  packing.add_argument(
    '--new-chat',
    action='store_true',
    help='for a conversation that has seen nothing: the messages and replies so far, then the message',
  )
  packing.add_argument(
    '--restart', action='store_true', help='start afresh instead of going on with the unfinished run of messages'
  )

  models = commands.add_parser(
    'models', help="list the summarize provider's models from its model list (costs no tokens)"
  )
  models.add_argument('--provider', choices=tuple(settings.PROVIDERS), help='default: the one set with config')
  models.add_argument('--base-url', help='default: the one set with config')
  models.add_argument('--json', action='store_true', help='print a JSON list')
  config = commands.add_parser('config', help='show or change the summarize provider, model, base URL and API key')
  config.add_argument('--provider', choices=tuple(settings.PROVIDERS), help='choose the provider to use and edit')
  config.add_argument('--model')
  config.add_argument('--base-url')
  keys = config.add_mutually_exclusive_group()
  keys.add_argument('--set-key', action='store_true', help='read an API key and save it in Windows Credential Manager')
  keys.add_argument('--delete-key', action='store_true', help='remove the saved API key')
  config.add_argument('--json', action='store_true', help='print the resulting settings as JSON')

  grouping = commands.add_parser('collection', help='group related videos (a course, a series, a playlist)')
  actions = grouping.add_subparsers(dest='action', required=True)

  def workspace_option(parser):
    parser.add_argument(
      '-o',
      '--output',
      type=Path,
      default=Path.cwd() / 'video-agent-output',
      help='the workspace passed to process (default: video-agent-output)',
    )

  for action, text in (
    ('create', 'make a collection, optionally with videos'),
    ('add', 'add videos, at the end or at --at'),
    ('remove', 'take videos out (their folders and summaries stay)'),
    ('show', 'each video with its state: processed, summarized, length, share of speech, maybe empty, skipped'),
    ('delete', "remove the collection's own folder (the videos' folders and summaries stay)"),
    ('skip', 'mark a video as skipped, with --reason (an empty reason takes it back)'),
    ('terms', "shared corrections, applied to every video's cleaned transcript"),
    ('list', 'the collections in the workspace'),
    ('follow', 'remember the list the videos come from (a series, a season, a playlist), or turn --auto on or off'),
    ('unfollow', 'forget the list; the videos stay'),
    ('update', "download the followed list's new videos and add them at the end"),
  ):
    sub = actions.add_parser(action, help=text)
    if action != 'list':
      sub.add_argument('name')
    if action in ('create', 'add', 'remove'):
      sub.add_argument('videos', type=Path, nargs='*' if action == 'create' else '+')
    if action == 'add':
      sub.add_argument('--at', type=positive_int, metavar='N', help='insert before the Nth video (1 = first)')
    if action == 'skip':
      sub.add_argument('video', type=Path)
      sub.add_argument('--reason', default='skipped', help='why; empty to take it back')
    if action == 'terms':
      sub.add_argument('--replace', nargs=2, action='append', default=[], metavar=('WRONG', 'RIGHT'))
      sub.add_argument('--remove', action='append', default=[], metavar='WRONG')
    if action == 'follow':
      sub.add_argument('url', nargs='?', help='the list; leave out to change --auto only')
      sub.add_argument('--folder', type=Path, help='where new videos are saved (default: <workspace>/下载)')
      sub.add_argument(
        '--auto',
        action=argparse.BooleanOptionalAction,
        help='whether the window checks the list on its own while it runs',
      )
    if action == 'update':
      sub.add_argument('--cookies', type=Path, help='Netscape cookies file for yt-dlp (Bilibili subtitles)')
      sub.add_argument('--no-subs', action='store_true', help="don't save the site's subtitle tracks")
      sub.add_argument('--yt-dlp', type=Path, help='path to yt-dlp executable')
      sub.add_argument('--yt-dlp-config', type=Path, help='explicit yt-dlp config file; other configs are ignored')
      sub.add_argument('--json', action='store_true', help='one JSON object per saved file, then the collection')
    workspace_option(sub)

  fixing = commands.add_parser(
    'fix',
    help='correct recurring mishearings: the original transcript stays, transcript.clean.* is used from then on',
  )
  fixing.add_argument('video', type=Path)
  fixing.add_argument(
    '-o',
    '--output',
    type=Path,
    default=Path.cwd() / 'video-agent-output',
    help='the workspace passed to process (default: video-agent-output)',
  )
  fixing.add_argument(
    '--replace',
    nargs=2,
    action='append',
    default=[],
    metavar=('WRONG', 'RIGHT'),
    help='replace WRONG with RIGHT throughout the transcript; a Latin word matches as a whole word only, Chinese as '
    'written, inside longer words too, so give only forms that are wrong wherever they occur',
  )
  fixing.add_argument('--remove', action='append', default=[], metavar='WRONG', help='take a correction back')
  fixing.add_argument('--reset', action='store_true', help='remove every correction and the cleaned transcript')
  fixing.add_argument('--json', action='store_true', help='print the corrections and the changed lines as JSON')

  show = commands.add_parser('show', help="print JSON about a video's processing folder without changing anything")
  show.add_argument('video', type=Path)
  show.add_argument(
    '-o',
    '--output',
    type=Path,
    default=Path.cwd() / 'video-agent-output',
    help='the workspace passed to process (default: video-agent-output)',
  )

  outlining = commands.add_parser(
    'outlines', help="print a summary's data and its two outlines (the points and the argument) as JSON"
  )
  outlining.add_argument('data', type=Path, help='the data beside a summary (总结.json; versions --json gives it)')
  outlining.add_argument('--json', action='store_true', help='print JSON (the only output)')

  removing = commands.add_parser(
    'delete',
    help='delete videos from the workspace: their folders (transcript, pictures, every summary) and their place in '
    'collections; the video file too, with its subtitle files, only when this program downloaded it',
  )
  removing.add_argument('videos', type=Path, nargs='+', metavar='VIDEO')
  removing.add_argument(
    '-o',
    '--output',
    type=Path,
    default=Path.cwd() / 'video-agent-output',
    help='the workspace passed to process (default: video-agent-output)',
  )
  removing.add_argument('--json', action='store_true', help='print what went and what stayed as JSON')

  moving = commands.add_parser(
    'relocate',
    help='follow a video moved to another folder: find it by name in the folders under its old one (or take --to), '
    'rename its processing folder for the new path and write the new path in its files and collections',
  )
  moving.add_argument('video', type=Path, metavar='VIDEO', help='where the video was')
  moving.add_argument(
    '--to', type=Path, help='where it is now (default: the one file of its name under its old folder)'
  )
  moving.add_argument(
    '-o',
    '--output',
    type=Path,
    default=Path.cwd() / 'video-agent-output',
    help='the workspace passed to process (default: video-agent-output)',
  )
  moving.add_argument('--json', action='store_true', help='print where it is now as JSON')

  # What runs each command.
  handlers = {
    download: _download,
    tools: _tools_command,
    inspect: _inspect,
    process: _process,
    shrink: _compress,
    frame: _frame,
    summarize: _summarize,
    history: _versions_command,
    sets: _pictures,
    packing: _pack,
    models: _models,
    config: _config,
    grouping: _collection,
    fixing: _fix,
    show: _show,
    outlining: _outlines,
    removing: _delete,
    moving: _relocate,
  }
  for command, handler in handlers.items():
    command.set_defaults(handler=handler)
  return parser


def _config(args) -> int:
  data = settings.load()
  name = args.provider or data['provider']
  entry = data['providers'].setdefault(name, {})
  changed = bool(args.provider and args.provider != data['provider'])
  data['provider'] = name
  for field in ('model', 'base_url'):
    value = getattr(args, field)
    if value:
      entry[field] = value.rstrip('/') if field == 'base_url' else value
      changed = True
  if changed:
    settings.save(data)
  if args.set_key:
    key = getpass.getpass(f'API key for {name}: ') if sys.stdin.isatty() else sys.stdin.readline().strip()
    if not key:
      print('No key entered; nothing saved')
      return 1
    settings.set_key(name, key)
  if args.delete_key:
    print('Key deleted' if settings.delete_key(name) else 'No saved key')
  defaults = settings.PROVIDERS[name]
  shown: contract.Config = {
    'provider': name,
    'model': entry.get('model') or defaults['model'],
    'base_url': entry.get('base_url') or defaults['base_url'] or '',
    'key': settings.key_source(name),
    'settings': str(settings.settings_path()),
  }
  if args.json:
    _emit(shown, contract.Config)
    return 0
  print(f'provider: {name}')
  print(f'model:    {shown["model"] or "(not set; pass --model)"}')
  print(f'base URL: {shown["base_url"]}')
  print(f'API key:  {shown["key"] or "none"}')
  print(f'settings: {shown["settings"]}')
  return 0


def _progress(args):
  """Status lines go to stdout normally, and to stderr when --json keeps stdout for results."""
  if getattr(args, 'json', False):
    return lambda message: print(message, file=sys.stderr, flush=True)
  return print


def _emit(value, shape, indent=None):
  """Prints a JSON result, of the type `shape` in contract.py; the tests check that it is."""
  if contract.CHECK:
    contract.check(value, shape)
  print(json.dumps(value, ensure_ascii=False, indent=indent), flush=True)


def _delete(args) -> int:
  done = [removal.delete(args.output, video) for video in args.videos]
  if args.json:
    _emit(done, list[contract.Deleted])
    return 0
  for entry in done:
    kept = '，视频文件留着（不是本程序下载的）' if entry['video_kept'] else f'，删了 {len(entry["files"])} 个文件'
    print(f'{entry["video"]}：删了 {len(entry["folders"])} 个处理文件夹{kept}')
  return 0


def _relocate(args) -> int:
  done = relocation.relocate(args.output, args.video, args.to)
  if args.json:
    _emit(done, contract.Relocated)
  else:
    print(f'{args.video} -> {done["video"]}' + (f'（处理文件夹：{done["folder"]}）' if done['folder'] else ''))
  return 0


def _outlines(args) -> int:
  data = json.loads(Path(args.data).read_text(encoding='utf-8'))
  _emit({'data': data, 'view': summary_data.view(data)}, contract.Outlines)
  return 0


def _show(args) -> int:
  video, info = probe(args.video)
  asset = asset_folder(args.output, video)
  manifest = asset / 'manifest.json'

  def existing(name):
    path = asset / name
    return str(path) if path.is_file() else None

  shown: contract.Show = {
    'video': str(video),
    'duration_s': duration(info),
    'folder': str(asset),
    'processed': manifest.is_file(),
    'manifest': json.loads(manifest.read_text(encoding='utf-8')) if manifest.is_file() else None,
    'summary': existing('总结.md'),
    'context': existing('summary-context.md'),
    'transcript': str(corrections.in_use(asset)) if corrections.in_use(asset) else None,
    'transcript_original': existing('transcript.txt'),
    'corrections': [list(pair) for pair in corrections.load(asset)],
    'extra_frames': sorted(str(path) for path in (asset / 'frames' / 'extra').glob('frame-*.jpg')),
    # Where processing would take subtitles from without asking, so the window can ask about BCut first.
    'subtitles': _subtitles_here(video, info),
    'direct_import': bool((ready := yanhekt.prepared(video)) and ready.direct),
    'compression': _compression(video, info),
    'downloaded': removal.downloaded(args.output, video),
    'chat_message': _chat_message(asset),
  }
  _emit(shown, contract.Show)
  return 0


def _chat_message(asset):
  run = staged.open_run(asset, 'one', staged_chat.KIND)
  if not run or not staged_chat.waiting(run):
    return None
  return len(staged_chat.history(run)) + 1


def _compression(video, info):
  """The state `compress --check` gives; 'not-smaller' only the cache knows."""
  found, cached = compression.known(video)
  if found and cached == 'not-smaller':
    return cached
  value = compression.state(info)
  if not found or cached != value:
    compression.remember(video, value)
  return value


def _subtitles_here(video, info):
  found = transcript.sidecar(video)
  if found:
    return found[1]
  if any(stream.get('codec_type') == 'subtitle' for stream in info.get('streams') or []):
    return 'embedded'
  return None


def _collection(args):
  workspace, action = args.output, args.action
  if action == 'list':
    _emit([collection.status(workspace, name) for name in collection.names(workspace)], list[contract.Collection])
    return 0
  if action == 'create':
    collection.create(workspace, args.name, args.videos)
  elif action == 'add':
    collection.add(workspace, args.name, args.videos, at=args.at - 1 if args.at else None)
  elif action == 'remove':
    collection.remove(workspace, args.name, args.videos)
  elif action == 'delete':
    collection.delete(workspace, args.name)
    print(f'deleted collection {args.name}')
    return 0
  elif action == 'skip':
    collection.skip(workspace, args.name, args.video, args.reason)
  elif action == 'terms':
    collection.set_terms(workspace, args.name, args.replace, args.remove)
  elif action == 'follow':
    if args.url:
      args.url = clean_url(args.url)
      where = args.folder or Path(workspace) / DOWNLOADS
      collection.follow(workspace, args.name, args.url, where, auto=bool(args.auto))
    elif args.auto is not None:
      collection.set_auto(workspace, args.name, args.auto)
    else:
      print('collection follow: give the list URL, or --auto / --no-auto')
      return 2
  elif action == 'unfollow':
    collection.unfollow(workspace, args.name)
  elif action == 'update':
    return _update(args)
  _emit(collection.status(workspace, args.name), contract.Collection)
  return 0


def _tools() -> contract.Tools:
  """Where each external program would come from; the window shows which optional ones are missing. With them, the
  version of the JSON the CLI prints, so the window can tell a CLI it does not fit."""
  from . import download, media, slide_extractor

  def first(find):
    try:
      return find()
    except (download.DownloadError, slide_extractor.SlideExtractorError, media.MediaError):
      return None

  yt_dlp = first(download.executable)
  extractor = first(slide_extractor.find_extractor)
  return {
    'json_version': contract.JSON_VERSION,
    'ffmpeg': first(lambda: media.tool('ffmpeg')),
    'ffprobe': first(lambda: media.tool('ffprobe')),
    'yt_dlp': ' '.join(yt_dlp) if yt_dlp else None,
    'slide_extractor': str(extractor) if extractor else None,
    'writers': staged_cli.found(),
  }


def _written(path, args):
  """Prints where a new text went; one kept beside an existing text says how to make it current."""
  print(path)
  if Path(path).name != SUMMARY_NAME:
    print(
      f'kept as a version beside the current text; make it current with: '
      f'video-agent versions "{args.video}" -o "{args.output}" --use "{Path(path).name}"',
      file=sys.stderr,
    )


def _versions(args):
  video, _ = probe(args.video)
  target = asset_folder(args.output, video) / SUMMARY_NAME
  with files.video_lock(target.parent, 'change versions'):
    if args.note:
      versions.set_note(target, *args.note)
    if args.use:
      versions.use(target, args.use)
    if args.delete:
      versions.delete(target, args.delete)
  found = versions.listing(target)
  if args.json:
    _emit(found, contract.Versions)
    return 0
  rows = ([found['current']] if found['current'] else []) + found['versions']
  files_by_id = {row['id']: row['file'] for row in rows}
  for row in rows:
    mark = '*' if row is found['current'] else ' '
    origin = {
      'fresh': '从头写',
      'revised': f'改自 {files_by_id.get(row["based_on"] or "", "一个已删除的版本")}',
      'unknown': '',
    }[row['origin']]
    print(f'{mark} {row["created"]}  {row["file"]}  {row["source"]}  {row["note"]}  {origin}'.rstrip())
  if not rows:
    print(f'{target.name} has no versions yet')
  return 0


def _pictures(args):
  video, _ = probe(args.video)
  asset = asset_folder(args.output, video)
  if not (asset / 'manifest.json').is_file():
    raise ValueError(f'{video.name} has not been processed in {args.output}; run process with the same --output first')
  with files.video_lock(asset, 'change the pictures'):
    if args.use:
      pictures.use(asset, args.use)
    if args.drop or args.restore:
      if args.base:
        pictures.use(asset, args.base)
      pictures.branch(asset, args.drop, args.restore, source='手动')
    if args.use or args.drop or args.restore:
      processor.write_context(asset)
  found = pictures.listing(asset)
  if args.json:
    _emit(found, contract.Pictures)
    return 0
  for node in found['nodes']:
    mark = '*' if node['id'] == found['current'] else ' '
    said = ' '.join(item for item in (node['source'], node['note']) if item)
    print(
      f'{mark} {node["id"]}  {node["created"][:16]}  {said}  {len(node["members"])} 张，不用 {len(node["dropped"])} 张'
    )
  return 0


def _files_in(folder):
  """The files already in a download folder, so a result can say whether this run saved it or found it there."""
  folder = Path(folder).expanduser()
  return {path.resolve() for path in folder.iterdir()} if folder.is_dir() else set()


def _update(args):
  workspace, name = args.output, args.name
  source = collection.load(workspace, name).get('source')
  if not source:
    print(f'collection {name} follows no list; set one with: video-agent collection follow {name} <URL>')
    return 1
  before = _files_in(source['folder'])
  try:
    paths, failures = download_urls(
      [source['url']],
      source['folder'],
      playlist=True,
      subtitles=not args.no_subs,
      executable_path=args.yt_dlp,
      config_path=args.yt_dlp_config,
      cookies_path=args.cookies,
      status=_progress(args),
      archive_path=collection.archive(workspace, name),
    )
  except DownloadError as error:
    print(f'collection update: ERROR: {error}')
    return 1
  for path in paths:
    if args.json:
      _emit({'path': str(path), 'new': path not in before}, contract.Saved)
  data = collection.checked(workspace, name, paths)
  print(f'{data["source"]["new"]} new videos in collection {name}', file=sys.stderr)
  if args.json:
    _emit(collection.status(workspace, name), contract.Collection)
  # yt-dlp reports a failure for one entry of a list as a failure of the whole run; what it saved is kept.
  return 1 if failures and not paths else 0


def _fix(args) -> int:
  video, _ = probe(args.video)
  asset = asset_folder(args.output, video)
  manifest_path = asset / 'manifest.json'
  if corrections.original_rows(asset) is None or not manifest_path.is_file():
    print(f'{video.name} has no transcript in {args.output}; run process with the same --output first')
    return 1
  with files.video_lock(asset, 'fix'):
    removed = set(args.remove)
    pairs = [] if args.reset else [pair for pair in corrections.load(asset) if pair[0] not in removed]
    for wrong, right in args.replace:
      pairs = [pair for pair in pairs if pair[0] != wrong] + [(wrong, right)]
    corrections.save(asset, pairs)
    changes = processor.refresh_transcript(asset)
  text = ' '.join(row[2] for row in corrections.original_rows(asset))
  unmatched = [wrong for wrong, _ in args.replace if not corrections._pattern(wrong).search(text)]
  if args.json:
    fixed: contract.Fixed = {
      'corrections': [list(pair) for pair in pairs],
      'unmatched': unmatched,
      'changed_lines': len(changes),
      'changes': [
        {'time': transcript_clock(start), 'before': before, 'after': after} for start, before, after in changes
      ],
    }
    _emit(fixed, contract.Fixed)
    return 0
  for start, before, after in changes[:40]:
    print(f'[{transcript_clock(start)}] {before}\n           {after}')
  if len(changes) > 40:
    print(f'... and {len(changes) - 40} more changed lines')
  for wrong in unmatched:
    print(f'not found in the transcript: {wrong}')
  print(
    f'{len(pairs)} corrections, {len(changes)} changed lines' + (', cleaned transcript removed' if not pairs else '')
  )
  return 0


def _download(args):
  args.urls = [clean_url(url) for url in args.urls]
  following = args.follow and args.collection and args.playlist and len(args.urls) == 1
  if args.follow and not following:
    print('download: --follow needs --playlist, --collection and exactly one URL')
    return 2
  if following:
    # Made first, so the download archive has its folder and records this first download.
    if not (collection.folder(args.workspace, args.collection) / collection.DATA).is_file():
      collection.create(args.workspace, args.collection)
    collection.follow(args.workspace, args.collection, args.urls[0], args.output, auto=args.auto)
  before = _files_in(args.output)
  try:
    paths, failures = download_urls(
      args.urls,
      args.output,
      format_selector=args.format_selector,
      playlist=args.playlist,
      subtitles=not args.no_subs,
      executable_path=args.yt_dlp,
      config_path=args.yt_dlp_config,
      cookies_path=args.cookies,
      status=_progress(args),
      found_list=(lambda found: _emit({'playlist': found}, contract.PlaylistFound)) if args.json else None,
      archive_path=collection.archive(args.workspace, args.collection) if following else None,
    )
  except DownloadError as error:
    print(f'download: ERROR: {error}')
    return 1
  for path in paths:
    if args.json:
      # A video yt-dlp found already saved is listed too; `new` tells the window not to process it again.
      _emit({'path': str(path), 'new': path not in before}, contract.Saved)
    else:
      print(f'Next: process this local file separately: {path}')
  if following:
    collection.checked(args.workspace, args.collection, paths)
    print(f'added {len(paths)} videos to collection {args.collection}, which follows the list', file=sys.stderr)
  elif args.collection and paths:
    if not (collection.folder(args.workspace, args.collection) / collection.DATA).is_file():
      collection.create(args.workspace, args.collection)
    collection.add(args.workspace, args.collection, paths)
    print(f'added {len(paths)} videos to collection {args.collection}', file=sys.stderr)
  return 1 if failures else 0


def _tools_command(args):
  found = _tools()
  if args.json:
    _emit(found, contract.Tools)
  else:
    for name, where in (found | found['writers']).items():
      if name in ('json_version', 'writers'):
        continue
      print(f'{name}: {where or "not found"}')
  return 0


def _inspect(args):
  video, info = probe(args.video)
  _emit(
    {'path': str(video), 'duration_s': duration(info), 'streams': info.get('streams', [])},
    contract.Inspected,
    indent=2,
  )
  return 0


def _compress(args):
  failures = 0
  for video in args.videos:
    try:
      if args.check:
        result = {'video': str(video), 'state': compression.check(video)}
        if not args.json:
          print(f'{video}: {result["state"] or "worth compressing"}')
      else:
        result = compression.compress(video, status=_progress(args))
    except (OSError, MediaError, compression.CompressError) as error:
      result, failures = {'video': str(video), 'error': str(error)}, failures + 1
      if not args.json:
        print(f'{video}: ERROR: {error}')
    if args.json:
      _emit(result, contract.Compressed | contract.Checked | contract.Failed)
  return 1 if failures else 0


def _versions_command(args):
  try:
    return _versions(args)
  except versions.VersionError as error:
    print(f'versions: {error}')
    return 1


def _chat_run(args, restart=False):
  """The run of messages to a chat AI (staged_chat.py), one conversation, gone on with until it is saved."""
  channel = staged_chat.Channel(getattr(args, 'source', '') or staged_chat.NAME)
  status = lambda message: print(message, file=sys.stderr, flush=True)
  return staged.Run(args.video, args.output, one=True, restart=restart, status=status, channel=channel)


def _chat_reply(args, text):
  """summarize --import --chat: the reply goes to the message the run waits for; the run goes on to the next message
  or the saved summary."""
  video, workspace = Path(args.video).resolve(), Path(args.output).resolve()
  asset = evidence.processed(video, workspace)[2]
  found = staged.open_run(asset, 'one', staged_chat.KIND)
  if not found or not staged_chat.waiting(found):
    raise ValueError('no message is waiting for a reply; get one with pack first')
  run = _chat_run(args)
  key = staged_chat.answer(run.dir, text)
  print(f'收到 {key} 的回答', file=sys.stderr)
  try:
    path = run.go(overwrite=args.overwrite)
  except staged_chat.Waiting:
    print('检查查出要改的地方，下一条消息发回同一个对话', file=sys.stderr)
    print(f'pack the next message with: video-agent pack "{args.video}" -o "{args.output}"', file=sys.stderr)
    return 0
  _written(path, args)
  return 0


def _import(args):
  """summarize --import: a text written elsewhere, saved as a summary, or with --chat a chat AI's reply."""
  # Bytes, not text: the GUI sends UTF-8, whatever code page a frozen build would decode stdin with.
  source = sys.stdin.buffer.read() if args.import_from == '-' else Path(args.import_from).read_bytes()
  text = source.decode('utf-8-sig')
  if args.chat:
    return _chat_reply(args, text)
  target, pairs = import_summary(
    args.video,
    args.output,
    text,
    overwrite=args.overwrite,
    source=args.source,
    note=args.note,
    status=lambda message: print(message, file=sys.stderr),
  )
  if pairs:
    listed = '、'.join(f'{wrong}→{right}' for wrong, right in pairs)
    print(f'applied {len(pairs)} transcript corrections from the summary: {listed}', file=sys.stderr)
  _written(target, args)
  return 0


def _summarize(args):
  if args.import_from:
    return _import(args)
  return _staged(args)


def _staged(args):
  channel = staged_agy
  if args.channel == 'api':
    if args.effort and args.effort not in EFFORTS:
      raise ValueError(f'--effort for the model API is one of {", ".join(EFFORTS)}')
    chosen = settings.resolve(args.provider, args.model, args.base_url) | {'effort': args.effort}
    channel = staged_api.Channel(chosen, settings.get_key(chosen['provider']))
  elif args.channel in staged_cli.CHANNELS:
    channel = staged_cli.CHANNELS[args.channel](args.model, args.effort)
  path = staged.summarize(
    args.video,
    args.output,
    channel=channel,
    model=None if args.channel == 'api' else args.model,
    fix_model=args.fix_model,
    restart=args.restart,
    one=args.one_conversation,
    overwrite=args.overwrite,
    status=lambda message: print(message, file=sys.stderr, flush=True),
  )
  _written(path, args)
  return 0


def _pack(args):
  run = _chat_run(args, restart=args.restart)
  if staged_chat.waiting(run.dir) is None:
    try:
      path = run.go()
    except staged_chat.Waiting:
      pass
    else:  # every reply was there already
      _written(path, args)
      return 0
  past = len(staged_chat.history(run.dir))
  if past:
    print(
      f'第 {past + 1} 条消息：发回同一个对话' + ('（新对话，带上前面的消息）' if args.new_chat else ''), file=sys.stderr
    )
  text, pictures = staged_chat.for_chat(
    staged_chat.message(run.dir, new_chat=args.new_chat),
    run.asset,
    args.max_files if args.folder else None,
    attach=bool(args.folder or args.zip),
    earlier=bool(past and not args.new_chat),
  )
  if args.folder:
    target, number = Path(args.folder) / f'{run.video.stem}-第{past + 1}条消息', 1
    while target.exists():
      number += 1
      target = Path(args.folder) / f'{run.video.stem}-第{past + 1}条消息-{number}'
    target.mkdir(parents=True)
    files.write_text(target / staged_chat.PROMPT_NAME, text)
    for name, path in pictures:
      shutil.copyfile(path, target / name)
    print(f'{target} ({len(pictures)} pictures)')
  elif args.zip:
    Path(args.zip).parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(args.zip, 'w', zipfile.ZIP_DEFLATED) as archive:
      archive.writestr(staged_chat.PROMPT_NAME, text)
      for name, path in pictures:
        archive.write(path, name)
    print(f'{args.zip} ({len(pictures)} pictures)')
  else:
    sys.stdout.write(text)
  return 0


def _models(args):
  where = settings.endpoint(args.provider, args.base_url)
  found = list_models(where, settings.get_key(where['provider']))
  if args.json:
    _emit(found, list[str])
  else:
    print('\n'.join(found))
  return 0


def _frame(args):
  video, info = probe(args.video)
  length = duration(info)
  asset = asset_folder(args.output, video)
  failures = 0
  for second in args.times:
    try:
      print(save_frame(video, asset, second, length))
    except MediaError as error:
      print(f'{second:g}s: ERROR: {error}')
      failures += 1
  return 1 if failures else 0


def _process(args):
  if args.allow_remote_asr and args.asr != 'bcut':
    raise ValueError('--allow-remote-asr requires --asr bcut')
  if (args.subtitles or args.slides) and len(args.videos) != 1:
    raise ValueError('--subtitles and --slides belong to one video; give one video with them')
  failures = 0
  say = _progress(args)
  for video in args.videos:
    try:
      result = process_video(
        video,
        args.output,
        interval=args.frame_interval,
        scene_threshold=args.scene_threshold,
        max_frames=args.max_frames,
        screen_region=args.screen_region,
        extract_slides=args.extract_slides,
        slide_extractor_path=args.slide_extractor,
        asr=args.asr,
        allow_remote_asr=args.allow_remote_asr,
        overwrite=args.overwrite_transcript,
        subtitles=args.subtitles,
        slides_folder=args.slides,
        prepared=yanhekt.prepared(video) if args.yanhekt else None,
        status=say,
        force=args.force,
      )
    except (OSError, MediaError, RuntimeError, ValueError) as error:
      if args.json:
        _emit({'video': str(video), 'error': str(error)}, contract.Failed)
      else:
        print(f'{video}: ERROR: {error}')
      failures += 1
      continue
    failures += bool(result['transcript_error']) + bool(result['slide_error'])
    if args.json:
      _emit({'video': str(video), **result, 'asset': str(result['asset'])}, contract.Processed)
      continue
    print(
      f'{video}: {result["rows"]} transcript segments, {result["frames"]} representative frames, '
      f'{result["slides"]} extracted slides'
    )
    if result['transcript_error']:
      print(f'{video}: transcript incomplete: {result["transcript_error"]}')
    if result['slide_error']:
      print(f'{video}: slides incomplete: {result["slide_error"]}')
  return 1 if failures else 0


def run(args):
  return args.handler(args)


def _utf8_output():
  """Help, paths and summaries contain Chinese. Pipes get UTF-8 (the GUI and other programs read that); a console
  keeps its encoding but shows a replacement character instead of crashing on what it cannot encode."""
  for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, 'reconfigure'):
      stream.reconfigure(errors='replace', **({} if stream.isatty() else {'encoding': 'utf-8'}))


def main(argv=None):
  _utf8_output()
  argv = sys.argv[1:] if argv is None else argv
  if argv[:1] == ['_yt-dlp']:  # internal: the bundled yt-dlp, for frozen builds (see download.executable)
    import yt_dlp

    return yt_dlp.main(argv[1:])
  if argv[:1] == ['_staged-gate']:  # internal: the hook that keeps agy to reading files (see staged_agy.gate)
    print(json.dumps(staged_agy.gate(argv[1]), ensure_ascii=False))
    return 0
  parser = build_parser()
  args = parser.parse_args(argv)
  try:
    return run(args)
  except KeyboardInterrupt:
    return 130
  except (OSError, MediaError, RuntimeError, ValueError) as error:
    parser.exit(2, f'{parser.prog}: error: {error}\n')
