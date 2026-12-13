// H3 Studio — single-page front end (no build step). Entry module.
import { $, S, R, api, toast, loadForm, modal, esc, featHint } from './js/core.js';
import { wireControls } from './js/controls.js';
import { initLayout, route, applyDoctor, applyConfigPills } from './js/layout.js';
import { initLibrary, loadLibrary } from './js/library.js';
import { initCreate, go } from './js/create.js';
import { initPrompt, refreshImproveState } from './js/prompt.js';
import { initJobs } from './js/jobs.js';
import { initFilm } from './js/film.js';
import { initProjects } from './js/projects.js';
import { initSettings, openSettings } from './js/settings.js';
import { initLightbox } from './js/lightbox.js';
import { initGoFloat } from './js/gofloat.js';

async function loadConfig() {
  try {
    const res = await api('api/config');
    S.conf = res || {};
    S.cfg = (res && res.config) || res || {};
    S.skills = (res && res.skills) || [];
  } catch (e) { toast(e.message, true); }
  try { const m = await api('api/models'); S.models = Array.isArray(m) ? m : []; } catch (_) { S.models = []; }
  applyConfigPills();
  R.buildInspectors && R.buildInspectors();
  refreshImproveState();
}
let docT;
async function loadDoctor() {
  clearTimeout(docT);
  try { S.doctor = await api('api/doctor'); } catch (_) { S.doctor = { comfy: false, features: (S.doctor && S.doctor.features) || {} }; }
  applyDoctor();
  if (!document.hidden) docT = setTimeout(loadDoctor, 60000);
}

function init() {
  loadForm();
  initLayout();
  wireControls();
  initLibrary();
  initCreate();
  initPrompt();
  initJobs();
  initFilm();
  initProjects();
  initSettings();
  initLightbox();
  initGoFloat();
  R.go = go;
  R.loadConfig = loadConfig;
  R.reloadLibrary = loadLibrary;
  R.refreshImprove = refreshImproveState;
  R.toastLong = () => {
    const miss = (($('#sbMissing').dataset.miss) || '').split(',').filter(Boolean);
    modal({ title: 'Kurulu olmayan özellikler', okText: 'Tamam', body: `<ul class="mdl-list">${miss.map(k => { const f = (S.doctor && S.doctor.features && S.doctor.features[k]) || {}; return `<li>${f.label ? `<b>${esc(f.label)}</b> — ` : ''}${esc(featHint(k))}${(f.missing || []).length ? `<br><span class="mono faint">eksik: ${esc(f.missing.slice(0, 4).join(', '))}</span>` : ''}</li>`; }).join('')}</ul>` });
  };
  document.addEventListener('visibilitychange', () => { if (!document.hidden) loadDoctor(); });
  route();
  Promise.all([loadConfig(), loadDoctor(), loadLibrary()]).then(() => {
    document.body.classList.add('ready');
    // settings opened by #ayarlar before config/models arrived: redraw it with real values
    if ($('#settings').classList.contains('open')) openSettings();
    if (/[?&]selftest=1/.test(location.search)) import('./js/selftest.js').then(m => m.run()).catch(e => console.error('SELFTEST load', e));
  });
}

window.addEventListener('error', e => console.error('UI error:', e.message, e.filename + ':' + e.lineno));
window.addEventListener('unhandledrejection', e => console.error('UI promise error:', e.reason && (e.reason.stack || e.reason.message || e.reason)));
init();
