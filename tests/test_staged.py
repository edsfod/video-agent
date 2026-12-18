"""The staged summary (staged.py): the program's checks, merges and marks, agy's events, and a whole run through a
scripted channel."""

import io
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from video_agent import cli, staged, staged_agy, summary_data, versions
from video_agent.evidence import SUMMARY_NAME
from video_agent.processor import process_video


@pytest.fixture
def processed(sample_video, tmp_path):
  workspace = tmp_path / 'work'
  process_video(sample_video, workspace, interval=2, max_frames=6, status=lambda message: None)
  return sample_video, workspace


DRAFT = """## 正文

- **S0** `观点` `00:00:02` 乙。
- **S1** 支撑 S0 `事实` `00:00:01` 甲公司的流水线把每个单元交给一个对话来写，程序检查以后只把查出的问题发回原对话。
  - 子行一
  - 子行二

## 画面

- #1–#3 无新内容：彩条
- #4 无用：重复 #1

## 补截

无

## 归属意见

无

## 边界

无
"""


def test_a_fix_replaces_what_it_names_and_keeps_sub_lines_it_leaves_out():
  patch = """## 正文

- **S1** 支撑 S0 `事实` `00:00:01` 改过的命题行。
- **S2** 展开 S0 `事实` `00:00:03` 新加的。
  - 新子行

## 画面

- #2 用在 S1：图上是什么。读出（上半）：`x`

## 归属意见

- 应属于 L2：它讲的是另一个话题
"""
  text, changed = staged.merge(DRAFT, patch)
  assert changed == 2
  found = staged.blocks(staged.section(text, '正文'))
  assert (
    found['S1'] == '- **S1** 支撑 S0 `事实` `00:00:01` 改过的命题行。\n  - 子行一\n  - 子行二'
  )  # the sub-lines stay
  assert list(found) == ['S0', 'S1', 'S2']
  shown = staged.section(text, '画面').splitlines()
  assert (
    shown[0].startswith('- #1、#3 无新内容') and shown[1].startswith('- #2 用在 S1') and shown[2].startswith('- #4')
  )
  assert staged.section(text, '归属意见') == '- 应属于 L2：它讲的是另一个话题'


def test_formulas_read_off_pictures_are_marked_once_and_commands_are_not():
  text = (
    '## 正文\n\n- **S1** `事实` `00:00:01` 公式 `=1+MOD(INT(NOW()*86400/A$40), 3)` 和命令 '
    '`$ lsusb 2>/dev/null; echo "---"` 和短的 `=A1+1`，核过的 `=SUM(B2:B90)+SUM(C2:C9)`。\n\n## 画面\n\n- #1 `=X`\n'
  )
  marked, count = staged.mark_unchecked(text, checked={'=SUM(B2:B90)+SUM(C2:C9)'})
  assert count == 1
  assert '`=1+MOD(INT(NOW()*86400/A$40), 3)`（AI 未核对）' in marked
  assert staged.mark_unchecked(marked, checked={'=SUM(B2:B90)+SUM(C2:C9)'})[1] == 0  # marked already
  assert '## 画面\n\n- #1 `=X`\n' in marked


def test_a_pointer_is_a_short_line_that_names_only_the_act():
  assert staged.pointer('- **S5** `事实` `00:01:00` 细化受控隔离机场景的信道条件。')
  assert staged.pointer('- **S2** 支撑 S0 `事实` 讲者展示了一个表格。')
  assert not staged.pointer(
    '- **S3** `事实` 讲者展示了一份充斥论文却缺乏开源代码仓库与个人主页的脱敏简历，在导师筛选中被判定为可信度极低。'
  )


def test_units_run_to_the_next_start_and_are_named_by_their_start():
  units = staged.parse_units(
    '## 单元\n- `00:01:00` 乙 | 演示 | 二 | 岔出 `00:00:00`\n- `00:00:00` 甲 | 话题 | 一 | L1\n- `00:02:00` 休息 | 略过 |\n',
    300,
  )
  assert [u['attach'] for u in units] == ['L1', '岔出 `00:00:00`', '']
  assert [(u['id'], u['start'], u['end'], u['skip']) for u in units] == [
    ('U000000', 0, 60, False),
    ('U000100', 60, 120, False),
    ('U000200', 120, 300, True),
  ]
  assert staged.unit_problems(units, 300) == []
  assert staged.unit_problems(units[2:], 300) == ['第一个单元没有从视频开头开始']
  assert staged.objections({'U1': '## 边界\n无', 'U2': '## 边界\n- 起点应挪到 `00:01:10`'}) == {
    'U2': '- 起点应挪到 `00:01:10`'
  }


def test_a_unit_is_a_tree_under_its_head_and_its_pictures_hang_on_items():
  unit = {'id': 'U000000', 'start': 0, 'end': 60, 'title': '甲', 'kind': '论证'}
  draft = (
    '## 正文\n\n- **S0** `观点` `00:00:40` 结论。\n- **S1** 支撑 S0 `事实` `00:00:10` 前提。\n  - 细节\n'
    '- **S2** `事实` `00:00:20` 没挂上。\n- **S3** 步骤 S9 `00:00:30` 父节点不在。\n'
    '- **S4** 支撑 S0 反驳 S1 `00:00:31` 两个父节点。\n- **S5** `推断` ← S1 旧写法。\n\n'
    '## 画面\n\n- #1–#2 用在 S1、S0：表格。读出（上半）：`x`\n- #3 无用：转场\n- #4 用在 S8：图\n'
  )
  paths, times = {1: 'a.jpg', 2: 'b.jpg', 3: 'c.jpg', 4: 'd.jpg'}, {1: 5, 2: 12}
  data, problems = summary_data.unit_data(unit, draft, paths, staged.section, times)
  assert problems == [
    'S2 没有写父节点：在编号后面写「支撑／反驳／步骤／展开 S<n>」',
    'S4 写了 2 个父节点，只能有一个',
    'S5 用了「←」：关系写在子节点上，每个条目写自己的父节点，例如「支撑 S0」',
    'S3 的父节点 S9 不存在',
    '「## 画面」里的 S8 不存在',
  ]
  items = {item['id']: item for item in data['items']}
  assert (items['S1']['parent'], items['S1']['edge'], items['S1']['time'], items['S1']['details']) == (
    'S0',
    '支撑',
    10,
    '- 细节',
  )
  assert items['S1']['pictures'] == [
    {'path': 'a.jpg', 'caption': '表格', 'time': 5},
    {'path': 'b.jpg', 'caption': '表格', 'time': 12},
  ]
  assert [(depth, item['id']) for depth, item in summary_data.tree(data)][:3] == [(0, 'S0'), (1, 'S1'), (1, 'S4')]
  ring = summary_data.read_items('- **S0** 头\n- **S1** 支撑 S2 甲\n- **S2** 支撑 S1 乙\n')[1]
  assert 'S1 往上的父节点连成了环' in ring
  assert summary_data.read_items('- **S1** 支撑 S0 甲 [图](a.jpg)\n')[1][0].startswith('没有头 **S0**')


def test_the_whole_holds_together_or_says_where_not():
  units = ['U000000', 'U000100', 'U000200', 'U000300', 'U000400']
  lines = summary_data.read_lines('- L1 话题：甲\n  - 主结论：U000100\n- L2 话题：乙\n- L3\n')
  assert lines[0] == {'id': 'L1', 'topic': '甲', 'conclusions': [{'unit': 'U000100'}]}
  edges = summary_data.read_edges(
    '- U000000 支撑 U000100 | 讲者 `00:01:30`：讲者说前面的例子证明了这一点 | 贡献：例子 X 说明 Y\n'
    '- `00:02:00` 铺垫 U000300\n- U000400 续 U000100\n'
  )
  assert edges[0] == {
    'from': 'U000000',
    'kind': '支撑',
    'to': 'U000100',
    'source': {'by': '讲者', 'time': 90, 'said': '讲者说前面的例子证明了这一点'},
    'contribution': '例子 X 说明 Y',
  }
  attach = '- U000000 L1\n- U000100 L1\n- U000200 岔出 U000100\n- U000300 岔出 U000000–U000100\n- U000300 L2\n'
  problems, found = summary_data.whole_problems(units, attach, lines, edges)
  assert found['U000300'] == {'side': {'between': ['U000000', 'U000100']}}
  assert problems == [
    'U000300 写了不止一个归属',
    'U000400 没有归属',
    'L3 没有话题',
    'L2 没有单元',
    'L3 没有单元',
    'U000300 标成了旁支，但 U000200 对它有铺垫关系：有单元依赖它，它不是旁支',
    'U000200 标成了旁支，但它铺垫 U000300：推进别的单元的不是旁支',
    'U000400 续 U000100：「续」的两端要在同一条主线里',
  ]
  # a member of a mainline with a conclusion that no edge leads from is found
  problems, _ = summary_data.whole_problems(
    units[:3], '- U000000 L1\n- U000100 L1\n- U000200 L1\n', lines[:1], edges[:1]
  )
  assert problems == ['U000200 属于 L1，但沿推进边走不到它的主结论：漏了推进边，或归属写错了']


def _item(key, parent, edge, time, text):
  return {
    'id': key,
    'parent': parent,
    'edge': edge,
    'time': time,
    'labels': ['事实'],
    'text': text,
    'details': '',
    'pictures': [],
  }


def _unit(uid, start, title, attach, items):
  return {
    'id': uid,
    'start': start,
    'end': start + 60,
    'title': title,
    'kind': '论证',
    'attach': attach,
    'items': items,
  }


def _data():
  head = lambda text, time: _item('S0', None, None, time, text)
  return {
    'format': 1,
    'title': '标题',
    'video': '视频：x',
    'meta': ['类型：测试', '预设：'],
    'notices': [],
    'abstract': '讲者用 U000000 论证了 `U000100.S0`。',  # a model may put an id in backticks
    'unsure': [],
    'units': [
      _unit(
        'U000000',
        0,
        '例子',
        {'line': 'L1'},
        [
          head('例子说明 Y。', 30),
          _item('S1', 'S0', '展开', 5, '例子的背景。'),
          _item('S2', 'S0', '步骤', 10, '先做 A。'),
          _item('S3', 'S2', '支撑', 12, '做 A 的理由。'),
        ],
      ),
      _unit('U000100', 60, '结论', {'line': 'L1'}, [head('所以 Z。', 70)]),
      _unit('U000200', 120, '题外话', {'side': {'unit': 'U000000'}}, [head('顺便一提。', 125)]),
      _unit('U000300', 180, '插话', {'side': {'between': ['U000000', 'U000100']}}, [head('插一句。', 185)]),
      _unit('U000400', 240, '问题', {'line': 'L1'}, [head('问题是 Q。', 245)]),
    ],
    'lines': [
      {'id': 'L1', 'topic': '为什么 Z', 'conclusions': [{'unit': 'U000100'}, {'id': 'K1', 'text': '归纳的 W。'}]}
    ],
    'edges': [
      {
        'from': 'U000000',
        'to': 'U000100',
        'kind': '支撑',
        'source': {'by': '总结者归纳'},
        'contribution': 'Y 是 Z 的一例',
      },
      {'from': 'U000400', 'to': 'U000000', 'kind': '铺垫', 'source': None, 'contribution': 'Q 引出例子'},
      {'from': 'U000100', 'to': 'K1', 'kind': '支撑', 'source': None, 'contribution': ''},
    ],
  }


def test_the_points_outline_lists_each_mainline_in_time_with_sides_where_they_hang():
  view = summary_data.view(_data())
  rows = [(r['unit'], r['depth'], r['side'], r['conclusion']) for r in view['points'][0]['rows']]
  # a unit's own side under it; a side between two units in its place in time; the conclusion marked on its unit
  assert rows == [
    ('U000000', 0, None, False),
    ('U000200', 1, 'unit', False),
    ('U000100', 0, None, True),
    ('U000300', 0, 'between', False),
    ('U000400', 0, None, False),
  ]
  # why: a forest along 支撑 and 铺垫; the summarizer's conclusion is a root here and nowhere in the points outline
  shown = [(r['unit'] or r['text'], r['depth'], r['kind']) for r in view['argument']]
  assert shown == [  # roots in time: one drawn by the summarizer at the time of the first unit under it
    ('归纳的 W。', 0, None),
    ('U000100', 1, '支撑'),
    ('U000000', 2, '支撑'),
    ('U000400', 3, '铺垫'),
    ('U000200', 0, None),
    ('U000300', 0, None),
  ]
  # opened, a unit is its tree; under one parent the edges the outline is about come first
  order = lambda outline: [(p['item'], p['depth']) for p in view['units']['U000000'][outline]]
  assert order('points') == [('S0', 0), ('S1', 1), ('S2', 1), ('S3', 2)]
  assert order('argument') == [('S0', 0), ('S2', 1), ('S3', 2), ('S1', 1)]
  assert view['units']['U000000']['points_more'] == ['S1'] and view['units']['U000000']['argument_more'] == ['S2']


def test_the_markdown_has_both_outlines_as_lists_of_links_and_every_unit_folded():
  data = _data()
  shown = {'path': 'a.jpg', 'caption': '表格'}
  data['units'][0]['items'][0]['pictures'] = data['units'][0]['items'][1]['pictures'] = [shown]
  text = summary_data.markdown(data)
  assert '讲者用「例子」论证了「结论」S0。' in text and '- 预设：' not in text
  data['units'][0]['items'][2]['details'] = '- 公式 `=A1+B1`（AI 未核对）'
  data['unsure'] = ['`00:00:10` 听不清']
  assert '## 关于这份总结\n\n需确认 1 处；AI 未核对 1 处。\n\n## 要点提纲' in summary_data.markdown(data)
  assert (
    '## 要点提纲\n\n### 为什么 Z\n\n- `00:00:00` [「例子」](#U000000)：例子说明 Y。\n'
    '  - `00:02:00` [「题外话」](#U000200)【旁支】：顺便一提。\n- `00:01:00` [「结论」](#U000100)【主结论】：所以 Z。\n'
    '- `00:03:00` [「插话」](#U000300)【旁支，插在两个单元之间】：插一句。\n' in text
  )
  assert '归纳的 W' not in text.split('## 论证提纲')[0]
  assert (
    '## 论证提纲\n\n- 总结者归纳：归纳的 W。\n  - 支撑：[「结论」](#U000100)：所以 Z。\n'
    '    - 支撑：[「例子」](#U000000)：Y 是 Z 的一例（总结者归纳）\n      - 铺垫：[「问题」](#U000400)：Q 引出例子\n'
    '- [「题外话」](#U000200)：顺便一提。\n- [「插话」](#U000300)：插一句。\n' in text
  )
  assert (
    '## 单元\n\n<details id="U000000"><summary><strong>例子</strong> <code>00:00:00–00:01:00</code>：例子说明 Y。</summary>'
    '\n\n论证 · 主线：为什么 Z\n\n- **S0** `事实` `00:00:30` 例子说明 Y。\n' in text
  )
  assert text.count('(<a.jpg>)') == 1  # a picture used for two items shows once


def test_a_turns_usage_is_the_sum_of_its_calls_failed_ones_included():
  usage = lambda n: {'input_tokens': n, 'cache_read_tokens': 1, 'output_tokens': 2, 'thinking_tokens': 1}
  events = [
    {'conversation_id': 'c1'},
    {'event': 'step_update', 'step_update': {'state': 'DONE', 'step_type': 'agent_response', 'usage': usage(10)}},
    {'event': 'step_update', 'step_update': {'state': 'ERROR', 'step_type': 'agent_response', 'usage': usage(5)}},
    {'event': 'step_update', 'step_update': {'state': 'DONE', 'step_type': 'tool', 'tool_name': 'view_file'}},
    {'event': 'result', 'result': {'status': 'SUCCESS', 'response': '## 正文', 'usage': {'input_tokens': 999}}},
  ]
  found = staged_agy.parse('\n'.join(json.dumps(e) for e in events))
  assert found['conversation'] == 'c1' and found['calls'] == 1 and found['failed'] == 1 and found['tools'] == 1
  assert found['usage'] == {'input': 15, 'cache_read': 2, 'output': 4, 'thinking': 2}
  with pytest.raises(staged_agy.ChannelError):
    staged_agy.parse(json.dumps({'event': 'result', 'result': {'status': 'ERROR', 'error': 'quota'}}))


def test_a_model_agy_does_not_know_is_named_and_stops_the_run_untried_again(tmp_path, monkeypatch):
  class Process:
    def __init__(self, *args, **kwargs):
      self.stdin, self.stderr = self, io.StringIO('Error: invalid model selection (--model "old")\nAvailable models:\n')

    def write(self, text):
      raise OSError(22, 'Invalid argument')

    def kill(self):
      pass

  slept = []
  monkeypatch.setattr(staged_agy.subprocess, 'Popen', Process)
  monkeypatch.setattr(staged_agy.time, 'sleep', slept.append)
  with pytest.raises(staged_agy.ModelError, match='agy 没有模型 old'):
    staged_agy.turn('提示', tmp_path, tmp_path / 'log', model='old')
  assert slept == []


def test_the_hook_lets_agy_read_only_inside_the_workspace(tmp_path, monkeypatch):
  call = lambda name, path: io.StringIO(json.dumps({'toolCall': {'name': name, 'args': {'AbsolutePath': str(path)}}}))
  assert staged_agy.gate(tmp_path, call('view_file', tmp_path / 'a.jpg'))['decision'] == 'allow'
  assert staged_agy.gate(tmp_path, call('view_file', tmp_path.parent / 'b.jpg'))['decision'] == 'deny'
  assert staged_agy.gate(tmp_path, call('run_command', tmp_path / 'a.jpg'))['decision'] == 'deny'
  # the hook runs in the workspace, so the root it is given is absolute even for a workspace named relatively
  folder = tmp_path / 'video'
  folder.mkdir()
  monkeypatch.chdir(tmp_path)
  staged_agy.prepare(Path('video'))
  hooks = (folder / '.agents' / 'hooks.json').read_text(encoding='utf-8')
  assert json.dumps(str(folder))[1:-1] in hooks
  assert folder.as_posix() in (folder / '.agents' / 'agents' / 'reader.md').read_text(encoding='utf-8')


SAYS = {
  '00:00:00': '开场时讲者先说今天要讲一个测试视频，听众由此知道后面的画面都是合成的。',
  '00:00:04': '后半段换成七条彩色竖条组成的标准测试图，用来核对显示器的颜色。',
}
ADDS = {'00:00:00': '合成画面没有声音以外的信息。', '00:00:04': '竖条从左到右依次变暗。'}


WHOLE = (
  '## 主线\n- L1 话题：测试图\n  - 主结论：U000004\n\n'
  '## 推进\n- U000000 铺垫 U000004 | 总结者归纳 | 贡献：先说明后面的画面是合成的\n'
)


class Channel:
  """A scripted agy: the main conversation's turns and each unit's first draft, with fixed usage."""

  NAME, MODEL, FIX_MODEL = 'fake', 'model-high', 'model-medium'

  def __init__(self):
    self.prompts = []

  def turn(self, prompt, workspace, log, *, conversation=None, model=None):
    self.prompts.append((prompt, conversation, model))
    if prompt.startswith('你是视频总结流水线的主对话'):
      reply = (
        '## 改正\n无\n\n## 锚点\n无\n\n## 无内容\n无\n\n## 主线\n- L1 话题：测试图\n\n'
        '## 单元\n- `00:00:00` 开场 | 话题 | 讲者说要讲什么 | L1\n- `00:00:04` 图表 | 演示 | 看图表 | L1\n\n'
        '## 推进\n- `00:00:00` 铺垫 `00:00:04`\n\n## 事项\n无\n\n## 元信息\n- 类型：测试\n\n## 连接处\n无\n'
      )
    elif prompt.startswith('最后一轮'):  # one unit left without an attachment, for the check to find
      reply = (
        f'{WHOLE}\n## 归属\n- U000004 L1\n\n## 概要\n讲者用 U000004 演示了测试图。\n\n## 元信息\n- 类型：测试\n\n'
        '## 须知\n### 点名、签到、小测\n无\n### 作业和截止时间\n- `00:00:03` 第 2 题下周交（又见 `00:00:05`）\n\n'
        '## 需确认\n无\n'
      )
    elif prompt.startswith('程序检查了「## 主线」'):
      reply = f'{WHOLE}\n## 归属\n- U000000 L1\n- U000004 L1\n'

    else:
      start = re.search(r'（`(\d\d:\d\d:\d\d)`–', prompt)[1]
      count = len(re.findall(r'^- #\d+ ', prompt.split('===== 画面清单 =====')[1], re.MULTILINE))
      second = staged.clock(staged.seconds(start) + 1)
      reply = (
        f'## 正文\n\n- **S0** `事实` `{second}` {SAYS[start]}\n'
        f'  - 子行\n- **S1** 展开 S0 `事实` `{second}` {ADDS[start]}\n\n## 画面\n\n'
        + (f'- #1–#{count} 用在 S0：彩条\n' if count else '无\n')
        + '\n## 补截\n\n## 事项\n无\n\n## 预设\n无\n\n## 需确认\n无\n\n## 归属意见\n无\n\n## 边界\n无\n'
      )
    return {
      'conversation': conversation or f'c{len(self.prompts)}',
      'response': reply,
      'calls': 1,
      'failed': 0,
      'tools': 0,
      'tool_names': {},
      'denied': [],
      'usage': {'input': 10, 'cache_read': 5, 'output': 3, 'thinking': 2},
      'seconds': 0.1,
    }


def test_a_whole_run_writes_short_neighbours_in_one_conversation_and_saves_the_tokens(processed, monkeypatch, capsys):
  video, workspace = processed
  channel = Channel()
  monkeypatch.chdir(workspace.parent)  # the workspace given as a relative path (`-o some/folder`)
  run = staged.Run(video, Path(workspace.name), status=lambda message: None, channel=channel)
  target = run.go()
  assert target.name == SUMMARY_NAME
  text = target.read_text(encoding='utf-8')
  assert '- **S0** `事实` `00:00:01`' in text and '- **S0** `事实` `00:00:05`' in text
  assert (
    '- `00:00:04` [「图表」](#U000004)【主结论】：后半段换成' in text
    and '## 论证提纲\n\n- [「图表」](#U000004)：后半段换成' in text
    and '  - 铺垫：[「开场」](#U000000)：先说明后面的画面是合成的（总结者归纳）' in text  # setup is drawn too
  )
  assert '讲者用「图表」演示了测试图。' in text
  assert (
    '### 须知\n\n#### 点名、签到、小测\n\n无\n\n#### 作业和截止时间\n\n- `00:00:03` 第 2 题下周交' in text
    and '模型：model-high，修改轮 model-medium；需确认 0 处；AI 未核对 0 处。' in text
  )
  data = json.loads((run.dir / 'summary.json').read_text(encoding='utf-8'))
  assert [u['attach'] for u in data['units']] == [{'line': 'L1'}, {'line': 'L1'}]
  assert run.record['whole_problems'] == []
  # M1, M3 and its fix in the main conversation; the two short units one after the other in a conversation of their
  # own, the second told only its own material; all on the first model
  conversations = [conversation for _, conversation, _ in channel.prompts]
  assert conversations == [None, None, 'c2', 'c1', 'c1'] and {model for *_, model in channel.prompts} == {'model-high'}
  assert '依次写相邻的几个单元：「开场」（`00:00:00`–`00:00:04`）、「图表」' in channel.prompts[1][0]
  assert channel.prompts[2][0].startswith('接着写下一个单元：图表') and '===== 规则' not in channel.prompts[2][0]
  assert '- U000000 没有归属' in channel.prompts[4][0]
  current = versions.listing(target)['current']
  assert current['source'] == 'fake 分单元写'
  assert current['data'] and versions.data_of(target)['units'][0]['id'] == 'U000000'  # the data is kept with it
  # the app draws the outlines from `outlines --json`, checked against its type (conftest)
  capsys.readouterr()
  assert cli.main(['outlines', current['data'], '--json']) == 0
  drawn = json.loads(capsys.readouterr().out)
  assert drawn['data']['units'][0]['id'] == 'U000000' and drawn['view']['points'][0]['line'] == 'L1'
  assert current['usage'] == {'calls': 5, 'input': 50, 'cache_read': 25, 'output': 15, 'thinking': 10}
  assert (run.dir / 'imported').is_file()
  # a run that is done is not gone on with: the next one starts afresh
  assert staged.Run(video, workspace, status=lambda message: None, channel=channel).dir != run.dir
  # the pictures a unit is told to open have absolute paths, which agy needs
  shown = re.findall(r'打开这些总图（每格左下角印着编号和时间）：(\S+?)。', channel.prompts[1][0])
  assert shown and all(Path(path).is_absolute() for path in shown[0].split('、'))


def test_neighbours_are_written_together_while_they_are_short():
  unit = lambda start, end: {'id': f'U{start}', 'start': start, 'end': end}
  cut = staged.groups([unit(0, 60), unit(60, 266), unit(266, 328), unit(328, 452), unit(452, 519), unit(600, 650)])
  # a run stays within GROUP_S seconds, and a unit after a gap (a skipped one between) starts a run of its own
  assert [[u['start'] for u in run] for run in cut] == [[0, 60], [266, 328, 452], [600]]
  assert staged.groups([unit(0, 400), unit(400, 420)]) == [[unit(0, 400)], [unit(400, 420)]]


def test_a_fix_names_its_unit_and_neighbours_in_one_conversation_take_turns(processed):
  video, workspace = processed
  seen, running = [], []

  class Slow(Channel):
    def turn(self, prompt, workspace, log, *, conversation=None, model=None):
      running.append(conversation)
      overlapped = running.count(conversation) > 1
      time.sleep(0.05)
      running.remove(conversation)
      seen.append((prompt, overlapped))
      reply = '## 正文\n- **S0** `事实` `00:00:01` 改过的头。\n\n## 不改\n无\n'
      return {'conversation': conversation, 'response': reply, 'calls': 1, 'failed': 0, 'tools': 0} | {
        'tool_names': {},
        'denied': [],
        'usage': {'input': 1, 'cache_read': 0, 'output': 1, 'thinking': 0},
        'seconds': 0.1,
      }

  run = staged.Run(video, workspace, status=lambda message: None, channel=Slow())
  folder = run.dir / 'units'
  units = [{'id': f'U00000{s}', 'title': f'第{s}段', 'start': s, 'end': s + 4} for s in (0, 4)]
  for unit in units:
    (folder / unit['id']).mkdir(parents=True)
    (folder / unit['id'] / 'body.md').write_text('## 正文\n- **S0** `事实` `00:00:01` 头。\n', encoding='utf-8')
    run.record['turns'][f'W-{unit["id"]}'] = {'conversation': 'shared'}
  with ThreadPoolExecutor(2) as pool:
    list(pool.map(lambda u: run.fix(u, folder / u['id'], f'W-{u["id"]}-fix1', ['问题']), units))
  assert len(seen) == 2 and not any(overlapped for _, overlapped in seen)
  assert {prompt.split('（')[0] for prompt, _ in seen} == {
    '程序检查了你写的单元「第0段」',
    '程序检查了你写的单元「第4段」',
  }


def test_units_of_one_conversation_are_fixed_in_one_turn_and_each_takes_its_part(processed):
  video, workspace = processed
  sent = []

  class Scripted(Channel):
    def turn(self, prompt, workspace, log, *, conversation=None, model=None):
      sent.append((prompt, conversation, model))
      reply = (
        '===== U000000 =====\n## 正文\n- **S0** `事实` `00:00:01` 甲。\n\n'
        '===== U000004 =====\n## 正文\n- **S0** `事实` `00:00:05` 乙。\n'
      )
      return {'conversation': conversation, 'response': reply, 'calls': 1, 'failed': 0, 'tools': 0} | {
        'tool_names': {},
        'denied': [],
        'usage': {'input': 1, 'cache_read': 0, 'output': 1, 'thinking': 0},
        'seconds': 0.1,
      }

  run = staged.Run(video, workspace, status=lambda message: None, channel=Scripted())
  units = [{'id': f'U00000{s}', 'title': f'第{s}段', 'kind': '话题', 'start': s, 'end': s + 4} for s in (0, 4)]
  for unit in units:
    folder = run.dir / 'units' / unit['id']
    folder.mkdir(parents=True)
    (folder / 'body.md').write_text('## 正文\n\n## 画面\n无\n', encoding='utf-8')  # no items: both are sent back
    (folder / 'frames.md').write_text('（这个单元没有画面）\n', encoding='utf-8')
    run.record['turns'][f'W-{unit["id"]}'] = {'conversation': 'shared'}
  run.fix_run(units)
  assert len(sent) == 1 and sent[0][1] == 'shared' and sent[0][2] == 'model-medium'
  assert sent[0][0].startswith('程序检查了你在这个对话里写的几个单元')
  assert '===== U000000：「第0段」' in sent[0][0] and '===== U000004：「第4段」' in sent[0][0]
  assert '- **S0** `事实` `00:00:01` 甲。' in (run.dir / 'units/U000000/body.md').read_text(encoding='utf-8')
  assert '- **S0** `事实` `00:00:05` 乙。' in (run.dir / 'units/U000004/body.md').read_text(encoding='utf-8')
  assert set(run.record['fixes']) == {'W-U000000-fix1', 'W-U000004-fix1'}


class OneChannel(Channel):
  """A scripted agy that writes the whole summary in one reply, the pictures put where their time is."""

  def turn(self, prompt, workspace, log, *, conversation=None, model=None):
    self.prompts.append((prompt, conversation, model))
    shown = re.findall(r'^- #(\d+) `(\d\d:\d\d:\d\d)`', prompt.split('===== 画面清单 =====')[1], re.MULTILINE)
    blocks = ''
    for start in ('00:00:00', '00:00:04'):
      mine = [n for n, at in shown if (staged.seconds(at) < 4) == (start == '00:00:00')]
      second = staged.clock(staged.seconds(start) + 1)
      blocks += (
        f'===== U{start.replace(":", "")} =====\n## 正文\n- **S0** `事实` `{second}` {SAYS[start]}\n'
        f'- **S1** 展开 S0 `事实` `{second}` {ADDS[start]}\n\n## 画面\n'
        + ''.join(f'- #{n} 用在 S0：彩条\n' for n in mine)
        + '\n## 补截\n无\n\n'
      )
    reply = (
      '===== 单元表 =====\n## 单元\n- `00:00:00` 开场 | 话题 | 讲者说要讲什么\n- `00:00:04` 图表 | 演示 | 看图表\n\n'
      + blocks
      + f'===== 全局 =====\n{WHOLE}\n## 归属\n- U000000 L1\n- U000004 L1\n\n## 概要\n讲者用 U000004 演示了测试图。\n\n'
      '## 元信息\n- 类型：测试\n\n## 须知\n- 点名、签到、小测：无\n\n## 需确认\n无\n'
    )
    return {'conversation': conversation or 'one', 'response': reply, 'calls': 1, 'failed': 0, 'tools': 0} | {
      'tool_names': {},
      'denied': [],
      'usage': {'input': 10, 'cache_read': 5, 'output': 3, 'thinking': 2},
      'seconds': 0.1,
    }


def test_one_conversation_writes_the_whole_summary_and_is_checked_like_the_staged_run(sample_video, tmp_path):
  video, workspace = sample_video, tmp_path / 'my work'  # a space in the path, as in many a user's folder
  process_video(video, workspace, interval=2, max_frames=6, status=lambda message: None)
  channel = OneChannel()
  run = staged.Run(video, workspace, one=True, status=lambda message: None, channel=channel)
  target = run.go()
  assert len(channel.prompts) == 1 and channel.prompts[0][0].startswith('你在做视频总结，一个对话写完整篇')
  assert '## 八、前置部分' in channel.prompts[0][0]  # it takes every section of the rules
  # the sheets are named whole, spaces and all
  sheets = re.search(r'打开这些总图[^：]*：([^\n]+)', channel.prompts[0][0])[1].split('。')[0].split('、')
  assert sheets and all(Path(sheet).is_file() for sheet in sheets)
  text = target.read_text(encoding='utf-8')
  assert '- **S0** `事实` `00:00:01`' in text and '- **S0** `事实` `00:00:05`' in text
  assert '讲者用「图表」演示了测试图。' in text and run.record['whole_problems'] == []
  assert versions.listing(target)['current']['source'] == 'fake 一个对话'
  # each unit has its share of the pictures, with the numbers of the whole list
  whole = set(run.paths(run.dir / 'all'))
  shares = [set(run.paths(run.dir / 'units' / uid)) for uid in ('U000000', 'U000004')]
  assert whole and shares[0] | shares[1] == whole and not shares[0] & shares[1]
  # a staged run is not taken for the unfinished one-conversation run, nor the other way round
  (run.dir / 'imported').unlink()
  assert staged.Run(video, workspace, status=lambda message: None, channel=channel).dir != run.dir
  assert staged.Run(video, workspace, one=True, status=lambda message: None, channel=channel).dir == run.dir


def test_the_length_suggests_a_way_and_the_command_only_says_so(processed, monkeypatch):
  assert [staged.suggested(s * 60) for s in (10, 15, 20, 21, 30, 100)] == [
    'one',
    'one',
    'one',
    'staged',
    'staged',
    'staged',
  ]
  video, workspace = processed
  monkeypatch.setattr(staged.Run, 'go', lambda self, overwrite=False: self.record['mode'])
  said = []
  assert staged.summarize(video, workspace, status=said.append) == 'staged'  # a short video, still written in stages
  assert any('可以加 --one-conversation' in line for line in said)
  said.clear()
  assert staged.summarize(video, workspace, one=True, restart=True, status=said.append) == 'one'
  assert not any('建议分单元写' in line for line in said)


def test_the_api_channel_takes_the_model_api_settings_and_its_runs_are_its_own(processed, monkeypatch):
  video, workspace = processed
  seen = []
  monkeypatch.setattr(staged.Run, 'go', lambda self, overwrite=False: seen.append(self) or workspace)
  monkeypatch.setattr(staged_agy, 'prepare', lambda folder: None)
  assert cli.main(['summarize', str(video), '-o', str(workspace), '--staged']) == 0
  args = ['summarize', str(video), '-o', str(workspace), '--staged', '--channel', 'api', '--provider', 'openai']
  assert cli.main([*args, '--base-url', 'http://127.0.0.1:1/v1', '--model', 'm', '--effort', 'low']) == 0
  agy, api = seen
  assert api.channel.config == {
    'provider': 'openai',
    'base_url': 'http://127.0.0.1:1/v1',
    'model': 'm',
    'effort': 'low',
  }
  assert (api.record['channel'], api.record['model'], api.record['fix_model']) == ('模型 API', 'm', 'm')
  # neither is gone on with through the other channel
  assert agy.record['channel'] == 'agy' and api.dir != agy.dir


def test_what_the_model_copies_from_the_prompt_is_taken_out_of_the_body():
  text = '## 正文\n\n- **S1** 甲\n  - 子行：乙\n  - 画面读出（上半、左下）：丙\n\n## 画面\n\n- #1 用在 S1：图。读出（上半）：丁\n'
  assert (
    staged.clean(text)
    == '## 正文\n\n- **S1** 甲\n  - 乙\n  - 画面：丙\n\n## 画面\n\n- #1 用在 S1：图。读出（上半）：丁\n'
  )
  # the model's own bracketed mark takes the program's form and is not marked again
  own = staged.clean('## 正文\n\n- **S1** 公式 `=1+MOD(INT(NOW()*86400/A$30), 3)` [AI 未核对]，图上 【AI 未核对】\n')
  marked, count = staged.mark_unchecked(own)
  assert count == 0 and marked.count('AI 未核对') == 2 and '`=1+MOD(INT(NOW()*86400/A$30), 3)`（AI 未核对）' in marked


def test_each_step_gets_its_sections_of_the_staged_rules():
  from importlib import resources

  assert '## 四、单元树' in staged.rules('W') and '## 八、前置部分' not in staged.rules('W')
  assert staged.rules('M3').startswith('## 七、') and '## 八、前置部分' in staged.rules('M3')
  text = resources.files('video_agent').joinpath('prompts/staged.md').read_text('utf-8')
  sections = set(re.findall(r'^## ([一二三四五六七八九十])、', text, re.MULTILINE))
  assert sections == set(''.join(staged.RULES.values()))  # every section goes to some step, and each step's exist


def test_the_pictures_given_are_those_of_the_set_in_use_with_slides_in_place_of_screen_pages(processed):
  video, workspace = processed
  run = staged.Run(video, workspace, channel=Channel())
  run.samples.mkdir(parents=True, exist_ok=True)
  (run.samples / 'gray.raw').write_bytes(bytes(staged.GRAY[0] * staged.GRAY[1]) * 4)  # 20 s, nothing changing
  run.manifest = run.manifest | {
    'screen_pages': [{'time_s': 3, 'path': 'frames/screen/page-1.jpg'}],
    'slide_extraction': {'slides': [{'time_s': 9, 'path': 'slides/slide-1.jpg'}]},
    'extra_frames': ['frames/extra/frame-00-00-19.jpg'],
  }
  found = [(second, kind, path.name) for second, kind, path in run.pictures_in(0, 20) if kind != '补帧']
  assert found == [(9, '课件', 'slide-1.jpg'), (19, '补截', 'frame-00-00-19.jpg')]


def test_a_run_left_for_a_new_one_does_not_come_back_once_the_new_one_is_saved(tmp_path):
  def run(name, saved):
    folder = tmp_path / staged.FOLDER / name
    folder.mkdir(parents=True)
    (folder / 'run.json').write_text('{"mode": "one", "channel": "chat"}', encoding='utf-8')
    if saved:
      (folder / 'imported').write_text('', encoding='utf-8')
    return folder

  left = run('2026-01-01 10-00-00', saved=False)
  assert staged.open_run(tmp_path, 'one', 'chat') == left
  run('2026-01-01 11-00-00', saved=True)
  assert staged.open_run(tmp_path, 'one', 'chat') is None


def test_notices_are_grouped_by_kind():
  grouped = '### 点名、签到、小测\n无\n\n### 课程要求\n- `00:01:00` 四次实验都要做\n- `00:02:00` 读第 3 章\n'
  assert summary_data.notices(grouped) == [
    {'kind': '点名、签到、小测', 'items': []},
    {'kind': '课程要求', 'items': ['`00:01:00` 四次实验都要做', '`00:02:00` 读第 3 章']},
  ]
  assert summary_data.notices('- 点名、签到、小测：无\n- 课程要求：读第 3 章') == [
    '点名、签到、小测：无',
    '课程要求：读第 3 章',
  ]  # written before the kinds were asked for


def test_a_summarys_data_still_counts_when_a_path_is_written_anew_in_both(tmp_path):
  data = _data()
  target = tmp_path / '总结.md'
  versions.save(target, summary_data.markdown(data), data=data)
  for path in (target, versions.data_path(target)):  # as relocation.py writes a moved video's path, digest untouched
    path.write_text(path.read_text(encoding='utf-8').replace('视频：x', '视频：y'), encoding='utf-8')
  assert versions.data_of(target)['video'] == '视频：y'
  target.write_text(target.read_text(encoding='utf-8') + '\n手改的一行\n', encoding='utf-8')
  assert versions.data_of(target) is None
