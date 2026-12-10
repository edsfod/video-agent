// Finding and running programs: the Video Agent CLI (the bundled one, this checkout's, or one on PATH), agy, the shells
// for the terminal, and the licence files.

const { app } = require('electron');
const { execFileSync, spawn } = require('node:child_process');
const path = require('node:path');
const fs = require('node:fs');
const { loadSettings } = require('./settings');

const VERSION = app.getVersion(); // package.json, kept equal to the CLI version
// Last resort in development when no CLI is installed: the release wheel through uvx (needs uv, not git).
const UVX_CLI = [
  'uvx', '--from',
  `https://github.com/edsfod/video-agent/releases/download/v${VERSION}/video_agent-${VERSION}-py3-none-any.whl`,
  'video-agent',
];

// An .exe first (started without a shell), then a .cmd or .bat; where.exe may list first a file with no extension that
// only Git Bash runs, or a .cmd before the .exe beside it.
function which(name) {
  try {
    const found = execFileSync('where.exe', [name], { encoding: 'utf8', windowsHide: true }).split(/\r?\n/).filter(Boolean);
    return found.find((file) => /\.exe$/i.test(file)) || found.find((file) => /\.(cmd|bat|com)$/i.test(file)) || found[0] || null;
  } catch {
    return null;
  }
}

// The frozen CLI shipped in the installer (resources/cli), with Python, ffmpeg and yt-dlp inside.
function bundledCli() {
  const file = path.join(process.resourcesPath, 'cli', 'video-agent.exe');
  return app.isPackaged && fs.existsSync(file) ? file : null;
}

// In development, the CLI of this checkout (uv's editable install in .venv), so the window and the code it calls
// match; an installed Video Agent's CLI on PATH may be older. CI has no .venv and installs the checkout on PATH.
function sourceCli() {
  const file = path.resolve(__dirname, '..', '..', '.venv', 'Scripts', 'video-agent.exe');
  return !app.isPackaged && fs.existsSync(file) ? file : null;
}

// Settings first, then the bundled CLI (packaged) or this checkout's (development), then one on PATH.
function cliCommand() {
  const custom = loadSettings().cli.trim();
  if (custom) return splitCommand(custom);
  const own = bundledCli() || sourceCli();
  if (own) return [own];
  return which('video-agent') ? ['video-agent'] : UVX_CLI;
}

// Child processes and terminals see the app's own CLI as `video-agent`, so shells can run it too.
function childEnv(extra = {}) {
  /** @type {Record<string, string | undefined>} */
  const env = { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1', ...extra };
  // AutoSlides Extractor downloaded from the settings, unless the user's own AUTOSLIDES_EXTRACTOR says otherwise.
  const extractor = !env.AUTOSLIDES_EXTRACTOR && require('./extractor').downloaded();
  if (extractor) env.AUTOSLIDES_EXTRACTOR = extractor;
  const own = bundledCli() || sourceCli();
  if (own) {
    // The copy is a plain object with Windows' own spelling (usually `Path`); adding `PATH` beside it would give the
    // child two entries, and node-pty's terminal would read the old one.
    const key = Object.keys(env).find((name) => name.toUpperCase() === 'PATH') || 'PATH';
    env[key] = `${path.dirname(own)};${env[key] || ''}`;
  }
  return env;
}

function splitCommand(text) {
  return (text.match(/"[^"]*"|\S+/g) || []).map((part) => part.replace(/^"|"$/g, ''));
}

// PRIVACY.md, the licence and the third-party notices: where the installer puts them, or in the source tree (where
// the notices exist only after a CLI build).
function aboutFiles() {
  const root = path.resolve(__dirname, '..', '..');
  const found = (file) => (fs.existsSync(file) ? file : null);
  if (!app.isPackaged) {
    const notices = path.join(root, 'build', 'cli', 'video-agent', 'THIRD-PARTY-NOTICES.txt');
    return { privacy: path.join(root, 'PRIVACY.md'), license: found(path.join(root, 'LICENSE')), notices: found(notices) };
  }
  return {
    privacy: path.join(process.resourcesPath, 'PRIVACY.md'),
    license: found(path.join(process.resourcesPath, 'LICENSE.txt')),
    notices: found(path.join(path.dirname(process.execPath), 'THIRD-PARTY-NOTICES.txt')),
  };
}

function shells() {
  const found = [];
  const add = (id, label, file, args = []) => file && found.push({ id, label, file, args });
  add('pwsh', 'PowerShell 7', which('pwsh.exe'), ['-NoLogo']);
  add('powershell', 'Windows PowerShell', which('powershell.exe'), ['-NoLogo']);
  add('cmd', '命令提示符', which('cmd.exe'));
  const git = which('git.exe');
  const bash = [
    git && path.resolve(path.dirname(git), '..', 'bin', 'bash.exe'),
    'C:\\Program Files\\Git\\bin\\bash.exe',
  ].find((candidate) => candidate && fs.existsSync(candidate));
  add('gitbash', 'Git Bash', bash, ['--login', '-i']);
  return found;
}

// Programs are started directly when they resolve to an .exe, so arguments need no cmd.exe quoting. A .cmd or .bat
// shim needs cmd.exe; then arguments are quoted, and prompts always travel through stdin, never as arguments.
function launch(command, args) {
  const found = path.isAbsolute(command) ? command : which(command);
  if (found && /\.exe$/i.test(found)) return { file: found, args, shell: false };
  return { file: quote(found || command), args: args.map(quote), shell: true };
}

// cmd.exe quoting for .cmd shims. cmd.exe still expands %NAME% inside quotes; such arguments are not supported.
function quote(value) {
  const text = String(value);
  if (/^[\w\-.:\\/=@+,]+$/.test(text)) return text;
  return `"${text.replace(/"/g, '""')}"`;
}

function runToEnd(command, args, stdin) {
  return new Promise((resolve) => {
    const run = launch(command, args);
    const child = spawn(run.file, run.args, {
      shell: run.shell,
      windowsHide: true,
      env: childEnv(),
    });
    child.stdin.end(stdin ?? '');
    let out = '';
    let err = '';
    child.stdout.setEncoding('utf8'); // as in startJob (jobs.js)
    child.stderr.setEncoding('utf8');
    child.stdout.on('data', (text) => (out += text));
    child.stderr.on('data', (text) => (err += text));
    child.on('error', (error) => resolve({ code: -1, out, err: error.message }));
    child.on('close', (code) => resolve({ code, out, err }));
  });
}

module.exports = { VERSION, aboutFiles, bundledCli, childEnv, cliCommand, launch, runToEnd, shells, which };
