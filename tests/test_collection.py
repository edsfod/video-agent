"""Collections: membership, shared terms and states."""

import json
import shutil

import pytest

from video_agent import cli
from video_agent.processor import asset_folder


@pytest.fixture
def two_videos(sample_video, tmp_path):
  """The sample and a copy with its own subtitles, so they are two different videos."""
  second = tmp_path / 'media' / 'part two.mp4'
  second.parent.mkdir()
  shutil.copyfile(sample_video, second)
  shutil.copyfile(sample_video.with_suffix('.srt'), second.with_suffix('.srt'))
  return sample_video.resolve(), second.resolve()


def _show(workspace, name, capsys):
  capsys.readouterr()
  assert cli.main(['collection', 'show', name, '-o', str(workspace)]) == 0
  return json.loads(capsys.readouterr().out)


def test_members_keep_their_order_and_shared_terms_reach_every_transcript(two_videos, tmp_path, capsys):
  first, second = two_videos
  workspace = tmp_path / 'work'
  assert cli.main(['process', str(first), '-o', str(workspace), '--frame-interval', '2']) == 0
  assert cli.main(['collection', 'create', '课程 A', str(second), '-o', str(workspace)]) == 0
  assert cli.main(['collection', 'add', '课程 A', str(first), str(second), '--at', '1', '-o', str(workspace)]) == 0
  shown = _show(workspace, '课程 A', capsys)
  assert [member['video'] for member in shown['videos']] == [str(first), str(second)], 'added once, at the front'
  assert [member['processed'] for member in shown['videos']] == [True, False]

  assert cli.main(['collection', 'terms', '课程 A', '--replace', '测试视频', '示例视频', '-o', str(workspace)]) == 0
  assert '今天讲示例视频' in (asset_folder(workspace, first) / 'transcript.clean.txt').read_text(encoding='utf-8')
  # A member processed later gets the terms too.
  assert cli.main(['process', str(second), '-o', str(workspace), '--frame-interval', '2']) == 0
  assert '今天讲示例视频' in (asset_folder(workspace, second) / 'summary-context.md').read_text(encoding='utf-8')

  # Short and almost wordless: maybe empty. Skipping keeps it in the list with the reason.
  shown = _show(workspace, '课程 A', capsys)
  assert all(member['maybe_empty'] for member in shown['videos'])
  assert cli.main(['collection', 'skip', '课程 A', str(second), '--reason', '只有 8 秒', '-o', str(workspace)]) == 0
  assert _show(workspace, '课程 A', capsys)['videos'][1]['skipped'] == '只有 8 秒'

  # Leaving the collection takes its terms away; deleting it leaves the videos' folders.
  assert cli.main(['collection', 'remove', '课程 A', str(first), '-o', str(workspace)]) == 0
  assert not (asset_folder(workspace, first) / 'transcript.clean.txt').exists()
  assert cli.main(['collection', 'delete', '课程 A', '-o', str(workspace)]) == 0
  assert not (workspace / '合集' / '课程 A').exists() and asset_folder(workspace, second).is_dir()
  assert not (asset_folder(workspace, second) / 'transcript.clean.txt').exists()
