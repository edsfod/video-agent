// The 总结 tab: who writes (a chat AI the user carries messages to, or the program), models, versions and importing a
// text.

import { $, $$, baseName, current, element, failed, joinPath, markdown, pageVideo, state } from './state.js';
import { ACTIVE, addTask, logAppend, sameVideo } from './task-panel.js';
import { when } from './updates.js';
import { refresh } from './video-list.js';
import { renderOutlines } from './summary-view.js';
import { initToc, renderToc } from './toc.js';
import { pictureSetLabel, showImage, showPictures } from './video-view.js';

// The command lines besides agy that write through the staged run (staged_cli.py), by their route and --channel name.
export const COMMAND_LINES = { claude: 'Claude Code', codex: 'Codex', pi: 'pi', grok: 'Grok', hermes: 'Hermes', dsh: 'DeepSeek Harness' };
const ROUTE_NOTES = {
  ...Object.fromEntries(
    Object.entries(COMMAND_LINES).map(([route, name]) => [route, `程序检查写出的内容，有问题自己让模型改。用你在 ${name} 里的登录和额度。`]),
  ),
  staged: '程序检查写出的内容，有问题自己让模型改。用你的 Antigravity 账号和额度。',
  api: '程序检查写出的内容，有问题自己让模型改。字幕和画面会发给该服务商，用量按它的价格计。',
  deepseek: '程序打开 DeepSeek 窗口一轮轮地发（第一次要在里面登录），每一轮都能在窗口里看到。',
};
const PROVIDERS = { anthropic: 'Anthropic', openai: 'OpenAI 兼容接口', deepseek: 'DeepSeek' };

// Who writes, as a task's title names it: the names 谁来写 lists (agy without its brackets, which the title has).
const writerName = (route) => ({ staged: 'agy', api: '模型 API', deepseek: 'DeepSeek 网页', ...COMMAND_LINES })[route];
export const routeMissing = (route) =>
  (route === 'staged' && !state.env.agy) || (route in COMMAND_LINES && !state.tools?.writers?.[route]);
// DeepSeek's web chat is a route only when turned on in the settings.
const routeOff = (route) => route === 'deepseek' && !state.settings.deepseekWeb;
// The routes that write through the staged run (summarize --staged): agy, the model API and the other command lines.
export const STAGED_ROUTES = ['staged', 'api', ...Object.keys(COMMAND_LINES)];

// The routes under 程序自动写, as 谁来写 lists them; `copy` is the other way, 自己交给网页 AI.
const AUTO_ROUTES = ['staged', ...Object.keys(COMMAND_LINES), 'api', 'deepseek'];
// The model API's provider, named beside it; read once and again after the settings close.
/** @type {Promise<string> | null} */
let provider = null;
$('settings').addEventListener('close', () => (provider = null));
function providerName() {
  provider ||= window.va.cliJson(['config', '--json']).then((config) => (failed(config) ? '' : PROVIDERS[config.provider] || ''));
  return provider;
}

// The model and thinking level each route runs with, chosen on the summary page and kept per route. Empty means the
// route's own default. The lists come from models.js through the main process, read once per route while the window is
// open; a model not in the list is typed in under 自定义….
const CUSTOM_MODEL = '\u0000custom';
export const modelFor = (route) => (state.settings.routeModels || {})[route] || '';
export const effortFor = (route) => (state.settings.routeEfforts || {})[route] || '';
export const modelTakes = (route) => STAGED_ROUTES.includes(route);
// The staged route's fix turns run on a model of their own, kept as the route 'staged-fix'.
export const FIX_ROUTE = 'staged-fix';
// How the staged route writes (staged.suggested): by default as the video's length suggests, up to 20 minutes in one
// conversation, longer in stages; a way chosen here is kept.
const SHORT_S = 20 * 60;
const WAYS = { staged: '分单元写', one: '一个对话写完' };
/** @param {number} seconds */
const suggestedWay = (seconds) => (seconds <= SHORT_S ? 'one' : 'staged');
/** A video not processed has no length, and no summary can be started for it. @param {any} video */
export const stagedWay = (video) =>
  state.settings.stagedWay || (video?.info?.duration_s ? suggestedWay(video.info.duration_s) : 'staged');
/** Whether a summary by `route` is written in one conversation, and its name in the task's title. @param {string} route @param {any} video */
export const summaryWay = (route, video) => {
  const one = STAGED_ROUTES.includes(route) && stagedWay(video) === 'one';
  const way = !STAGED_ROUTES.includes(route) ? '' : one ? '一个对话 ' : '分单元写 ';
  return { one, name: way + writerName(route) };
};

// Who writes and how: on the summary page and in a collection's 总结 dialog (lists.js), the same saved choices in
// controls whose ids begin with `prefix`.
/**
 * @typedef {object} Fields
 * @property {'route' | 'batch'} prefix
 * @property {() => string | null} route the writer chosen
 * @property {(route: string) => void} choose another writer was chosen
 * @property {() => number | undefined} seconds the video's length; undefined for several videos
 * @property {() => void} [changed] after a choice is saved
 */
const field = (/** @type {Fields} */ fields, /** @type {string} */ name) => $(`${fields.prefix}-${name}`);

function renderWay(/** @type {Fields} */ fields) {
  const shown = STAGED_ROUTES.includes(String(fields.route()));
  field(fields, 'way-label').hidden = !shown;
  if (!shown) return;
  const seconds = fields.seconds();
  const byLength = seconds ? `按时长（${Math.round(seconds / 60)} 分钟：${WAYS[suggestedWay(seconds)]}）` : '按时长（超过 20 分钟的分单元写）';
  field(fields, 'way').replaceChildren(
    element('option', { value: '', textContent: byLength }),
    ...Object.entries(WAYS).map(([value, label]) => element('option', { value, textContent: label })),
  );
  field(fields, 'way').value = state.settings.stagedWay || '';
}
const modelLists = {};

async function renderModel(/** @type {Fields} */ fields) {
  const route = fields.route();
  field(fields, 'model-label').hidden = !route || !modelTakes(route);
  if (!route || !modelTakes(route)) return;
  const select = field(fields, 'model');
  const custom = field(fields, 'model-custom');
  const fill = (list, note) => {
    if (route !== fields.route()) return; // another route was chosen meanwhile
    const saved = modelFor(route);
    const known = list.models.some((model) => model.value === saved);
    select.replaceChildren(
      element('option', {
        value: '',
        textContent: { api: '默认（设置里的模型）', staged: '默认（gemini-4-hydrogen-high）' }[route] || '默认（它自己的默认模型）',
      }),
      ...list.models.map((model) => element('option', { value: model.value, textContent: model.label })),
      element('option', { value: CUSTOM_MODEL, textContent: '自定义…' }),
    );
    select.value = !saved ? '' : known ? saved : CUSTOM_MODEL;
    custom.hidden = select.value !== CUSTOM_MODEL;
    if (select.value === CUSTOM_MODEL) custom.value = saved;
    // A model may list the levels it takes; otherwise the route's list is for all.
    const levels = list.models.find((model) => model.value === saved)?.efforts || list.efforts;
    field(fields, 'effort-label').hidden = !levels.length;
    field(fields, 'effort').replaceChildren(
      element('option', { value: '', textContent: '默认' }),
      ...levels.map((level) => element('option', { value: level, textContent: level })),
    );
    field(fields, 'effort').value = levels.includes(effortFor(route)) ? effortFor(route) : '';
    field(fields, 'model-note').textContent = note || '';
    field(fields, 'fix-model-label').hidden = route !== 'staged';
    field(fields, 'fix-model-custom').hidden = true;
    if (route === 'staged') {
      const fix = modelFor(FIX_ROUTE);
      field(fields, 'fix-model').replaceChildren(
        element('option', { value: '', textContent: '默认（gemini-4-hydrogen-medium）' }),
        ...list.models.map((model) => element('option', { value: model.value, textContent: model.label })),
        element('option', { value: CUSTOM_MODEL, textContent: '自定义…' }),
      );
      field(fields, 'fix-model').value = !fix ? '' : list.models.some((model) => model.value === fix) ? fix : CUSTOM_MODEL;
      field(fields, 'fix-model-custom').hidden = field(fields, 'fix-model').value !== CUSTOM_MODEL;
      if (!field(fields, 'fix-model-custom').hidden) field(fields, 'fix-model-custom').value = fix;
    }
  };
  if (!modelLists[route]) {
    fill({ models: [], efforts: [] }, '正在读取模型列表…');
    modelLists[route] = window.va.models(route).catch((error) => ({ models: [], efforts: [], error: error.message }));
  }
  const list = await modelLists[route];
  if (list.error) delete modelLists[route]; // asked again next time
  const unread = list.models.length || route in COMMAND_LINES ? '' : '没有读到模型列表，可以选「自定义…」自己填。';
  fill(list, list.error ? `读不到模型列表：${list.error}。可以选「自定义…」自己填。` : unread);
}

export function bindFields(/** @type {Fields} */ fields) {
  const save = async (changes) => {
    state.settings = await window.va.saveSettings(changes);
    fields.changed?.();
  };
  const keep = (/** @type {'routeModels' | 'routeEfforts'} */ key, /** @type {string} */ route, /** @type {string} */ value) =>
    save({ [key]: { ...(state.settings[key] || {}), [route]: value } });
  field(fields, 'writer').onchange = () => fields.choose(field(fields, 'writer').value);
  field(fields, 'way').onchange = () => save({ stagedWay: field(fields, 'way').value });
  field(fields, 'model').onchange = async () => {
    const custom = field(fields, 'model').value === CUSTOM_MODEL;
    field(fields, 'model-custom').hidden = !custom;
    if (custom) return field(fields, 'model-custom').focus();
    await keep('routeModels', String(fields.route()), field(fields, 'model').value);
    renderModel(fields); // the thinking levels may follow the model
  };
  field(fields, 'model-custom').onchange = () => keep('routeModels', String(fields.route()), field(fields, 'model-custom').value.trim());
  field(fields, 'fix-model').onchange = () => {
    const custom = field(fields, 'fix-model').value === CUSTOM_MODEL;
    field(fields, 'fix-model-custom').hidden = !custom;
    if (custom) return field(fields, 'fix-model-custom').focus();
    keep('routeModels', FIX_ROUTE, field(fields, 'fix-model').value);
  };
  field(fields, 'fix-model-custom').onchange = () => keep('routeModels', FIX_ROUTE, field(fields, 'fix-model-custom').value.trim());
  field(fields, 'effort').onchange = () => keep('routeEfforts', String(fields.route()), field(fields, 'effort').value);
}

export function renderFields(/** @type {Fields} */ fields) {
  renderWriter(fields);
  renderModel(fields);
  renderWay(fields);
}

/** @type {Fields} */
const PAGE = {
  prefix: 'route',
  route: () => state.route,
  choose: (route) => {
    state.route = state.autoRoute = route;
    renderSetup(current());
  },
  seconds: () => current()?.info?.duration_s,
};

// The writer 程序自动写 starts with: the one used last, else the first that is there.
export const autoRoute = () =>
  [state.autoRoute, 'staged', 'api'].find((route) => route && !routeOff(route) && !routeMissing(route)) || 'api';

// Who writes: nothing is chosen for the user, who first says which of the two ways.
function chooseWay(way) {
  if (way === 'web') state.route = 'copy';
  else state.route = state.autoRoute = autoRoute();
  // Only the setup above changes: the text below is the same whichever writes the next one.
  renderSetup(current());
}
for (const button of $$('[data-way]')) button.onclick = () => chooseWay(button.dataset.way);

async function renderWriter(/** @type {Fields} */ fields) {
  const select = field(fields, 'writer');
  const option = (route, name) => element('option', { value: route, textContent: name, disabled: routeMissing(route) });
  const names = (api) => ({
    ...COMMAND_LINES,
    staged: routeMissing('staged') ? 'Antigravity（agy，没有找到）' : 'Antigravity（agy）',
    api: api ? `模型 API（${api}）` : '模型 API',
    deepseek: 'DeepSeek 网页',
  });
  const fill = (api) => {
    // A command line not installed is left out; agy, the first way, stays and says it was not found. DeepSeek's web
    // chat opens a window for each video, so it is offered for one video only.
    const offered = AUTO_ROUTES.filter(
      (route) => !routeOff(route) && !(route in COMMAND_LINES && routeMissing(route)) && !(route === 'deepseek' && fields.prefix === 'batch'),
    );
    select.replaceChildren(...offered.map((route) => option(route, names(api)[route])));
    select.value = String(fields.route());
    select.title = routeMissing('staged') ? '没有找到 agy（winget install Google.AntigravityCLI）' : '';
  };
  fill('');
  const api = await providerName();
  if (AUTO_ROUTES.includes(String(fields.route()))) fill(api);
}
bindFields(PAGE);

// The chat way: which message is next, where it goes, and the two ways out of a conversation that went wrong.
function renderWeb(video) {
  const info = video.info;
  const waiting = info?.chat_message || 0; // 0: no message has been taken
  const number = waiting || 1;
  const fresh = state.web.newChat === video.path && number > 1;
  $('web-take').textContent = `第 1 步　拿第 ${number} 条消息`;
  $('web-send').textContent = fresh
    ? '新开一个对话发过去：消息里带着前面的全部内容。'
    : number > 1
      ? '发到刚才的同一个对话。'
      : '新开一个对话，发过去。';
  for (const id of ['copy-message', 'export-folder', 'import-summary']) $(id).disabled = packing || !info?.processed;
  $('web-restart').disabled = packing;
  $('web-new-chat').hidden = number < 2;
  $('web-new-chat').textContent = fresh ? '还用原来的对话' : '原来的对话找不到了';
  $('web-restart').hidden = !waiting;
  $('export-limit').value = state.settings.webFiles || 50;
}

// Which set of pictures the next summary is given, by any route (pictures.py); the 画面 tab chooses it.
async function renderPictureSet(video) {
  const line = $('summary-pictures');
  line.hidden = true;
  if (!video.info?.processed) return;
  const sets = await window.va.cliJson(['pictures', video.path, '-o', state.settings.workspace, '--json']);
  if (failed(sets) || pageVideo() !== video) return;
  const node = sets.nodes.find((item) => item.id === sets.current);
  if (!node) return;
  line.textContent = `画面：用「${pictureSetLabel(node)}」这套，在「画面」里可以换。`;
  line.hidden = false;
}

// The card above the text: who writes, what the chosen way takes, and its buttons.
export function renderSetup(video) {
  if (state.route && routeOff(state.route)) state.route = null;
  if (state.route && routeMissing(state.route)) state.route = 'api';
  const info = video.info;
  const way = !state.route ? null : state.route === 'copy' ? 'web' : 'auto';
  $('way-choice').hidden = !!way;
  $('way-chosen').hidden = !way;
  for (const button of $$('.way-switch [data-way]')) button.setAttribute('aria-pressed', String(button.dataset.way === way));
  $('way-auto').hidden = way !== 'auto';
  $('way-web').hidden = way !== 'web';
  const status = way !== 'web' ? '' : state.web.saved === video.path ? '已存成总结。' : (info?.chat_message || 0) > 1 ? '上一条回答查过了，还有要改的地方。' : '';
  $('web-status').textContent = status;
  $('web-status').hidden = !status;
  $('open-summary').hidden = !info?.summary;
  if (way === 'web') renderWeb(video);
  if (way !== 'auto') return;
  renderFields(PAGE);
  $('route-note').textContent = ROUTE_NOTES[String(state.route)] || '';
  $('run-summary').disabled = !info?.processed;
  $('run-summary').textContent = info?.summary ? '重新生成总结' : '生成总结';
  $('rounds-limit-label').hidden = state.route !== 'deepseek';
  $('rounds-limit').value = state.settings.webRounds || 6;
}

export async function renderSummary(video) {
  renderSetup(video);
  const article = $('summary');
  const info = video.info;
  renderPictureSet(video);
  $('summary-side').hidden = true;
  if (!info?.processed) {
    $('summary-versions').hidden = true;
    article.replaceChildren(element('p', { className: 'placeholder', textContent: '先在「处理」里处理这个视频，再生成总结。' }));
    return;
  }
  if (!info.summary) {
    $('summary-versions').hidden = true;
    article.replaceChildren(element('p', { className: 'placeholder', textContent: '还没有总结。' }));
    return;
  }
  // Versions live beside 总结.md (versions.py), so the links in any of them resolve from the same folder.
  const found = await window.va.cliJson(['versions', video.path, '-o', state.settings.workspace, '--json']);
  const list = failed(found) ? { current: null, versions: [] } : found;
  const chosen = state.version;
  if (!chosen || chosen.video !== video.path || !list.versions.some((entry) => entry.file === chosen.file)) {
    state.version = null;
  }
  renderVersions(list);
  const version = state.version;
  const shown = (version && list.versions.find((entry) => entry.file === version.file)?.path) || info.summary;
  const banner = () =>
    state.version &&
    article.prepend(element('p', { className: 'version-banner', textContent: '正在看另一个版本；点「设为当前」才会换掉现在的总结。' }));
  // A text written from data (the staged route) is drawn from the data: two outlines and units that open
  // (summary-view.js); any other is its Markdown.
  const entry = (version && list.versions.find((item) => item.file === version.file)) || list.current;
  if (entry?.data) {
    const found = await window.va.cliJson(['outlines', entry.data, '--json']);
    if (!failed(found)) {
      // The outlines are drawn again when another is chosen; the list beside them follows.
      const drawn = () => renderToc(article);
      renderOutlines(article, found, (href) => openTarget(info, href), { video: video.path, folder: info.folder, browse: showPictures, drawn });
      banner();
      return;
    }
  }
  const text = await window.va.read(shown);
  article.innerHTML = markdown(text || '');
  banner();
  renderToc(article);
  gatherPointPictures(article);
  for (const link of article.querySelectorAll('a[href]')) {
    const href = link.getAttribute('href') || '';
    /** @type {HTMLAnchorElement} */ (link).onclick = (event) => {
      event.preventDefault();
      if (href.startsWith('#')) return showEntry(article, href.slice(1));
      openTarget(info, href);
    };
  }
}

// A link in a summary: a web page, a picture (shown in the app), or a file of the video's folder or an absolute one.
function openTarget(info, href) {
  if (/^https?:/.test(href)) return window.va.external(href);
  const target = decodeURIComponent(href.replace(/^<|>$/g, ''));
  const file = /^[a-z]:/i.test(target) ? target.replace(/\//g, '\\') : joinPath(info.folder, target);
  if (/\.(jpe?g|png)$/i.test(file)) showImage(file, target);
  else window.va.open(file);
}

// The pictures forest.py puts at the end of a point in 要点, each after ' · ', shown under the point as small chips. Only
// those move: a picture linked inside the sentence, or in a list under the point, stays where it is.
function gatherPointPictures(article) {
  const heading = [...article.querySelectorAll('h2')].find((item) => item.textContent.trim() === '要点');
  let list = heading?.nextElementSibling;
  while (list && !['UL', 'OL', 'H2'].includes(list.tagName)) list = list.nextElementSibling;
  if (!list || list.tagName === 'H2') return;
  /** @param {ChildNode | null} node */
  const skipped = (node) =>
    !!node && ((node.nodeType === Node.TEXT_NODE && !(node.textContent || '').trim()) ||
      (node instanceof HTMLElement && ['UL', 'OL'].includes(node.tagName)));
  for (const point of list.children) {
    const line = point.querySelector(':scope > p') || point; // a loose list puts the line in a paragraph
    const pictures = [];
    let node = line.lastChild;
    for (;;) {
      while (skipped(node)) node = node?.previousSibling || null;
      if (!(node instanceof HTMLAnchorElement) || !/\.(jpe?g|png)>?$/i.test(node.getAttribute('href') || '')) break;
      const before = node.previousSibling;
      if (before?.nodeType !== Node.TEXT_NODE || !/·\s*$/.test(before.textContent || '')) break;
      node.className = 'point-picture';
      pictures.unshift(node);
      before.textContent = (before.textContent || '').replace(/\s*·\s*$/, '');
      node = before;
    }
    if (!pictures.length) continue;
    const next = line === point ? point.querySelector(':scope > ul, :scope > ol') : line.nextSibling;
    point.insertBefore(element('div', { className: 'point-pictures' }, pictures), next);
  }
}

// A unit in the argument outline links to the unit in the points outline (summary_data.py), which opens; a number in
// 主线与单元 links to its entry in 详细内容 (forest.py): the bold number there, after that heading.
function showEntry(article, number) {
  const unit = /^U\d{6}$/.test(number) ? article.querySelector(`details#${number}`) : null;
  if (unit instanceof HTMLDetailsElement) {
    unit.open = true;
    unit.scrollIntoView({ block: 'start' });
    unit.classList.add('entry-shown');
    setTimeout(() => unit.classList.remove('entry-shown'), 1500);
    return;
  }
  const heading = [...article.querySelectorAll('h2')].find((item) => item.textContent.trim() === '详细内容');
  if (!heading) return;
  const entry = [...article.querySelectorAll('strong')].find(
    (item) =>
      item.textContent === number &&
      !item.closest('a') &&
      !!(heading.compareDocumentPosition(item) & Node.DOCUMENT_POSITION_FOLLOWING),
  );
  const target = entry?.closest('li') || entry;
  if (!target) return;
  target.scrollIntoView({ block: 'center' });
  target.classList.add('entry-shown');
  setTimeout(() => target.classList.remove('entry-shown'), 1500);
}

// Where a text came from (versions.py): written afresh, or from another version, named by its time.
const versionLabel = (entry, list) => {
  const all = [list.current, ...list.versions].filter((other) => !!other);
  const parent = all.find((other) => other.id === entry.based_on);
  const origin = { fresh: '从头写', revised: `改自 ${parent ? when(parent.created) : '一个已删除的版本'}`, unknown: '' }[entry.origin];
  return [when(entry.created), entry.source, entry.note, origin].filter(Boolean).join(' · ');
};

function renderVersions(list) {
  state.versionList = list;
  const others = list.versions;
  $('summary-versions').hidden = !others.length && !list.current?.note;
  $('summary-version-pick').replaceChildren(
    element('option', { value: '', textContent: `当前：${list.current ? versionLabel(list.current, list) : ''}` }),
    ...others.map((entry) => element('option', { value: entry.file, textContent: versionLabel(entry, list) })),
  );
  $('summary-version-pick').value = state.version?.file || '';
  $('summary-version-use').disabled = $('summary-version-delete').disabled = !state.version;
}

const versionArgs = (...args) => ['versions', pageVideo().path, '-o', state.settings.workspace, ...args];
$('summary-version-pick').onchange = () => {
  const file = $('summary-version-pick').value;
  state.version = file ? { video: pageVideo().path, file } : null;
  renderSummary(current());
};
// The version shown, for its buttons, which show only with one.
const chosenVersion = () => /** @type {{ video: string, file: string }} */ (state.version).file;
$('summary-version-use').onclick = async () => {
  const result = await window.va.cliText(versionArgs('--use', chosenVersion()));
  if (result.code !== 0) return alert(`没有换成：${(result.err || result.out).trim()}`);
  state.version = null;
  summaryState('已换成这个版本；原来的总结留作一个版本。');
  await refresh(current());
};
$('summary-version-delete').onclick = async () => {
  if (!confirm('删除这个版本？删除后找不回来。')) return;
  const result = await window.va.cliText(versionArgs('--delete', chosenVersion()));
  if (result.code !== 0) return alert(`没有删除：${(result.err || result.out).trim()}`);
  state.version = null;
  await refresh(current());
};
// Electron has no window.prompt(), so the note is edited in a dialog of its own, starting from the note it has.
$('summary-version-note').onclick = () => {
  const list = state.versionList;
  const version = state.version;
  const shown = version ? list?.versions.find((entry) => entry.file === version.file) : list?.current;
  $('note-text').value = shown?.note || '';
  $('note-dialog').showModal();
  $('note-text').select();
};
$('note-text').onkeydown = (event) => {
  if (event.key !== 'Enter' || event.isComposing) return;
  event.preventDefault();
  $('note-dialog').close('save');
};
$('note-dialog').addEventListener('close', async () => {
  if ($('note-dialog').returnValue !== 'save') return;
  const file = state.version?.file || '总结.md';
  const result = await window.va.cliText(versionArgs('--note', file, $('note-text').value.trim()));
  if (result.code !== 0) return alert(`没有保存备注：${(result.err || result.out).trim()}`);
  renderSummary(current());
});

$('open-summary').onclick = () => {
  const summary = pageVideo().info?.summary;
  if (summary) window.va.open(summary);
};

$('run-summary').onclick = async () => {
  const video = pageVideo();
  const info = video.info;
  const route = state.route;
  if (!info || !route) return; // not read yet, or no route chosen
  const { one, name } = summaryWay(route, video);
  // A summary there already stays current; the new one is kept as a version to compare and choose.
  if (info.summary) summaryState('已经有总结：新写的会另存为一个版本，原来的不动。');
  addTask({
    kind: 'summary',
    title: `总结（${name}）：${baseName(video.path)}`,
    route,
    maxFiles: route === 'deepseek' ? state.settings.webFiles || 50 : undefined,
    maxRounds: route === 'deepseek' ? state.settings.webRounds || 6 : undefined,
    video: video.path,
    folder: info.folder,
    oneConversation: one || undefined,
    overwrite: false,
  });
};

// The messages for a chat AI come from the CLI (`pack`): the first, or what the checks found in the reply imported
// last. `--new-chat` gives it with everything before it, for a conversation that has seen nothing.
const packArgs = (video) => [
  'pack', video.path, '-o', state.settings.workspace,
  ...(state.web.newChat === video.path ? ['--new-chat'] : []),
];

let summaryTimer;
function summaryState(text, stays = false) {
  $('summary-state').textContent = text;
  clearTimeout(summaryTimer);
  if (!stays) summaryTimer = setTimeout(() => ($('summary-state').textContent = ''), 10000);
}

// The first message of a video prepares its pictures, which takes minutes for a long one. Meanwhile `doing` stays up and
// the buttons of the chat way are off: a second `pack` would write the same files.
let packing = false;
async function pack(video, doing, ...extra) {
  const allow = (/** @type {boolean} */ busy) => {
    packing = busy;
    const shown = current();
    if (shown) renderWeb(shown);
  };
  summaryState(doing, true);
  allow(true);
  try {
    return await window.va.cliText([...packArgs(video), ...extra]);
  } finally {
    allow(false);
  }
}

// A message went out, so a run waits for its reply.
function taken(video) {
  if (video.info) video.info.chat_message ||= 1;
  state.web.saved = null;
  if (pageVideo() === video) renderSetup(video);
}

$('copy-message').onclick = async () => {
  const video = pageVideo();
  const result = await pack(video, '正在准备…第一次要先备图，长视频要几分钟。');
  if (result.code !== 0) return summaryState(`没有复制：${(result.err || result.out).trim()}`);
  await window.va.copy(result.out);
  summaryState(`已复制 ${result.out.length} 个字符。画面没有一起复制。`);
  taken(video);
};

// For chat AIs that take files one by one up to a limit: the prompt and numbered pictures.
$('export-folder').onclick = async () => {
  const video = pageVideo();
  const limit = Math.max(2, Number($('export-limit').value) || 50);
  if (limit !== state.settings.webFiles) state.settings = await window.va.saveSettings({ webFiles: limit });
  const parent = await window.va.pickFolder('导出到哪个文件夹（会在里面新建一个文件夹）');
  if (!parent) return;
  const doing = '正在导出…第一次要先备图，长视频要几分钟。';
  const result = await pack(video, doing, '--folder', parent, '--max-files', String(limit));
  if (result.code !== 0) return summaryState(`没有导出：${(result.err || result.out).trim()}`);
  const folder = result.out.trim().replace(/ \(\d+ pictures\)$/, '');
  summaryState(`已导出到 ${baseName(folder)}：把里面的文件全部交给网页 AI，提示词.md 也是其中一个。`);
  window.va.reveal(folder);
  taken(video);
};

$('web-new-chat').onclick = () => {
  const video = pageVideo();
  state.web.newChat = state.web.newChat === video.path ? null : video.path;
  renderSetup(video);
};

$('web-restart').onclick = async () => {
  const video = pageVideo();
  if (!confirm('从头再写？这次网页对话的进度不要了，已经存下的总结不受影响。')) return;
  const result = await pack(video, '正在准备…要重新备图，长视频要几分钟。', '--restart');
  if (result.code !== 0) return summaryState(`没有成功：${(result.err || result.out).trim()}`);
  state.web.newChat = null;
  await refresh(video);
  summaryState('已经从头开始：拿第 1 条消息，发到一个新对话。');
};

// The DeepSeek route's rounds at most, kept for the next task.
$('rounds-limit').onchange = async () => {
  const limit = Math.max(1, Math.round(Number($('rounds-limit').value)) || 6);
  $('rounds-limit').value = limit;
  if (limit !== state.settings.webRounds) state.settings = await window.va.saveSettings({ webRounds: limit });
};

// A video with a running or queued processing or summary task would be written twice.
function busyWriting(video) {
  return state.tasks.some((task) => ACTIVE.has(task.status) && ['process', 'summary'].includes(task.kind) && sameVideo(task.video, video.path));
}

/** @type {string | null} a file chosen to import instead of the pasted text */
export let importFile = null;

$('import-summary').onclick = () => {
  if (busyWriting(current())) return alert('这个视频正在处理或总结，等任务结束再导入。');
  openImport();
};

export function openImport() {
  importFile = null;
  $('import-text').value = '';
  $('import-file-name').textContent = '';
  $('import-note').value = '';
  $('import-current').checked = false;
  // A reply by default when a message is waiting for one; a text of one's own is saved as it is.
  $('import-chat').checked = state.route === 'copy' && !!current()?.info?.chat_message;
  $('import-note-label').hidden = $('import-chat').checked;
  // Choosing only matters with something there already; the first text becomes current anyway.
  $('import-current-label').hidden = !current()?.info?.summary;
  $('import-dialog').showModal();
}

$('import-file').onclick = async () => {
  importFile = await window.va.pickFile('选择总结文件', [{ name: 'Markdown', extensions: ['md', 'markdown', 'txt'] }]);
  $('import-file-name').textContent = importFile ? `将导入 ${baseName(importFile)}（文本框里的内容不用）` : '';
};

$('import-chat').onchange = () => ($('import-note-label').hidden = $('import-chat').checked);

$('import-dialog').addEventListener('close', async () => {
  if ($('import-dialog').returnValue !== 'save') return;
  const text = $('import-text').value;
  if (!importFile && !text.trim()) return;
  const video = pageVideo();
  const chat = $('import-chat').checked;
  const args = ['summarize', video.path, '-o', state.settings.workspace, '--import', importFile || '-', '--source', '网页 AI'];
  if (chat) args.push('--chat');
  const note = $('import-note').value.trim();
  if (note && !chat) args.push('--note', note);
  const asCurrent = !video.info?.summary || $('import-current').checked;
  if (asCurrent) args.push('--make-current');
  const result = await window.va.cliText(args, importFile ? '' : text);
  if (result.code !== 0) return alert(`没有导入：${(result.err || result.out).trim()}`);
  if (chat) {
    state.web.newChat = null;
    if (result.err.includes('pack the next message')) {
      await refresh(video);
      return summaryState('检查查出要改的地方：照上面的步骤拿下一条消息。');
    }
    state.web.saved = video.path;
  }
  const fixed = /applied (\d+) transcript corrections/.exec(result.err)?.[1];
  summaryState(
    (asCurrent ? '已导入，设为当前总结。' : '已导入，另存为一个版本；在上面的「版本」里查看或设为当前。') +
      (fixed ? `按总结里的「字幕改正」改了 ${fixed} 处错字，原字幕保留。` : ''),
  );
  await refresh(video);
});

// Back to the top of a long summary: shown once the first screen is scrolled past.
{
  const panel = /** @type {HTMLElement} */ (document.querySelector('#video .panel[data-panel=summary]'));
  panel.addEventListener('scroll', () => ($('summary-top').hidden = panel.scrollTop < panel.clientHeight));
  $('summary-top').onclick = () => panel.scrollTo({ top: 0, behavior: 'smooth' });
  initToc();
}
