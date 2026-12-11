"""Other agent command lines as channels of the staged summary (docs/staged-design.md): claude, codex, pi, grok,
hermes and dsh. One turn is one run of the program in the video folder, in a new conversation or one it goes on with,
with its own system prompt and, as far as each program allows, only the tool that opens a picture: none of them is left
able to run commands or write files. What each takes and prints was read from the version named at its class."""

import json
import os
import re
import shutil
import subprocess
import threading
import time
import tomllib
import uuid
from pathlib import Path

from . import files
from .staged_agy import ChannelError, ModelError

DEFAULT = '默认模型'  # no model named: the program's own
LIMIT_S = 1800


def _system(tool):
  # One line: it goes on the command line, and some programs are .cmd files, where a line break would cut it.
  return (
    f'你按用户的指令读材料和图片，然后用中文回答。消息里说的 view_file 就是你的 {tool}；互不依赖的文件在同一步里一起打开。'
    '回答就是最终结果，不写文件，不运行命令。'
  )


def _usage(input=0, cache_read=0, output=0, thinking=0):
  return {'input': input, 'cache_read': cache_read, 'output': output, 'thinking': thinking}


def _events(stdout):
  for line in stdout.splitlines():
    try:
      event = json.loads(line)
    except ValueError:
      continue
    if isinstance(event, dict):
      yield event


class Channel:
  """One of the programs below, with the model and thinking level every turn is run with (None: the program's own
  default). The levels are each program's; it says so itself when it does not know one."""

  NAME = PROGRAM = TOOL = INSTALL = ''

  def __init__(self, model=None, effort=None):
    self.MODEL = self.FIX_MODEL = model or DEFAULT
    self.effort = effort

  def program(self):
    return shutil.which(self.PROGRAM)

  def turn(self, prompt, workspace, log, *, conversation=None, model=None):
    """One turn, with the same result as staged_agy.turn. Raises ChannelError when the turn does not finish."""
    program = self.program()
    if not program:
      raise ModelError(f'找不到 {self.NAME}：{self.INSTALL}')
    began = time.time()
    workspace, log = Path(workspace).resolve(), Path(log).resolve()
    log.parent.mkdir(parents=True, exist_ok=True)
    folder = log.parent.parent / 'conversations'
    folder.mkdir(parents=True, exist_ok=True)
    model = None if model in (None, DEFAULT) else model
    args, stdin = self.command(prompt, workspace, folder, conversation, model)
    env = {k: v for k, v in os.environ.items() if k != 'CLAUDECODE'} | self.env()
    stdout, stderr, code = _run([program, *args], stdin, workspace, env)
    with open(log, 'a', encoding='utf-8', newline='\n') as out:
      out.write(f'===== {time.strftime("%H:%M:%S")} {self.NAME} {model or DEFAULT}\n{stdout}')
      if stderr.strip():
        out.write('--- stderr\n' + stderr[-2000:] + '\n')
    found = self.parse(stdout, stderr, code, folder, conversation)
    found |= self.usage(program, env, folder, found['conversation'])
    names = found.get('tool_names', {})
    return {
      'conversation': found['conversation'],
      'response': found['response'],
      'calls': found.get('calls', 1),
      'failed': 0,
      'tools': sum(names.values()),
      'tool_names': names,
      'denied': found.get('denied', []),
      'usage': found.get('usage') or _usage(),
      'seconds': round(time.time() - began, 1),
    }

  def env(self):
    return {}

  def usage(self, program, env, folder, conversation):
    """Fields of the result asked of the program after the turn, for one whose output does not carry them."""
    return {}

  def command(self, prompt, workspace, folder, conversation, model):
    """(arguments, what goes to stdin or None)."""
    raise NotImplementedError

  def parse(self, stdout, stderr, code, folder, conversation):
    """{'conversation', 'response', 'calls', 'tool_names', 'usage'} from what the program printed."""
    raise NotImplementedError

  def failed(self, said, code=None):
    said = ' '.join(str(said or '').split())[-400:] or f'退出码 {code}，没有给出原因'
    return ChannelError(f'{self.NAME} 没有完成：{said}')


def _run(command, stdin, workspace, env):
  process = subprocess.Popen(
    command,
    stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    cwd=workspace,
    env=env,
    text=True,
    encoding='utf-8',
    errors='replace',
    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
  )
  try:
    stdout, stderr = process.communicate(stdin, timeout=LIMIT_S)
  except subprocess.TimeoutExpired as error:
    if os.name == 'nt':  # a .cmd file's program is a child of it, which kill() alone would leave running
      subprocess.run(['taskkill', '/T', '/F', '/PID', str(process.pid)], check=False, capture_output=True)
    process.kill()
    process.communicate()
    raise ChannelError(f'{LIMIT_S // 60} 分钟没有回答，已停止这一轮') from error
  return stdout, stderr, process.returncode


class _Messages(Channel):
  """A program that prints events in the shape of Anthropic's messages and ends with a `result` event."""

  def parse(self, stdout, stderr, code, folder, conversation):
    result, calls, names = None, set(), {}
    for event in _events(stdout):
      if event.get('type') == 'result':
        result = event
      elif event.get('type') == 'assistant':
        message = event.get('message') or {}
        calls.add(message.get('id'))
        for block in message.get('content') or []:
          if block.get('type') == 'tool_use':
            names[block.get('name')] = names.get(block.get('name'), 0) + 1
    if not result or result.get('is_error'):
      said = (result or {}).get('result') or stderr or (result or {}).get('subtype')
      if 'selected model' in str(said):
        raise ModelError(f'{self.NAME} 用不了这个模型：{said}')
      raise self.failed(said, code)
    used = result.get('usage') or {}
    thinking = (used.get('output_tokens_details') or {}).get('thinking_tokens') or 0
    return {
      'conversation': result.get('session_id') or conversation,
      'response': result.get('result') or '',
      'calls': len(calls) or 1,
      'tool_names': names,
      'denied': [d.get('tool_name') for d in result.get('permission_denials') or []],
      'usage': _usage(
        (used.get('input_tokens') or 0) + (used.get('cache_creation_input_tokens') or 0),
        used.get('cache_read_input_tokens') or 0,
        (used.get('output_tokens') or 0) - thinking,
        thinking,
      ),
    }


class Claude(_Messages):
  """Claude Code 2.1.310. No settings of the user's are read, so no hooks, MCP servers, skills or CLAUDE.md come
  along; the login is used. Read is its only tool, and without a permission it opens files under the folder it runs
  in."""

  NAME = PROGRAM = 'claude'
  TOOL = 'Read'
  INSTALL = '安装 Claude Code 并登录'

  def env(self):
    # on a subscription login it adds its advisor tool by itself, which calls a second model
    return {'CLAUDE_CODE_DISABLE_AUTO_MEMORY': '1', 'CLAUDE_CODE_DISABLE_ADVISOR_TOOL': '1'}

  def command(self, prompt, workspace, folder, conversation, model):
    args = ['-p', '--output-format', 'stream-json', '--verbose', '--system-prompt', _system(self.TOOL)]
    args += ['--tools', self.TOOL, '--strict-mcp-config', '--setting-sources', '', '--disable-slash-commands']
    args += ['--model', model] if model else []
    args += ['--effort', self.effort] if self.effort else []
    args += ['--resume', conversation] if conversation else []
    return args, prompt


class Grok(_Messages):
  """Grok 1.0.46. What it would take from Claude Code and Cursor (rules, skills, MCP servers) is switched off, and its
  gateway to MCP tools is removed, so read_file is all the model is given."""

  NAME = PROGRAM = 'grok'
  TOOL = 'read_file'
  INSTALL = '安装 Grok 命令行，运行 grok login 登录'

  def env(self):
    kinds = ('AGENTS', 'HOOKS', 'MCPS', 'RULES', 'SKILLS')
    return {f'GROK_{other}_{kind}_ENABLED': 'false' for other in ('CLAUDE', 'CURSOR') for kind in kinds}

  def command(self, prompt, workspace, folder, conversation, model):
    asked = folder / f'grok-{uuid.uuid4().hex}.txt'
    files.write_text(asked, prompt)
    args = ['--output-format', 'streaming-messages-json', '--system-prompt-override', _system(self.TOOL)]
    args += ['--tools', self.TOOL, '--disallowed-tools', 'search_tool,use_tool', '--deny', 'MCPTool']
    args += ['--no-subagents', '--no-plan', '--disable-web-search', '--permission-mode', 'dontAsk']
    args += ['--model', model] if model else []
    args += ['--reasoning-effort', self.effort] if self.effort else []
    args += ['--resume', conversation] if conversation else ['--session-id', str(uuid.uuid4())]
    return args + ['--prompt-file', str(asked)], None


class Codex(Channel):
  """Codex 0.177.0. Neither its shell nor its sub-agents are on, and its sandbox is read-only, so the tool it has for
  writing files writes nothing. It is given its own list of models, changed so that view_image is a tool of its own
  and no script environment is on. The user's config is not read, apart from the address of its backend; the login is.
  Nor does a turn carry this computer's skills, permissions or environment."""

  NAME = PROGRAM = 'codex'
  TOOL = 'view_image'
  INSTALL = '安装 Codex 命令行并登录'
  OFF = (
    'shell_tool',
    'unified_exec',
    'plugins',
    'multi_agent',
    'image_generation',
    'browser_use',
    'in_app_browser',
    'computer_use',
    'apps',
    'skill_search',
    'sleep_tool',
    'hooks',
    'goals',
  )
  # Settings that keep text out of every turn. A version that does not know one of them, or the list of models, stops
  # before it asks the model, so the turn is run again without it.
  QUIET = (
    'include_permissions_instructions',
    'include_apps_instructions',
    'include_collaboration_mode_instructions',
    'include_environment_context',
    'skills.include_instructions',
  )

  def __init__(self, model=None, effort=None):
    super().__init__(model, effort)
    self.unknown = set()
    self.listed, self.listing = False, threading.Lock()

  def turn(self, prompt, workspace, log, **how):
    with self.listing:  # units are written side by side; one of them fetches
      if not self.listed:
        _codex_fetch_models(self.program())
        self.listed = True
    while True:
      try:
        return super().turn(prompt, workspace, log, **how)
      except ChannelError as error:
        refused = re.search(r'unknown configuration field `([^`]+)`', str(error))
        if not refused or refused[1] not in (*self.QUIET, 'model_catalog_json'):
          raise
        self.unknown.add(refused[1])

  def command(self, prompt, workspace, folder, conversation, model):
    system = folder / 'codex-system.md'
    files.write_text(system, _system(self.TOOL) + '\n')
    args = ['--json', '--skip-git-repo-check', '--ignore-user-config', '--ignore-rules']
    for setting in (
      f'model_instructions_file={json.dumps(str(system))}',
      'sandbox_mode="read-only"',
      'approval_policy="never"',
      'project_doc_max_bytes=0',
      'web_search="disabled"',
      'features.multi_agent_v2=false',
      'agents.enabled=false',
      *(f'{name}=false' for name in self.QUIET if name not in self.unknown),
    ):
      args += ['-c', setting]
    if address := _codex_address():
      args += ['-c', f'chatgpt_base_url={json.dumps(address)}']
    if 'model_catalog_json' not in self.unknown and (listed := _codex_models(folder)):
      args += ['-c', f'model_catalog_json={json.dumps(str(listed))}']
    for feature in self.OFF:
      args += ['--disable', feature]
    args += ['-m', model] if model else []
    args += ['-c', f'model_reasoning_effort={json.dumps(self.effort)}'] if self.effort else []
    return (['exec', 'resume', *args, conversation, '-'] if conversation else ['exec', *args, '-']), prompt

  def parse(self, stdout, stderr, code, folder, conversation):
    thread, said, total, error, names = conversation, None, None, None, {}
    for event in _events(stdout):
      kind = event.get('type')
      if kind == 'thread.started':
        thread = event.get('thread_id')
      elif kind == 'item.completed':
        item = event.get('item') or {}
        if item.get('type') == 'agent_message':
          said = item.get('text')
        elif item.get('type') not in ('reasoning', 'error'):
          names[item.get('type')] = names.get(item.get('type'), 0) + 1
      elif kind == 'turn.completed':
        total = event.get('usage') or {}
      elif kind in ('turn.failed', 'error'):
        error = (event.get('error') or {}).get('message') or event.get('message')
    if total is None or said is None:
      if 'model' in str(error) and ('not supported' in str(error) or 'does not exist' in str(error)):
        raise ModelError(f'codex 用不了这个模型：{error}')
      raise self.failed(error or stderr, code)
    # The usage it reports is the whole conversation's: this turn's is what was added since the last one.
    kept = folder / f'codex-{thread}.json'
    before = json.loads(kept.read_text(encoding='utf-8')) if kept.is_file() else {}
    files.write_text(kept, json.dumps(total) + '\n')

    def added(field):
      return max(0, (total.get(field) or 0) - (before.get(field) or 0))

    cached, thinking = added('cached_input_tokens'), added('reasoning_output_tokens')
    return {
      'conversation': thread,
      'response': said,
      'tool_names': names,
      'usage': _usage(added('input_tokens') - cached, cached, added('output_tokens') - thinking, thinking),
    }


def _codex_home():
  return Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')


def _codex_fetch_models(program):
  """Codex given a list of models fetches none, so one older than a day is fetched first; no model is asked."""
  cache = _codex_home() / 'models_cache.json'
  if not program or (cache.is_file() and time.time() - cache.stat().st_mtime < 86400):
    return
  try:
    subprocess.run(
      [program, 'debug', 'models'],
      stdin=subprocess.DEVNULL,
      capture_output=True,
      timeout=60,
      check=False,
      creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
  except (OSError, subprocess.TimeoutExpired):
    pass  # the old list, or none, does


def _codex_models(folder):
  """Codex's list of models with every tool called directly, written into `folder`; None when this computer has no
  list. As served, view_image is called from code in a script environment, whose tool definitions are several times as
  long."""
  direct = {
    'tool_mode': None,
    'multi_agent_version': None,
    'experimental_supported_tools': [],
    'supports_search_tool': False,
  }
  try:
    models = json.loads((_codex_home() / 'models_cache.json').read_text(encoding='utf-8'))['models']
    text = json.dumps({'models': [model | direct for model in models]})
  except (OSError, ValueError, KeyError, TypeError):
    return None
  path = Path(folder) / 'codex-models.json'
  if not path.is_file() or path.read_text(encoding='utf-8') != text:
    files.write_text(path, text)
  return path


def _codex_address():
  """The backend address the user's config names, or None. Without it a run that ignores the config would go around
  the address the user chose."""
  try:
    return tomllib.loads((_codex_home() / 'config.toml').read_text(encoding='utf-8-sig')).get('chatgpt_base_url')
  except (OSError, ValueError):
    return None


class Pi(Channel):
  """pi 0.99.1: no extensions, skills, prompt templates or context files; read is its only tool."""

  NAME = PROGRAM = 'pi'
  TOOL = 'read'
  INSTALL = '安装 pi，在里面用 /login 登录'

  def command(self, prompt, workspace, folder, conversation, model):
    args = ['-p', '--mode', 'json', '--system-prompt', _system(self.TOOL), '--tools', self.TOOL]
    args += ['--no-extensions', '--no-skills', '--no-context-files', '--no-prompt-templates']
    args += ['--session-id', conversation or str(uuid.uuid4())]
    # relative to the video folder, which it runs in: a .cmd file takes no path with & or ^ in it
    args += ['--session-dir', os.path.relpath(folder / 'pi', workspace)]
    args += ['--model', model] if model else []
    args += ['--thinking', self.effort] if self.effort else []
    return args, prompt

  def parse(self, stdout, stderr, code, folder, conversation):
    session, said, error, calls, names, used = conversation, None, None, 0, {}, _usage()
    for event in _events(stdout):
      if event.get('type') == 'session':
        session = event.get('id')
      message = event.get('message') or {}
      if event.get('type') != 'message_end' or message.get('role') != 'assistant':
        continue
      calls += 1
      tokens = message.get('usage') or {}
      used['input'] += (tokens.get('input') or 0) + (tokens.get('cacheWrite') or 0)
      used['cache_read'] += tokens.get('cacheRead') or 0
      used['output'] += tokens.get('output') or 0
      for block in message.get('content') or []:
        if block.get('type') == 'toolCall':
          names[block.get('name')] = names.get(block.get('name'), 0) + 1
      said = ''.join(block.get('text', '') for block in message.get('content') or [] if block.get('type') == 'text')
      error = message.get('errorMessage') if message.get('stopReason') in ('error', 'aborted') else None
    if error or not said:  # it exits with 0 when the model could not be reached
      raise self.failed(error or stderr, code)
    return {'conversation': session, 'response': said, 'calls': calls, 'tool_names': names, 'usage': used}


class Hermes(Channel):
  """Hermes Agent 1.0.0: the vision toolset alone, which is one tool, and none of the user's rules, memory or skills.
  It takes no system prompt, so the instructions head the first message. What it used is read from its record of
  the conversation after the turn."""

  NAME = PROGRAM = 'hermes'
  TOOL = 'vision_analyze'
  INSTALL = '安装 Hermes Agent 并配好模型'

  def env(self):
    return {'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8'}

  def command(self, prompt, workspace, folder, conversation, model):
    args = ['chat', '-Q', '--query-file', '-', '-t', 'vision', '--ignore-rules', '--source', 'tool']
    args += ['--model', model] if model else []
    args += ['--reasoning', self.effort] if self.effort else []
    args += ['--resume', conversation] if conversation else []
    return args, prompt if conversation else f'{_system(self.TOOL)}\n\n{prompt}'

  def parse(self, stdout, stderr, code, folder, conversation):
    found = [line.split(':', 1)[1].strip() for line in stderr.splitlines() if line.startswith('session_id:')]
    if code != 0 or not stdout.strip() or not (found or conversation):
      raise self.failed(stderr or stdout, code)
    return {'conversation': found[-1] if found else conversation, 'response': stdout.strip()}

  def usage(self, program, env, folder, conversation):
    record = folder / f'hermes-{uuid.uuid4().hex}.jsonl'
    kept = folder / f'hermes-{conversation}.json'
    export = [program, 'sessions', 'export', '--format', 'jsonl', '--session-id', conversation, str(record)]
    try:
      subprocess.run(export, env=env, check=True, capture_output=True, timeout=60)
      session = json.loads(record.read_text(encoding='utf-8').splitlines()[0])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
      return {}  # the turn is done all the same; only its usage stays unknown
    finally:
      record.unlink(missing_ok=True)  # it holds the whole conversation
    fields = ('input_tokens', 'cache_read_tokens', 'output_tokens', 'reasoning_tokens', 'api_call_count')
    total = {field: session.get(field) or 0 for field in fields}
    before = json.loads(kept.read_text(encoding='utf-8')) if kept.is_file() else {}
    files.write_text(kept, json.dumps(total) + '\n')
    new = {field: max(0, total[field] - before.get(field, 0)) for field in fields}
    return {
      'calls': new['api_call_count'] or 1,
      'usage': _usage(
        new['input_tokens'],
        new['cache_read_tokens'],
        new['output_tokens'] - new['reasoning_tokens'],
        new['reasoning_tokens'],
      ),
    }


class Dsh(Channel):
  """DeepSeek Harness 0.2.2-rc.5, whose command line comes with the desktop app. A patch over its headless profile
  takes away the shell, search, web, agent and skill tools; what it has left for writing is stopped by its read-only
  mode, which also leaves the folder's permissions as they are. It uses the key or login of that profile."""

  NAME = PROGRAM = 'dsh'
  TOOL = 'read_image（文本文件用 read）'
  INSTALL = '安装 DeepSeek Harness，给命令行配好 API 密钥或登录'
  OFF = (
    'tool-pwsh',
    'tool-bash',
    'tool-jobs',
    'tool-fs-search',
    'tool-skill',
    'tool-web',
    'tool-agent-team',
    'tool-subagent',
    'tool-subagent-fork',
    'tool-subagent-control',
    'tool-workflow',
    'tool-todo',
    'tool-goal',
    'tool-plugin-manager',
    'tool-working-directory',
    'plan-mode',
    'agent-instructions',
  )

  def program(self):
    found = shutil.which(self.PROGRAM)
    if found:
      return found
    for folder in _install_folders('DeepSeek Harness'):
      file = Path(folder) / 'resources' / 'runtime' / 'cli' / 'bin' / 'dsh.cmd'
      if file.is_file():
        return str(file)
    return None

  def command(self, prompt, workspace, folder, conversation, model):
    patch = folder / 'dsh.yml'
    entries = [{'id': 'system-prompt', 'config': {'personaPrefix': _system(self.TOOL)}}]
    entries += [{'id': name, 'disabled': True} for name in self.OFF]
    if model:  # 'model', or 'provider/model' for one of another provider
      provider, _, name = model.rpartition('/')
      entries.append(
        {'id': 'agent-default-model', 'config': {'provider': provider or 'deepseek-official', 'model': name}}
      )
    files.write_text(patch, json.dumps(entries, ensure_ascii=False, indent=1) + '\n')  # JSON is YAML
    args = ['--profile', 'headless', '--patch', os.path.relpath(patch, workspace), '--json']
    args += ['--permission-mode', 'read-only']
    args += ['--session-id', conversation] if conversation else []
    return args + ['-'], prompt

  def parse(self, stdout, stderr, code, folder, conversation):
    session, final, calls, names, used = conversation, None, 0, {}, _usage()
    for event in _events(stdout):
      kind = event.get('type')
      if kind == 'session':
        session = event.get('sessionId')
      elif kind == 'tool_call':
        names[event.get('tool')] = names.get(event.get('tool'), 0) + 1
      elif kind == 'status' and event.get('usage'):
        calls += 1
        tokens = event['usage']
        used['input'] += (tokens.get('inputTokens') or 0) + (tokens.get('cacheWriteTokens') or 0)
        used['cache_read'] += tokens.get('cacheReadTokens') or 0
        used['output'] += tokens.get('outputTokens') or 0
      elif kind == 'final':
        final = event
    reason = (final or {}).get('reason') or {}
    if reason.get('kind') != 'completed':
      said = (reason.get('error') or {}).get('message') or stderr
      raise self.failed(said, code)
    return {
      'conversation': session,
      'response': final.get('text') or '',
      'calls': calls,
      'tool_names': names,
      'usage': used,
    }


def _install_folders(app):
  """Where an app may be installed: the folders its uninstall entries name (any drive), and the usual ones."""
  found = []
  if os.name == 'nt':
    import winreg

    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
      try:
        with winreg.OpenKey(hive, r'Software\Microsoft\Windows\CurrentVersion\Uninstall') as key:
          for index in range(winreg.QueryInfoKey(key)[0]):
            try:
              with winreg.OpenKey(key, winreg.EnumKey(key, index)) as entry:
                if app in str(winreg.QueryValueEx(entry, 'DisplayName')[0]):
                  found.append(str(winreg.QueryValueEx(entry, 'InstallLocation')[0]).strip('"'))
            except OSError:
              continue
      except OSError:
        continue
  for root in (
    os.environ.get('LOCALAPPDATA') and Path(os.environ['LOCALAPPDATA']) / 'Programs',
    os.environ.get('ProgramFiles'),
  ):
    if root:
      found.append(str(Path(root) / app))
  return [folder for folder in found if folder]


CHANNELS = {cls.NAME: cls for cls in (Claude, Codex, Pi, Grok, Hermes, Dsh)}


def found():
  """{channel name: the program it would run, or None}."""
  return {name: cls().program() for name, cls in CHANNELS.items()}
