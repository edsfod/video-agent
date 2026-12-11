// The table of contents beside a summary: its headings, and in a summary drawn from data each line of the outline shown
// (summary-view.js marks them with data-toc). Each is a jump to its place, the one being read marked. The reader drags
// its left edge to set its width and folds it away; the text takes the room left. Both choices are kept.

import { $, element, inline } from './state.js';

const NARROWEST = 160; // below this its edge is hard to find again
const kept = (key) => localStorage.getItem(`summary-toc-${key}`);
const keep = (key, value) => localStorage.setItem(`summary-toc-${key}`, String(value));

export function renderToc(article) {
  const side = $('summary-side');
  const toc = $('summary-toc');
  const heads = /** @type {HTMLElement[]} */ ([...article.querySelectorAll('h2, h3, [data-toc]')]);
  side.hidden = heads.length < 3;
  const links = heads.map((head) => {
    const title = head.dataset.toc || head.textContent || '';
    return element('button', {
      type: 'button',
      className: head.dataset.depth ? 'toc-line' : head.tagName === 'H3' ? 'toc-sub' : '',
      style: `--depth: ${head.dataset.depth || 0}`,
      // a line of an outline is Markdown, which may hold a formula; a heading is shown as it is drawn
      innerHTML: head.dataset.toc ? inline(title) : head.innerHTML,
      title,
      onclick: () => head.scrollIntoView({ block: 'start' }),
    });
  });
  toc.replaceChildren(...links);
  const panel = /** @type {HTMLElement} */ (article.closest('.panel'));
  let marked = -1;
  panel.onscroll = () => {
    // The outlines' choice stays at the top and covers what is under it.
    const bar = /** @type {HTMLElement | null} */ (article.querySelector('.outline-bar'));
    const top = panel.getBoundingClientRect().top + (bar?.offsetHeight || 0) + 28;
    let at = 0;
    heads.forEach((head, index) => head.getBoundingClientRect().top <= top && (at = index));
    if (at === marked || !links[at]) return;
    marked = at;
    links.forEach((link, index) => link.classList.toggle('current', index === at));
    // The list follows the reading, without moving the page as scrollIntoView would.
    const { offsetTop, offsetHeight } = links[at];
    if (offsetTop < toc.scrollTop) toc.scrollTop = offsetTop;
    else if (offsetTop + offsetHeight > toc.scrollTop + toc.clientHeight) toc.scrollTop = offsetTop + offsetHeight - toc.clientHeight;
  };
  panel.onscroll(new Event('scroll'));
}

export function initToc() {
  const side = $('summary-side');
  const edge = $('toc-resize');
  const fold = $('toc-fold');
  const panel = /** @type {HTMLElement} */ (side.closest('.panel'));
  const setWidth = (width) => {
    const most = $('summary').parentElement.clientWidth / 2 || width;
    side.style.setProperty('--toc-width', `${Math.round(Math.max(NARROWEST, Math.min(width, most)))}px`);
  };
  const setFolded = (folded) => {
    side.classList.toggle('folded', folded);
    fold.textContent = folded ? '目录' : '收起';
    fold.setAttribute('aria-expanded', String(!folded));
  };
  if (kept('width')) side.style.setProperty('--toc-width', `${Number(kept('width'))}px`);
  setFolded(kept('folded') === 'true');
  fold.onclick = () => {
    setFolded(!side.classList.contains('folded'));
    keep('folded', side.classList.contains('folded'));
  };
  edge.onpointerdown = (down) => {
    down.preventDefault();
    edge.setPointerCapture(down.pointerId);
    const width = side.offsetWidth;
    edge.onpointermove = (move) => setWidth(width + down.clientX - move.clientX);
    edge.onlostpointercapture = () => {
      edge.onpointermove = null;
      keep('width', side.offsetWidth);
    };
  };
  // As tall as what shows of the page, less the room of 回到顶部 under it, so its own end can be scrolled to.
  new ResizeObserver(() => panel.clientHeight && (side.style.maxHeight = `${panel.clientHeight - 90}px`)).observe(panel);
}
