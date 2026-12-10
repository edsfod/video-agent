"""The file and folder names the desktop app relies on are the ones the CLI writes (ARCHITECTURE.md, A7).
Renaming one on either side without the other fails here."""

from pathlib import Path

from video_agent import cli, evidence, removal

ROOT = Path(__file__).resolve().parents[1]

# Each name, and the files outside the CLI that spell it out.
USED = {
  evidence.SUMMARY_NAME: ['gui/src/chat-rounds.js', 'gui/src/renderer/summary.js'],
  cli.DOWNLOADS: ['gui/src/jobs.js', 'gui/src/renderer/video-view.js'],
}


def test_the_app_spells_the_names_the_cli_writes():
  for name, files in USED.items():
    for file in files:
      assert f"'{name}'" in (ROOT / file).read_text(encoding='utf-8'), f'{file} does not use {name}'


def test_deleting_looks_in_the_folder_downloads_go_to():
  assert removal.DOWNLOADS == cli.DOWNLOADS
