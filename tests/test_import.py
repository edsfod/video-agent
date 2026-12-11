"""Saving a text as a summary (importer.py) and its versions; the model list; what summarize needs first."""

import io
import json
from pathlib import Path

import pytest

from video_agent import cli, files, model_api, pictures
from video_agent.evidence import video_line
from video_agent.importer import clean, import_summary
from video_agent.model_api import list_models
from video_agent.processor import asset_folder, process_video

SUMMARY = '# 测试视频\n\n## 概要\n\n一段测试视频，`00:00:03` 展示图表，讲者说明了每种颜色的用途。\n'


@pytest.fixture
def processed(sample_video, tmp_path):
  workspace = tmp_path / 'work'
  process_video(sample_video, workspace, interval=2, max_frames=6, status=lambda message: None)
  return sample_video, workspace


def config(provider, url):
  base = url if provider == 'anthropic' else f'{url}/v1'
  return {'provider': provider, 'model': 'test-model', 'base_url': base}


def test_the_model_list_costs_no_tokens_and_effort_is_sent_only_when_chosen(fake_model, no_proxy):
  reply = {'stop_reason': 'end_turn', 'content': [{'type': 'text', 'text': '好'}]}
  server = fake_model([reply, reply], models=['claude-b', 'claude-a'])
  assert list_models(config('anthropic', server.url), 'secret') == ['claude-a', 'claude-b']
  assert server.requests[0]['path'] == '/v1/models?limit=1000'
  assert server.requests[0]['headers']['x-api-key'] == 'secret'
  anthropic, http = model_api.PROVIDERS['anthropic'], model_api._session()
  anthropic.send(http, config('anthropic', server.url), 'secret', '', [anthropic.user([('text', '写')])], None)
  plain = server.requests[-1]['body']
  assert 'thinking' not in plain and plain['max_tokens'] == 16000
  chosen = config('anthropic', server.url) | {'effort': 'medium'}
  anthropic.send(http, chosen, 'secret', '', [anthropic.user([('text', '写')])], None)
  assert server.requests[-1]['body']['thinking'] == {'type': 'enabled', 'budget_tokens': 8000}
  assert server.requests[-1]['body']['max_tokens'] == 24000

  openai = fake_model([{'choices': [{'message': {'role': 'assistant', 'content': '好'}}]}], models=['m-2', 'm-1'])
  assert list_models(config('openai', openai.url), '') == ['m-1', 'm-2']
  assert openai.requests[0]['path'] == '/v1/models'
  compatible = model_api.PROVIDERS['openai']
  chosen = config('openai', openai.url) | {'effort': 'high'}
  compatible.send(http, chosen, '', '', [compatible.user([('text', '写')])], None)
  assert openai.requests[-1]['body']['reasoning_effort'] == 'high'


def test_summarize_needs_the_video_processed_and_waits_for_no_other_writer(sample_video, processed, tmp_path, capsys):
  with pytest.raises(SystemExit):
    cli.main(['summarize', str(sample_video), '-o', str(tmp_path / 'empty')])
  assert 'run process' in capsys.readouterr().err
  video, workspace = processed
  asset = asset_folder(workspace, video.resolve())
  with files.video_lock(asset, 'test'):
    assert cli.main(['process', str(video), '-o', str(workspace), '--json']) == 1
    assert 'Another Video Agent run is changing' in json.loads(capsys.readouterr().out)['error']
    with pytest.raises(SystemExit):
      cli.main(['summarize', str(video), '-o', str(workspace), '--import', str(Path(__file__))])
    assert 'Another Video Agent run is changing' in capsys.readouterr().err
    assert cli.main(['frame', str(video), '3', '-o', str(workspace)]) == 0
  assert [path.name for path in (asset / 'frames' / 'extra').iterdir()] == ['frame-00-00-03.jpg']
  assert not list(asset.rglob('*.part*'))


def test_video_line_reads_like_a_title():
  video = 'C:/下载/Agent-native 开发 [08-Raw⧸26生成式软件工程⧸NJU] [BV11LWw6VEHW].mp4'
  assert video_line(video, 5829.4) == (
    '视频：Agent-native 开发 [08-Raw/26生成式软件工程/NJU] [BV11LWw6VEHW] · '
    '[打开视频](<C:/下载/Agent-native 开发 [08-Raw⧸26生成式软件工程⧸NJU] [BV11LWw6VEHW].mp4>) · 时长：1:37:09'
  )
  assert video_line('C:/v/clip.mp4', 65).endswith('时长：1:05')


def test_imports_never_lose_a_summary_and_versions_can_be_chosen(processed, monkeypatch, capsys):
  video, workspace = processed
  pasted = f'```markdown\n{SUMMARY}```\n'
  monkeypatch.setattr('sys.stdin', io.TextIOWrapper(io.BytesIO(pasted.encode('utf-8'))))
  assert cli.main(['summarize', str(video), '-o', str(workspace), '--import', '-', '--note', 'Gemini']) == 0
  target = asset_folder(workspace, video.resolve()) / '总结.md'
  assert target.read_text(encoding='utf-8') == SUMMARY
  again = workspace / 'again.md'
  again.write_text('# 第二版\n\n' + '内容' * 30, encoding='utf-8')
  capsys.readouterr()
  assert cli.main(['summarize', str(video), '-o', str(workspace), '--import', str(again), '--source', '网页 AI']) == 0
  assert target.read_text(encoding='utf-8') == SUMMARY, 'a second import does not replace the current summary'
  assert 'make it current with' in capsys.readouterr().err

  def listing():
    assert cli.main(['versions', str(video), '-o', str(workspace), '--json']) == 0
    return json.loads(capsys.readouterr().out)

  found = listing()
  assert (found['current']['note'], found['current']['source']) == ('Gemini', '导入')
  assert found['current']['pictures'] == pictures.current(asset_folder(workspace, video.resolve()))
  [kept] = found['versions']
  assert kept['source'] == '网页 AI'
  assert cli.main(['versions', str(video), '-o', str(workspace), '--use', kept['file']]) == 0
  capsys.readouterr()
  assert target.read_text(encoding='utf-8').startswith('# 第二版')
  found = listing()
  assert found['current']['source'] == '网页 AI'
  [old] = found['versions']
  assert old['note'] == 'Gemini' and (target.parent / old['file']).read_text(encoding='utf-8') == SUMMARY
  assert cli.main(['versions', str(video), '-o', str(workspace), '--note', old['file'], '第一版']) == 0
  capsys.readouterr()
  assert listing()['versions'][0]['note'] == '第一版'
  assert cli.main(['versions', str(video), '-o', str(workspace), '--delete', old['file']]) == 0
  capsys.readouterr()
  assert listing()['versions'] == [] and not (target.parent / old['file']).exists()


def test_import_repairs_rewritten_links_the_video_line_and_takes_corrections(processed):
  from video_agent import corrections

  video, workspace = processed
  asset = asset_folder(workspace, video.resolve())
  page = next(asset.glob('frames/*/screen/*.jpg')).relative_to(asset).as_posix()
  text = (
    '# 标题\n\n视频：别的名字 · 打开视频 · 时长：0:08 · 字幕：[transcript.txt](https://www.google.com/search?q=transcript.txt)\n\n'
    f'- 一点 [画面](https://www.google.com/search?q={page})，另一点 [画面](sandbox:/mnt/data/material/{page})\n'
    '- 外链 [官网](https://example.com/?q=frames/none.jpg) 不动\n\n'
    '## 字幕改正\n\n- 测试画面 → 测试图像\n- `彩色` -> `彩色的`\n'
  )
  target, pairs = import_summary(video, workspace, text, source='网页 AI')
  saved = target.read_text(encoding='utf-8')
  assert f'[画面]({page})，另一点 [画面]({page})' in saved
  assert '[transcript.txt](transcript.txt)' in saved and 'https://example.com/?q=frames/none.jpg' in saved
  assert '[打开视频](<' in saved and '别的名字' not in saved
  assert '字幕改正' not in saved
  assert pairs == [('测试画面', '测试图像'), ('彩色', '彩色的')]
  assert corrections.load(asset) == pairs
  assert (asset / 'transcript.clean.srt').is_file()


def test_imported_windows_line_endings_stay_single(processed):
  video, workspace = processed
  text = '# 标题\r\n\r\n## 概要\r\n\r\n```\r\n  [Intent]\r\n     |\r\n  [Spec]\r\n```\r\n' + '内容' * 30 + '\r\n'
  target, _ = import_summary(video, workspace, text)
  saved = target.read_bytes()
  assert b'\r' not in saved
  assert b'```\n  [Intent]\n     |\n  [Spec]\n```' in saved
  again, _ = import_summary(video, workspace, saved.decode('utf-8'), overwrite=True)
  assert again.read_bytes() == saved, 'importing a saved summary again changes nothing'


def test_the_code_block_a_chat_ai_puts_the_summary_in_is_taken_off():
  inner = '# 标题\n\n```python\nprint(1)\n```\n'
  assert clean(f'````markdown\n{inner}````') == inner  # four backticks, as the message asks
  assert clean('```md\n# 标题\n```') == '# 标题\n'
  assert clean(inner) == inner  # a summary that starts and ends otherwise is left as it is


def test_the_pictures_are_chosen_by_hand_as_a_tree_of_sets(processed, capsys):
  video, workspace = processed
  asset = asset_folder(workspace, video.resolve())
  every = pictures.members(asset)
  third = every[2]
  # A picture dropped from a chosen set, and one restored, each a new set; later summaries are given the current one.
  assert cli.main(['pictures', str(video), '-o', str(workspace), '--from', '0', '--drop', third, '--json']) == 0
  listed = json.loads(capsys.readouterr().out)
  assert listed['nodes'][-1]['source'] == '手动' and listed['nodes'][-1]['parent'] == '0'
  assert third in listed['nodes'][-1]['dropped'] and third not in pictures.members(asset)
  assert third not in (asset / 'summary-context.md').read_text(encoding='utf-8')
  assert cli.main(['pictures', str(video), '-o', str(workspace), '--restore', third]) == 0
  assert pictures.members(asset) == every
  assert cli.main(['pictures', str(video), '-o', str(workspace), '--use', '0']) == 0


def test_ffmpeg_lists_take_pictures_given_relative_to_the_working_folder(tmp_path, monkeypatch):
  import subprocess

  from video_agent import media

  (tmp_path / 'in').mkdir()
  subprocess.run(
    [media.tool('ffmpeg'), '-v', 'error', '-filter_complex', 'testsrc=s=160x90:r=1:d=5[v]', '-map', '[v]']
    + [str(tmp_path / 'in' / 'p-%03d.jpg')],
    check=True,
  )
  # one slide of another size among the rest, as AutoSlides sometimes keeps
  subprocess.run(
    [media.tool('ffmpeg'), '-y', '-v', 'error', '-filter_complex', 'testsrc=s=100x76:r=1:d=1[v]', '-map', '[v]']
    + ['-frames:v', '1', str(tmp_path / 'in' / 'p-003.jpg')],
    check=True,
  )
  monkeypatch.chdir(tmp_path)  # a workspace given as a relative path (`-o some/folder`)
  found = media.sheets([Path('in') / f'p-{n:03d}.jpg' for n in range(1, 6)], 2, Path('out') / 'sheets')
  assert len(found) == 2
  assert media.frame_size(media.probe(found[0])[1]) == media.frame_size(media.probe(found[1])[1])
  # and the grey thumbnails that tell which screen pages to merge, which give nothing when they fail
  assert len(media.thumbnails([{'path': Path('in') / 'p-001.jpg'}, {'path': Path('in') / 'p-002.jpg'}], 'out')) == 2
