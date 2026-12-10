// The 总结 tab: routes, models, versions, copying material and importing a text.

import { $, $$, baseName, current, element, failed, joinPath, markdown, pageVideo, state } from './state.js';
import { ACTIVE, addTask, logAppend, sameVideo } from './task-panel.js';
import { when } from './updates.js';
import { refresh } from './video-list.js';
import { renderOutlines } from './summary-view.js';
import { pictureSetLabel, showImage } from './video-view.js';

const ROUTE_NOTES = {
  staged: '用 Antigravity 命令行（agy）分阶段写：主对话分单元，几个对话同时写单元（相邻的短单元合在一个对话里），程序检查后只把问题发回原对话改，最后由主对话写全局的部分；短视频可以一个对话写完，检查和修改照旧。只给模型看图的工具，不运行命令。用你的 Antigravity 账号和额度。',
  api: '用设置里的模型 API 写，做法和「分阶段 agy」一样：分单元写或一个对话写完，程序检查后把问题发回原对话改。模型只有看图一个工具，要支持工具调用和图片。字幕和画面会发给该服务商，用量按它的价格计。',
  deepseek: '在 DeepSeek 网页版里一个对话写完：程序打开 DeepSeek 窗口（第一次要在里面登录），发去消息和画面，开着深度思考和智能搜索。程序检查它的回答，有要改的地方就把下一条消息发回同一个对话，检查都通过就存成总结；最多的轮数在下面设。每一轮都能在窗口里看到。',
  copy: '把写总结的消息复制到剪贴板，交给任何网页 AI，在一个对话里写完。要连画面一起给，用「导出 zip」；不收 zip、文件数有上限的（如 DeepSeek 网页版最多 50 个），用「导出文件夹」，先放总图。回答用「导入总结」粘贴回来：程序检查，有要改的地方，再点复制或导出拿下一条消息，发回同一个对话，检查都通过就存成总结。',
};

// The route's name in task titles.
export const routeName = (route) => ({ api: '模型 API', deepseek: 'DeepSeek 网页', staged: '分阶段 agy', copy: '复制材料' })[route];
export const routeMissing = (route) => route === 'staged' && !state.env.agy;
// DeepSeek's web chat is a route only when turned on in the settings.
const routeOff = (route) => route === 'deepseek' && !state.settings.deepseekWeb;
// The routes that write through the staged run (summarize --staged): agy and the model API.
export const STAGED_ROUTES = ['staged', 'api'];
const routeNote = (route) => (!route && '选一种总结方式。') || ROUTE_NOTES[route] || '';

// The model and thinking level each route runs with, chosen on the summary page and kept per route. Empty means the
// route's own default. The lists come from models.js through the main process, read once per route while the window is
// open; a model not in the list is typed in under 自定义….
const CUSTOM_MODEL = '\u0000custom';
export const modelFor = (route) => (state.settings.routeModels || {})[route] || '';
export const effortFor = (route) => (state.settings.routeEfforts || {})[route] || '';
export const modelTakes = (route) => ['api', 'staged'].includes(route);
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
  return { one, name: one ? `一个对话 ${route === 'staged' ? 'agy' : '模型 API'}` : routeName(route) };
};

function renderWay(video) {
  const shown = STAGED_ROUTES.includes(String(state.route));
  $('route-way-label').hidden = !shown;
  if (!shown) return;
  const seconds = video?.info?.duration_s;
  const byLength = seconds ? `按时长（${Math.round(seconds / 60)} 分钟：${WAYS[suggestedWay(seconds)]}）` : '按时长';
  $('route-way').replaceChildren(
    element('option', { value: '', textContent: byLength }),
    ...Object.entries(WAYS).map(([value, label]) => element('option', { value, textContent: label })),
  );
  $('route-way').value = state.settings.stagedWay || '';
}
$('route-way').onchange = () => saveRouteChoice({ stagedWay: $('route-way').value });
const modelLists = {};

async function saveRouteChoice(changes) {
  state.settings = await window.va.saveSettings(changes);
}

async function renderModel() {
  const route = state.route;
  $('route-model-label').hidden = !route || !modelTakes(route);
  if (!route || !modelTakes(route)) return;
  const select = $('route-model');
  const fill = (list, note) => {
    if (route !== state.route) return; // another route was chosen meanwhile
    const saved = modelFor(route);
    const known = list.models.some((model) => model.value === saved);
    select.replaceChildren(
      element('option', {
        value: '',
        textContent: { api: '默认（设置里的模型）', staged: '默认（gemini-4-hydrogen-high）' }[route],
      }),
      ...list.models.map((model) => element('option', { value: model.value, textContent: model.label })),
      element('option', { value: CUSTOM_MODEL, textContent: '自定义…' }),
    );
    select.value = !saved ? '' : known ? saved : CUSTOM_MODEL;
    $('route-model-custom').hidden = select.value !== CUSTOM_MODEL;
    if (select.value === CUSTOM_MODEL) $('route-model-custom').value = saved;
    // A model may list the levels it takes; otherwise the route's list is for all.
    const levels = list.models.find((model) => model.value === saved)?.efforts || list.efforts;
    $('route-effort-label').hidden = !levels.length;
    $('route-effort').replaceChildren(
      element('option', { value: '', textContent: '默认' }),
      ...levels.map((level) => element('option', { value: level, textContent: level })),
    );
    $('route-effort').value = levels.includes(effortFor(route)) ? effortFor(route) : '';
    $('route-model-note').textContent = note || '';
    $('route-fix-model-label').hidden = route !== 'staged';
    $('route-fix-model-custom').hidden = true;
    if (route === 'staged') {
      const fix = modelFor(FIX_ROUTE);
      $('route-fix-model').replaceChildren(
        element('option', { value: '', textContent: '默认（gemini-4-hydrogen-medium）' }),
        ...list.models.map((model) => element('option', { value: model.value, textContent: model.label })),
        element('option', { value: CUSTOM_MODEL, textContent: '自定义…' }),
      );
      $('route-fix-model').value = !fix ? '' : list.models.some((model) => model.value === fix) ? fix : CUSTOM_MODEL;
      $('route-fix-model-custom').hidden = $('route-fix-model').value !== CUSTOM_MODEL;
      if (!$('route-fix-model-custom').hidden) $('route-fix-model-custom').value = fix;
    }
  };
  if (!modelLists[route]) {
    fill({ models: [], efforts: [] }, '正在读取模型列表…');
    modelLists[route] = window.va.models(route).catch((error) => ({ models: [], efforts: [], error: error.message }));
  }
  const list = await modelLists[route];
  if (list.error) delete modelLists[route]; // asked again next time
  fill(list, list.error ? `读不到模型列表：${list.error}。可以选「自定义…」自己填。` : list.models.length ? '' : '没有读到模型列表，可以选「自定义…」自己填。');
}

$('route-model').onchange = async () => {
  const custom = $('route-model').value === CUSTOM_MODEL;
  $('route-model-custom').hidden = !custom;
  if (custom) return $('route-model-custom').focus();
  await saveRouteChoice({ routeModels: { ...(state.settings.routeModels || {}), [String(state.route)]: $('route-model').value } });
  renderModel(); // the thinking levels may follow the model
};
$('route-model-custom').onchange = () =>
  saveRouteChoice({ routeModels: { ...(state.settings.routeModels || {}), [String(state.route)]: $('route-model-custom').value.trim() } });
$('route-fix-model').onchange = () => {
  const custom = $('route-fix-model').value === CUSTOM_MODEL;
  $('route-fix-model-custom').hidden = !custom;
  if (custom) return $('route-fix-model-custom').focus();
  saveRouteChoice({ routeModels: { ...(state.settings.routeModels || {}), [FIX_ROUTE]: $('route-fix-model').value } });
};
$('route-fix-model-custom').onchange = () =>
  saveRouteChoice({ routeModels: { ...(state.settings.routeModels || {}), [FIX_ROUTE]: $('route-fix-model-custom').value.trim() } });
$('route-effort').onchange = () =>
  saveRouteChoice({ routeEfforts: { ...(state.settings.routeEfforts || {}), [String(state.route)]: $('route-effort').value } });

function renderRoutes() {
  if (state.route && (routeOff(state.route) || !document.querySelector(`input[name=route][value="${state.route}"]`))) state.route = null;
  for (const input of $$('input[name=route]')) {
    input.parentElement.hidden = routeOff(input.value);
    const missing = routeMissing(input.value);
    input.disabled = missing;
    input.parentElement.classList.toggle('unavailable', missing);
    input.parentElement.title = missing ? '没有找到 agy（winget install Google.AntigravityCLI）' : '';
    input.checked = input.value === state.route;
    // Only the setup above changes: the text below is the same whichever route writes the next one.
    input.onchange = () => {
      state.route = input.value;
      renderSetup(current());
    };
  }
  $('route-note').textContent = routeNote(state.route);
  renderModel();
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

// The card above the text: routes, model and the buttons the chosen route has.
export function renderSetup(video) {
  renderRoutes();
  renderWay(video);
  const info = video.info;
  $('run-summary').disabled = !info?.processed || !state.route;
  $('run-summary').textContent = state.route === 'copy' ? '复制材料' : info?.summary ? '重新生成总结' : '生成总结';
  $('open-summary').hidden = !info?.summary;
  const copying = state.route === 'copy' && !!info?.processed;
  for (const id of ['export-zip', 'export-folder', 'export-limit-label', 'import-summary']) $(id).hidden = !copying;
  $('export-limit').value = state.settings.webFiles || 50;
  $('rounds-limit-label').hidden = state.route !== 'deepseek' || !info?.processed;
  $('rounds-limit').value = state.settings.webRounds || 6;
}

export async function renderSummary(video) {
  renderSetup(video);
  const article = $('summary');
  const info = video.info;
  renderPictureSet(video);
  $('summary-toc').hidden = true;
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
      renderOutlines(article, found, (href) => openTarget(info, href), { video: video.path, folder: info.folder, zoom: showImage, drawn });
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

// On a wide window the sections of a summary are listed beside it, each a jump to its heading, the one being read
// marked: a summary shown as Markdown, or drawn from data (its front, the topics of the outline shown, 需确认).
function renderToc(article) {
  const toc = $('summary-toc');
  const heads = /** @type {HTMLElement[]} */ ([...article.querySelectorAll('h2, h3')]);
  toc.hidden = heads.length < 3;
  if (toc.hidden) return toc.replaceChildren();
  const links = heads.map((head) =>
    element('button', {
      type: 'button',
      className: head.tagName === 'H3' ? 'toc-sub' : '',
      textContent: head.textContent,
      title: head.textContent,
      onclick: () => head.scrollIntoView({ block: 'start' }),
    }),
  );
  toc.replaceChildren(element('p', { className: 'toc-title', textContent: '目录' }), ...links);
  const panel = /** @type {HTMLElement} */ (article.closest('.panel'));
  panel.onscroll = () => {
    const top = panel.getBoundingClientRect().top + 24;
    let at = 0;
    heads.forEach((head, index) => head.getBoundingClientRect().top <= top && (at = index));
    links.forEach((link, index) => link.classList.toggle('current', index === at));
  };
  panel.onscroll(new Event('scroll'));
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
  if (route === 'copy') return copyMaterial();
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

// The message comes from the CLI (`pack`), the same text the zip holds: the first, or what the checks found in the
// reply imported last.
const packArgs = (video) => ['pack', video.path, '-o', state.settings.workspace];
/** Which message `pack` gave, from what it said: 「第 2 条消息」 after the first. @param {string} said */
const messageNumber = (said) => {
  const found = /^第 \d+ 条消息/m.exec(said);
  return found ? `（${found[0]}）` : '';
};

let summaryTimer;
function summaryState(text) {
  $('summary-state').textContent = text;
  clearTimeout(summaryTimer);
  summaryTimer = setTimeout(() => ($('summary-state').textContent = ''), 10000);
}

async function copyMaterial() {
  const result = await window.va.cliText(packArgs(current()));
  if (result.code !== 0) return alert(`没有复制：${result.err || result.out}`);
  await window.va.copy(result.out);
  summaryState(`已复制${messageNumber(result.err)} ${result.out.length} 个字符。画面没有一起复制；要连画面一起给，用「导出 zip」。`);
}

$('export-zip').onclick = async () => {
  const video = pageVideo();
  const file = await window.va.pickSave('导出给网页 AI 的材料', `${baseName(video.path).replace(/\.[^.]+$/, '')}-材料.zip`);
  if (!file) return;
  summaryState('正在打包…');
  const result = await window.va.cliText([...packArgs(video), '--zip', file]);
  if (result.code !== 0) return summaryState(`没有导出：${(result.err || result.out).trim()}`);
  summaryState(`已导出${messageNumber(result.err)}：${result.out.trim()}。把 提示词.md 和图片交给网页 AI；不收 zip 的，就解压后上传。`);
  window.va.reveal(file);
};

// For chat AIs that take files one by one up to a limit: the prompt and numbered pictures.
$('export-folder').onclick = async () => {
  const video = pageVideo();
  const limit = Math.max(2, Number($('export-limit').value) || 50);
  if (limit !== state.settings.webFiles) state.settings = await window.va.saveSettings({ webFiles: limit });
  const parent = await window.va.pickFolder('导出到哪个文件夹（会在里面新建一个文件夹）');
  if (!parent) return;
  summaryState('正在导出…');
  const result = await window.va.cliText([...packArgs(video), '--folder', parent, '--max-files', String(limit)]);
  if (result.code !== 0) return summaryState(`没有导出：${(result.err || result.out).trim()}`);
  const folder = result.out.trim().replace(/ \(\d+ pictures\)$/, '');
  summaryState(`已导出${messageNumber(result.err)}到 ${baseName(folder)}：把里面的文件全部交给网页 AI，提示词.md 也是其中一个。`);
  window.va.reveal(folder);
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
  // A reply to the copied message by default on the copy route; a text of one's own is saved as it is.
  $('import-chat').checked = state.route === 'copy';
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
  if (chat && result.err.includes('pack the next message')) {
    return summaryState('检查查出要改的地方：再点「复制材料」或导出，把下一条消息发回同一个对话，回答照样导入。');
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
}
