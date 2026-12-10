// Collections: the list on the library page and a collection's page (docs/collections-design.md).

import { askSkip, renderSource } from './lists.js';
import { $, $$, baseName, CLI_JSON_VERSION, current, element, joinPath, markdown, state } from './state.js';
import { COMMAND_LINES, routeMissing } from './summary.js';
import { sameVideo, videoTask } from './task-panel.js';
import { addVideos, cover, isVideo, renderList, select, showHome } from './video-list.js';
import { renderVideo } from './video-view.js';

// A collection is an ordered set of related videos (docs/collections-design.md); everything goes through
// `video-agent collection`.

/** @type {(...args: string[]) => ['collection', ...string[]]} */
const collectionArgs = (...args) => ['collection', ...args, '-o', state.settings.workspace];
export const currentCollection = () => state.collections.find((item) => item.name === state.collection) || null;
// The collection whose page is open, for the buttons on that page: they can be clicked only while it is shown.
export const pageCollection = () => /** @type {import('../cli-types').Collection} */ (currentCollection());

// A list that could not be read keeps the collections shown before instead of emptying 合集 and putting every episode
// under 视频; it says so and is read again a little later.
// One read at a time: every video refreshed at start and every task that ends asks for one, and dozens running at once
// finished in any order, an older answer last. Asks that come while one runs share a single read after it.
let collectionRetry = null;
let collectionRead = null;
let collectionAgain = false;
export async function loadCollections() {
  if (collectionRead) {
    collectionAgain = true;
    return collectionRead;
  }
  collectionRead = readCollections();
  try {
    await collectionRead;
  } finally {
    collectionRead = null;
  }
  if (collectionAgain) {
    collectionAgain = false;
    await loadCollections();
  }
}

// A CLI set in the settings may be older or newer than this window, and print what it does not read.
export function cliMismatch(found) {
  if (found.error || found.json_version === CLI_JSON_VERSION) return null;
  const age = (found.json_version ?? 0) < CLI_JSON_VERSION ? '旧' : '新';
  return `用的 Video Agent 命令行比桌面程序${age}，两边的数据格式对不上，有些内容可能显示不出来或出错。在设置里清空「Video Agent 命令」，就会改用安装包自带的。`;
}

async function readCollections() {
  const result = await window.va.cliJson(collectionArgs('list'));
  clearTimeout(collectionRetry);
  if (Array.isArray(result)) {
    state.collections = result;
    state.collectionsError = null;
  } else {
    state.collectionsError = result?.error || '没有读到';
    collectionRetry = setTimeout(loadCollections, 5000);
  }
  renderList(); // also the collections
  if (state.view === 'collection') renderVideo();
}

// Each collection, and under it its videos when it is open: on its page, playing one of its videos, or opened with ▸.
// The library lists collections only; their videos are opened from the collection's page, where there is room. A
// collection holding the video shown is marked as well.
export function renderCollectionList() {
  const failed = state.collectionsError
    ? [element('p', { className: 'muted small-text collection-error', textContent: `合集列表这次没读到，几秒后再读：${(state.collectionsError.split('\n').pop() || '').slice(0, 160)}` })]
    : [];
  if (state.cliMismatch) failed.unshift(element('p', { className: 'muted small-text collection-error', textContent: state.cliMismatch }));
  $('collection-list').replaceChildren(
    ...failed,
    ...state.collections.map((item) => {
      const holdsCurrent = state.view === 'video' && item.videos.some((member) => isVideo(member.video, current()));
      const active = (state.view === 'collection' && item.name === state.collection) || holdsCurrent;
      const busy = item.videos.filter((member) => videoTask({ path: member.video })).length; // queued or running
      // A collection's card: the pictures of its first episodes fanned out, so it reads as a pile of videos.
      const known = item.videos.map((member) => state.videos.find((video) => isVideo(member.video, video))).filter((video) => !!video?.info);
      const covers = known.slice(0, 3).map((video) => cover(video));
      const summarized = item.videos.filter((member) => member.summary).length;
      const row = element('div', { className: 'video-item collection-item' + (active ? ' active' : '') }, [
        element('span', { className: 'cover pile' }, covers.length ? covers : [element('span', { className: 'cover empty-cover' }, [element('span', { textContent: '合集' })])]),
        element('span', { className: 'card-body' }, [
          element('span', { className: 'name', textContent: item.name, title: `${item.name}\n${item.folder}` }),
          element('span', { className: 'card-meta' }, [
            element('span', { className: 'badge', textContent: `${item.videos.length} 集` + (busy ? ` · ${busy} 个任务` : '') }),
            ...(summarized ? [element('span', { className: 'fact-word', textContent: `已总结 ${summarized}` })] : []),
          ]),
          element('span', { className: 'origin', textContent: '合集 · 点开看各集' }),
        ]),
      ]);
      // Its own page open: back to the start page; one of its videos open: to its page.
      row.onclick = () => (state.view === 'collection' && item.name === state.collection ? showHome() : openCollection(item.name));
      return row;
    }),
  );
}

// A collection's video opens on its own page; it is kept in the window's list of known videos, hidden from 视频.
function openMember(path) {
  const known = state.videos.find((video) => isVideo(path, video));
  return known ? select(known.path) : addVideos([path]);
}

export function openCollection(name) {
  state.view = 'collection';
  state.collection = name;
  renderList();
  renderCollectionList();
  renderVideo();
}

export async function collectionCommand(args, done = '') {
  const result = await window.va.cliJson(collectionArgs(...args));
  $('collection-state').textContent = result.error ? `没有成功：${result.error}` : done;
  await loadCollections();
  return !result.error;
}

// `compress --check` states that need no compressing: the button's text and its explanation.
export const COMPRESSION = {
  compressed: ['已压缩', '本程序已经压缩过这个视频'],
  efficient: ['不用压缩', '已经是 AV1、HEVC 或 VP9 编码，再压缩省不了多少'],
  'not-smaller': ['压缩过，没变小', '试过一次，压出来没有变小，原文件保留了'],
};

function memberBadges(member) {
  const badges = [];
  const add = (text, kind = '', title = '') => badges.push(element('span', { className: `badge ${kind}`, textContent: text, title }));
  if (member.skipped) add(`已跳过：${member.skipped}`);
  else if (member.summary) add('已总结', 'done');
  else add(member.processed ? '已处理' : '未处理');
  if (member.maybe_empty && !member.skipped) add('可能是空的', 'busy');
  if (COMPRESSION[member.compression]) add(...COMPRESSION[member.compression].slice(0, 1), 'muted', COMPRESSION[member.compression][1]);
  return badges;
}

export async function renderCollection() {
  const item = currentCollection();
  if (!item) {
    state.view = 'video';
    return renderVideo();
  }
  $('collection-name').textContent = item.name;
  $('collection-path').textContent = item.folder;
  renderSource(item);
  $('collection-members').replaceChildren(
    ...item.videos.map((member) => {
      const name = element('span', { className: 'name', textContent: member.name, title: member.video });
      name.onclick = () => openMember(member.video);
      const skip = element('button', { className: 'ghost small', textContent: member.skipped ? '不跳过' : '跳过' });
      skip.onclick = () => (member.skipped ? collectionCommand(['skip', item.name, member.video, '--reason', '']) : askSkip(member));
      const out = element('button', { className: 'ghost small', textContent: '移出', title: '只是移出合集，视频和它的总结都还在' });
      out.onclick = () => collectionCommand(['remove', item.name, member.video]);
      return element('div', { className: 'member' + (member.skipped ? ' skipped' : '') }, [
        element('span', { className: 'index', textContent: String(member.index) }),
        name,
        ...memberBadges(member),
        skip,
        out,
      ]);
    }),
  );
  if (!item.videos.length) {
    $('collection-members').replaceChildren(element('p', { className: 'muted', textContent: '还没有视频。在下面选一个加进来，或在视频页点「加入合集」。' }));
  }
  const others = state.videos.filter((video) => !item.videos.some((member) => isVideo(member.video, video)));
  $('collection-add-choice').replaceChildren(
    element('option', { value: '', textContent: others.length ? '从视频列表选一个…' : '视频列表里没有可加的视频' }),
    ...others.map((video) => element('option', { value: video.path, textContent: baseName(video.path) })),
  );
  $('collection-add-choice').disabled = !others.length;
  $('collection-add').disabled = true;
  const live = item.videos.filter((member) => !member.skipped);
  $('collection-process-all').disabled = !live.some((member) => !member.processed);
  $('collection-summarize-all').disabled = !live.some((member) => member.processed && !member.summary);
  for (const [route, name] of Object.entries(COMMAND_LINES)) {
    if (!routeMissing(route) && !$('collection-route').querySelector(`option[value=${route}]`)) {
      $('collection-route').append(element('option', { value: route, textContent: name }));
    }
  }
  for (const option of $('collection-route').options) option.disabled = routeMissing(option.value);
  if ($('collection-route').selectedOptions[0]?.disabled) $('collection-route').value = 'api';
  $('collection-terms-count').textContent = item.terms.length ? `（${item.terms.length} 条）` : '';
  $('collection-terms').replaceChildren(
    ...item.terms.map(([wrong, right]) => {
      const undo = element('button', { className: 'ghost small', textContent: '撤销' });
      undo.onclick = () => collectionCommand(['terms', item.name, '--remove', wrong], `已撤销 ${wrong}`);
      return element('span', { className: 'correction' }, [element('span', { textContent: `${wrong} → ${right}` }), undo]);
    }),
  );
}

$('collection-folder').onclick = () => window.va.open(pageCollection().folder);
$('collection-delete').onclick = async () => {
  const item = currentCollection();
  if (!item || !confirm(`删除合集「${item.name}」吗？各个视频和它们的总结都会保留，只删合集自己的文件（共用术语，以及以前写的合集总结和学习提纲）。`)) return;
  state.view = 'video';
  await collectionCommand(['delete', item.name]);
  renderVideo();
};
