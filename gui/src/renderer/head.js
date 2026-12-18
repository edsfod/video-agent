// A video's or a collection's header (name, path and buttons) gives its room to the page while the page is read
// down, and comes back as soon as the page is scrolled up, or reaches its top. The tabs under it stay.

import { $$ } from './state.js';

const STEP = 6; // pixels scrolled at once that count as a direction, not a tremor of the wheel or the trackpad
// While the header slides, the page under it changes height and may clamp its scroll, which is not the reader's.
const SETTLE_MS = 260;

/** @type {WeakMap<HTMLElement, (shown: boolean) => void>} */
const showers = new WeakMap();

for (const page of $$('.video')) {
  const head = page.querySelector('.video-head');
  if (!(head instanceof HTMLElement)) continue;
  /** @type {WeakMap<Element, number>} */
  const last = new WeakMap();
  let settling = 0;
  const show = (/** @type {boolean} */ shown) => {
    if (head.classList.contains('tucked') !== shown) return;
    head.classList.toggle('tucked', !shown);
    head.style.marginTop = shown ? '' : `-${head.offsetHeight}px`;
    settling = performance.now() + SETTLE_MS;
  };
  showers.set(page, show);
  page.addEventListener(
    'scroll',
    (event) => {
      const panel = event.target;
      if (!(panel instanceof HTMLElement) || !panel.classList.contains('panel')) return;
      const top = panel.scrollTop;
      const before = last.get(panel) ?? 0;
      last.set(panel, top);
      if (top <= 0) show(true);
      else if (performance.now() < settling) return;
      else if (top - before > STEP) show(false);
      else if (before - top > STEP) show(true);
    },
    true,
  );
}

/** Brings the header of `page` back at once, as when another tab or video is opened. @param {HTMLElement} page */
export function showHead(page) {
  showers.get(page)?.(true);
}
