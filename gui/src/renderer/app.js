// The page's entry: loads every view and starts the window.

import './lists.js';
import './log-window.js';
import './settings.js';
import './summary.js';
import './terminal.js';
import { cliMismatch, loadCollections } from './collections.js';
import { renderAccounts } from './site-accounts.js';
import { $, $$, failed, state } from './state.js';
import { renderTasks } from './task-panel.js';
import { renderAbout } from './settings.js';
import { renderUpdate } from './updates.js';
import { refresh, renderList, select } from './video-list.js';
import { renderTab, renderVideo } from './video-view.js';

async function init() {
  state.settings = await window.va.settings();
  state.env = await window.va.env();
  renderUpdate(await window.va.updateState());
  window.va.accounts().then((list) => ((state.accounts = list), renderAccounts()));
  state.videos = state.settings.videos.map((path) => ({ path, info: null }));
  state.tasks = await window.va.tasks();
  $('download-then-process').checked = state.settings.processAfterDownload !== false; // on unless turned off
  renderTasks();
  // Nothing is opened at start. The list waits for the collections, which hide their videos from 视频; drawn before, it
  // showed every video for a moment.
  renderVideo();
  renderAbout();
  await loadCollections();
  window.va.cliJson(['tools', '--json']).then((found) => {
    state.tools = failed(found) ? null : found;
    state.cliMismatch = cliMismatch(found);
    renderList();
    if (state.view === 'video') renderVideo();
  });
  await Promise.all(state.videos.map(refresh));
}

// For the end-to-end tests, which read the collection list again after breaking it, and open a video again after
// reloading the window.
window.vaPage = { loadCollections, select };

// Used by `electron . --screenshot=<file> --select=<n> --tab=<name>`.
// The element once it is there: a summary is read and drawn after its tab is shown.
const drawn = async (/** @type {() => Element | null | undefined} */ find) => {
  for (let i = 0; i < 100 && !find(); i++) await new Promise((resolve) => setTimeout(resolve, 100));
  return /** @type {HTMLElement | undefined} */ (find() || undefined);
};

// What `--screenshot` shows (window.js): a tab of a video; 'summary' at its outline, 'unit' with the first unit open and
// one of its pictures beside the items.
window.__screenshot = async ({ select: index, tab }) => {
  await ready;
  if (index !== undefined && state.videos[Number(index)]) await select(state.videos[Number(index)].path);
  if (tab === 'logs' || tab === 'settings') return $(`open-${tab}`).click();
  if (tab) {
    state.tab = tab === 'unit' ? 'summary' : tab;
    renderTab();
    if (tab === 'terminal') $('new-terminal').click();
    const outline = () => document.querySelector('#summary ul.outline .unit-link');
    if (tab === 'unit') {
      (await drawn(outline))?.click();
      (await drawn(() => document.querySelectorAll('#unit-dialog .thumb-image')[1]))?.click();
    }
    // the outline's switch, just above it
    if (tab === 'summary' && (await drawn(outline))) document.querySelector('#summary [data-toc$="提纲"]')?.previousElementSibling?.scrollIntoView();
  }
};

const ready = init();

