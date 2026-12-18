// A summary drawn from its data (`outlines --json`, summary_data.py; ADR-0013): the front, then one of two outlines,
// chosen at the top, which stays in view. The points outline says what was said; the argument outline why and how.
// Each unit shows as one line; a switch shows one level more under each line; clicking a unit opens it whole in a
// window of its own, ordered as the outline it came from orders it, and × goes back to where the reader was.
// The unit's window fills the program's window: the items on the left, the footage on the right. A picture clicked
// under an item shows there large; a time clicked anywhere plays the video there from that moment.

import { element, fileUrl, inline, joinPath, markdown } from './state.js';

/** @typedef {import('../cli-types').Outlines} Outlines */
/** @typedef {import('../cli-types').Unit} Unit */
/** @typedef {import('../cli-types').ItemPicture} ItemPicture */
/** @typedef {'points' | 'argument'} Outline */
/** @typedef {{ video: string, folder: string, zoom: (file: string, caption: string) => void, drawn?: () => void }} Media */

const OUTLINES = /** @type {const} */ ([
  ['points', '要点提纲'],
  ['argument', '论证提纲'],
]);
const SIDES = { unit: '旁支', between: '旁支，插在两个单元之间', line: '旁支，给整条主线做背景' };
const TIME = /\b(\d{1,2}:\d{2}:\d{2})\b/g;
// A unit's text this wide or wider has its pictures in a column beside it (the text's least width, the column, the gap).
const MARGIN_FROM = 760;

/** @type {Outline} */
let chosen = 'points';
let more = false; // one level more under each unit: its aspects (要点), or its reasons and steps (论证)
let stageFolded = true; // the footage beside a unit folded away (at first), kept from one unit to the next

const clock = (/** @type {number} */ second) => {
  const s = Math.round(second);
  return [Math.floor(s / 3600), Math.floor(s / 60) % 60, s % 60].map((n) => String(n).padStart(2, '0')).join(':');
};
const seconds = (/** @type {string} */ text) => text.split(':').reduce((sum, part) => sum * 60 + Number(part), 0);
/**
 * A line of an outline that the table of contents (toc.js) lists too.
 * @param {HTMLElement} line @param {string} title @param {number} depth
 */
function inContents(line, title, depth) {
  line.dataset.toc = title;
  line.dataset.depth = String(depth);
  return line;
}

/**
 * Turns every time written in `node` (00:04:26, or `00:04:26`) into a button that calls `play` with its second.
 * @param {HTMLElement} node @param {(second: number) => void} play
 */
function timeButtons(node, play) {
  const button = (/** @type {string} */ text) =>
    element('button', { type: 'button', className: 'time-link', textContent: text, title: '从这里播放', onclick: () => play(seconds(text)) });
  for (const code of node.querySelectorAll('code')) {
    const text = (code.textContent || '').trim();
    if (/^\d{1,2}:\d{2}:\d{2}$/.test(text)) code.replaceWith(button(text));
  }
  const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
  const texts = [];
  for (let text = walker.nextNode(); text; text = walker.nextNode()) {
    if (!text.parentElement?.closest('button, a, code, pre')) texts.push(text);
  }
  for (const text of texts) {
    const value = text.textContent || '';
    if (!TIME.test(value)) continue;
    TIME.lastIndex = 0;
    const parts = [];
    let last = 0;
    for (const found of value.matchAll(TIME)) {
      parts.push(value.slice(last, found.index), button(found[1]));
      last = (found.index || 0) + found[0].length;
    }
    parts.push(value.slice(last));
    /** @type {ChildNode} */ (text).replaceWith(...parts);
  }
  return node;
}

/**
 * Draws the summary into `article`. `open` opens a link that is not a unit (a picture, the video, a file); `media`
 * says where the video and the pictures are.
 * @param {HTMLElement} article
 * @param {Outlines} found
 * @param {(href: string) => void} open
 * @param {Media} media
 */
export function renderOutlines(article, found, open, media) {
  const { data, view } = found;
  const units = new Map(data.units.map((unit) => [unit.id, unit]));
  const topics = new Map(data.lines.map((line) => [line.id, line.topic]));
  const head = (/** @type {Unit} */ unit) => unit.items.find((item) => item.id === 'S0')?.text || '';
  // A unit named by its id in the model's text (U004027, U004027.S3) becomes a link that opens it; the backticks a model
  // may put around the id go too, or the link would show as code.
  const rich = (/** @type {string} */ text) =>
    (text || '').replace(/ ?(`?)\bU(\d{6})(\.S\d+)?\b\1 ?/g, (all, _, digits, item) => {
      const unit = units.get(`U${digits}`);
      return unit ? `[「${unit.title}」${item ? item.slice(1) : ''}](#U${digits})` : all;
    });
  // The unit a moment falls in: the units cover the video one after another.
  const unitAt = (/** @type {number} */ second) =>
    data.units.find((unit) => unit.start <= second && second < unit.end) || data.units[data.units.length - 1];

  /** @type {{ id: string, from: Outline }[]} */
  const trail = [];
  const dialog = unitDialog();
  const stage = makeStage(dialog, media, open);

  /** @param {HTMLElement} node @param {Outline} from */
  const wire = (node, from) => {
    for (const link of node.querySelectorAll('a[href]')) {
      const href = link.getAttribute('href') || '';
      /** @param {MouseEvent} event */
      const click = (event) => {
        event.preventDefault();
        if (/^#U\d{6}$/.test(href)) openUnit(href.slice(1), from);
        else open(href);
      };
      /** @type {HTMLAnchorElement} */ (link).onclick = click;
    }
    return node;
  };
  // Outside a unit's window, a time opens the unit it falls in and plays from it.
  const playOutside = (/** @type {Outline} */ from) => (/** @type {number} */ second) => openUnit(unitAt(second).id, from, false, second);
  const html = (/** @type {string} */ tag, /** @type {string} */ text, from = chosen, className = '') =>
    timeButtons(wire(element(tag, { className, innerHTML: inline(rich(text)) }), from), playOutside(from));
  const unitLink = (/** @type {string} */ id, /** @type {Outline} */ from) =>
    element('button', {
      type: 'button',
      className: 'unit-link',
      innerHTML: inline(units.get(id)?.title || id),
      onclick: () => openUnit(id, from),
    });

  /** Where a unit belongs, in words. @param {Unit} unit */
  const where = (unit) => {
    const attach = unit.attach || {};
    const name = (/** @type {string} */ id) => `「${units.get(id)?.title || id}」`;
    if (attach.line) return `主线：${topics.get(attach.line) || attach.line}`;
    const side = attach.side || {};
    if (side.unit) return `旁支，从${name(side.unit)}岔出`;
    if (side.between) return `旁支，插在${name(side.between[0])}和${name(side.between[1])}之间`;
    if (side.line) return `旁支，给主线「${topics.get(side.line) || side.line}」做背景`;
    return '没有归属';
  };

  /** The items one level down that the outline brings forward, under a unit's line. @param {string} id @param {Outline} from */
  const moreUnder = (id, from) => {
    const unit = units.get(id);
    const shown = view.units[id]?.[from === 'points' ? 'points_more' : 'argument_more'] || [];
    if (!more || !unit || !shown.length) return [];
    const items = shown.map((key) => unit.items.find((item) => item.id === key)).filter((item) => !!item);
    return [element('ul', { className: 'outline-more' }, items.map((item) => html('li', item.text, from)))];
  };

  const points = () =>
    view.points.flatMap((group) => [
      element('h3', { innerHTML: inline(group.topic || group.line || '') }),
      element(
        'ul',
        { className: 'outline' },
        group.rows.map((row) => {
          const unit = /** @type {Unit} */ (units.get(row.unit));
          const marks = [row.side ? SIDES[row.side] : '', row.conclusion ? '主结论' : ''].filter(Boolean);
          const line = element('li', { className: 'outline-row timed' }, [
            element('button', {
              type: 'button',
              className: 'outline-time',
              textContent: clock(unit.start),
              title: '打开这个单元，从这里播放',
              onclick: () => openUnit(row.unit, 'points', false, unit.start),
            }),
            element('div', { className: `outline-text${row.depth ? ' nested' : ''}`, style: `margin-left: ${row.depth * 1.6}em` }, [
              unitLink(row.unit, 'points'),
              ...marks.map((mark) => element('span', { className: 'outline-mark', textContent: mark })),
              '：',
              html('span', head(unit), 'points'),
              ...moreUnder(row.unit, 'points'),
            ]),
          ]);
          return inContents(line, unit.title, row.depth);
        }),
      ),
    ]);

  const argument = () => [
    element(
      'ul',
      { className: 'outline' },
      view.argument.map((row) => {
        const style = `margin-left: ${row.depth * 1.6}em`;
        const className = `outline-row${row.depth ? ' nested' : ''}`;
        if (row.unit === null) {
          const said = html('span', row.text, 'argument');
          const line = element('li', { className, style }, [element('span', { className: 'outline-mark', textContent: '总结者归纳' }), said]);
          return inContents(line, said.textContent || '', row.depth);
        }
        const unit = /** @type {Unit} */ (units.get(row.unit));
        const kind = row.kind ? [element('span', { className: 'outline-edge', textContent: row.kind })] : [];
        if (row.repeat) {
          return element('li', { className, style }, [...kind, unitLink(row.unit, 'argument'), html('span', '（在别处展开）', 'argument', 'muted')]);
        }
        const source = row.source;
        const said = !source
          ? ''
          : source.by === '讲者'
            ? `（讲者 \`${clock(source.time || 0)}\`：${source.said || ''}）`
            : '（总结者归纳）';
        const line = element('li', { className, style }, [
          ...kind,
          unitLink(row.unit, 'argument'),
          '：',
          html('span', (row.kind && row.contribution) || head(unit), 'argument'),
          ...(said ? [html('span', said, 'argument', 'muted')] : []),
          ...moreUnder(row.unit, 'argument'),
        ]);
        return inContents(line, unit.title, row.depth);
      }),
    ),
  ];

  const body = element('div', { className: 'outline-body' });
  const tabs = OUTLINES.map(([key, label]) =>
    element('button', {
      type: 'button',
      className: 'outline-tab',
      textContent: label,
      onclick: () => {
        chosen = key;
        draw();
      },
    }),
  );
  const toggle = element('input', {
    type: 'checkbox',
    checked: more,
    onchange: () => {
      more = toggle.checked;
      draw();
    },
  });
  const draw = () => {
    tabs.forEach((tab, index) => tab.setAttribute('aria-pressed', String(OUTLINES[index][0] === chosen)));
    body.replaceChildren(...(chosen === 'points' ? points() : argument()));
    // The outline itself is a section of the table of contents (toc.js), its lines under it.
    body.dataset.toc = OUTLINES.find(([key]) => key === chosen)?.[1];
    media.drawn?.();
  };

  /** @type {ResizeObserver | undefined} */
  let arranging;
  /**
   * Opens a unit whole; a unit opened from inside another can be gone back from. `at` plays the video from that
   * second; without it the footage shows the unit's start, paused.
   * @param {string} id @param {Outline} from @param {number=} at
   */
  function openUnit(id, from, again = false, at = undefined) {
    const unit = units.get(id);
    if (!unit) return;
    if (!again) trail.push({ id, from });
    const back = /** @type {HTMLButtonElement} */ (dialog.querySelector('.unit-back'));
    back.hidden = trail.length < 2;
    back.onclick = () => {
      trail.pop();
      const last = trail[trail.length - 1];
      openUnit(last.id, last.from, true);
    };
    /** @type {HTMLElement} */ (dialog.querySelector('.unit-title')).replaceChildren(
      element('span', { innerHTML: inline(unit.title) }),
      element('span', { className: 'unit-span', textContent: `${clock(unit.start)}–${clock(unit.end)}` }),
    );
    /** @type {HTMLElement} */ (dialog.querySelector('.unit-where')).textContent = `${unit.kind} · ${where(unit)}`;
    const items = new Map(unit.items.map((item) => [item.id, item]));
    const play = (/** @type {number} */ second) => stage.play(second);
    const inUnit = (/** @type {HTMLElement} */ node) => timeButtons(node, play);
    /** @type {ItemPicture[]} every picture of the unit once, in the order shown, for stepping through */
    const pictures = [];
    /** @type {Map<string, HTMLElement>} */
    const thumbs = new Map();
    /** @type {{ item: HTMLElement, box: HTMLElement }[]} each item's pictures, placed by `arrange` */
    const placed = [];
    /** @type {Set<string>} */
    let above = new Set(); // the pictures of the item above, not shown again under this one
    const rows = (view.units[id]?.[from] || []).map(({ item: key, depth }) => {
      const item = /** @type {import('../cli-types').Item} */ (items.get(key));
      const line = element('div', { className: 'unit-item-line' }, [
        element('span', { className: 'item-meta' }, [
          element('span', { className: 'item-id', textContent: item.id }),
          ...(depth && item.edge ? [element('span', { className: 'outline-edge', textContent: item.edge })] : []),
          ...item.labels.map((label) => element('span', { className: 'item-label', textContent: label })),
          ...(item.time === null
            ? []
            : [element('button', { type: 'button', className: 'play-at', textContent: `▶ ${clock(item.time)}`, title: '从这里播放', onclick: () => play(/** @type {number} */ (item.time)) })]),
        ]),
        inUnit(wire(element('span', { className: depth ? '' : 'item-head', innerHTML: inline(rich(item.text)) }), from)),
      ]);
      const parts = [line];
      if (item.details) parts.push(inUnit(wire(element('div', { className: 'markdown', innerHTML: markdown(rich(item.details)) }), from)));
      // Pictures in a row of small ones; several in a row with the same caption (frames of one motion) show as one.
      const shown = [];
      const own = item.pictures;
      const mine = new Set(own.map((picture) => picture.path));
      for (let i = 0; i < own.length; ) {
        let j = i + 1;
        while (j < own.length && own[j].caption === own[i].caption) j++;
        const group = own.slice(i, j);
        i = j;
        for (const picture of group) if (!pictures.some((known) => known.path === picture.path)) pictures.push(picture);
        if (group.every((picture) => above.has(picture.path))) continue;
        const first = group[0];
        const figure = element('figure', { className: 'thumb' }, [
          element('button', { type: 'button', className: 'thumb-image', title: first.caption, onclick: () => stage.picture(first.path) }, [
            element('img', { src: fileUrl(where_(first.path)), alt: first.caption, loading: 'lazy' }),
            ...(group.length > 1 ? [element('span', { className: 'thumb-count', textContent: `${group.length} 张` })] : []),
          ]),
          element('figcaption', { innerHTML: inline(first.caption || '画面') }),
        ]);
        const begin = first.time;
        const end = group[group.length - 1].time;
        if (group.length > 1 && typeof begin === 'number' && typeof end === 'number') {
          figure.append(element('button', { type: 'button', className: 'play-at', textContent: `▶ ${clock(begin).slice(3)}–${clock(end).slice(3)}`, title: '播放这一段', onclick: () => play(begin) }));
        }
        for (const picture of group) if (!thumbs.has(picture.path)) thumbs.set(picture.path, figure);
        shown.push(figure);
      }
      above = mine;
      const row = element('li', { className: `unit-item${depth ? ' nested' : ''}`, style: `margin-left: ${depth * 1.4}em` }, parts);
      if (shown.length) placed.push({ item: row, box: element('div', { className: 'thumbs' }, shown) });
      return row;
    });
    const body = /** @type {HTMLElement} */ (dialog.querySelector('.unit-body'));
    const list = element('ul', { className: 'unit-items' }, rows);
    const margin = element('div', { className: 'unit-margin' });
    body.replaceChildren(element('div', { className: 'unit-flow' }, [list, margin]));
    // The pictures in a column of their own beside the text, so the text reads on without them: each item's level with
    // its first line, or below the pictures before it. A window too narrow for the column keeps them under their items.
    const arrange = () => {
      const wide = body.clientWidth >= MARGIN_FROM;
      body.dataset.margin = String(wide);
      for (const { item, box } of placed) (wide ? margin : item).append(box);
      let bottom = 0;
      for (const { item, box } of placed) {
        const top = wide ? Math.max(/** @type {HTMLElement} */ (item.firstElementChild).offsetTop, bottom) : 0;
        box.style.top = wide ? `${top}px` : '';
        bottom = top + box.offsetHeight + 14;
      }
      margin.style.height = wide ? `${bottom}px` : '';
    };
    arranging?.disconnect();
    arranging = new ResizeObserver(arrange);
    arranging.observe(body);
    arranging.observe(list);
    arrange();
    stage.unit(unit, pictures, thumbs);
    if (!dialog.open) dialog.showModal();
    dialog.querySelector('.unit-body')?.scrollTo(0, 0);
    if (at === undefined) stage.cue(unit.start);
    else stage.play(at);
  }
  // A picture's path is the summary folder's, or a whole path.
  const where_ = (/** @type {string} */ path) => (/^[a-z]:/i.test(path) ? path : joinPath(media.folder, path));

  const listed = (/** @type {string[]} */ lines) => {
    const kept = lines.filter((line) => !/^[^：:]{1,12}[：:]\s*$/.test(line)); // an item left empty
    return kept.length ? element('ul', {}, kept.map((line) => html('li', line))) : element('p', { textContent: '无' });
  };
  // Grouped by kind; data written before the notices were grouped is one list.
  const notices = (/** @type {import('../cli-types').SummaryData['notices']} */ found) =>
    typeof found[0] === 'string'
      ? [listed(/** @type {string[]} */ (found))]
      : /** @type {import('../cli-types').NoticeGroup[]} */ (found).flatMap((group) => [
          element('h4', { textContent: group.kind }),
          listed(group.items),
        ]);
  const front = [
    element('h1', { innerHTML: inline(data.title) }),
    html('p', data.video),
    element('h2', { textContent: '元信息' }),
    listed(data.meta),
    ...(data.notices.length ? [element('h3', { textContent: '须知' }), ...notices(data.notices)] : []),
    element('h2', { textContent: '概要' }),
    html('p', data.abstract),
    element('h2', { textContent: '关于这份总结' }),
    element('p', {
      textContent: `${[
        ...(view.about.model ? [`模型：${view.about.model}`] : []),
        `需确认 ${view.about.unsure} 处`,
        `AI 未核对 ${view.about.unchecked} 处`,
      ].join('；')}。`,
    }),
  ];
  const bar = element('div', { className: 'outline-bar' }, [
    element('div', { className: 'outline-tabs' }, tabs),
    element('label', { className: 'outline-more-toggle' }, [toggle, ' 多露一层']),
  ]);
  article.replaceChildren(...front, bar, body, element('h2', { textContent: '需确认' }), listed(data.unsure));
  trail.length = 0;
  dialog.onclose = () => {
    trail.length = 0;
    stage.stop();
  };
  draw();
}

/**
 * The footage beside a unit: the video, or one of the unit's pictures large.
 * @param {HTMLDialogElement} dialog @param {Media} media @param {(href: string) => void} open
 */
function makeStage(dialog, media, open) {
  const video = /** @type {HTMLVideoElement} */ (dialog.querySelector('.stage-video'));
  const image = /** @type {HTMLImageElement} */ (dialog.querySelector('.stage-image'));
  const note = /** @type {HTMLElement} */ (dialog.querySelector('.stage-note'));
  const caption = /** @type {HTMLElement} */ (dialog.querySelector('.stage-caption'));
  const tools = /** @type {HTMLElement} */ (dialog.querySelector('.stage-tools'));
  const band = /** @type {HTMLElement} */ (dialog.querySelector('.stage-band'));
  const range = /** @type {HTMLElement} */ (dialog.querySelector('.stage-range'));
  const where = (/** @type {string} */ path) => (/^[a-z]:/i.test(path) ? path : joinPath(media.folder, path));
  /** @type {Unit | null} */
  let unit = null;
  /** @type {ItemPicture[]} */
  let pictures = [];
  /** @type {Map<string, HTMLElement>} */
  let thumbs = new Map();
  let shownPicture = -1;
  let failed = '';

  // Beside the items or above them, whichever shows the video larger: a wide, low picture (a camera and a screen side
  // by side) is larger across the top; a 16:9 one beside the items. A narrow window always puts it on top.
  const main = /** @type {HTMLElement} */ (dialog.querySelector('.unit-main'));
  const place = () => {
    const width = main.clientWidth || window.innerWidth;
    const height = main.clientHeight || window.innerHeight;
    const shape = video.videoWidth && video.videoHeight ? video.videoWidth / video.videoHeight : 16 / 9;
    const besideWidth = Math.max(360, width * 0.46) - 40;
    const beside = Math.min(besideWidth, (height - 140) * shape) ** 2 / shape;
    const topHeight = height * 0.4;
    const top = Math.min(width - 48, topHeight * shape) ** 2 / shape;
    dialog.dataset.stage = width < 1000 || top > beside ? 'top' : 'side';
  };
  window.addEventListener('resize', place);
  video.addEventListener('loadedmetadata', place);
  // Folded, the items take the whole window; the footage comes back when anything asks for it.
  const fold = (/** @type {boolean} */ folded) => {
    stageFolded = folded;
    dialog.dataset.folded = String(folded);
    if (folded) video.pause();
  };
  /** @type {HTMLButtonElement} */ (dialog.querySelector('.stage-fold')).onclick = () => fold(true);
  /** @type {HTMLButtonElement} */ (dialog.querySelector('.stage-open')).onclick = () => fold(false);

  const mark = (/** @type {string | null} */ path) => {
    for (const figure of new Set(thumbs.values())) figure.classList.remove('shown');
    if (path) thumbs.get(path)?.classList.add('shown');
  };
  const drawBand = () => {
    if (!unit || !video.duration) return void (range.hidden = true);
    range.hidden = false;
    band.style.left = `${(unit.start / video.duration) * 100}%`;
    band.style.width = `${((unit.end - unit.start) / video.duration) * 100}%`;
  };
  const showVideo = () => {
    image.hidden = true;
    video.hidden = !!failed;
    shownPicture = -1;
    mark(null);
    note.hidden = !failed;
    caption.textContent = unit ? `视频 · 这个单元 ${clock(unit.start)}–${clock(unit.end)}` : '视频';
    tools.replaceChildren(
      ...(failed ? [element('button', { type: 'button', className: 'small', textContent: '用系统播放器打开', onclick: () => open(media.video) })] : []),
    );
    drawBand();
  };
  const load = () => {
    const url = fileUrl(media.video);
    if (video.getAttribute('src') !== url) {
      failed = '';
      video.src = url;
    }
  };
  /** @param {number} second @param {boolean} go */
  const seek = (second, go) => {
    if (go) fold(false);
    load();
    showVideo();
    const jump = () => {
      video.currentTime = second;
      if (go) video.play().catch(() => {});
      drawBand();
    };
    if (video.readyState >= 1) jump();
    else video.addEventListener('loadedmetadata', jump, { once: true });
  };
  video.addEventListener('error', () => {
    failed = '这个视频在窗口里放不了';
    note.textContent = `${failed}（${video.error?.message || `错误 ${video.error?.code}`}）。`;
    if (image.hidden) showVideo();
  });
  video.addEventListener('loadedmetadata', drawBand);

  const showPicture = (/** @type {number} */ index) => {
    const picture = pictures[index];
    if (!picture) return;
    fold(false);
    video.pause();
    shownPicture = index;
    video.hidden = true;
    note.hidden = true;
    range.hidden = true;
    image.hidden = false;
    image.src = fileUrl(where(picture.path));
    image.alt = picture.caption;
    image.onclick = () => media.zoom(where(picture.path), picture.caption);
    caption.replaceChildren(
      element('span', { className: 'stage-count', textContent: `图 ${index + 1}/${pictures.length}` }),
      element('span', { innerHTML: inline(picture.caption || '画面') }),
    );
    const time = picture.time;
    tools.replaceChildren(
      element('button', { type: 'button', className: 'small', textContent: '‹ 上一张', disabled: index === 0, onclick: () => showPicture(index - 1) }),
      element('button', { type: 'button', className: 'small', textContent: '下一张 ›', disabled: index === pictures.length - 1, onclick: () => showPicture(index + 1) }),
      ...(typeof time === 'number'
        ? [element('button', { type: 'button', className: 'small', textContent: `▶ 从 ${clock(time)} 播放`, onclick: () => seek(time, true) })]
        : []),
      element('button', { type: 'button', className: 'small ghost', textContent: '回到视频', onclick: () => showVideo() }),
    );
    mark(picture.path);
  };
  dialog.addEventListener('keydown', (event) => {
    if (shownPicture < 0 || event.target instanceof HTMLInputElement) return;
    if (event.key === 'ArrowLeft') showPicture(Math.max(0, shownPicture - 1));
    else if (event.key === 'ArrowRight') showPicture(Math.min(pictures.length - 1, shownPicture + 1));
    else return;
    event.preventDefault();
  });

  return {
    /** @param {Unit} next @param {ItemPicture[]} list @param {Map<string, HTMLElement>} figures */
    unit(next, list, figures) {
      fold(stageFolded);
      place();
      unit = next;
      pictures = list;
      thumbs = figures;
    },
    /** Shows the unit's footage at `second`, paused. @param {number} second */
    cue: (/** @type {number} */ second) => seek(second, false),
    /** Plays the video from `second`. @param {number} second */
    play: (/** @type {number} */ second) => seek(second, true),
    /** Shows one of the unit's pictures large. @param {string} path */
    picture: (/** @type {string} */ path) => showPicture(pictures.findIndex((picture) => picture.path === path)),
    stop: () => video.pause(),
  };
}

/** The window a unit opens in, made once. */
function unitDialog() {
  const found = document.getElementById('unit-dialog');
  if (found instanceof HTMLDialogElement) return found;
  const dialog = element('dialog', { id: 'unit-dialog' }, [
    element('div', { className: 'unit-head' }, [
      element('button', { type: 'button', className: 'ghost unit-back', textContent: '←', title: '回到上一个单元' }),
      element('div', { className: 'grow' }, [element('h2', { className: 'unit-title' }), element('p', { className: 'unit-where muted' })]),
      element('button', { type: 'button', className: 'ghost close-x', textContent: '×', title: '关闭', onclick: () => dialog.close() }),
    ]),
    element('div', { className: 'unit-main' }, [
      element('div', { className: 'unit-body' }),
      element('aside', { className: 'unit-stage' }, [
        element('button', { type: 'button', className: 'stage-open', textContent: '展开画面', title: '展开画面' }),
        element('div', { className: 'stage-head' }, [
          element('span', { className: 'stage-label', textContent: '画面' }),
          element('button', { type: 'button', className: 'ghost small stage-fold', textContent: '收起', title: '收起画面，条目占满窗口' }),
        ]),
        element('div', { className: 'stage-view' }, [
          element('video', { className: 'stage-video', controls: true, preload: 'metadata' }),
          element('img', { className: 'stage-image', hidden: true, title: '点一下看原图' }),
          element('p', { className: 'stage-note', hidden: true }),
        ]),
        element('div', { className: 'stage-range', hidden: true, title: '这个单元在整段视频里的位置' }, [element('div', { className: 'stage-band' })]),
        element('div', { className: 'stage-caption' }),
        element('div', { className: 'stage-tools' }),
      ]),
    ]),
  ]);
  document.body.append(dialog);
  return /** @type {HTMLDialogElement} */ (dialog);
}
