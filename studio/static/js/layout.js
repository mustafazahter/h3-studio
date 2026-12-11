// Shell: tabs + hash routing, theme, collapsible side panels, keyboard shortcuts, status pills.
import { $, $$, S, R, store, esc, feat, featHint, FEATURES } from './core.js';
import { ic } from './icons.js';
import { openSettings, closeSettings } from './settings.js';

export const TABS = ['gorsel', 'video', 'giydirme', 'film', 'projeler'];
const SUB = { gorsel: 'Görsel · H3-Image / P-H3', video: 'Video · MiniMax H3', giydirme: 'Giydirme · sanal deneme', film: 'Film Ajanı · plan + üretim hattı', projeler: 'Projeler' };

/* ---------- tabs & routing ---------- */
export function setTab(t) {
  if (!TABS.includes(t)) t = 'gorsel';
  const changed = S.tab !== t;
  S.tab = t;
  document.body.dataset.tab = t;
  $$('.rbtn[data-tab]').forEach(b => { b.classList.toggle('on', b.dataset.tab === t); b.setAttribute('aria-selected', b.dataset.tab === t); });
  $$('.pane').forEach(p => p.classList.toggle('on', p.dataset.pane === t));
  $$('.ipane').forEach(p => p.classList.toggle('on', p.dataset.ip === t));
  $('#inspSub').textContent = SUB[t];
  $('#inspStripLbl').textContent = SUB[t].split(' · ')[0];
  moveInd();
  if (changed || !R._tabInit) {
    R._tabInit = true;
    if (t === 'film') R.filmTab && R.filmTab();
    if (t === 'projeler') R.projectsRefresh && R.projectsRefresh();
  }
}
export function moveInd() {
  const b = $(`.rbtn[data-tab="${S.tab}"]`);
  const ind = $('#railInd');
  if (b && ind) { ind.style.transform = `translate(${b.offsetLeft}px, ${b.offsetTop}px)`; ind.style.width = b.offsetWidth + 'px'; ind.style.height = b.offsetHeight + 'px'; }
}
export function nav(h, replace = false) {
  try { (replace ? history.replaceState : history.pushState).call(history, null, '', location.pathname + location.search + '#' + h); } catch (_) { /* file:// */ }
  route(h);
}
export function route(force) {
  const h = typeof force === 'string' ? force : decodeURIComponent(location.hash.slice(1));
  if (h === 'ayarlar') { if (!document.body.dataset.tab) setTab(S.tab); openSettings(); return; }
  closeSettings(false);
  setTab(TABS.includes(h) ? h : S.tab || 'gorsel');
}

/* ---------- theme ---------- */
const mq = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
function urlTheme() { try { const t = new URLSearchParams(location.search).get('theme'); return t === 'dark' || t === 'light' ? t : null; } catch (_) { return null; } }
export function resolvedTheme(mode) { return mode === 'dark' || mode === 'light' ? mode : (mq && mq.matches ? 'dark' : 'light'); }
export function applyTheme() {
  const mode = urlTheme() || store.get('h3s-theme', 'system') || 'system';
  const t = resolvedTheme(mode);
  document.documentElement.dataset.theme = t;
  const b = $('#themeBtn');
  if (b) { b.innerHTML = ic(t === 'dark' ? 'sun' : 'moon', 17); b.title = t === 'dark' ? 'Açık temaya geç (Porselen)' : 'Koyu temaya geç (Grafit)'; b.setAttribute('aria-label', b.title); }
  const meta = $('meta[name="theme-color"]');
  if (meta) meta.content = t === 'dark' ? '#131416' : '#F5F5F3';
  requestAnimationFrame(moveInd);
}
export function setTheme(mode) {
  store.set('h3s-theme', mode);
  if (urlTheme()) { try { const u = new URL(location.href); u.searchParams.delete('theme'); history.replaceState(null, '', u); } catch (_) { /* ignore */ } }
  document.documentElement.classList.add('theming');
  applyTheme();
  setTimeout(() => document.documentElement.classList.remove('theming'), 350);
}
R.setTheme = setTheme;

/* ---------- collapsible side panels ---------- */
function setCollapsed(side, on, persist = true) {
  document.body.classList.toggle(side === 'left' ? 'lc' : 'rc', on);
  if (persist) store.set(side === 'left' ? 'h3s-left' : 'h3s-right', on);
  const btn = side === 'left' ? $('#libToggle') : null;
  if (btn) { btn.classList.toggle('on', !on); btn.setAttribute('aria-expanded', !on); }
  $(side === 'left' ? '#libCollapse' : '#inspCollapse')?.setAttribute('aria-expanded', !on);
  setTimeout(moveInd, 460);
}
export function toggleSide(side) { setCollapsed(side, !document.body.classList.contains(side === 'left' ? 'lc' : 'rc')); }
export const isCollapsed = side => document.body.classList.contains(side === 'left' ? 'lc' : 'rc');
R.toggleSide = toggleSide;

/* ---------- status / doctor ---------- */
export function applyDoctor() {
  const d = S.doctor;
  const ok = d ? !!d.comfy : null;
  const pill = $('#pillComfy');
  pill.classList.toggle('off', ok === false);
  pill.querySelector('.t').textContent = ok === false ? 'ComfyUI · bağlantı yok' : ok ? 'ComfyUI · bağlı' : 'ComfyUI · denetleniyor';
  const gpu = d && d.gpu;
  const gp = $('#pillGpu');
  if (gpu && (gpu.name || gpu.vram_total)) {
    gp.hidden = false;
    const tot = gpu.vram_total ?? gpu.vram_total_gb, used = gpu.vram_used ?? gpu.vram_used_gb;
    gp.querySelector('.mono').textContent = `${gpu.name || 'GPU'}${tot ? ` · ${Math.round(tot)} GB` : ''}`;
    const bar = gp.querySelector('.vram i');
    if (bar && tot) bar.style.width = `${Math.min(100, (used || 0) / tot * 100)}%`;
    $('#sbVram').textContent = tot ? `${String((used || 0).toFixed ? (+used).toFixed(1) : used).replace('.', ',')} / ${Math.round(tot)} GB` : '—';
  } else { gp.hidden = true; $('#sbVram').textContent = '—'; }
  const comfyUrl = (S.cfg && S.cfg.comfy_url) || 'http://127.0.0.1:8188';
  $('#sbComfy').textContent = comfyUrl.replace(/^https?:\/\//, '');
  $('#sbComfyLed').classList.toggle('on', !!ok);
  // missing features summary
  const miss = d && d.features ? Object.entries(d.features).filter(([, f]) => f && !f.ok).map(([k]) => k) : [];
  const fm = $('#sbMissing');
  fm.hidden = !miss.length;
  if (miss.length) {
    fm.innerHTML = `${ic('warn', 12)}<b>${miss.length} özellik kurulu değil</b>`;
    fm.title = miss.map(k => `• ${(FEATURES[k] || { what: k }).what}`).join('\n');
    fm.dataset.miss = miss.join(',');
  }
  // engine defaults when the preferred one is missing
  if (!feat(S.g.engine).ok && feat(S.g.engine === 'h3image' ? 'ph3' : 'h3image').ok) S.g.engine = S.g.engine === 'h3image' ? 'ph3' : 'h3image';
  if (!feat(S.t.engine).ok && feat('h3image').ok) S.t.engine = 'h3image';
  if (!feat('audio_post').ok) S.v.apost = false;
  R.buildInspectors && R.buildInspectors();
  R.refreshImprove && R.refreshImprove();
}
export function applyConfigPills() {
  const st = (S.cfg && S.cfg.storage) || {};
  const dir = (S.conf && S.conf.data_dir) || st.data_dir || '';
  // Drive is mounted by the Colab cell; the server only tells us where its data lives
  const on = st.save_outputs_drive ?? (dir ? /\/drive\/|MyDrive|Drive/i.test(dir) : true);
  const p = $('#pillDrive');
  p.classList.toggle('off', !on);
  p.querySelector('.ok').textContent = on ? 'kaydediliyor' : 'kapalı';
  p.title = on ? `Veriler ${dir || "Drive'ım/H3Studio"} klasörüne kaydediliyor` : `Veriler yalnızca bu oturumda tutuluyor${dir ? ` (${dir})` : ''}`;
  if (S.cfg && S.cfg.comfy_url) $('#sbComfy').textContent = S.cfg.comfy_url.replace(/^https?:\/\//, '');
  $('#sbDrive').title = dir;
  $('#sbDrive').textContent = dir ? dir.replace(/^\/content\/drive\/MyDrive/, "Drive'ım") : (on ? "Drive'ım/H3Studio" : 'yerel');
}

/* ---------- init ---------- */
export function initLayout() {
  R.nav = nav;
  R.feat = feat; R.featHint = featHint;
  R.applyDoctor = applyDoctor;
  applyTheme();
  if (mq && mq.addEventListener) mq.addEventListener('change', () => { if ((store.get('h3s-theme', 'system') || 'system') === 'system') applyTheme(); });
  const narrow = window.innerWidth <= 1180;
  setCollapsed('left', store.get('h3s-left', narrow), false);
  setCollapsed('right', store.get('h3s-right', false), false);

  document.addEventListener('click', e => {
    const T = e.target;
    let el;
    if ((el = T.closest('.rbtn[data-tab]'))) { nav(el.dataset.tab); return; }
    if (T.closest('#openSettings,#openSettings2')) { nav('ayarlar'); return; }
    if (T.closest('#themeBtn')) { setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'); return; }
    if (T.closest('#libToggle,#libCollapse,#libExpand')) { toggleSide('left'); return; }
    if (T.closest('#inspCollapse,#inspExpand')) { toggleSide('right'); return; }
    if (T.closest('#sbMissing')) {
      const miss = ($('#sbMissing').dataset.miss || '').split(',').filter(Boolean);
      R.toastLong && R.toastLong(miss.map(k => featHint(k)).join('\n'));
    }
  });
  document.addEventListener('keydown', e => {
    const tag = (e.target.tagName || '').toLowerCase();
    const typing = tag === 'input' || tag === 'textarea' || e.target.isContentEditable;
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
      const p = e.target.closest && e.target.closest('.pane');
      const t = p ? p.dataset.pane : S.tab;
      if (t && t !== 'projeler') { e.preventDefault(); R.go && R.go(t); }
      return;
    }
    if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
    if ($('#settings').classList.contains('open') || $('#modal').classList.contains('open') || document.body.classList.contains('lb-on')) {
      if (e.key === 'Escape' && $('#settings').classList.contains('open') && !$('#modal').classList.contains('open')) closeSettings();
      return;
    }
    if (e.key === '[') { e.preventDefault(); toggleSide('left'); }
    else if (e.key === ']') { e.preventDefault(); toggleSide('right'); }
  });
  window.addEventListener('hashchange', () => route());
  window.addEventListener('resize', moveInd);
  if (document.fonts) document.fonts.ready.then(moveInd);
}
