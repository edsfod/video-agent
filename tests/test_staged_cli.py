"""The other command lines as channels (staged_cli.py): what each is run with, and what is read from what it prints."""

import json
import sys

import pytest

from video_agent import staged_agy, staged_cli


@pytest.fixture(autouse=True)
def codex_home(tmp_path, monkeypatch):
  monkeypatch.setenv('CODEX_HOME', str(tmp_path / 'codex-home'))
  return tmp_path / 'codex-home'


def lines(*events):
  return '\n'.join(json.dumps(event, ensure_ascii=False) for event in events)


def test_none_of_the_command_lines_is_left_a_shell_or_a_way_to_write(tmp_path):
  folder = tmp_path / 'conversations'
  folder.mkdir()
  said = {}
  for name, channel in staged_cli.CHANNELS.items():
    args, stdin = channel().command('提示', tmp_path, folder, None, None)
    said[name] = ' '.join(args)
    assert '提示' not in said[name]  # a summary's prompt is too long for a command line
    assert stdin is None or stdin.endswith('提示')
  assert '--tools Read --strict-mcp-config --setting-sources ' in said['claude']
  assert 'sandbox_mode="read-only"' in said['codex'] and '--disable shell_tool' in said['codex']
  assert '--tools read ' in said['pi'] and '--no-extensions' in said['pi']
  assert '--tools read_file --disallowed-tools search_tool,use_tool' in said['grok']
  assert '-t vision' in said['hermes']
  assert '--permission-mode read-only' in said['dsh']
  off = {entry['id'] for entry in json.loads((folder / 'dsh.yml').read_text(encoding='utf-8')) if entry.get('disabled')}
  assert {'tool-pwsh', 'tool-bash', 'tool-web', 'tool-subagent'} <= off


def test_claude_s_result_is_read_and_a_failed_one_fails_the_turn(tmp_path):
  message = {'id': 'a', 'content': [{'type': 'tool_use', 'name': 'Read'}]}
  usage = {'input_tokens': 4, 'cache_creation_input_tokens': 6, 'cache_read_input_tokens': 20, 'output_tokens': 30}
  usage['output_tokens_details'] = {'thinking_tokens': 12}
  done = {'type': 'result', 'is_error': False, 'session_id': 's1', 'result': '好', 'usage': usage}
  found = staged_cli.Claude().parse(lines({'type': 'assistant', 'message': message}, done), '', 0, tmp_path, None)
  assert (found['conversation'], found['response'], found['tool_names']) == ('s1', '好', {'Read': 1})
  assert found['usage'] == {'input': 10, 'cache_read': 20, 'output': 18, 'thinking': 12}
  with pytest.raises(staged_agy.ChannelError, match='Not signed in'):
    staged_cli.Grok().parse(lines({'type': 'result', 'is_error': True}), 'Error: Not signed in.', 1, tmp_path, None)


def test_codex_s_usage_is_the_conversation_s_so_a_turn_counts_what_was_added(tmp_path):
  def turn(input_tokens, cached, output):
    usage = {'input_tokens': input_tokens, 'cached_input_tokens': cached, 'output_tokens': output}
    return lines(
      {'type': 'thread.started', 'thread_id': 't1'},
      {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': '好'}},
      {'type': 'turn.completed', 'usage': usage},
    )

  first = staged_cli.Codex().parse(turn(100, 40, 10), '', 0, tmp_path, None)
  second = staged_cli.Codex().parse(turn(250, 140, 25), '', 0, tmp_path, 't1')
  assert first['usage'] == {'input': 60, 'cache_read': 40, 'output': 10, 'thinking': 0}
  assert second['usage'] == {'input': 50, 'cache_read': 100, 'output': 15, 'thinking': 0}


def test_codex_goes_to_the_address_the_user_s_config_names(tmp_path, codex_home):
  said = lambda: ' '.join(staged_cli.Codex().command('写', tmp_path, tmp_path, None, None)[0])
  assert 'chatgpt_base_url' not in said() and 'include_environment_context=false' in said()
  codex_home.mkdir()
  (codex_home / 'config.toml').write_text('chatgpt_base_url = "https://example.test/api/"\n', encoding='utf-8')
  assert '-c chatgpt_base_url="https://example.test/api/"' in said()


def test_codex_is_given_its_models_with_every_tool_called_directly(tmp_path, codex_home):
  command = lambda: ' '.join(staged_cli.Codex().command('写', tmp_path, tmp_path, None, None)[0])
  assert 'model_catalog_json' not in command()
  codex_home.mkdir()
  model = {'slug': 'm', 'tool_mode': 'code_mode_only', 'experimental_supported_tools': ['clock'], 'kept': 1}
  (codex_home / 'models_cache.json').write_text(json.dumps({'models': [model]}), encoding='utf-8')
  assert 'model_catalog_json=' in command()
  [given] = json.loads((tmp_path / 'codex-models.json').read_text(encoding='utf-8'))['models']
  assert (given['tool_mode'], given['experimental_supported_tools'], given['kept']) == (None, [], 1)


def test_a_codex_that_does_not_know_a_setting_is_run_again_without_it(tmp_path):
  script = (
    'import sys\n'
    "if 'include_apps_instructions=false' in sys.argv:\n"
    "  sys.exit('Error: unknown configuration field `include_apps_instructions` for -c/--config.')\n"
    'print(\'{"type": "item.completed", "item": {"type": "agent_message", "text": "好"}}\')\n'
    'print(\'{"type": "turn.completed", "usage": {}}\')\n'
  )

  class Fake(staged_cli.Codex):
    def program(self):
      return sys.executable

    def command(self, *given):
      return ['-X', 'utf8', '-c', script, *super().command(*given)[0]], given[0]

  channel = Fake()
  assert channel.turn('写', tmp_path, tmp_path / 'run' / 'log' / 'ONE.log')['response'] == '好'
  assert channel.unknown == {'include_apps_instructions'}


def test_pi_ends_well_even_when_the_model_could_not_be_reached(tmp_path):
  failed = {'role': 'assistant', 'content': [], 'stopReason': 'error', 'errorMessage': 'OAuth refresh failed'}
  with pytest.raises(staged_agy.ChannelError, match='OAuth refresh failed'):
    staged_cli.Pi().parse(lines({'type': 'message_end', 'message': failed}), '', 0, tmp_path, 'c')


def test_dsh_s_events_give_the_answer_and_each_step_s_usage(tmp_path):
  step = {'type': 'status', 'phase': 'step_end', 'usage': {'inputTokens': 7, 'outputTokens': 2, 'cacheReadTokens': 3}}
  events = lines(
    {'type': 'session', 'sessionId': 'session-1'},
    {'type': 'tool_call', 'tool': 'read_image'},
    step,
    step,
    {'type': 'final', 'reason': {'kind': 'completed'}, 'text': '好'},
  )
  found = staged_cli.Dsh().parse(events, '', 0, tmp_path, None)
  assert (found['conversation'], found['response'], found['calls']) == ('session-1', '好', 2)
  assert found['usage'] == {'input': 14, 'cache_read': 6, 'output': 4, 'thinking': 0}


def test_a_turn_runs_the_program_in_the_video_folder_and_keeps_its_log(tmp_path):
  script = "import os,sys; print(sys.stdin.read()); print(os.getcwd()); print('session_id: s9', file=sys.stderr)"

  class Fake(staged_cli.Hermes):
    def program(self):
      return sys.executable

    def command(self, prompt, workspace, folder, conversation, model):
      return ['-X', 'utf8', '-c', script], prompt

    def usage(self, *_):
      return {}

  log = tmp_path / 'run' / 'log' / 'ONE.log'
  found = Fake().turn('写总结', tmp_path, log)
  assert found['conversation'] == 's9' and found['response'].splitlines() == ['写总结', str(tmp_path.resolve())]
  assert '写总结' in log.read_text(encoding='utf-8')


def test_a_program_that_is_not_there_stops_the_run(tmp_path, monkeypatch):
  monkeypatch.setattr(staged_cli.shutil, 'which', lambda name: None)
  with pytest.raises(staged_agy.ModelError, match='找不到 claude'):
    staged_cli.Claude().turn('写', tmp_path, tmp_path / 'run' / 'log' / 'ONE.log')


@pytest.mark.parametrize(
  ('name', 'given'),
  [
    ('claude', '--effort high'),
    ('codex', 'model_reasoning_effort="high"'),
    ('pi', '--thinking high'),
    ('grok', '--reasoning-effort high'),
    ('hermes', '--reasoning high'),
  ],
)
def test_the_thinking_level_goes_to_each_command_line_in_its_own_words(tmp_path, name, given):
  for conversation in (None, 'c1'):
    args, _ = staged_cli.CHANNELS[name](None, 'high').command('写', tmp_path, tmp_path, conversation, None)
    assert given in ' '.join(args)
  assert given not in ' '.join(staged_cli.CHANNELS[name]().command('写', tmp_path, tmp_path, None, None)[0])
