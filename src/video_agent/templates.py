"""The rules and template that the summaries written in one go follow (prompts/summary.md). The staged run has its
own rules (prompts/staged.md, ADR-0015); templates of the user's own are withdrawn (docs/roadmap.md)."""

import re
from importlib import resources

STANDARD = '标准'


def text():
  return resources.files('video_agent').joinpath('prompts/summary.md').read_text(encoding='utf-8')


# The list under a heading that names 自查, up to the next heading.
CHECKS = re.compile(r'^#{2,4} [^\n]*自查[^\n]*\n(.*?)(?=^#{1,4} |\Z)', re.MULTILINE | re.DOTALL)
ITEM = re.compile(r'^\s*(?:\d+\.|[-*]) ', re.MULTILINE)


def checklist(template_text):
  """A template's own checks before finishing (the list in its 自查 section), which a chat AI's prompt repeats at its
  end and a 复查 goes through, so the rules are written once; '' for a template without one."""
  match = CHECKS.search(template_text)
  item = ITEM.search(match[1]) if match else None
  return match[1][item.start() :].strip() if item else ''
