// End-to-end test: drives the real window with Playwright and the real Video Agent CLI on a synthetic video.
// The model is a local fake; CLI settings live in a temporary %APPDATA%. Run with `npm test`.

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { _electron: electron } = require('playwright-core');

const GUI = path.resolve(__dirname, '..');
const ROOT = fs.mkdtempSync(path.join(os.tmpdir(), 'va-e2e-'));
const WORKSPACE = path.join(ROOT, 'workspace');
const APPDATA = path.join(ROOT, 'appdata');
const VIDEO = path.join(ROOT, 'media', 'sample clip [e2e].mp4');
// From a checkout, the repository's own CLI (.venv) comes first on PATH: an installed Video Agent's copy, which the
// installer puts on PATH for the terminal, would otherwise answer for an older version.
const VENV = path.resolve(GUI, '..', '.venv', 'Scripts');
const PATH_KEY = Object.keys(process.env).find((key) => key.toUpperCase() === 'PATH') || 'PATH';
const SEARCH = fs.existsSync(VENV) && !process.env.VA_E2E_EXE ? `${VENV};${process.env[PATH_KEY]}` : process.env[PATH_KEY];
// DeepSeek's web chat is a local page with the parts deepseek.js uses (written in test.before).
const DEEPSEEK_PAGE = path.join(ROOT, 'deepseek.html');
const ENV = {
  ...process.env,
  [PATH_KEY]: SEARCH,
  VA_E2E_BACKGROUND: '1',
  VA_DEEPSEEK_URL: require('node:url').pathToFileURL(DEEPSEEK_PAGE).href,
  // AutoSlides Extractor, which finds the screen pages where it is installed, is left out: results must not depend
  // on the machine.
  AUTOSLIDES_EXTRACTOR: 'none',
  VA_DEEPSEEK_RETRY_MS: '500',
  VA_DEEPSEEK_START_MS: '6000',
  VA_DEEPSEEK_GAP_MS: '1500',
  VA_DEEPSEEK_LIMIT_MS: '500',
  APPDATA,
  NO_PROXY: '127.0.0.1,localhost',
  no_proxy: '127.0.0.1,localhost',
};
// A summary in the 标准 template as it was saved: the numbers in 要点 linked, and the picture of P1 brought to its point.
const SUMMARY = '# 测试视频\n\n## 概要\n\n一段测试视频（**P1**）。\n\n## 要点\n\n'
  + '- `00:00:00`–`00:00:05` 讲者展示一张图表（[**P1**](#P1)） · [画面：图表](frames/extra/frame-00-00-03.jpg)\n'
  + '- `00:00:00`–`00:00:02` 开场（[**P2**](#P2)）\n'
  + '- `00:00:03`–`00:00:05` 图上是[彩条](frames/extra/frame-00-00-03.jpg)（[**P1**](#P1)）\n\n'
  + '## 详细内容\n\n### 演示 `00:00:00`–`00:00:08`\n\n'
  + '- **P1** `事实` `00:00:03` 讲者展示了一张图表。[画面：图表](frames/extra/frame-00-00-03.jpg)\n'
  + '- **P2** `事实` `00:00:01` 讲者打招呼。\n';

function cli(args) {
  return execFileSync('video-agent', args, { env: ENV, encoding: 'utf8', windowsHide: true });
}

function makeVideo() {
  fs.mkdirSync(path.dirname(VIDEO), { recursive: true });
  // Filter sources and mpeg4, so that the LGPL FFmpeg the installer ships can make it too (no lavfi, no libx264).
  execFileSync('ffmpeg', [
    '-y', '-hide_banner', '-loglevel', 'error',
    '-filter_complex', 'testsrc=duration=4:size=320x240:rate=10[a];smptebars=duration=4:size=320x240:rate=10[b];'
      + '[a][b]concat=n=2:v=1:a=0[v];sine=frequency=440:duration=8[s]',
    '-map', '[v]', '-map', '[s]', '-c:v', 'mpeg4', '-q:v', '3', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', VIDEO,
  ]);
  fs.writeFileSync(VIDEO.replace(/\.mp4$/, '.srt'),
    '1\n00:00:00,500 --> 00:00:02,500\n大家好，今天讲测试视频\n\n2\n00:00:03,000 --> 00:00:05,000\n我们看看这张图表\n');
}

// The whole summary in one reply, as the staged run's one conversation asks for it (staged_prompts.ONE): the unit
// table, each unit's items with the pictures of the list put where their time is, and the parts about the whole.
function oneReply(prompt) {
  const shown = [...prompt.split('===== 画面清单 =====')[1].matchAll(/^- #(\d+) `(\d\d):(\d\d):(\d\d)`/gm)]
    .map(([, number, h, m, s]) => ({ number, second: Number(h) * 3600 + Number(m) * 60 + Number(s) }));
  const says = { 0: ['开场时讲者先说今天要讲一个测试视频，听众由此知道后面的画面都是合成的。', '合成画面没有声音以外的信息。'],
    4: ['后半段换成七条彩色竖条组成的标准测试图，用来核对显示器的颜色。', '竖条从左到右依次变暗。'] };
  const units = [0, 4].map((start) => {
    const time = `00:00:0${start + 1}`;
    const mine = shown.filter(({ second }) => (second < 4) === (start === 0));
    return `===== U00000${start} =====\n## 正文\n- **S0** \`事实\` \`${time}\` ${says[start][0]}\n`
      + `- **S1** 展开 S0 \`事实\` \`${time}\` ${says[start][1]}\n\n## 画面\n`
      + mine.map(({ number }) => `- #${number} 用在 S0：彩条\n`).join('') + '\n## 补截\n无\n\n';
  });
  return '===== 单元表 =====\n## 单元\n- `00:00:00` 开场 | 话题 | 讲者说要讲什么\n- `00:00:04` 图表 | 演示 | 看图表\n\n'
    + units.join('')
    + '===== 全局 =====\n## 主线\n- L1 话题：测试图\n  - 主结论：U000004\n\n'
    + '## 推进\n- U000000 铺垫 U000004 | 总结者归纳 | 贡献：先说明后面的画面是合成的\n\n'
    + '## 归属\n- U000000 L1\n- U000004 L1\n\n## 概要\n讲者用 U000004 演示了测试图。\n\n'
    + '## 元信息\n- 类型：测试\n\n## 须知\n- 点名、签到、小测：无\n\n## 需确认\n无\n';
}

// A fake OpenAI-compatible server for the staged run in one conversation: the first reply opens the first sheet the
// prompt names with view_file, the second writes the whole summary.
function fakeModel() {
  const requests = [];
  const reply = (body) => {
    const [first, ...rest] = body.messages.filter((message) => message.role === 'user');
    const prompt = typeof first.content === 'string' ? first.content : first.content.map((part) => part.text || '').join('');
    if (rest.length) return { choices: [{ message: { role: 'assistant', content: oneReply(prompt) } }] };
    const sheet = prompt.match(/打开这些总图[^：]*：([^\n]+)/)[1].split('。')[0].split('、')[0];
    return { choices: [{ message: { role: 'assistant', content: null, tool_calls: [
      { id: 'c1', type: 'function', function: { name: 'view_file', arguments: JSON.stringify({ AbsolutePath: sheet }) } }] } }] };
  };
  const server = http.createServer((request, response) => {
    // The model list (video-agent models), which costs no tokens.
    if (request.method === 'GET') return response.end(JSON.stringify({ data: [{ id: 'fake-model' }, { id: 'chosen-model' }] }));
    let body = '';
    // Decoded across chunks: a character split between two chunks would otherwise come out as two U+FFFD.
    request.setEncoding('utf8');
    request.on('data', (chunk) => (body += chunk));
    request.on('end', () => {
      requests.push(JSON.parse(body));
      response.setHeader('Content-Type', 'application/json');
      response.end(JSON.stringify(reply(requests.at(-1))));
    });
  });
  return new Promise((resolve) => server.listen(0, '127.0.0.1', () => resolve({ server, requests })));
}

// What deepseek.js watches of the page's requests: an upload and a message, each refused when asked for (?refuse) with
// DeepSeek's own answers to sending too often, and every message kept.
function fakeDeepSeekApi() {
  const messages = [];
  const server = http.createServer((request, response) => {
    let body = '';
    request.setEncoding('utf8'); // as in fakeModel
    request.on('data', (chunk) => (body += chunk));
    request.on('end', () => {
      const refuse = request.url.includes('refuse');
      response.setHeader('Access-Control-Allow-Origin', '*');
      if (request.url.includes('upload_file')) {
        return response.end(JSON.stringify({ code: 0, msg: '', data: { biz_code: refuse ? 7 : 0, biz_msg: refuse ? 'rate limit reached' : '', biz_data: null } }));
      }
      messages.push(JSON.parse(body));
      response.setHeader('Content-Type', 'text/event-stream');
      const hint = 'event: hint\ndata: {"type":"error","content":"Messages too frequent. Try again later.","clear_response":true,"finish_reason":"rate_limit_reached"}\n\nevent: close\ndata: {"click_behavior":"retry"}\n\n';
      response.end(`event: ready\ndata: {"request_message_id":1}\n\n${refuse ? hint : ''}`);
    });
  });
  return new Promise((resolve) => server.listen(0, '127.0.0.1', () => resolve({ server, messages })));
}

// The packaged build (VA_E2E_EXE, in CI's installer job) runs only the tests that reach what packaging changes: the
// bundled CLI and FFmpeg, the licence and privacy files, the terminal's
// native module, the tray icon and cookie encryption. The rest, declared with devTest, run on the unpackaged app alone
// so the whole suite does not run twice.
// The list of videos and collections is on the library page; a test that works on it goes back there first.
async function library() {
  if (await page.isVisible('#go-library')) await page.click('#go-library');
  await page.waitForSelector('.app[data-screen=library]');
}

const devTest = (name, fn) => test(name, { skip: !!process.env.VA_E2E_EXE && 'runs on the unpackaged app' }, fn);
// DeepSeek's web chat is a trial feature: its tests are kept and skipped until it is taken up properly.
const trialTest = (name, fn) => test(name, { skip: 'DeepSeek 网页版是试验特性' }, fn);

let app;
let page;

// Waits until the saved settings pass `check`. page.waitForFunction would not wait for an async predicate: the promise
// it returns already counts as true.
async function saved(check, timeout = 15_000) {
  for (const end = Date.now() + timeout; ; await new Promise((resolve) => setTimeout(resolve, 100))) {
    const settings = await page.evaluate(() => window.va.settings());
    if (check(settings)) return settings;
    if (Date.now() > end) assert.fail(`the settings were not saved as expected: ${JSON.stringify(settings).slice(0, 500)}`);
  }
}
// The parts of chat.deepseek.com that deepseek.js drives. The second file of the first message shows Server busy once,
// and goes when its card is clicked, as on the real page;
// the first message hangs at 正在分析图片 and the second gets a busy notice, as DeepSeek's servers give at times; then
// the answer asks for pictures in a 画面调整 section, and the next round's (its prompt starts with the candidates taken),
// its 复查 finding nothing more and the sections it leaves out said, ends the rounds. Each answer takes the place of the
// oldest one on the page, as the real page drops earlier answers, and its last line comes a second after the rest.
// What it was sent and every file attached are kept in localStorage, which outlives loading the page again. A test sets
// what comes of the next messages there (plan: hang, busy, refuse, wrong, late) and of uploads (uploads: refuse, fail;
// busyLeft: this many tries end in Server busy).
const FAKE_DEEPSEEK = `<!doctype html><meta charset="utf-8"><title>DeepSeek</title>
<div id="chat"></div>
<div><div><div><div><div><div>
  <div id="attachments"></div>
  <textarea></textarea>
  <div class="ds-toggle-button">DeepThink</div><div class="ds-toggle-button ds-toggle-button--selected">Search</div>
  <input type="file" multiple hidden>
  <div id="send" role="button" class="ds-button ds-button--primary ds-button--circle ds-button--disabled"><svg><path d="M8 1"/></svg></div>
</div></div></div></div></div></div>
<script>
  const box = document.querySelector('textarea');
  const send = document.getElementById('send');
  const icon = send.querySelector('path');
  const attachments = document.getElementById('attachments');
  window.sent = JSON.parse(localStorage.getItem('sent') || '[]');
  window.attached = JSON.parse(localStorage.getItem('attached') || '[]');
  window.retried = JSON.parse(localStorage.getItem('retried') || '[]');
  document.querySelector('input').onchange = (event) => {
    for (const file of event.target.files) {
      const item = document.createElement('div');
      item.className = 'ds-animated-size-item';
      item.innerHTML = '<div role="button" tabindex="0"><img><div tabindex="0">×</div></div>';
      item.querySelector('img').alt = file.name;
      item.querySelector('[tabindex="0"] [tabindex="0"]').onclick = (click) => (click.stopPropagation(), item.remove());
      attachments.append(item);
      window.attached.push(file.name);
      const upload = (first) => {
        const uploads = localStorage.getItem('uploads');
        const left = Number(localStorage.getItem('busyLeft')) || 0;
        const busy = (first && window.attached.length === 2) || left > 0;
        if (left > 0) localStorage.setItem('busyLeft', String(left - 1));
        const refused = uploads === 'refuse';
        if (refused) localStorage.removeItem('uploads');
        fetch('__API__/api/v0/file/upload_file' + (refused ? '?refuse' : ''), { method: 'POST', body: file.name });
        item.dataset.uploading = '';
        setTimeout(() => {
          delete item.dataset.uploading;
          item.querySelector('.state')?.remove();
          const said = uploads === 'fail' ? 'Upload failed' : busy || refused ? 'Server busy' : '';
          if (said) item.insertAdjacentHTML('beforeend', '<div class="state">' + said + '</div>');
        }, 300);
      };
      item.querySelector('[role=button]').onclick = () => {
        if (!item.querySelector('.state')) return;
        window.retried.push(file.name);
        localStorage.setItem('retried', JSON.stringify(window.retried));
        upload(false);
      };
      upload(true);
    }
    localStorage.setItem('attached', JSON.stringify(window.attached));
    event.target.value = ''; // the same file can be chosen again, as on the real page
  };
  for (const button of document.querySelectorAll('.ds-toggle-button')) button.onclick = () => button.classList.toggle('ds-toggle-button--selected');
  setInterval(() => send.classList.toggle('ds-button--disabled', !box.value || !!attachments.querySelector('[data-uploading]')), 50);
  send.onclick = () => {
    if (!box.value) return;
    const text = box.value;
    const files = [...attachments.querySelectorAll('img')].map((img) => img.alt);
    const toggles = [...document.querySelectorAll('.ds-toggle-button--selected')].map((button) => button.textContent);
    window.sent.push({ text, files, toggles, at: Date.now() });
    localStorage.setItem('sent', JSON.stringify(window.sent));
    const plan = JSON.parse(localStorage.getItem('plan') || '["hang","busy"]');
    const step = plan.shift();
    localStorage.setItem('plan', JSON.stringify(plan));
    const busy = step === 'busy';
    box.value = '';
    attachments.replaceChildren();
    icon.setAttribute('d', 'M2 4'); // the stop square while writing
    if (step === 'hang') return document.getElementById('chat').append('正在分析图片');
    if (step === 'late') {
      // An earlier answer drawn after the marking, for a message that never reached the server.
      const old = document.createElement('div');
      old.className = 'ds-markdown';
      old.textContent = '一段迟到的旧回答，不是这一轮的。';
      document.getElementById('chat').append(old);
      setTimeout(() => icon.setAttribute('d', 'M8 1'), 200);
      return;
    }
    const parent = step === 'wrong' ? 7 : text.startsWith('程序检查了') ? 2 : null;
    fetch('__API__/api/v0/chat/completion' + (step === 'refuse' ? '?refuse' : ''), {
      method: 'POST',
      body: JSON.stringify({ parent_message_id: parent, prompt: text, ref_file_ids: files }),
    });
    if (step === 'refuse' || step === 'wrong') return;
    setTimeout(() => {
      // The first message (the whole task) is answered with the second unit left out, which the checks send back; the
      // next (that unit's fix, or in a new conversation the messages so far ending with it) with that unit.
      const ask = text.split('===== 最后一条消息，现在回答它 =====').pop().trim();
      const next = ask.startsWith('程序检查了');
      const q = String.fromCharCode(96);
      const shown = [...(text.split('===== 画面清单 =====')[1] || '').matchAll(/^- #(\\d+) .(\\d\\d):(\\d\\d):(\\d\\d)./gm)]
        .map((m) => ({ n: m[1], s: Number(m[2]) * 3600 + Number(m[3]) * 60 + Number(m[4]) }));
      const unit = (start, says, adds, title) => '## 正文\\n- **S0** ' + q + '事实' + q + ' ' + q + '00:00:0' + (start + 1) + q + ' ' + says + '\\n'
        + '- **S1** 展开 S0 ' + q + '事实' + q + ' ' + q + '00:00:0' + (start + 1) + q + ' ' + adds + '\\n\\n## 画面\\n'
        + shown.filter((p) => (p.s < 4) === (start === 0)).map((p) => '- #' + p.n + ' 用在 S0：' + title + '\\n').join('') + '\\n## 补截\\n';
      if (!next) localStorage.setItem('unit4', unit(4, '后半段换成七条彩色竖条组成的标准测试图，用来核对显示器的颜色。', '竖条从左到右依次变暗。', '彩条'));
      const first = '===== 单元表 =====\\n## 单元\\n- ' + q + '00:00:00' + q + ' 开场 | 话题 | 讲者说要讲什么\\n- ' + q + '00:00:04' + q + ' 图表 | 演示 | 看图表\\n\\n'
        + '===== U000000 =====\\n' + unit(0, '开场时讲者先说今天要讲一个测试视频，听众由此知道后面的画面都是合成的。', '合成画面没有声音以外的信息。', '测试图案') + '无\\n\\n'
        + '===== U000004 =====\\n\\n'
        + '===== 全局 =====\\n## 主线\\n- L1 话题：测试图\\n  - 主结论：U000004\\n\\n'
        + '## 推进\\n- U000000 铺垫 U000004 | 总结者归纳 | 贡献：先说明后面的画面是合成的\\n\\n'
        + '## 归属\\n- U000000 L1\\n- U000004 L1\\n\\n## 概要\\n讲者用 U000004 演示了测试图。\\n\\n'
        + '## 元信息\\n- 类型：测试\\n\\n## 须知\\n- 点名、签到、小测：无\\n\\n## 需确认\\n';
      const answer = document.createElement('div');
      answer.className = 'ds-markdown';
      const code = document.createElement('pre');
      if (busy) answer.textContent = '服务器繁忙，请稍后再试。';
      else code.textContent = next ? localStorage.getItem('unit4') : first;
      if (!busy) answer.append(code);
      document.querySelector('.ds-markdown')?.remove();
      document.getElementById('chat').append(answer);
      icon.setAttribute('d', 'M8 1');
      // The last line reaches the page after the button is back, as on the real page.
      if (!busy) setTimeout(() => (code.textContent += next ? '无\\n' : '- ' + q + '00:00:06' + q + ' 彩条的颜色顺序没听清\\n'), 1000);
    }, 2500);
  };
</script>`;

// Every confirm() is accepted unless a test asks for the other answer (refuse). They are answered inside the page:
// Electron shows confirm() and alert() as native message boxes, which Windows brings onto the screen even for a window
// placed off it.
const answerDialogs = () =>
  page.evaluate(() => {
    window.vaRefuse = false;
    window.confirm = () => !window.vaRefuse;
    window.alert = () => {};
  });
const refuse = (value) => page.evaluate((answer) => (window.vaRefuse = answer), value);
let model;
let deepseekApi;

test.before(async () => {
  makeVideo();
  deepseekApi = await fakeDeepSeekApi();
  fs.writeFileSync(DEEPSEEK_PAGE, FAKE_DEEPSEEK.replaceAll('__API__', `http://127.0.0.1:${deepseekApi.server.address().port}`));
  model = await fakeModel();
  cli(['config', '--provider', 'openai', '--model', 'fake-model', '--base-url', `http://127.0.0.1:${model.server.address().port}/v1`]);
  const userData = path.join(ROOT, 'gui-data');
  fs.mkdirSync(userData, { recursive: true });
  fs.writeFileSync(path.join(userData, 'settings.json'), JSON.stringify({ workspace: WORKSPACE, videos: [VIDEO], shell: 'cmd', checkUpdates: false }));
  // VA_E2E_EXE=<path to Video Agent.exe> runs the same tests against a packaged build.
  const packaged = process.env.VA_E2E_EXE;
  app = await electron.launch({
    executablePath: packaged || require('electron'),
    args: [...(packaged ? [] : ['.']), `--user-data=${userData}`],
    cwd: GUI,
    env: ENV,
  });
  page = await app.firstWindow();
  page.on('dialog', (dialog) => dialog.accept()); // only if one gets past answerDialogs
  await answerDialogs();
  await page.waitForSelector('#video-list .video-item .badge:text("未处理")');
  // Nothing is open at start; the tests work on the one video.
  await page.waitForSelector('.app[data-screen="library"]');
  await page.click('#video-list .video-item');
  await page.waitForSelector('#video:not([hidden])');
});

// A test that fails halfway can leave a dialog open or a stub in place, which would fail every test after it.
test.afterEach(async () => {
  await refuse(false).catch(() => {});
  await app?.evaluate(() => {
    globalThis.vaRestoreDialogs?.();
    delete globalThis.vaRestoreDialogs;
  }).catch(() => {});
  await page?.evaluate(() => document.querySelectorAll('dialog[open]').forEach((dialog) => dialog.close())).catch(() => {});
});

test.after(async () => {
  await app?.close();
  model?.server.close();
  deepseekApi?.server.close();
  // The app's processes may hold a file for a moment after it closes (EPERM, EBUSY); rmSync retries those.
  fs.rmSync(ROOT, { recursive: true, force: true, maxRetries: 10, retryDelay: 500 });
});

test('process the video from the window', async () => {
  await page.click('#run-process');
  // The video's page shows its own task under its name; a click shows the task's output.
  await page.waitForSelector('#video-task:not([hidden]):has-text("处理")');
  await page.click('#video-task');
  await page.waitForSelector('#log:not([hidden])');
  assert.match(await page.textContent('#log-title'), /处理/);
  await page.waitForSelector('#video-list .video-item .badge:text("已处理")', { state: 'attached', timeout: 60_000 });
  const facts = await page.textContent('#facts');
  assert.match(facts, /2 段 · 同名字幕文件/); // the file name, long for downloads, only as the card's tooltip
  assert.equal(await page.getAttribute('#facts .fact:nth-child(2)', 'title'), 'sample clip [e2e].srt');
  assert.match(facts, /布局整个画面是屏幕/);
  await page.waitForSelector('#layout-card:not([hidden]) #layout-image');
  assert.match(await page.textContent('#log-text'), /完成/);
  await page.waitForSelector('#video-task', { state: 'hidden' }); // only while the task is queued or running
});

devTest('the same processing is queued once, and the queue empties when it ends', async () => {
  assert.equal(await page.isVisible('#open-tasks'), true, 'every task is reachable from a video page too');
  await Promise.all([page.click('#run-process'), page.click('#run-process')]);
  await page.waitForFunction(() => document.querySelector('#task-note').textContent.includes('已经在队列里'));
  assert.equal(await page.locator('.task-item', { hasText: '处理：' }).count(), 2); // the first run and this one
  await page.waitForFunction(() => document.querySelector('#open-tasks').textContent === '任务', null, { timeout: 60_000 });
  await page.waitForSelector('#video-list .video-item .badge:text("已处理")', { state: 'attached' });
});

devTest('transcript tab lists the lines', async () => {
  await page.click('.tabs button[data-tab=transcript]');
  await page.waitForSelector('#transcript .line');
  assert.equal(await page.locator('#transcript .line').count(), 2);
  await page.fill('#transcript-filter', '图表');
  await page.waitForFunction(() => document.querySelectorAll('#transcript .line').length === 1);
});

devTest('a correction gives a cleaned transcript and keeps the original', async () => {
  await page.fill('#transcript-filter', '');
  await page.fill('#correction-wrong', '测试视频');
  await page.fill('#correction-right', '示例视频');
  await page.click('#corrections-form button[type=submit]');
  await page.waitForFunction(() => document.querySelector('#transcript').textContent.includes('今天讲示例视频'));
  assert.match(await page.textContent('#corrections-state'), /改动了 1 行/);
  await page.check('#transcript-original');
  await page.waitForFunction(() => document.querySelector('#transcript').textContent.includes('今天讲测试视频'));
  await page.uncheck('#transcript-original');
  await page.click('#corrections-list button');
  await page.waitForFunction(() => document.querySelector('#corrections-list').children.length === 0);
  await page.waitForFunction(() => document.querySelector('#transcript').textContent.includes('今天讲测试视频'));
});

devTest('frames tab takes an extra frame', async () => {
  await page.click('.tabs button[data-tab=frames]');
  await page.waitForSelector('.frame img');
  await page.fill('#frame-times', '0:05');
  await page.click('#frame-form button[type=submit]');
  await page.waitForSelector('.frame.extra', { timeout: 30_000 });
  const loaded = await page.$eval('.frame.extra img', (img) => img.complete && img.naturalWidth > 0);
  assert.ok(loaded, 'the extra frame image loads from file://');
});

// Who writes the next summary: one of the program's writers, or a chat AI the user carries the messages to. The way is
// picked on a card the first time and on the switch afterwards; one of the two is on screen.
const chooseWay = (way) => page.click(`[data-way=${way}]:visible`);
async function writeWith(route) {
  await chooseWay('auto');
  await page.waitForSelector(`#route-writer option[value=${route}]`, { state: 'attached' });
  await page.selectOption('#route-writer', route);
}

test('summary through the model API, in one conversation with one round of view_file', async () => {
  await page.click('.tabs button[data-tab=summary]');
  assert.equal(await page.getAttribute('.way-card:first-child', 'data-way'), 'web', 'the chat AI comes first');
  assert.equal(await page.isVisible('#way-chosen'), false, 'no way is chosen for the user');
  await writeWith('api');
  // A short video is written in one conversation unless chosen otherwise, as through agy.
  await page.waitForSelector('#route-way-label:not([hidden])');
  // A model chosen on the page for this route, instead of the one in the settings.
  // A model from the provider's list and a thinking level, instead of the model in the settings.
  await page.waitForSelector('#route-model option[value="chosen-model"]', { state: 'attached' });
  await page.selectOption('#route-model', 'chosen-model');
  await saved((settings) => settings.routeModels?.api === 'chosen-model');
  await page.selectOption('#route-effort', 'high');
  await saved((settings) => settings.routeEfforts?.api === 'high');
  await page.click('#run-summary');
  await page.waitForSelector('#summary .outline-row', { timeout: 120_000 });
  assert.match(await page.textContent('#summary'), /演示了测试图/);
  assert.equal(model.requests[0].model, 'chosen-model');
  assert.equal(model.requests[0].reasoning_effort, 'high');
  assert.equal(await page.isHidden('#route-model-label'), false);
  // A model not in the list is typed in.
  await page.selectOption('#route-model', { label: '自定义…' });
  await page.fill('#route-model-custom', 'typed-model');
  await page.press('#route-model-custom', 'Tab');
  await saved((settings) => settings.routeModels?.api === 'typed-model');
  await page.selectOption('#route-model', '');
  await page.selectOption('#route-effort', '');
  await saved((settings) => !settings.routeModels?.api && !settings.routeEfforts?.api);
  assert.equal(model.requests.length, 2, 'the checks found nothing to send back');
  assert.equal(model.requests[0].tools[0].function.name, 'view_file');
  assert.equal(model.requests[1].messages.at(-1).content[1].type, 'image_url');
  await page.waitForSelector('#video-list .video-item .badge:text("已总结")', { state: 'attached' });
  const { current } = JSON.parse(cli(['versions', VIDEO, '-o', WORKSPACE, '--json']));
  assert.equal(current.source, '模型 API 一个对话');
});

// The CLI's own Python, for what the tests save without a command: the checkout's .venv, or the environment
// `uv tool install .` made (in CI).
function cliPython() {
  const local = path.join(VENV, 'python.exe');
  const tools = () => execFileSync('uv', ['tool', 'dir'], { encoding: 'utf8', windowsHide: true }).trim();
  return fs.existsSync(local) ? local : path.join(tools(), 'video-agent', 'Scripts', 'python.exe');
}

// DeepSeek's web chat is a summary route only once turned on in the settings.
async function turnOnDeepSeek() {
  if (await page.evaluate(async () => (await window.va.settings()).deepseekWeb)) return;
  await page.click('#open-settings');
  await page.waitForSelector('#settings[open]');
  await page.check('#set-deepseek-web');
  await page.click('#save-settings');
  await page.waitForFunction(async () => (await window.va.settings()).deepseekWeb === true);
  await chooseWay('auto');
  await page.waitForSelector('#route-writer option[value=deepseek]', { state: 'attached' });
}

trialTest('summary through DeepSeek\'s web chat, in rounds until it asks for no more pictures', async () => {
  await page.click('.tabs button[data-tab=summary]');
  await chooseWay('auto');
  await page.waitForSelector('#route-writer option[value=api]', { state: 'attached' });
  assert.equal(await page.locator('#route-writer option[value=deepseek]').count(), 0, 'not a writer until turned on');
  await turnOnDeepSeek();
  await writeWith('deepseek');
  // The rounds at most, kept in the settings and given to the task.
  await page.waitForSelector('#rounds-limit-label:not([hidden])');
  assert.equal(await page.inputValue('#rounds-limit'), '6');
  await page.fill('#rounds-limit', '2');
  await page.dispatchEvent('#rounds-limit', 'change');
  await page.waitForFunction(async () => (await window.va.settings()).webRounds === 2);
  await page.click('#run-summary');
  const done = async () => {
    for (const end = Date.now() + 120_000; ; await new Promise((resolve) => setTimeout(resolve, 500))) {
      const task = (await page.evaluate(() => window.va.tasks())).find((item) => item.title.startsWith('总结（DeepSeek 网页'));
      if (task && !['queued', 'running'].includes(task.status)) return task;
      if (Date.now() > end) {
        const output = task ? await page.evaluate((id) => window.va.taskOutput(id), task.id) : [];
        assert.fail(`the DeepSeek task did not end (${task?.status}): ${output.map(([, text]) => text).join('').slice(-1500)}`);
      }
    }
  };
  const task = await done();
  const output = await page.evaluate((id) => window.va.taskOutput(id), task.id);
  assert.equal(task.status, 'done', JSON.stringify(output).slice(-1500));
  assert.equal(task.maxRounds, 2);
  const sent = await app.evaluate(({ BrowserWindow }) =>
    BrowserWindow.getAllWindows().find((win) => win.getTitle() === 'DeepSeek').webContents.executeJavaScript('window.sent'));
  assert.equal(sent.length, 4, 'sent again after it hung and after the busy notice; a second round for the pictures, then none');
  assert.equal(sent[1].text, sent[0].text, 'the same message again');
  assert.equal(sent[2].text, sent[0].text, 'the same message again');
  assert.match(sent[2].text, /^你在做视频总结，一个对话写完整篇/);
  assert.deepEqual(sent[2].toggles, ['DeepThink', 'Search'], 'DeepThink and Search on');
  assert.ok(sent[2].files.length > 0 && sent[2].files.every((name) => name.endsWith('.jpg')));
  const attached = await app.evaluate(({ BrowserWindow }) =>
    BrowserWindow.getAllWindows().find((win) => win.getTitle() === 'DeepSeek').webContents.executeJavaScript('window.attached'));
  assert.deepEqual([...sent[0].files].sort(), [...sent[2].files].sort(), 'the file that failed to upload went with the rest');
  assert.equal(attached.slice(0, sent[0].files.length).filter((name) => name === attached[1]).length, 1, 'not chosen anew');
  const retried = await app.evaluate(({ BrowserWindow }) =>
    BrowserWindow.getAllWindows().find((win) => win.getTitle() === 'DeepSeek').webContents.executeJavaScript('window.retried'));
  assert.deepEqual(retried, [attached[1]], 'that card clicked, once');
  assert.ok(output.some(([, text]) => text.includes('点重试')), 'the upload retry is in the task output');
  assert.match(sent[3].text, /^程序检查了你写的单元「图表」/, 'the second answer found, though the page kept no more answers than before');
  assert.ok(output.some(([, text]) => text.includes('正在分析图片')), 'the hang is in the task output');
  assert.ok(output.some(([, text]) => text.includes('服务器繁忙')), 'the retry is in the task output');
  // A summary was there already (the model API's), so it is a version beside it, saved once at the end.
  const versions = JSON.parse(cli(['versions', VIDEO, '-o', WORKSPACE, '--json'])).versions.filter((item) => item.source === 'DeepSeek 网页 一个对话');
  assert.deepEqual(versions.map((item) => item.note), ['2 轮']);
});

devTest('the 画面 tab shows one set of pictures, and a picture dropped by hand leaves it as a new set', async () => {
  await page.click('.tabs button[data-tab=frames]');
  await page.waitForSelector('#picture-sets:not([hidden])');
  const count = () => page.$$eval('#frames .frame', (cards) => cards.length);
  const before = await count();
  await page.hover('#frames .frame');
  await page.click('#frames .frame .frame-toggle');
  await page.waitForFunction((n) => document.querySelectorAll('#frames .frame').length === n - 1, before);
  const sets = JSON.parse(cli(['pictures', VIDEO, '-o', WORKSPACE, '--json']));
  const made = sets.nodes.find((node) => node.id === sets.current);
  const root = sets.nodes[0];
  assert.equal(made.source, '手动');
  // Left out besides the one dropped: the candidates DeepSeek was offered and did not link.
  assert.equal(made.dropped.length, root.dropped.length + 1);
  assert.match(await page.$eval('#picture-set option:checked', (option) => option.textContent), /手动.*以后的总结用这套/);
  // The pictures it leaves out show only when asked for, and come back from there.
  const [dropped] = made.dropped.filter((path) => !root.dropped.includes(path));
  await page.check('#picture-show-dropped');
  await page.click(`#frames .frame.dropped[data-path="${dropped}"] .frame-toggle`);
  await page.waitForSelector(`#frames .frame:not(.dropped)[data-path="${dropped}"]`);
  await page.uncheck('#picture-show-dropped');
  await page.waitForFunction(() => !document.querySelector('#frames .frame.dropped'));
  assert.equal(await count(), before);
  await page.click('.tabs button[data-tab=summary]');
  await page.waitForSelector('#summary-pictures:not([hidden])');
  assert.match(await page.textContent('#summary-pictures'), /手动/);
});

// A summary in the 标准 template, as earlier versions wrote it, saved as a version beside the current one and shown.
devTest('a summary in the 标准 template shows the pictures of its points under them', async () => {
  cli(['frame', VIDEO, '00:00:03', '-o', WORKSPACE]);
  const file = path.join(ROOT, 'standard-summary.md');
  fs.writeFileSync(file, SUMMARY);
  const script = [
    'import json, sys', 'from pathlib import Path', 'from video_agent import importer',
    "text = Path(sys.argv[3]).read_text(encoding='utf-8')",
    "target, _ = importer.import_summary(sys.argv[1], sys.argv[2], text, source='测试 标准')",
    'print(json.dumps(Path(target).name))',
  ].join('\n');
  const version = JSON.parse(execFileSync(cliPython(), ['-c', script, VIDEO, WORKSPACE, file], { env: ENV, encoding: 'utf8', windowsHide: true }));
  await page.click('.tabs button[data-tab=summary]');
  await page.selectOption('#summary-version-pick', ''); // lists the versions again
  await page.waitForSelector(`#summary-version-pick option[value="${version}"]`, { state: 'attached' });
  await page.selectOption('#summary-version-pick', version);
  await page.waitForSelector('#summary h1:text("测试视频")');
  // 要点: the picture of P1 as a chip under its point, without the ' · ' it was joined with or an underline; a point
  // whose items have no picture gets no row of chips.
  const points = await page.$$eval('#summary h2:text-is("要点") + ul > li', (items) => items.map((item) => ({
    text: item.textContent,
    chips: [...item.querySelectorAll(':scope > .point-pictures > a.point-picture')].map((link) => ({
      href: link.getAttribute('href'),
      line: getComputedStyle(link).textDecorationLine,
    })),
    rows: item.querySelectorAll('.point-pictures').length,
    inline: item.querySelectorAll(':scope > a[href$=".jpg"]:not(.point-picture)').length,
  })));
  assert.equal(points.length, 3);
  assert.deepEqual(points[0].chips, [{ href: 'frames/extra/frame-00-00-03.jpg', line: 'none' }]);
  assert.ok(!points[0].text.includes('·'), points[0].text);
  assert.equal(points[1].rows, 0);
  // A picture the point links inside its sentence stays there (and is not brought again at the end).
  assert.equal(points[2].rows, 0);
  assert.equal(points[2].inline, 1);
  // The number jumps to its entry in 详细内容, and the chip opens the picture.
  await page.click('#summary h2:text-is("要点") + ul > li a[href="#P1"]');
  await page.waitForSelector('#summary li.entry-shown:has-text("讲者展示了一张图表")');
  await page.click('#summary a.point-picture');
  await page.waitForSelector('#lightbox[open]');
  await page.click('#lightbox');
  await page.selectOption('#summary-version-pick', '');
});

devTest('a chat AI is carried the message, and its reply brings the next one until started over', async () => {
  const clipboard = () => app.evaluate(({ clipboard }) => clipboard.readText());
  const copy = async () => {
    await page.evaluate(() => (document.querySelector('#summary-state').textContent = ''));
    await page.click('#copy-message');
    await page.waitForFunction(() => document.querySelector('#summary-state').textContent.includes('已复制'));
    return clipboard();
  };
  const step = (number) => page.waitForSelector(`#web-take:has-text("拿第 ${number} 条消息")`);
  await chooseWay('web');
  await step(1);
  // What was done outside the window shows when it comes to the front again.
  assert.equal(await page.isVisible('#web-restart'), false);
  cli(['pack', VIDEO, '-o', WORKSPACE]);
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await page.waitForSelector('#web-restart:not([hidden])');
  const copied = await copy();
  assert.match(copied, /^你在做视频总结，一个对话写完整篇/);
  assert.match(copied, /我们看看这张图表/);
  await page.waitForSelector('#web-restart:not([hidden])');
  assert.equal(await page.isVisible('#web-new-chat'), false, 'nothing said yet to carry over');
  // A reply that leaves a unit out is answered with a second message.
  await page.click('#import-summary');
  assert.equal(await page.isChecked('#import-chat'), true);
  await page.fill('#import-text', oneReply(copied).replace(/===== U000004 =====[\s\S]*?(?====== 全局)/, '===== U000004 =====\n\n'));
  await page.click('#import-dialog button[value=save]');
  await step(2);
  assert.match(await page.textContent('#web-status'), /还有要改的地方/);
  assert.match(await page.textContent('#web-send'), /同一个对话/);
  await page.click('#web-new-chat');
  assert.match(await page.textContent('#web-send'), /新开一个对话/);
  assert.match(await copy(), /^下面是之前一个对话里的全部消息/);
  await page.click('#web-restart');
  await step(1);
  assert.equal(await page.isVisible('#web-status'), false);
  assert.match(await copy(), /^你在做视频总结/);
});

devTest('a version note is edited in a dialog that starts from the note it has', async () => {
  const listed = () => JSON.parse(cli(['versions', VIDEO, '-o', WORKSPACE, '--json']));
  const [version] = listed().versions;
  await page.selectOption('#summary-version-pick', version.file);
  await page.click('#summary-version-note');
  await page.waitForSelector('#note-dialog[open]');
  await page.fill('#note-text', '第一次的备注');
  await page.press('#note-text', 'Enter');
  await page.waitForFunction((file) => document.querySelector(`#summary-version-pick option[value="${file}"]`)?.textContent.includes('第一次的备注'), version.file);
  await page.click('#summary-version-note');
  assert.equal(await page.inputValue('#note-text'), '第一次的备注');
  await page.fill('#note-text', '改过的备注');
  await page.click('#note-dialog button[value=save]');
  await page.waitForFunction((file) => document.querySelector(`#summary-version-pick option[value="${file}"]`)?.textContent.includes('改过的备注'), version.file);
  assert.equal(listed().versions.find((entry) => entry.file === version.file).note, '改过的备注');
  const before = listed().current.note;
  await page.selectOption('#summary-version-pick', '');
  await page.click('#summary-version-note');
  await page.fill('#note-text', '当前这份');
  await page.click('#note-dialog button[value=cancel]');
  assert.equal(listed().current.note, before);
});

devTest('a folder for a chat AI holds the prompt and pictures within the file limit', async () => {
  await chooseWay('web');
  await page.fill('#export-limit', '3');
  const parent = path.join(ROOT, 'exports');
  fs.mkdirSync(parent);
  await app.evaluate(({ dialog, shell }, folder) => {
    const [open, reveal] = [dialog.showOpenDialog, shell.showItemInFolder];
    globalThis.vaRestoreDialogs = () => Object.assign(dialog, { showOpenDialog: open }) && Object.assign(shell, { showItemInFolder: reveal });
    dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [folder] });
    shell.showItemInFolder = () => {}; // no Explorer window
  }, parent);
  await page.click('#export-folder');
  await page.waitForSelector('#export-folder[disabled]'); // a second export would write the same files
  await page.waitForFunction(() => document.querySelector('#summary-state').textContent.includes('已导出到'));
  assert.equal(await page.isEnabled('#export-folder'), true);
  await app.evaluate(() => globalThis.vaRestoreDialogs());
  const [folder] = fs.readdirSync(parent);
  assert.equal(fs.readdirSync(path.join(parent, folder)).length, 3);
  assert.ok(fs.existsSync(path.join(parent, folder, '提示词.md')));
});

devTest('a collection lists its videos, follows a list and compresses its videos', async () => {
  await library();
  await page.click('#new-collection');
  await page.fill('#collection-dialog-name', '测试合集');
  await page.click('#collection-dialog button[value=save]');
  await page.waitForSelector('#collection:not([hidden]) #collection-name:text("测试合集")');
  assert.equal(await page.isDisabled('#collection-add'), true, 'nothing chosen yet');
  await page.selectOption('#collection-add-choice', { index: 1 }); // 0 is the prompt
  await page.click('#collection-add');
  await page.waitForSelector('#collection-members .member .badge:text("已总结")');
  assert.match(await page.textContent('#collection-list'), /测试合集1 集/);
  // 总结… says which videos and how before anything starts; one summarized already is offered but not ticked.
  await page.click('#collection-summarize-all');
  await page.waitForSelector('#batch-dialog[open]');
  assert.equal(await page.isChecked('#batch-videos input'), false);
  assert.equal(await page.isDisabled('#batch-start'), true);
  await page.selectOption('#batch-writer', 'api');
  await page.selectOption('#batch-way', 'staged');
  await page.check('#batch-videos input');
  assert.match(await page.textContent('#batch-plan'), /总结 1 集：1 集分单元写.*另存为一个版本/);
  await page.selectOption('#batch-way', 'one');
  await page.waitForFunction(() => document.querySelector('#batch-plan').textContent.includes('0 集分单元写，1 集一个对话写完'));
  await page.selectOption('#batch-way', '');
  await page.click('#batch-dialog button[value=cancel]');
  // Following a list keeps its link for later checks; nothing is downloaded until 检查新视频.
  assert.equal(await page.isVisible('#collection-follow-form'), true);
  await page.fill('#collection-follow-url', 'https://example.com/list');
  await page.click('#collection-follow-form button[type=submit]');
  await page.waitForSelector('#collection-following:not([hidden])');
  assert.match(await page.textContent('#collection-source-info'), /example\.com\/list.*还没检查过/);
  await page.click('#collection-auto');
  await page.waitForFunction(() => document.querySelector('#collection-state').textContent === '');
  assert.equal(JSON.parse(cli(['collection', 'show', '测试合集', '-o', WORKSPACE])).source.auto, true);
  // 压缩各集 asks before replacing files that are not this program's downloads; dismissed, it compresses none.
  await refuse(true);
  await page.click('#collection-compress-all');
  await page.waitForFunction(() => document.querySelector('#collection-state').textContent === '没有要压缩的。');
  await refuse(false);
  await page.click('#collection-unfollow');
  await page.waitForSelector('#collection-follow-form:not([hidden])');
  // A video in a collection is not under 视频 and not spread out on the library page: it opens from the collection's page,
  // which its page leads back to; taking it out brings it back under 视频.
  assert.equal(await page.$$eval('#video-list .video-item', (all) => all.length), 0);
  assert.equal(await page.$$eval('#collection-list .video-item', (all) => all.length), 1);
  await page.click('#collection-members .member .name');
  await page.waitForSelector('#video:not([hidden])');
  await page.click('.tabs button[data-tab=process]'); // the header is not shown on the summary tab
  assert.equal(await page.locator('#collection-list .collection-item.active').count(), 1, 'its collection is marked');
  assert.match(await page.textContent('#video-collection'), /测试合集 · 第 1 集/);
  // A list that cannot be read keeps what was shown and is read again instead of dumping episodes under 视频.
  const stored = path.join(WORKSPACE, '合集', '测试合集', 'collection.json');
  const good = fs.readFileSync(stored, 'utf8');
  fs.writeFileSync(stored, '{ broken');
  await page.evaluate(() => window.vaPage.loadCollections());
  await page.waitForSelector('#collection-list .collection-error', { state: 'attached' });
  assert.equal(await page.$$eval('#collection-list .collection-item', (all) => all.length), 1, 'the collection stays');
  assert.equal(await page.$$eval('#video-list .video-item', (all) => all.length), 0, 'its video stays out of 视频');
  fs.writeFileSync(stored, good);
  await page.waitForSelector('#collection-list .collection-error', { state: 'detached', timeout: 15_000 });
  await page.click('#video-collection');
  await page.click('#collection-members .member button:text("移出")');
  await library();
  await page.waitForSelector('#video-list .video-item');
  await page.click('#video-list .video-item');
  await page.waitForSelector('#video:not([hidden])');
  // ← 视频库 goes back to the library page, from a video's page and from a collection's.
  await page.click('#go-library');
  await page.waitForSelector('.app[data-screen=library]');
  await page.click('#collection-list .collection-item');
  await page.waitForSelector('#collection:not([hidden])');
  await page.click('#go-library');
  await page.waitForSelector('.app[data-screen=library]');
  await page.click('#video-list .video-item');
  await page.waitForSelector('#video:not([hidden])');
});

devTest('the library page finds by name, and shows collections or videos alone', async () => {
  await library();
  const shown = (selector) => page.$$eval(selector, (all) => all.filter((item) => item.checkVisibility()).length);
  assert.deepEqual([await shown('#collection-list .collection-item'), await shown('#video-list .video-item')], [1, 1]);
  // The name holds every word typed; with none found, it says so.
  await page.fill('#library-search', '测试 合集');
  assert.deepEqual([await shown('#collection-list .collection-item'), await shown('#video-list .video-item')], [1, 0]);
  assert.equal(await page.isHidden('#library-none'), true);
  await page.fill('#library-search', '没有这个名字');
  assert.deepEqual([await shown('#collection-list .collection-item'), await shown('#video-list .video-item')], [0, 0]);
  assert.equal(await page.isVisible('#library-none'), true);
  await page.fill('#library-search', '');
  await page.click('.library-filter button[data-filter=videos]');
  assert.deepEqual([await shown('#collection-list .collection-item'), await shown('#video-list .video-item')], [0, 1]);
  assert.equal(await page.getAttribute('.library-filter button[data-filter=videos]', 'aria-pressed'), 'true');
  await page.click('.library-filter button[data-filter=collections]');
  assert.deepEqual([await shown('#collection-list .collection-item'), await shown('#video-list .video-item')], [1, 0]);
  await page.click('.library-filter button[data-filter=all]');
  await page.click('#video-list .video-item');
  await page.waitForSelector('#video:not([hidden])');
});

// AutoSlides may put each course in a folder of its own, and back: the video is found by its name, and its processing
// folder, summaries and collection follow it each way. Before the terminal is opened in its folder: a folder a process
// works in cannot be renamed on Windows, as at the program's start, when this is done, no terminal is open yet.
devTest('a video moved into a course folder and back is followed, with its summaries', async () => {
  const moved = path.join(ROOT, 'media', '测试课程__c1', path.basename(VIDEO));
  // The list names it as the command line resolves it: the temporary folder can be named short (RUNNER~1) here.
  const same = (a, b) => fs.existsSync(a) && fs.realpathSync.native(a).toLowerCase() === fs.realpathSync.native(b).toLowerCase();
  let listed = VIDEO;
  for (const [from, to] of [[VIDEO, moved], [moved, VIDEO]]) {
    fs.mkdirSync(path.dirname(to), { recursive: true });
    fs.renameSync(from, to);
    await page.reload();
    listed = (await saved((settings) => settings.videos.some((video) => same(video, to)))).videos.find((video) => same(video, to));
    const shown = JSON.parse(cli(['show', to, '-o', WORKSPACE]));
    assert.ok(shown.processed && shown.summary, JSON.stringify(shown).slice(0, 300));
  }
  await page.evaluate((video) => window.vaPage.select(video), listed); // open, as the tests after it expect
  await page.waitForSelector('.tabs button[data-tab=process]');
});

devTest('the settings download AutoSlides Extractor\'s portable build into the data folder', async () => {
  // A release as GitHub's API gives it, with a zip holding the program in a folder, served from here.
  const files = path.join(ROOT, 'extractor-release');
  fs.mkdirSync(path.join(files, 'pack', 'AutoSlides Extractor'), { recursive: true });
  fs.writeFileSync(path.join(files, 'pack', 'AutoSlides Extractor', 'AutoSlidesExtractor.exe'), 'not a real program');
  const zip = path.join(files, 'AutoSlides.Extractor-9.9.9-Windows-x64-Portable.zip');
  execFileSync(path.join(process.env.SystemRoot, 'System32', 'tar.exe'), ['-a', '-cf', zip, '-C', path.join(files, 'pack'), 'AutoSlides Extractor'], { windowsHide: true });
  const bytes = fs.readFileSync(zip);
  const server = http.createServer((request, response) => {
    if (request.url === '/release') {
      const asset = {
        name: path.basename(zip),
        size: bytes.length,
        digest: 'sha256:' + require('node:crypto').createHash('sha256').update(bytes).digest('hex'),
        browser_download_url: `http://127.0.0.1:${server.address().port}/zip`,
      };
      response.end(JSON.stringify({ tag_name: 'v9.9.9', assets: [asset] }));
    } else response.end(bytes);
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  try {
    await app.evaluate((_, url) => (process.env.VA_EXTRACTOR_RELEASE = url), `http://127.0.0.1:${server.address().port}/release`);
    await page.click('#open-settings');
    await page.waitForSelector('#settings[open]');
    await page.click('#download-extractor');
    await page.waitForFunction(() => /已下载 v9\.9\.9|没有下载成功/.test(document.querySelector('#extractor-info').textContent));
    assert.match(await page.textContent('#extractor-info'), /已下载 v9\.9\.9/);
    const program = path.join(ROOT, 'gui-data', 'tools', 'AutoSlides Extractor', 'AutoSlides Extractor', 'AutoSlidesExtractor.exe');
    assert.equal(fs.readFileSync(program, 'utf8'), 'not a real program');
    await page.click('#close-settings');
  } finally {
    server.close();
  }
});

test('settings show the version, the licence and PRIVACY.md', async () => {
  await page.click('#open-settings');
  await page.waitForSelector('#settings[open]');
  await page.waitForFunction(() => /AGPL/.test(document.querySelector('#about-text').textContent));
  assert.match(await page.textContent('#about-text'), /Video Agent \d+\.\d+\.\d+/);
  assert.equal(await page.isVisible('#about-license'), true);
  await page.click('#about-privacy');
  await page.waitForSelector('#privacy-dialog[open] #privacy-text h2');
  const text = await page.textContent('#privacy-text');
  assert.match(text, /检查更新/);
  assert.doesNotMatch(text, /隐私和使用须知/); // the title is the dialog's, not repeated
  await page.click('#close-privacy');
  // The list of sections on the left scrolls to one and marks it.
  await page.click('#settings .settings-nav a[href="#set-sec-about"]');
  await page.waitForSelector('#settings .settings-nav a.current[href="#set-sec-about"]');
  assert.equal(await page.$$eval('#settings .settings-nav a.current', (all) => all.length), 1);
  // The notices exist in a source tree only after a CLI build.
  if (process.env.VA_E2E_EXE) assert.equal(await page.isVisible('#about-notices'), true);
  await page.click('#settings button[value=cancel]');
  if (!process.env.VA_E2E_EXE) return;
  // The installer's licence page: NSIS reads it as UTF-8 only after a byte order mark, and wants CRLF line ends.
  const licencePage = fs.readFileSync(path.join(path.dirname(process.env.VA_E2E_EXE), 'PRIVACY.txt'));
  assert.deepEqual([...licencePage.subarray(0, 3)], [0xef, 0xbb, 0xbf]);
  assert.doesNotMatch(licencePage.toString('utf8'), /[^\r]\n/);
  assert.match(licencePage.toString('utf8'), /【隐私】/);
});

test('settings dialog saves the model through the CLI', async () => {
  const keyBefore = JSON.parse(cli(['config', '--json', '--provider', 'openai'])).key;
  await page.click('#open-settings');
  await page.waitForSelector('#settings[open]');
  await page.waitForFunction(() => document.querySelector('#set-model').value === 'fake-model');
  if (process.env.VA_E2E_EXE) assert.match(await page.textContent('#env-info'), /安装程序自带的 video-agent/);
  await page.fill('#set-model', 'fake-model-2');
  assert.equal(await page.isChecked('#set-yanhekt'), true, 'Yanhekt slides are used unless turned off');
  await page.uncheck('#set-yanhekt');
  if (!keyBefore) await page.fill('#set-key', 'e2e-test-key');
  await page.click('#save-settings');
  await page.waitForFunction(() => !document.querySelector('#settings').open);
  await page.waitForFunction(async () => (await window.va.settings()).yanhekt === false);
  let shown;
  for (let i = 0; i < 40 && shown?.model !== 'fake-model-2'; i++) {
    await new Promise((resolve) => setTimeout(resolve, 250));
    shown = JSON.parse(cli(['config', '--json']));
  }
  assert.equal(shown.model, 'fake-model-2');
  if (!keyBefore) {
    assert.equal(shown.key, 'Credential Manager');
    cli(['config', '--provider', 'openai', '--delete-key']);
  }
});

devTest('settings close at once without changes and ask first with them', async () => {
  const shown = () => page.$eval('#settings', (dialog) => dialog.open);
  await page.click('#open-settings');
  await page.waitForSelector('#settings[open]');
  await page.keyboard.press('Escape');
  await page.waitForFunction(() => !document.querySelector('#settings').open);
  await page.click('#open-settings');
  await page.waitForSelector('#settings[open]');
  const limit = await page.inputValue('#set-limit-download');
  await page.fill('#set-limit-download', String(Number(limit) + 1));
  await page.click('#close-settings');
  assert.equal(await shown(), true);
  assert.equal(await page.isVisible('#settings-unsaved'), true);
  await page.click('#discard-settings');
  await page.waitForFunction(() => !document.querySelector('#settings').open);
  await page.click('#open-settings');
  await page.waitForSelector('#settings[open]');
  assert.equal(await page.inputValue('#set-limit-download'), limit, 'the change was dropped');
  await page.mouse.click(5, 5); // outside the dialog
  await page.waitForFunction(() => !document.querySelector('#settings').open);
});

devTest('logs record every job and never the API key', async () => {
  await page.click('#open-settings');
  await page.click('#open-logs');
  await page.waitForSelector('#logs[open] .log-entry');
  const titles = await page.locator('.log-entry').allTextContents();
  assert.ok(titles.some((text) => /处理：sample clip \[e2e\]\.mp4.*完成/.test(text)), titles.join(' | '));
  assert.ok(titles.some((text) => text.includes('总结（一个对话 模型 API · chosen-model · high）')));
  await page.locator('.log-entry', { hasText: '处理：' }).first().click(); // newest of the two processing runs
  await page.waitForFunction(() => document.querySelector('#log-view').textContent.includes('evidence saved'));
  await page.click('#close-logs');
  await page.click('#close-settings');

  const dir = path.join(ROOT, 'gui-data', 'logs');
  const files = [path.join(dir, 'main.log'), ...fs.readdirSync(path.join(dir, 'jobs')).map((name) => path.join(dir, 'jobs', name))];
  const all = files.map((file) => fs.readFileSync(file, 'utf8')).join('\n');
  assert.match(all, /job task-[\w-]+ started: 处理/);
  assert.doesNotMatch(all, /e2e-test-key/);
});

// Runs the DeepSeek route with what the fake page is told to do, and returns the task and its output.
async function runDeepSeek(fake) {
  cli(['pictures', VIDEO, '-o', WORKSPACE, '--use', '0']); // every picture, as earlier rounds linked none of them
  const deepseekTasks = async () => (await page.evaluate(() => window.va.tasks())).filter((item) => item.title.startsWith('总结（DeepSeek 网页'));
  const known = new Set((await deepseekTasks()).map((item) => item.id));
  await app.evaluate(({ BrowserWindow }, values) => {
    const script = Object.entries(values).map(([key, value]) => `localStorage.setItem(${JSON.stringify(key)}, ${JSON.stringify(value)});`).join('');
    return BrowserWindow.getAllWindows().find((win) => win.getTitle() === 'DeepSeek').webContents.executeJavaScript(script);
  }, fake);
  await page.click('.tabs button[data-tab=summary]');
  await turnOnDeepSeek();
  await writeWith('deepseek');
  await page.click('#run-summary');
  for (const end = Date.now() + 120_000; ; await new Promise((resolve) => setTimeout(resolve, 500))) {
    const task = (await deepseekTasks()).find((item) => !known.has(item.id));
    if (task && !['queued', 'running'].includes(task.status)) {
      return { task, output: (await page.evaluate((id) => window.va.taskOutput(id), task.id)).map(([, text]) => text).join('') };
    }
    if (Date.now() > end) assert.fail('the DeepSeek task did not end');
  }
}

trialTest('a DeepSeek task waits out a refusal for sending too often and checks what went out', async () => {
  const before = deepseekApi.messages.length;
  // Refused at the upload and at the send; a message into another conversation; an old answer drawn for a message that
  // never left, which must not pass for the new answer.
  const { task, output } = await runDeepSeek({ uploads: 'refuse', plan: '["refuse","wrong","late"]', sent: '[]', attached: '[]' });
  assert.equal(task.status, 'done', output.slice(-1500));
  assert.match(output, /这条消息接到了别的对话后面，重新发送/);
  assert.match(output, /发出 6 秒还没有开始写/, 'the old answer did not end the wait');
  const messages = deepseekApi.messages.slice(before);
  assert.deepEqual(messages.map((message) => message.parent_message_id), [null, 7, null, 2], 'refused, wrong, the first round, the second');
  assert.equal(messages[0].prompt, messages[2].prompt, 'the same message after the refusal');
  assert.equal(messages[2].ref_file_ids.length, messages[0].ref_file_ids.length);
  const sent = await app.evaluate(({ BrowserWindow }) =>
    BrowserWindow.getAllWindows().find((win) => win.getTitle() === 'DeepSeek').webContents.executeJavaScript('window.sent'));
  assert.ok(sent.slice(1).every((message, index) => message.at - sent[index].at >= 1400), 'messages are kept apart');
  const summaries = fs.readdirSync(WORKSPACE, { recursive: true }).filter((name) => name.endsWith('.md'));
  assert.ok(summaries.every((name) => !fs.readFileSync(path.join(WORKSPACE, name), 'utf8').includes('迟到的旧回答')));
});

trialTest('a long conversation goes on in a new one, with what the next round needs', async () => {
  const before = deepseekApi.messages.length;
  await app.evaluate(() => (process.env.VA_DEEPSEEK_NEW_CHAT_CHARS = '1'));
  // Server busy on every try at first: past the tries it is waited out, not a failure.
  const { task, output } = await runDeepSeek({ plan: '[]', sent: '[]', attached: '[]', busyLeft: '20' });
  await app.evaluate(() => delete process.env.VA_DEEPSEEK_NEW_CHAT_CHARS);
  assert.equal(task.status, 'done', output.slice(-1500));
  assert.match(output, /第 2 轮：对话太长，换一个新对话/);
  const [first, second] = deepseekApi.messages.slice(before);
  assert.equal(second.parent_message_id, null, 'not in the conversation before');
  assert.match(second.prompt, /^下面是之前一个对话里的全部消息/);
  assert.match(second.prompt, /你在做视频总结，一个对话写完整篇/, 'the first message, with the rules');
  assert.match(second.prompt, /大家好，今天讲测试视频/, 'the transcript');
  assert.match(second.prompt, /开场时讲者先说今天要讲一个测试视频/, 'the reply');
  assert.match(second.prompt, /程序检查了你写的单元「图表」/, 'the message now');
  assert.ok(second.ref_file_ids.length > 0 && second.ref_file_ids.length <= first.ref_file_ids.length + 4, 'the pictures');
});

trialTest('a picture that cannot be uploaded stops the message, and the set of pictures stays', async () => {
  const before = deepseekApi.messages.length;
  const set = () => JSON.parse(cli(['pictures', VIDEO, '-o', WORKSPACE, '--json']));
  const nodes = set().nodes;
  const { task, output } = await runDeepSeek({ uploads: 'fail', plan: '[]', sent: '[]', attached: '[]' });
  assert.notEqual(task.status, 'done', output.slice(-1500));
  assert.match(output, /上传 3 次都失败/);
  assert.equal(deepseekApi.messages.length, before, 'nothing went out without its pictures');
  assert.equal(set().current, '0');
  assert.equal(set().nodes.length, nodes.length);
  // What a failed task's page holds is not passed on to the next one.
  assert.equal(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().some((win) => win.getTitle() === 'DeepSeek')), false);
});

test('closing the window keeps the app in the tray', async () => {
  const labels = await app.evaluate(() => global.vaTray.labels());
  for (const label of ['显示窗口', '添加本地视频…', '打开日志文件夹', '退出']) assert.ok(labels.includes(label), label);
  assert.equal(await app.evaluate(() => global.vaTray.tooltip()), 'Video Agent');
  // The main window, not DeepSeek's, which an earlier test opened.
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().find((win) => win.getTitle() !== 'DeepSeek').close());
  assert.equal(await app.evaluate(() => global.vaTray.windowVisible()), false);
  await app.evaluate(() => global.vaTray.click('显示窗口'));
  assert.equal(await app.evaluate(() => global.vaTray.windowVisible()), true);
});

test('embedded terminal runs a command in the video folder', async () => {
  await page.click('.tabs button[data-tab=terminal]');
  // Nothing starts until asked for.
  await page.waitForSelector('#terminal .terminal-note');
  assert.equal(await page.locator('.xterm-rows').count(), 0);
  assert.equal(await page.textContent('#new-terminal'), '启动终端');
  await page.click('#new-terminal');
  await page.waitForSelector('.xterm-rows');
  assert.equal(await page.textContent('#new-terminal'), '新建终端');
  await page.waitForFunction(() => document.querySelector('.xterm-rows').textContent.includes('>'), null, { timeout: 30_000 });
  await page.click('#terminal');
  await page.keyboard.type('echo va-e2e-%CD%');
  await page.keyboard.press('Enter');
  await page.waitForFunction(
    () => /va-e2e-.*sample-clip/.test(document.querySelector('.xterm-rows').textContent.replace(/\s+/g, '')),
    null,
    { timeout: 30_000 },
  );
  if (!process.env.VA_E2E_EXE) return;
  // The packaged app puts its bundled CLI first on the terminal's PATH.
  await page.keyboard.type('where video-agent');
  await page.keyboard.press('Enter');
  await page.waitForFunction(
    () => /resources\\cli\\video-agent\.exe/i.test(document.querySelector('.xterm-rows').textContent.replace(/\s+/g, '')),
    null,
    { timeout: 30_000 },
  );
});

test('a site login is exported as a Netscape cookies file for yt-dlp', async () => {
  const file = path.join(ROOT, 'cookies', 'bilibili.txt');
  const written = await app.evaluate(async ({ session }, file) => {
    const store = session.fromPartition('persist:bilibili');
    const expirationDate = Math.floor(Date.now() / 1000) + 3600;
    const url = 'https://www.bilibili.com/';
    await store.cookies.set({ url, domain: '.bilibili.com', name: 'SESSDATA', value: 'login', httpOnly: true, secure: true, expirationDate });
    await store.cookies.set({ url, name: 'buvid3', value: 'host-only', expirationDate });
    await store.cookies.set({ url: 'https://example.com/', name: 'other', value: 'elsewhere', expirationDate });
    const result = await global.vaAccounts.writeCookies('bilibili', file);
    await store.clearStorageData();
    return [result, await global.vaAccounts.writeCookies('bilibili', `${file}.after-logout`)];
  }, file);
  assert.deepEqual(written, [file, null]);
  const lines = fs.readFileSync(file, 'utf8').trim().split('\n');
  assert.equal(lines[0], '# Netscape HTTP Cookie File');
  assert.ok(lines.some((line) => /^#HttpOnly_\.bilibili\.com\tTRUE\t\/\tTRUE\t\d+\tSESSDATA\tlogin$/.test(line)), lines.join(' | '));
  assert.ok(lines.some((line) => /^www\.bilibili\.com\tFALSE\t\/\tFALSE\t\d+\tbuvid3\thost-only$/.test(line)), lines.join(' | '));
  assert.ok(!lines.some((line) => line.includes('elsewhere')));
});

devTest('accounts are listed in an order of one\'s own, can be hidden, and take an imported cookies.txt', async () => {
  const names = () => page.$$eval('#accounts .account-name', (all) => all.map((item) => item.textContent));
  await page.click('#open-settings');
  await page.waitForSelector('#settings[open] #accounts .account');
  assert.deepEqual(await names(), ['哔哩哔哩', '抖音', 'YouTube']);
  await page.click('#accounts .account[data-account=youtube] button[title=往前]');
  await page.waitForFunction(() => document.querySelector('#accounts .account:nth-child(2)')?.dataset.account === 'youtube');
  await page.click('#accounts .account[data-account=douyin] button:text("隐藏")');
  await page.waitForSelector('#accounts-hidden:not([hidden]) a:text("抖音")');
  assert.deepEqual(await names(), ['哔哩哔哩', 'YouTube']);
  assert.deepEqual((await page.evaluate(() => window.va.settings())).accountOrder, ['bilibili', 'youtube', 'douyin']);
  await page.click('#accounts-hidden a:text("抖音")');
  await page.waitForFunction(() => document.querySelectorAll('#accounts .account').length === 3);
  // A cookies.txt from a browser, for when Google will not sign in here: only the site's own cookies are kept.
  const exported = path.join(ROOT, 'youtube-cookies.txt');
  const later = Math.floor(Date.now() / 1000) + 3600;
  fs.writeFileSync(exported, ['# Netscape HTTP Cookie File',
    `.youtube.com\tTRUE\t/\tTRUE\t${later}\tSAPISID\tfrom-browser`,
    `#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t${later}\tLOGIN_INFO\tsecret`,
    `.google.com\tTRUE\t/\tTRUE\t${later}\tSID\tnot-for-youtube`, ''].join('\n'));
  await app.evaluate(({ dialog }, chosen) => {
    const open = dialog.showOpenDialog;
    globalThis.vaRestoreDialogs = () => Object.assign(dialog, { showOpenDialog: open });
    dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [chosen] });
  }, exported);
  await page.click('#accounts .account[data-account=youtube] button:text("从浏览器导入…")');
  await page.waitForSelector('#cookie-dialog[open] #cookie-home:text("https://www.youtube.com/")');
  await page.click('#cookie-file');
  await page.waitForSelector('#cookie-state:text("导入了 2 条YouTube的 Cookie")');
  await page.waitForSelector('#accounts .account[data-account=youtube] .account-state:text("已登录")');
  await app.evaluate(() => globalThis.vaRestoreDialogs());
  await page.click('#cookie-dialog button[value=close]');
  const file = path.join(ROOT, 'cookies', 'youtube.txt');
  await app.evaluate(({}, file) => global.vaAccounts.writeCookies('youtube', file), file);
  const text = fs.readFileSync(file, 'utf8');
  assert.match(text, /\.youtube\.com\tTRUE\t\/\tTRUE\t\d+\tSAPISID\tfrom-browser/);
  assert.match(text, /#HttpOnly_\.youtube\.com\t.*LOGIN_INFO\tsecret/);
  assert.doesNotMatch(text, /not-for-youtube/);
  await page.click('#accounts .account[data-account=youtube] button:text("退出登录")');
  await page.waitForSelector('#accounts .account[data-account=youtube] .account-state:text("没有登录")');
  await page.click('#close-settings');
  // The hint under the link names what a link from such a site needs.
  await library();
  await page.fill('#download-url', 'https://www.douyin.com/video/7300000000000000000');
  await page.waitForSelector('#download-hint:not([hidden]) #download-login:text("打开")');
  await page.fill('#download-url', 'https://www.youtube.com/watch?v=abc');
  await page.waitForSelector('#download-hint', { state: 'hidden' });
  await page.fill('#download-url', '');
  await page.click('#video-list .video-item');
  await page.waitForSelector('#video:not([hidden])');
});

devTest('a subtitle file of another name replaces the transcript', async () => {
  const file = path.join(ROOT, 'teacher.vtt');
  fs.writeFileSync(file, 'WEBVTT\n\n00:00:01.000 --> 00:00:02.000\n老师给的字幕\n');
  await app.evaluate(({ dialog }, chosen) => {
    const open = dialog.showOpenDialog;
    globalThis.vaRestoreDialogs = () => Object.assign(dialog, { showOpenDialog: open });
    dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [chosen] });
  }, file);
  await page.click('.tabs button[data-tab=transcript]');
  await page.fill('#transcript-filter', '');
  await page.click('#import-subtitles');
  await page.waitForFunction(() => document.querySelector('#transcript').textContent.includes('老师给的字幕'), null, {
    timeout: 60_000,
  });
  await app.evaluate(() => globalThis.vaRestoreDialogs());
  assert.equal(JSON.parse(cli(['show', VIDEO, '-o', WORKSPACE])).manifest.transcript.source, 'file:teacher.vtt');
});

devTest('a folder of slide images is taken and placed by the screen pages', async () => {
  const folder = path.join(ROOT, '课件');
  fs.mkdirSync(folder);
  execFileSync('ffmpeg', ['-v', 'error', '-y', '-ss', '6', '-i', VIDEO, '-frames:v', '1', path.join(folder, 'page.png')]);
  await app.evaluate(({ dialog }, chosen) => {
    const open = dialog.showOpenDialog;
    globalThis.vaRestoreDialogs = () => Object.assign(dialog, { showOpenDialog: open });
    dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [chosen] });
  }, folder);
  await page.click('.tabs button[data-tab=frames]');
  await page.click('#import-slides');
  await page.waitForSelector('#pages-title:text("课件（1）")', { timeout: 60_000 });
  await app.evaluate(() => globalThis.vaRestoreDialogs());
});

// A summary written by the staged route is kept with its data, which the summary page draws; it is saved here from
// data made up for the test, as a version beside the current summary.
devTest('a unit opens beside its footage: pictures under its items, and every time written plays the video from there', async () => {
  const { folder } = JSON.parse(cli(['show', VIDEO, '-o', WORKSPACE]));
  const pictures = fs.readdirSync(path.join(folder, 'frames'), { recursive: true })
    .filter((name) => name.endsWith('.jpg') && !name.includes('layout'))
    .map((name) => `frames/${name.split(path.sep).join('/')}`);
  assert.ok(pictures.length >= 3, pictures.join(', '));
  const item = (id, parent, edge, time, text, shots = []) => ({ id, parent, edge, time, labels: ['事实'], text, details: '', pictures: shots });
  const data = {
    format: 1, title: '测试视频', video: '视频：测试', meta: ['类型：测试'],
    notices: [{ kind: '点名、签到、小测', items: [] }, { kind: '课程要求', items: ['`00:00:02` 看完彩条'] }],
    abstract: '讲者先放 `U000000`，再放彩条。',
    unsure: ['`00:00:06` 彩条的颜色顺序没听清'],
    units: [
      { id: 'U000000', start: 0, end: 4, title: '测试图案', kind: '演示', attach: { line: 'L1' }, items: [
        item('S0', null, null, 1, '讲者先放测试图案。', [{ path: pictures[0], caption: '测试图案', time: 1 }, { path: pictures[1], caption: '测试图案', time: 2 }]),
        item('S1', 'S0', '展开', 2, '图案在 `00:00:03` 换了一格。', [{ path: pictures[2], caption: '换格以后', time: 3 }]),
      ] },
      { id: 'U000004', start: 4, end: 8, title: '彩条', kind: '演示', attach: { line: 'L1' }, items: [item('S0', null, null, 5, '然后放彩条，解 $Ax=b$，两次各花 $5 和 $6。')] },
    ],
    lines: [{ id: 'L1', topic: '测试画面', conclusions: [] }],
    edges: [],
  };
  const file = path.join(ROOT, 'summary-data.json');
  fs.writeFileSync(file, JSON.stringify(data));
  const script = [
    'import json, sys', 'from pathlib import Path', 'from video_agent import importer, summary_data',
    "data = json.loads(Path(sys.argv[3]).read_text(encoding='utf-8'))",
    "target, _ = importer.import_summary(sys.argv[1], sys.argv[2], summary_data.markdown(data), source='测试 分单元写', data=data)",
    'print(json.dumps(Path(target).name))',
  ].join('\n');
  const version = JSON.parse(execFileSync(cliPython(), ['-c', script, VIDEO, WORKSPACE, file], { env: ENV, encoding: 'utf8', windowsHide: true }));
  await page.click('.tabs button[data-tab=summary]');
  await page.selectOption('#summary-version-pick', ''); // lists the versions again
  await page.waitForSelector(`#summary-version-pick option[value="${version}"]`, { state: 'attached' });
  await page.selectOption('#summary-version-pick', version);
  // the current summary is drawn from data too, so wait for this one's own unit
  await page.waitForSelector('#summary .unit-link:has-text("测试图案")');
  // The notices are drawn by kind, an empty kind as 无.
  assert.deepEqual(await page.locator('#summary h4').allTextContents(), ['点名、签到、小测', '课程要求']);
  assert.equal(await page.locator('#summary h4 + p', { hasText: '无' }).count(), 1);
  // A formula written between dollar signs is set as one; two prices in a sentence are not.
  const said = page.locator('#summary .outline-row', { hasText: '然后放彩条' });
  assert.equal(await said.locator('.katex').count(), 1);
  assert.ok((await said.textContent()).includes('两次各花 $5 和 $6'));
  // The id the model put in backticks in 概要 is a link to its unit, not code.
  assert.equal(await page.locator('#summary p a[href="#U000000"]').count(), 1);
  assert.equal(await page.locator('#summary p code', { hasText: 'U000000' }).count(), 0);
  // The sections and the lines of the outline are listed beside it.
  await page.waitForSelector('#summary-side:not([hidden])');
  assert.ok((await page.textContent('#summary-toc')).includes('概要'));
  assert.ok((await page.textContent('#summary-toc')).includes('要点提纲'));
  assert.deepEqual(await page.locator('#summary-toc .toc-line').allTextContents(), ['测试图案', '彩条']);
  // Its edge drags it wider, and folded away it leaves its room to the summary.
  const widths = () => page.evaluate(() => [document.querySelector('#summary-side').offsetWidth, document.querySelector('#summary').offsetWidth]);
  const [side, text] = await widths();
  await page.locator('#toc-resize').hover({ position: { x: 3, y: 5 } }); // scrolls to it on a short screen
  const edge = await page.locator('#toc-resize').boundingBox();
  await page.mouse.move(edge.x + edge.width / 2, edge.y + 5);
  await page.mouse.down();
  await page.mouse.move(edge.x + edge.width / 2 - 60, edge.y + 5, { steps: 3 });
  await page.mouse.up();
  const [wider, narrower] = await widths();
  assert.deepEqual([wider - side, text - narrower], [60, 60]);
  await page.click('#toc-fold');
  assert.equal(await page.isVisible('#summary-toc'), false);
  assert.ok((await widths())[1] > text);
  await page.click('#toc-fold');
  assert.deepEqual(await widths(), [wider, narrower]);
  // The video's header slides away as the page is read down and comes back as it is scrolled up; the tabs stay.
  const tucked = () => page.$eval('#video .video-head', (head) => head.classList.contains('tucked'));
  const scroll = (top) => page.evaluate((at) => document.querySelector('#video .panel[data-panel=summary]').scrollTo(0, at), top);
  await scroll(0); // hovering the list's edge above scrolls a short window down, which slides the header away
  await page.waitForFunction(() => !document.querySelector('#video .video-head').classList.contains('tucked'));
  assert.equal(await page.isVisible('#video .video-head'), true);
  await page.waitForTimeout(400); // a scroll while the header slides back is not the reader's (head.js SETTLE_MS)
  await page.evaluate(() => (document.querySelector('#summary').style.minHeight = '5000px'));
  // A few pixels at a time, as a trackpad scrolls, still count: what matters is how far the page has gone one way.
  const creep = (by, frames) =>
    page.evaluate(
      async ([step, count]) => {
        const panel = document.querySelector('#video .panel[data-panel=summary]');
        for (let i = 0; i < count; i++) {
          panel.scrollBy(0, step);
          await new Promise((resolve) => requestAnimationFrame(resolve));
        }
      },
      [by, frames],
    );
  await creep(4, 60);
  assert.equal(await tucked(), true);
  await page.waitForTimeout(400);
  await creep(-4, 12);
  assert.equal(await tucked(), false);
  await page.waitForTimeout(400);
  await scroll(3000);
  await page.waitForFunction(() => document.querySelector('#video .video-head').classList.contains('tucked'));
  assert.equal(await page.isVisible('#video .tabs'), true);
  // The outline's switch stays at the very top of the page, with no strip above it for the text to show through.
  await page.waitForFunction(() => {
    const panel = document.querySelector('#video .panel[data-panel=summary]').getBoundingClientRect();
    return Math.abs(document.querySelector('#summary .outline-bar').getBoundingClientRect().top - panel.top) < 1;
  });
  await page.waitForTimeout(400); // the slide's own change of the page's height is not taken for scrolling
  await scroll(2800);
  await page.waitForFunction(() => !document.querySelector('#video .video-head').classList.contains('tucked'));
  await page.waitForTimeout(400);
  await scroll(3000);
  await page.waitForFunction(() => document.querySelector('#video .video-head').classList.contains('tucked'));
  // Another tab starts at its top, with the header.
  await page.click('.tabs button[data-tab=frames]');
  assert.equal(await tucked(), false);
  await page.click('.tabs button[data-tab=summary]');
  await page.waitForSelector('#summary .unit-link:has-text("测试图案")');
  // Back to the top, once the first screen is scrolled past.
  await page.evaluate(() => (document.querySelector('#summary').style.minHeight = '5000px'));
  await scroll(3000);
  await page.waitForSelector('#summary-top:not([hidden])');
  await page.click('#summary-top');
  await page.waitForFunction(() => document.querySelector('#video .panel[data-panel=summary]').scrollTop === 0);
  await page.waitForSelector('#summary-top[hidden]', { state: 'attached' });
  assert.equal(await tucked(), false);
  await page.evaluate(() => (document.querySelector('#summary').style.minHeight = ''));
  await page.click('#summary .unit-link:has-text("测试图案")');
  await page.waitForSelector('#unit-dialog[open]');
  assert.equal(await page.getAttribute('#unit-dialog', 'data-folded'), 'true', 'the footage starts folded');
  // Pictures under their item; two in a row with one caption are one, which counts them.
  assert.equal(await page.locator('#unit-dialog .thumb').count(), 2);
  assert.match(await page.textContent('#unit-dialog .thumb >> nth=0'), /2 张/);
  // Beside the text in a column of their own, each level with its item; the text has none between its lines.
  assert.equal(await page.getAttribute('#unit-dialog .unit-body', 'data-margin'), 'true');
  assert.equal(await page.locator('#unit-dialog .unit-items .thumb').count(), 0);
  const level = await page.evaluate(() => {
    const line = document.querySelector('#unit-dialog .unit-item-line').getBoundingClientRect();
    const box = document.querySelector('#unit-dialog .unit-margin .thumbs').getBoundingClientRect();
    return [Math.round(box.top - line.top), box.left > line.right];
  });
  assert.deepEqual(level, [0, true]);
  // A picture opens large over the window, which stays as it was: the footage folded, the text where it was.
  await page.click('#unit-dialog .thumb-image >> nth=1');
  await page.waitForSelector('#lightbox[open]');
  assert.ok((await page.getAttribute('#lightbox-image', 'src')).includes(path.basename(pictures[2])));
  assert.equal(await page.getAttribute('#unit-dialog', 'data-folded'), 'true');
  assert.match(await page.textContent('#lightbox-caption'), /^图 3\/3 · 换格以后/);
  // It steps back through the unit's pictures, and plays the video from the one shown.
  await page.keyboard.press('ArrowLeft');
  assert.ok((await page.getAttribute('#lightbox-image', 'src')).includes(path.basename(pictures[1])));
  await page.click('#lightbox-tools button:has-text("下一张")');
  assert.equal(await page.isVisible('#lightbox[open]'), true);
  // As large as the window holds, however small the picture itself.
  const fill = await page.evaluate(() => {
    const box = document.querySelector('#lightbox-image').getBoundingClientRect();
    return Math.max(box.width / innerWidth, box.height / innerHeight);
  });
  assert.ok(fill > 0.8, String(fill));
  await page.click('#lightbox-image');
  await page.waitForSelector('#lightbox', { state: 'hidden' });
  assert.equal(await page.getAttribute('#unit-dialog', 'data-folded'), 'true');
  await page.click('#unit-dialog .thumb-image >> nth=1');
  await page.click('#lightbox-tools button:has-text("▶ 从 00:00:03 播放")');
  await page.waitForSelector('#lightbox', { state: 'hidden' });
  await page.waitForFunction(() => {
    const video = document.querySelector('#unit-dialog .stage-video');
    return !video.hidden && video.readyState >= 1 && Math.abs(video.currentTime - 3) < 1;
  });
  await page.click('#unit-dialog .stage-fold');
  await page.waitForSelector('#unit-dialog[data-folded=true]');
  // A time in the text unfolds the footage and plays the video from there.
  const playing = (second) => page.waitForFunction((at) => {
    const video = document.querySelector('#unit-dialog .stage-video');
    return !video.hidden && video.readyState >= 1 && Math.abs(video.currentTime - at) < 1;
  }, second);
  await page.click('#unit-dialog .time-link:text("00:00:03")');
  await page.waitForSelector('#unit-dialog[data-folded=false]');
  await playing(3);
  await page.click('#unit-dialog .close-x');
  await page.waitForSelector('#unit-dialog', { state: 'hidden' });
  // A time in the outline opens the unit it falls in, playing from there.
  await page.click('#summary .outline-time:has-text("00:00:04")');
  await page.waitForSelector('#unit-dialog[open] .unit-title:has-text("彩条")');
  await playing(4);
  await page.click('#unit-dialog .close-x');
  await page.selectOption('#summary-version-pick', '');
});

devTest('remove the video from the list', async () => {
  await page.click('.tabs button[data-tab=process]'); // the header is not shown on the summary tab
  await page.click('#remove-video');
  await page.waitForSelector('.app[data-screen=library]');
  assert.equal(await page.locator('#video-list .video-item').count(), 0);
});

devTest('added local videos are processed at once, and those without subtitles are asked about first', async () => {
  const folder = path.join(ROOT, 'local');
  fs.mkdirSync(folder);
  const withSubs = path.join(folder, 'with subs.mp4');
  const bare = path.join(folder, 'bare.mp4');
  fs.copyFileSync(VIDEO, withSubs);
  fs.copyFileSync(VIDEO.replace(/\.mp4$/, '.srt'), withSubs.replace(/\.mp4$/, '.srt'));
  fs.copyFileSync(VIDEO, bare);
  await app.evaluate(({ dialog }, chosen) => {
    const open = dialog.showOpenDialog;
    globalThis.vaRestoreDialogs = () => Object.assign(dialog, { showOpenDialog: open });
    dialog.showOpenDialog = async () => ({ canceled: false, filePaths: chosen });
  }, [withSubs, bare]);
  await library();
  await page.click('#add-videos');
  await page.waitForSelector('#nosubs-dialog[open]');
  await app.evaluate(() => globalThis.vaRestoreDialogs());
  assert.equal(await page.textContent('#nosubs-list'), 'bare.mp4');
  await page.click('#nosubs-dialog button[value=later]');
  await page.waitForSelector('#video-list .video-item:has-text("with subs") .badge:text("已处理")', { state: 'attached', timeout: 60_000 });
  assert.match(await page.textContent('#video-list .video-item:has-text("bare")'), /未处理/);

  // Yanhekt recordings with their slides beside them are only imported, so they run together.
  await page.evaluate(() => window.va.saveSettings({ yanhekt: true })); // turned off by the settings test
  const recordings = ['第1周', '第2周'].map((week) => {
    const video = path.join(folder, `screen_${week}.mp4`);
    fs.copyFileSync(VIDEO, video);
    fs.copyFileSync(VIDEO.replace(/\.mp4$/, '.srt'), video.replace(/\.mp4$/, '.srt'));
    const slides = path.join(folder, `slides_${week}`);
    fs.mkdirSync(slides);
    execFileSync('ffmpeg', ['-v', 'error', '-y', '-i', VIDEO, '-frames:v', '1', path.join(slides, 'Slide_001.png')]);
    const events = [{ id: 'a', changeAt: 0, initialFile: 'Slide_001.png' }];
    fs.writeFileSync(path.join(slides, 'timeline.json'), JSON.stringify({ events, resolutions: { a: { file: 'Slide_001.png', state: 'canonical' } } }));
    return video;
  });
  await app.evaluate(({ dialog }, chosen) => {
    const open = dialog.showOpenDialog;
    globalThis.vaRestoreDialogs = () => Object.assign(dialog, { showOpenDialog: open });
    dialog.showOpenDialog = async () => ({ canceled: false, filePaths: chosen });
  }, recordings);
  await library();
  await page.click('#add-videos');
  for (const week of ['第1周', '第2周']) {
    await page.waitForSelector(`#video-list .video-item:has-text("screen_${week}") .badge:text("已处理")`, { state: 'attached', timeout: 60_000 });
  }
  await app.evaluate(() => globalThis.vaRestoreDialogs());
  const imported = await page.evaluate(async () => (await window.va.tasks()).filter((task) => /screen_/.test(task.title)));
  assert.deepEqual(imported.map((task) => [task.direct, task.status]), [[true, 'done'], [true, 'done']]);
});

devTest('chosen videos are deleted together: a downloaded one with its file, a local one keeps its file', async () => {
  const got = path.join(WORKSPACE, '下载', 'got [BV1].mp4');
  fs.mkdirSync(path.dirname(got), { recursive: true });
  fs.copyFileSync(VIDEO, got);
  fs.copyFileSync(VIDEO.replace(/\.mp4$/, '.srt'), got.replace(/\.mp4$/, '.ai-zh.srt'));
  cli(['process', got, '-o', WORKSPACE, '--subtitles', got.replace(/\.mp4$/, '.ai-zh.srt')]);
  await app.evaluate(({ dialog }, chosen) => {
    const open = dialog.showOpenDialog;
    globalThis.vaRestoreDialogs = () => Object.assign(dialog, { showOpenDialog: open });
    dialog.showOpenDialog = async () => ({ canceled: false, filePaths: chosen });
  }, [got]);
  await library();
  await page.click('#add-videos');
  await page.waitForSelector('#video-list .video-item:has-text("got [BV1]") .badge:text("已处理")', { state: 'attached', timeout: 60_000 });
  await app.evaluate(() => globalThis.vaRestoreDialogs());
  const local = path.join(ROOT, 'local', 'with subs.mp4');
  const folders = () => fs.readdirSync(WORKSPACE).filter((name) => /^(got|with-subs)/.test(name));
  assert.equal(folders().length, 2);
  await library();
  await page.click('#choose-videos');
  await page.click('#video-list .video-item:has-text("got [BV1]")');
  await page.click('#video-list .video-item:has-text("with subs")');
  assert.equal(await page.textContent('#delete-chosen'), '删除 2 个');
  await page.click('#delete-chosen'); // its confirm() is accepted
  await page.waitForFunction(() => !document.querySelector('#video-list .video-item.choosing'));
  assert.equal(await page.locator('#video-list .video-item:has-text("got [BV1]")').count(), 0);
  assert.equal(await page.locator('#video-list .video-item:has-text("with subs")').count(), 0);
  assert.deepEqual(folders(), [], 'their folders are gone');
  assert.equal(fs.existsSync(got) || fs.existsSync(got.replace(/\.mp4$/, '.ai-zh.srt')), false, 'downloaded: the files go');
  assert.equal(fs.existsSync(local), true, 'added from disk: the file stays');
});

devTest('ticked tasks stop together, and 全部停止 stops the rest', async () => {
  // A page that never finishes: a byte every half second, so yt-dlp keeps reading it and never times out.
  const sockets = new Set();
  const server = http.createServer((request, response) => {
    response.writeHead(200, { 'Content-Type': 'text/html' });
    const timer = setInterval(() => response.write(' '), 500);
    response.on('close', () => clearInterval(timer));
  });
  server.on('connection', (socket) => (sockets.add(socket), socket.on('close', () => sockets.delete(socket))));
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const port = /** @type {import('node:net').AddressInfo} */ (server.address()).port;
  try {
    // Four downloads of it: three run (the default limit), the fourth is queued.
    await page.evaluate((url) => Promise.all(['甲', '乙', '丙', '丁'].map((name) => window.va.addTask({
      kind: 'download', title: `等待${name}`, url: `${url}/${encodeURIComponent(name)}`,
    }))), `http://127.0.0.1:${port}`);
    await library();
    if (await page.isHidden('#log')) await page.click('#open-tasks');
    const item = (name) => `#task-list .task-item:has-text("等待${name}")`;
    const states = () => page.evaluate(async () => {
      const tasks = (await window.va.tasks()).filter((task) => task.title.startsWith('等待'));
      const outputs = await Promise.all(tasks.map((task) => window.va.taskOutput(task.id)));
      return tasks.map((task, i) => `${task.title} ${task.status}: ${JSON.stringify(outputs[i]).slice(0, 400)}`).join('\n');
    });
    try {
      await page.waitForSelector(`${item('乙')} .badge:text("运行中")`, { timeout: 15_000 });
    } catch (error) {
      assert.fail(`等待乙 is not running:\n${await states()}\n${error.message}`);
    }
    const stopped = async (name) => {
      try {
        await page.waitForSelector(`${item(name)} .badge:text("已停止")`, { timeout: 15_000 });
      } catch (error) {
        assert.fail(`等待${name} did not stop:\n${await states()}\n${error.message}`);
      }
    };
    assert.equal(await page.isDisabled('#stop-all'), false);
    assert.equal(await page.isHidden('#stop-picked'), true, 'nothing ticked yet');
    await page.check(`${item('甲')} .pick`);
    await page.check(`${item('丁')} .pick`);
    assert.equal(await page.textContent('#stop-picked'), '停止所选（2）');
    await page.click('#stop-picked');
    await stopped('甲');
    await stopped('丁');
    assert.equal(await page.textContent(`${item('乙')} .badge`), '运行中', 'the ones not ticked go on');
    await page.click('#stop-all'); // its confirm() is accepted
    await stopped('乙');
    await stopped('丙');
    assert.equal(await page.isDisabled('#stop-all'), true);
    assert.equal(await page.$$eval('#task-list .pick', (all) => all.length), 0);
    // Clearing the ended tasks takes the shown one's output with it.
    await page.click(`${item('甲')} .name`);
    await page.waitForFunction(() => document.querySelector('#log-text').textContent.includes('已停止'));
    await page.click('#clear-tasks');
    await page.waitForFunction(() => !document.querySelector('#task-list .task-item'));
    assert.equal(await page.textContent('#log-text'), '');
  } finally {
    for (const socket of sockets) socket.destroy();
    server.close();
  }
});

