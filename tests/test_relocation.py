"""Following a video moved to another folder: its processing folder, the paths written in it, and its collections."""

import json

import pytest

from video_agent import cli, collection, processor, relocation, versions


def _lecture(root, folder=''):
  video = root / folder / 'screen_操作系统_第4周.mp4'
  video.parent.mkdir(parents=True, exist_ok=True)
  video.write_bytes(b'video')
  slides = video.with_name('slides_操作系统_第4周')
  slides.mkdir()
  (slides / 'slide-001.png').write_bytes(b'png')
  return video.resolve(), slides.resolve()


def test_a_video_moved_into_a_course_folder_keeps_its_summaries(tmp_path, capsys):
  workspace, storage = tmp_path / 'work', tmp_path / 'yhkt'
  old, old_slides = _lecture(storage)
  asset = processor.asset_folder(workspace, old)
  (asset / 'staged').mkdir(parents=True)
  (asset / 'manifest.json').write_text(
    json.dumps({'source_video': str(old), 'imported': str(old_slides)}, ensure_ascii=False), encoding='utf-8'
  )
  line = f'视频：第4周 · [打开视频](<{str(old).replace(chr(92), "/")}>)'
  (asset / '总结.md').write_text(f'# 第4周\n\n{line}\n', encoding='utf-8')
  (asset / '总结.json').write_text(json.dumps({'video': line}, ensure_ascii=False), encoding='utf-8')
  (asset / 'staged' / 'run.json').write_text(json.dumps({'video': str(old)}), encoding='utf-8')
  (asset / 'transcript.txt').write_text(f'[00:00:01] {old}\n', encoding='utf-8')  # not a file it writes paths in
  collection.save(workspace, {'name': 'OS', 'videos': [str(old)], 'terms': [], 'skipped': {str(old): '重复'}})
  # AutoSlides moves the recording and its slides into the course's folder.
  new, new_slides = _lecture(storage, '操作系统__c73674')
  old.unlink()
  (old_slides / 'slide-001.png').unlink()
  old_slides.rmdir()

  assert cli.main(['relocate', str(old), '-o', str(workspace), '--json']) == 0
  done = json.loads(capsys.readouterr().out)
  target = processor.asset_folder(workspace, new)
  assert done == {'video': str(new), 'folder': str(target), 'collections': ['OS']}
  assert not asset.exists() and target.is_dir()
  manifest = json.loads((target / 'manifest.json').read_text(encoding='utf-8'))
  assert manifest == {'source_video': str(new), 'imported': str(new_slides)}
  forward = str(new).replace('\\', '/')
  assert f'[打开视频](<{forward}>)' in (target / '总结.md').read_text(encoding='utf-8')
  assert forward in json.loads((target / '总结.json').read_text(encoding='utf-8'))['video']
  assert json.loads((target / 'staged' / 'run.json').read_text(encoding='utf-8')) == {'video': str(new)}
  assert str(old) in (target / 'transcript.txt').read_text(encoding='utf-8')
  data = collection.load(workspace, 'OS')
  assert (data['videos'], data['skipped']) == ([str(new)], {str(new): '重复'})


def test_a_video_is_not_guessed(tmp_path):
  workspace, storage = tmp_path / 'work', tmp_path / 'yhkt'
  old, _ = _lecture(storage)
  with pytest.raises(relocation.RelocateError, match='still there'):
    relocation.relocate(workspace, old)
  _lecture(storage, 'a')
  _lecture(storage, 'b')
  old.unlink()
  with pytest.raises(relocation.RelocateError, match='2 files named'):
    relocation.relocate(workspace, old)
  # Told where it went, it follows; a folder there already (the moved video added and processed again) is left alone.
  there = (storage / 'a' / old.name).resolve()
  processor.asset_folder(workspace, old).mkdir(parents=True)
  processor.asset_folder(workspace, there).mkdir(parents=True)
  with pytest.raises(relocation.RelocateError, match='already has a processing folder'):
    relocation.relocate(workspace, old, there)
  # Followed already (from the command line) while a list still names the old path: nothing more to move.
  processor.asset_folder(workspace, old).rmdir()
  assert relocation.relocate(workspace, old, there)['folder'] == str(processor.asset_folder(workspace, there))


def test_a_video_is_found_from_the_root_of_its_layout(tmp_path):
  """AutoSlides switching from by course and session back to flat moves a video up, out of the folder it was in; a copy
  in its hidden trash folder is not the video."""
  storage = tmp_path / 'yhkt'
  old = (storage / '操作系统__c73674' / '第4周_星期一_第2大节__s900745' / 'screen_操作系统_第4周.mp4').resolve()
  new, _ = _lecture(storage)
  (storage / '.autoslidesTrash').mkdir()
  (storage / '.autoslidesTrash' / old.name).write_bytes(b'video')
  assert relocation.find(old) == new
  assert relocation.root(old.parent) == storage.resolve()
  assert relocation.root(storage / 'others') == storage / 'others'  # not a layout folder: looked for under it


def test_a_summarys_data_is_still_its_texts_after_the_move(tmp_path):
  workspace, storage = tmp_path / 'work', tmp_path / 'yhkt'
  old, _ = _lecture(storage)
  summary = processor.asset_folder(workspace, old) / '总结.md'
  summary.parent.mkdir(parents=True)
  forward = str(old).replace('\\', '/')
  current, _ = versions.save(summary, f'[打开视频](<{forward}>)\n', data={'video': forward})
  other, _ = versions.save(summary, f'[打开视频](<{forward}>)\n', data={'video': forward})
  other.write_text(other.read_text(encoding='utf-8') + '手改的一行\n', encoding='utf-8')
  new, _ = _lecture(storage, '操作系统__c73674')
  old.unlink()

  relocation.relocate(workspace, old)
  moved = processor.asset_folder(workspace, new)
  assert versions.data_of(moved / current.name) == {
    'video': str(new).replace('\\', '/'),
    'digest': versions.digest((moved / current.name).read_text(encoding='utf-8')),
  }
  assert versions.data_of(moved / other.name) is None  # changed by hand before: not made the data's by the move
