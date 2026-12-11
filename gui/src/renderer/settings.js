// The settings dialog.

import { $, $$, element, failed, LIMITED, markdown, state } from './state.js';
import { ACTIVE } from './task-panel.js';
import { renderUpdate, SOURCE_PAGE } from './updates.js';
import { refresh } from './video-list.js';
import { renderVideo } from './video-view.js';

$('open-settings').onclick = async () => {
  $('set-workspace').value = state.settings.workspace;
  $('set-cli').value = state.settings.cli;
  $('set-key').value = '';
  $('set-close-to-tray').checked = state.settings.closeToTray !== false;
  $('set-compress-downloads').checked = state.settings.compressDownloads !== false;
  $('set-compress-local').checked = state.settings.compressLocal === true;
  $('set-yanhekt').checked = !!state.settings.yanhekt;
  $('set-theme').value = state.settings.theme || 'system';
  $('set-check-updates').checked = state.settings.checkUpdates !== false;
  $('set-deepseek-web').checked = !!state.settings.deepseekWeb;
  $('set-beta-updates').checked = state.settings.betaUpdates ?? (state.appVersion || '').includes('-'); // as updater.js decides
  for (const kind of LIMITED) $(`set-limit-${kind}`).value = state.settings.limits[kind] ?? 1;
  renderWorkspaceLock();
  $('set-update-mirror').value = state.settings.updateMirror || '';
  renderUpdate(await window.va.updateState());
  const cli = state.env.bundled ? '安装程序自带的 video-agent' : state.env.cli.join(' ');
  $('env-info').textContent = `正在用的命令：${cli} · Antigravity CLI（agy）：${state.env.agy ? '已找到' : '没有找到'}`;
  renderExtractor();
  const config = await window.va.cliJson(['config', '--json']);
  if (failed(config)) {
    $('api-info').textContent = `读取不到 API 设置：${config.error}`;
  } else {
    $('set-provider').value = config.provider;
    $('set-model').value = config.model || '';
    $('set-base-url').value = config.base_url || '';
    $('api-info').textContent = `API key：${config.key || '还没有'}`;
  }
  $('settings-unsaved').hidden = true;
  $('settings').showModal();
  settingsShown = settingsValues();
};

// Closing by ×, Esc or a click outside keeps nothing; with changes it asks first, otherwise it just closes.
let settingsShown = '';
const SETTINGS_FIELDS = [
  'set-theme', 'set-workspace', 'set-cli', 'set-close-to-tray', 'set-compress-downloads', 'set-compress-local', 'set-check-updates', 'set-beta-updates', 'set-deepseek-web', 'set-yanhekt', 'set-update-mirror', 'set-limit-download',
  'set-limit-process', 'set-limit-summary', 'set-limit-compress', 'set-provider', 'set-model', 'set-base-url', 'set-key',
];
const settingsValues = () => JSON.stringify(SETTINGS_FIELDS.map((id) => ($(id).type === 'checkbox' ? $(id).checked : $(id).value)));
// AutoSlides Extractor: where the CLI finds it, and the portable build downloaded on request (extractor.js).
function renderExtractor() {
  const found = state.tools?.slide_extractor;
  $('extractor-info').textContent = found ? `正在用：${found}` : '没有找到，屏幕页用本程序自己的规则。';
  $('download-extractor').textContent = found ? '下载最新的免安装版' : '下载免安装版';
}

$('download-extractor').onclick = async () => {
  const button = /** @type {HTMLButtonElement} */ ($('download-extractor'));
  button.disabled = true;
  $('extractor-info').textContent = '正在查最新版本…';
  const off = window.va.onExtractorProgress(({ source, received, total }) => {
    $('extractor-info').textContent = `从 ${source} 下载：${(received / 1048576).toFixed(1)} / ${(total / 1048576).toFixed(0)} MB`;
  });
  try {
    const { version } = await window.va.downloadExtractor();
    const found = await window.va.cliJson(['tools', '--json']);
    if (!failed(found)) state.tools = found;
    renderExtractor();
    $('extractor-info').textContent = `已下载 ${version}。${$('extractor-info').textContent}`;
  } catch (error) {
    $('extractor-info').textContent = `没有下载成功：${String(error.message).replace(/^Error invoking remote method '[^']+': (Error: )?/, '')}`;
  } finally {
    off();
    button.disabled = false;
  }
};

function closeSettings() {
  if (settingsValues() === settingsShown) return $('settings').close('cancel');
  $('settings-unsaved').hidden = false;
  $('discard-settings').textContent = '不保存';
  $('save-settings').focus();
}
$('close-settings').onclick = closeSettings;
$('settings').addEventListener('cancel', (event) => (event.preventDefault(), closeSettings()));
$('settings').addEventListener('click', (event) => event.target === $('settings') && closeSettings());
$('set-theme').onchange = () => window.va.previewTheme($('set-theme').value);
$('settings').addEventListener('close', () => {
  // Setting the theme repaints the whole window (most of a second), so only a previewed one is put back.
  const saved = state.settings.theme || 'system';
  if ($('settings').returnValue !== 'save' && $('set-theme').value !== saved) window.va.previewTheme(saved);
  $('settings-unsaved').hidden = true;
  $('discard-settings').textContent = '取消';
});
// Read-only windows close on a click outside too.
for (const id of ['privacy-dialog', 'logs']) $(id).addEventListener('click', (event) => event.target === $(id) && $(id).close());

// Tasks keep the workspace they were added with; changing it under them would hide their results.
export function renderWorkspaceLock() {
  const active = state.tasks.filter((task) => ACTIVE.has(task.status)).length;
  $('pick-workspace').disabled = active > 0;
  $('workspace-lock').hidden = active === 0;
}

// The list of sections on the left: a click scrolls to the section; the one being read is marked as it scrolls.
{
  const body = /** @type {HTMLElement} */ (document.querySelector('#settings .settings-body'));
  const links = /** @type {HTMLAnchorElement[]} */ ([...document.querySelectorAll('#settings .settings-nav a')]);
  const mark = () => {
    const top = body.getBoundingClientRect().top;
    let current = links[0];
    for (const link of links) {
      const section = document.querySelector(link.getAttribute('href') || '');
      if (section && section.getBoundingClientRect().top - top < 80) current = link;
    }
    if (body.scrollTop + body.clientHeight >= body.scrollHeight - 4) current = links[links.length - 1];
    for (const link of links) link.classList.toggle('current', link === current);
  };
  for (const link of links) {
    link.onclick = (event) => {
      event.preventDefault();
      document.querySelector(link.getAttribute('href') || '')?.scrollIntoView({ block: 'start' });
    };
  }
  body.addEventListener('scroll', mark);
  $('settings').addEventListener('toggle', mark);
  mark();
}

// 关于: the version and licence, PRIVACY.md shown in a dialog, the licence and third-party notices opened as files.
export async function renderAbout() {
  const about = await window.va.about();
  $('about-text').textContent = `Video Agent ${about.version}。自由软件，以 GNU AGPL 3.0 或更高版本发布，不提供任何担保。`;
  $('about-privacy').onclick = () => {
    const text = about.privacy.replace(/^# .*\n+/, ''); // the dialog has the title
    $('privacy-text').innerHTML = markdown(text);
    $('privacy-dialog').showModal();
  };
  $('about-license').hidden = !about.license;
  $('about-license').onclick = () => about.license && window.va.open(about.license);
  $('about-notices').hidden = !about.notices;
  $('about-notices').onclick = () => about.notices && window.va.open(about.notices);
  $('about-source').onclick = () => window.va.external(SOURCE_PAGE);
}
$('close-privacy').onclick = () => $('privacy-dialog').close();

$('pick-workspace').onclick = async () => {
  const folder = await window.va.pickFolder('选择工作区');
  if (folder) $('set-workspace').value = folder;
};

$('set-provider').onchange = async () => {
  const config = await window.va.cliJson(['config', '--json', '--provider', $('set-provider').value]);
  if (!failed(config)) {
    $('set-model').value = config.model || '';
    $('set-base-url').value = config.base_url || '';
    $('api-info').textContent = `API key：${config.key || '还没有'}`;
  }
};

$('delete-key').onclick = async () => {
  const result = await window.va.cliText(['config', '--provider', $('set-provider').value, '--delete-key']);
  $('api-info').textContent = result.out.split('\n')[0] || result.err;
};

$('settings').addEventListener('close', async () => {
  if ($('settings').returnValue !== 'save') return;
  const workspaceChanged = $('set-workspace').value !== state.settings.workspace;
  state.settings = await window.va.saveSettings({
    workspace: $('set-workspace').value,
    cli: $('set-cli').value.trim(),
    closeToTray: $('set-close-to-tray').checked,
    compressDownloads: $('set-compress-downloads').checked,
    compressLocal: $('set-compress-local').checked,
    yanhekt: $('set-yanhekt').checked,
    theme: $('set-theme').value,
    checkUpdates: $('set-check-updates').checked,
    // Kept only when it differs from the default, so a beta installed later still looks for betas.
    betaUpdates: $('set-beta-updates').checked === (state.appVersion || '').includes('-') ? undefined : $('set-beta-updates').checked,
    updateMirror: $('set-update-mirror').value.trim(),
    deepseekWeb: $('set-deepseek-web').checked || undefined,
    limits: Object.fromEntries(
      LIMITED.map((kind) => [kind, Math.min(8, Math.max(1, Number($(`set-limit-${kind}`).value) || 1))]),
    ),
  });
  const args = ['config', '--provider', $('set-provider').value];
  if ($('set-model').value.trim()) args.push('--model', $('set-model').value.trim());
  if ($('set-base-url').value.trim()) args.push('--base-url', $('set-base-url').value.trim());
  const key = $('set-key').value;
  if (key) args.push('--set-key');
  const result = await window.va.cliText(args, key ? key + '\n' : '');
  $('set-key').value = '';
  if (result.code !== 0) alert(`API 设置没有保存：${result.err || result.out}`);
  state.env = await window.va.env();
  renderVideo(); // the routes follow the settings: the model API's, and whether agy is found
  if (workspaceChanged) await Promise.all(state.videos.map(refresh));
});
