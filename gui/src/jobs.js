// Running the queue's tasks (tasks.js holds the queue): each kind's CLI command line, cookies for a download, and what
// follows a finished task.

const { spawn } = require('node:child_process');
const path = require('node:path');
const fs = require('node:fs');
const shared = require('./shared');
const { send } = shared;
const accounts = require('./accounts');
const chatRounds = require('./chat-rounds');
const { TaskQueue, DEFAULT_LIMITS } = require('./tasks');
const { cookiesDir, loadSettings } = require('./settings');
const { childEnv, cliCommand, launch } = require('./programs');
const { updateTray } = require('./window');

/**
 * @param {string} id
 * @param {string} command
 * @param {string[]} args
 * @param {{ cwd?: string, stdin?: string, env?: Record<string, string>, title?: string, prompt?: string, onClose?: () => void }} [options]
 */
function startJob(id, command, args, { cwd, stdin, env, title = id, prompt, onClose } = {}) {
  const run = launch(command, args);
  const log = shared.logs.job(id, { title, command: [command, ...args], cwd, ...(prompt ? { prompt } : {}) });
  // stdin is a pipe only when there is something to send (checked below).
  const child = /** @type {import('node:child_process').ChildProcessWithoutNullStreams} */ (spawn(run.file, run.args, {
    cwd,
    shell: run.shell,
    windowsHide: true,
    env: childEnv(env),
    stdio: [stdin === undefined ? 'ignore' : 'pipe', 'pipe', 'pipe'],
  }));
  shared.jobs.set(id, { child, title });
  if (stdin !== undefined) child.stdin.end(stdin);
  const relay = (stream) => (text) => {
    log.write(text);
    shared.queue.output(id, stream, text);
    send('job:output', { id, stream, text });
  };
  // Decoded across chunks: a character split between two chunks would otherwise come out as two U+FFFD.
  child.stdout.setEncoding('utf8');
  child.stderr.setEncoding('utf8');
  child.stdout.on('data', relay('stdout'));
  child.stderr.on('data', relay('stderr'));
  child.on('error', (error) => {
    log.write(`${error.message}\n`);
    shared.queue.output(id, 'stderr', `${error.message}\n`);
    send('job:output', { id, stream: 'stderr', text: `${error.message}\n` });
  });
  child.on('close', (code) => {
    onClose?.();
    shared.jobs.delete(id);
    log.close(code);
    shared.queue.exited(id, code);
  });
}

function stopJob(id) {
  const job = shared.jobs.get(id);
  if (job) spawn('taskkill', ['/PID', String(job.child.pid), '/T', '/F'], { windowsHide: true });
}

// The CLI arguments of each kind of task. The workspace is fixed when the task is added.
function cliArgs(task) {
  const out = ['-o', task.workspace];
  switch (task.kind) {
    case 'download': {
      // A followed list's new videos: the collection knows the list and the folder.
      if (task.update) return ['collection', 'update', task.update, ...out, '--json'];
      const args = ['download', task.url, '-o', path.join(task.workspace, '下载'), '--json'];
      if (task.playlist) args.push('--playlist');
      if (task.collection) args.push('--collection', task.collection, '--workspace', task.workspace);
      if (task.follow) args.push('--follow');
      if (task.auto) args.push('--auto');
      return args;
    }
    case 'process': {
      // Processing asked for in the window always runs again.
      const args = ['process', task.video, ...out, '--json', '--force', '--frame-interval', String(task.interval)];
      if (task.maxFrames) args.push('--max-frames', String(task.maxFrames));
      if (task.bcut) args.push('--asr', 'bcut', '--allow-remote-asr'); // the user's BCut setting, on by default
      // AutoSlides Extractor finds the screen pages where the CLI finds it, unless turned off in the window.
      if (loadSettings().extractor === false) args.push('--no-extract-slides');
      if (task.screenRegion) args.push('--screen-region', task.screenRegion);
      if (task.subtitles) args.push('--subtitles', task.subtitles);
      if (task.slidesFolder) args.push('--slides', task.slidesFolder);
      return args;
    }
    case 'frame':
      return ['frame', task.video, ...task.times, ...out];
    case 'compress':
      return ['compress', task.video, '--json'];
    case 'collection': {
      const args = ['summarize', '--collection', task.collection, ...out];
      if (task.model) args.push('--model', task.model);
      if (task.effort) args.push('--effort', task.effort);
      if (task.template) args.push('--template', task.template);
      if (task.guide) args.push('--guide');
      if (task.request) args.push('--request', task.request);
      if (task.overwrite) args.push('--overwrite');
      return args;
    }
    case 'summary': {
      const args = ['summarize', task.video, ...out];
      if (task.model) args.push('--model', task.model);
      if (task.route === 'staged') args.push('--staged');
      if (task.oneConversation) args.push('--one-conversation');
      if (task.fixModel) args.push('--fix-model', task.fixModel);
      if (task.effort) args.push('--effort', task.effort);
      if (task.template) args.push('--template', task.template);
      if (task.request && task.route !== 'staged') args.push('--request', task.request);
      if (task.overwrite) args.push('--overwrite');
      return args;
    }
    default:
      throw new Error(`unknown task kind: ${task.kind}`);
  }
}

// A compression stopped from here is killed before it can delete its half-written copy beside the video (named by
// files.temporary_beside); the next compression of that video would remove it too, but it may never come.
function removeLeftovers(video) {
  const { dir, name, ext } = path.parse(video);
  const escape = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const pattern = new RegExp(`^\\.${escape(name)}\\.[0-9a-f]{8}\\.part${escape(ext)}$`);
  try {
    for (const file of fs.readdirSync(dir).filter((item) => pattern.test(item))) fs.rmSync(path.join(dir, file), { force: true });
  } catch (error) {
    shared.logs.line('warn', `could not remove what a stopped compression left beside ${video}: ${error.message}`);
  }
}

function startTask(task) {
  if (task.kind === 'summary' && task.route === 'deepseek') return chatRounds.startDeepSeek(task);
  // The staged route is the CLI's own (summarize --staged), run like the model API route.
  if (['summary', 'collection'].includes(task.kind) && !['api', 'staged'].includes(task.route)) {
    shared.queue.output(task.id, 'stderr', `没有「${task.route}」这种写法。\n`);
    return shared.queue.exited(task.id, -1);
  }
  const [command, ...prefix] = cliCommand();
  const args = [...prefix, ...cliArgs(task)];
  const options = { cwd: task.workspace, title: task.title };
  // A second later: FFmpeg, killed with the tree, may hold the file a moment longer than the CLI.
  if (task.kind === 'compress') options.onClose = () => task.stopping && setTimeout(() => removeLeftovers(task.video), 1000);
  const site = task.kind === 'download' && accounts.siteOf(task.url);
  if (!site) return startJob(task.id, command, args, options);
  // The site's cookies go to yt-dlp as a cookies file that lives as long as the download.
  accounts
    .writeCookies(site, path.join(cookiesDir(), `${task.id}.txt`))
    .then((cookies) => {
      if (task.stopping) return shared.queue.exited(task.id, -1);
      startJob(task.id, command, [...args, ...(cookies ? ['--cookies', cookies] : [])], {
        ...options,
        onClose: () => cookies && fs.rmSync(cookies, { force: true }),
      });
    })
    .catch((error) => {
      shared.queue.output(task.id, 'stderr', `${error.message}\n`);
      shared.queue.exited(task.id, -1);
    });
}

// After a download: its new files are compressed when 压缩下载的视频 is on, then processed ("process after download")
// with the window's frame settings and BCut setting, without slides. Files the download found already saved, as when
// a collection of downloaded videos starts following its list, are left alone.
function followUp(task) {
  const { frameInterval, maxFrames, bcut, compressDownloads } = loadSettings();
  // Downloads are compressed first when the setting is on; processing follows the compression.
  if (task.kind === 'download' && compressDownloads !== false) {
    return (task.fresh || task.paths).map((video) => ({
      kind: 'compress', title: `压缩：${path.basename(video)}`, video, workspace: task.workspace, then: task.then,
    }));
  }
  const videos = task.kind === 'compress' ? [task.video] : task.kind === 'download' ? task.fresh || task.paths : [];
  if (task.then !== 'process') return [];
  return videos.map((video) => ({
    kind: 'process',
    title: `处理：${path.basename(video)}`,
    video,
    workspace: task.workspace,
    interval: task.interval ?? frameInterval,
    maxFrames: task.maxFrames ?? maxFrames,
    bcut: task.bcut ?? bcut, // a local video's answer in the window, else the BCut setting
  }));
}

function createQueue() {
  shared.queue = new TaskQueue({
    start: startTask,
    stop: (task) => {
      if (task.route === 'deepseek') return chatRounds.stop(task.id);
      return stopJob(task.id);
    },
    changed: () => {
      updateTray();
      send('tasks:changed', shared.queue.list());
    },
    limits: () => ({ ...DEFAULT_LIMITS, ...loadSettings().limits }),
    followUp,
  });
}

module.exports = { createQueue };
