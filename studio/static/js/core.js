// Core: shared state, helpers, API client, toast, modal dialogs, media URL helpers.
import { ic } from './icons.js';

export const $ = (s, r = document) => r.querySelector(s);
export const $$ = (s, r = document) => [...r.querySelectorAll(s)];
export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
export const dec = (v, d = 2) => Number(v).toFixed(d).replace('.', ',');
export const sleep = ms => new Promise(r => setTimeout(r, ms));
export const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

/* ---------- storage (never throws: private mode / disabled storage) ---------- */
export const store = {
  get(k, def = null) { try { const v = localStorage.getItem(k); return v === null ? def : JSON.parse(v); } catch (_) { return def; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (_) { /* ignore */ } },
};

/* ---------- formatting ---------- */
export function fmtEta(sec) {
  if (sec == null || !isFinite(sec)) return '';
  sec = Math.max(0, Math.round(sec));
  if (sec < 5) return 'birazdan';
  if (sec < 60) return `~${sec} sn`;
  if (sec >= 180 && sec < 3600) return `~${Math.round(sec / 60)} dk`;  // seconds are noise in long estimates
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  if (h) return `~${h} sa ${m} dk`;
  return s ? `~${m} dk ${s} sn` : `~${m} dk`;
}
export function fmtDur(sec) {
  if (sec == null || !isFinite(sec)) return '';
  sec = Math.round(sec);
  return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}`;
}
export function fmtBytes(n) {
  if (!n && n !== 0) return '';
  if (n < 1024 * 1024) return `${dec(n / 1024, 0)} KB`;
  if (n < 1024 ** 3) return `${dec(n / 1048576, 1)} MB`;
  return `${dec(n / 1024 ** 3, 2)} GB`;
}
export function fmtAgo(ts) {
  if (!ts) return '';
  const d = Date.now() / 1000 - ts;
  if (d < 45) return 'şimdi';
  if (d < 3600) return `${Math.round(d / 60)} dk önce`;
  if (d < 86400) return `${Math.round(d / 3600)} sa önce`;
  if (d < 172800) return 'dün';
  return `${Math.round(d / 86400)} gün önce`;
}
export const trLower = s => String(s).toLocaleLowerCase('tr');
export const trUpper = s => String(s).toLocaleUpperCase('tr');

/* ---------- global app state ---------- */
export const S = {
  tab: 'gorsel',
  doctor: null, conf: null, cfg: null, skills: [], models: [],
  library: [], folders: [], folder: null, libFilter: 'all', libSel: new Set(),
  jobs: [], runs: [], run: null, projects: [], project: null,
  resFilter: 'all',
  g: { mode: 'edit', engine: 'h3image', ar: 'auto', size: '2K', seed: '', imp: true, refs: [] },
  v: { mode: 'ref', ar: 'auto', res: '720P', dur: 10, motion: 'off', skill: '', profile: 'quality', fast: true, aq: 'standard', apost: false, seed: '', imp: true, fl: 'first', first: null, last: null, img: [], vid: [], aud: [], extend: null },
  t: { out: 'image', model: null, slots: {}, keep: { face: true, hair: true, pose: true, background: false, light: true }, fit: 'regular', extract: true, size: '2K', engine: 'h3image', seed: '', note: '', dur: 8, move: 'runway', cam: 'static', res: '720P', profile: 'quality', aq: 'standard' },
  f: { tpl: 'shotlist', dur: 30, planner: 'gemini', res: '720P', motion: 'mid', ar: '16:9', keys: false, sb: false, use: 'first_frame', char: false, trans: 'auto', music: 'none', dialog: true, level: true, idea: '', refs: [], prefix: '' },
  prompts: { gorsel: '', video: '' },
  imp: { gorsel: { text: '', sig: null, open: false }, video: { text: '', sig: null, open: false } },
};

// Persist the form part of the state between sessions (best effort).
const FORM_KEYS = ['g', 'v', 't', 'f', 'prompts', 'resFilter', 'libFilter'];
export function saveForm() {
  const o = {};
  for (const k of FORM_KEYS) o[k] = S[k];
  store.set('h3s-form', o);
}
export function loadForm() {
  const o = store.get('h3s-form');
  if (!o || typeof o !== 'object') return;
  for (const k of FORM_KEYS) {
    if (o[k] === undefined) continue;
    if (S[k] && typeof S[k] === 'object' && !Array.isArray(S[k])) Object.assign(S[k], o[k]);
    else S[k] = o[k];
  }
  if (S.t.move === 'turn360') S.t.move = 'turn';
  // try-on slots hold a list of items since several pieces per category are allowed
  for (const k of Object.keys(S.t.slots || {})) {
    const v = S.t.slots[k];
    S.t.slots[k] = (Array.isArray(v) ? v : [v]).filter(x => x && x.id);
    if (!S.t.slots[k].length) delete S.t.slots[k];
  }
}
let saveT;
export function saveFormSoon() { clearTimeout(saveT); saveT = setTimeout(saveForm, 400); }

/* ---------- registry of render functions (avoids import cycles) ---------- */
export const R = {};
const listeners = {};
export function on(evt, fn) { (listeners[evt] ||= []).push(fn); }
export function emit(evt, ...a) { (listeners[evt] || []).forEach(fn => { try { fn(...a); } catch (e) { console.error(e); } }); }

/* ---------- API ---------- */
export async function api(path, body, headers) {
  let opt = {};
  if (body !== undefined) {
    opt = headers ? { method: 'POST', body, headers } : { method: 'POST', body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' } };
  }
  let r;
  try { r = await fetch(path, opt); } catch (e) { throw new Error('Sunucuya ulaşılamadı — Colab hücresi çalışıyor mu?'); }
  let data = null;
  try { data = await r.json(); } catch (_) { data = null; }
  if (!r.ok || (data && data.error)) throw new Error((data && data.error) || `İstek başarısız (${r.status})`);
  return data;
}

/* ---------- toast ---------- */
let toastT;
export function toast(msg, isError = false) {
  const t = $('#toast');
  if (!t) return;
  t.querySelector('.tx').textContent = msg;
  t.classList.toggle('err', !!isError);
  t.querySelector('.ti').innerHTML = ic(isError ? 'warn' : 'check', 15);
  t.classList.add('show');
  clearTimeout(toastT);
  toastT = setTimeout(() => t.classList.remove('show'), isError ? 6000 : 2600);
}

/* ---------- labels ---------- */
export const KIND_TR = { image: 'Görsel', video: 'Video', audio: 'Ses' };
export const TASK_TR = { T2I: 'T2I', t2i: 'T2I', I2I: 'Görselden görsel', Tryon: 'Giydirme', Tryoff: 'Ayıklama', tryoff: 'Ayıklama', Edit: 'Düzenle', edit: 'Düzenle', Ref2VA: 'Ref2VA', I2VA: 'I2VA', FL2VA: 'FL2VA', L2VA: 'L2VA', T2VA: 'T2VA', tryon: 'Giydirme', TryOn: 'Giydirme', film_shot: 'Film', film: 'Film' };
export const STAGE_TR = {
  queued: 'Sırada', prepare: 'Hazırlanıyor', sample: 'Örnekleniyor', audio_refine: 'Ses arıtılıyor', children: 'Alt işler sürüyor', edit: 'Giydiriliyor', draw: 'Görsel çiziliyor', low: 'Düşük çözünürlük', high: 'Yüksek çözünürlük',
  decode: 'Çözülüyor / kaydediliyor', join: '(uzatma) birleştiriliyor', joining: '(uzatma) birleştiriliyor',
  rewrite: 'Prompt iyileştiriliyor', extract: 'Kıyafet ayıklanıyor', tryon: 'Giydiriliyor', still: 'Giydiriliyor',
  video: 'Videoya çevriliyor', audio_post: 'Ses iyileştiriliyor', mux: 'Ses birleştiriliyor', refine: 'İnce ayar geçişi',
};
export const STATUS_TR = { queued: 'Sırada', running: 'Çalışıyor', joining: 'Birleştiriliyor', done: 'Tamam', error: 'Hata', stopped: 'Durduruldu' };
export const isActive = j => ['queued', 'running', 'joining'].includes(j.status);

/* ---------- mentions ---------- */
// Turkish labels (@Görsel1 @Video1 @Ses1) plus English aliases.
export const MENTION_RE = /@(Görsel|Gorsel|Image|Picture|Video|Ses|Audio)\s?(\d+)/gi;
export const MENTION_KIND = { 'görsel': 'image', 'gorsel': 'image', image: 'image', picture: 'image', video: 'video', ses: 'audio', audio: 'audio' };
export const KIND_LABEL = { image: 'Görsel', video: 'Video', audio: 'Ses' };

/* ---------- media URLs ---------- */
export const assetById = id => S.library.find(a => a.id === id);
export const assetUrl = a => (a ? (rel(a.url) || (a.file ? `library/${encodeURIComponent(a.file)}` : '')) : '');
export const thumbUrl = a => (a ? (rel(a.thumb_url) || (a.thumb ? `library/${encodeURIComponent(a.thumb)}` : a.kind === 'image' ? assetUrl(a) : '')) : '');
// Server URLs like "/outputs/x.mp4" become relative so the app also works behind a path prefix (Colab proxy).
export const rel = u => (typeof u === 'string' && u[0] === '/' && u[1] !== '/' ? u.slice(1) : u);
export function viewUrl(v) {
  if (!v) return '';
  if (typeof v === 'string') return rel(/^(https?:|\/|outputs\/|api\/|library\/)/.test(v) ? v : `outputs/${encodeURIComponent(v)}`);
  if (v.url) return rel(v.url);
  return `api/view?filename=${encodeURIComponent(v.filename)}&subfolder=${encodeURIComponent(v.subfolder || '')}&type=${v.type || 'output'}`;
}
// The playable/viewable result of a job: {kind, url, thumb, name} or null.
export function jobMedia(j) {
  if (!j) return null;
  if (j.full_video) return { kind: 'video', url: viewUrl(`outputs/${j.full_video}`), thumb: j.thumb ? viewUrl(j.thumb) : '', name: j.full_video };
  if (j.video) return { kind: 'video', url: viewUrl(j.video), thumb: j.thumb ? viewUrl(j.thumb) : '', name: j.video.filename || 'video.mp4' };
  if (j.image) return { kind: 'image', url: viewUrl(j.image), thumb: viewUrl(j.image), name: j.image.filename || 'gorsel.png' };
  if (Array.isArray(j.outputs) && j.outputs.length) {
    const o = j.outputs[j.outputs.length - 1];
    const kind = o.kind || (/\.(mp4|webm|mov)$/i.test(o.filename || o.url || '') ? 'video' : 'image');
    return { kind, url: viewUrl(o), thumb: kind === 'image' ? viewUrl(o) : (o.thumb ? viewUrl(o.thumb) : ''), name: o.filename || o.name || '' };
  }
  if (Array.isArray(j.children) && j.children.length) {
    for (let i = j.children.length - 1; i >= 0; i--) {
      const c = S.jobs.find(x => x.id === (j.children[i].id || j.children[i]));
      const m = c && c.status === 'done' && jobMedia(c);
      if (m) return m;
    }
  }
  return null;
}
export function jobKind(j) {
  const m = jobMedia(j);
  if (m) return m.kind;
  if (j.kind === 'tryon') return j.output === 'video' ? 'video' : 'image';
  return j.mode === 'image' || j.kind === 'image' ? 'image' : 'video';
}

/* ---------- doctor (feature availability) ---------- */
export const FEATURES = {
  video_quality: { what: 'MiniMax H3 “Kalite” profil modelleri', flag: '“H3 video · Kalite”' },
  video_max: { what: 'MiniMax H3 “Maksimum” profil modelleri', flag: '“H3 video · Maksimum”' },
  video_fast: { what: 'hızlı profil modelleri (Singularity × 10Eros)', flag: '“H3 video · Hızlı”' },
  h3image: { what: 'H3-Image modelleri', flag: '“H3-Image”' },
  ph3: { what: 'P-H3 görsel modelleri', flag: '“P-H3”' },
  fashn: { what: 'FASHN VTON v1.5 düğümü', flag: '“FASHN VTON”' },
  audio_post: { what: 'ses iyileştirme düğümleri (süper çözünürlük + gürültü azaltma)', flag: '“Ses iyileştirme”' },
  rewriter_local: { what: 'yerel 9B prompt iyileştirici', flag: '“Yerel prompt iyileştirici”' },
  video_extend: { what: 'video uzatma düğümleri', flag: '“H3 video”' },
  audio_refine: { what: 'ses arıtma eklentisi', flag: '“Ses iyileştirme”' },
  h3image_fidelity: { what: 'Reference Fidelity LoRA', flag: '“H3-Image”' },
  ffmpeg: { what: 'ffmpeg', flag: '“ffmpeg”' },
  tryon: { what: 'H3-Image, P-H3 veya FASHN VTON', flag: '“H3-Image”' },
};
export function feat(name) {
  const d = S.doctor;
  if (!d || !d.features) return { ok: true, missing: [] };
  let f = d.features[name];
  if (!f && name === 'video_max') f = d.features.video_quality;
  if (!f) return { ok: true, missing: [] };
  return { ok: !!f.ok, missing: f.missing || [], hint: f.hint };
}
export function featHint(name) {
  const f = feat(name);
  if (f.ok) return '';
  if (f.hint) return f.hint;
  const info = FEATURES[name] || { what: name, flag: name };
  return `Bu özellik için ${info.what} kurulu değil — Colab ① hücresinde ${info.flag} seçeneğini işaretle.`;
}

/* ---------- modal dialogs (ask / confirm / choose) ---------- */
export function modal({ title, body, okText = 'Tamam', danger = false, onOk }) {
  return new Promise(resolve => {
    const m = $('#modal');
    m.innerHTML = `<div class="mdl" role="dialog" aria-modal="true" aria-labelledby="mdlT">
      <div class="mdl-h"><h3 id="mdlT">${esc(title)}</h3></div>
      <div class="mdl-b">${body}</div>
      <div class="mdl-f"><span class="spacer"></span><button type="button" class="btn btn-soft" data-m="no">İptal</button><button type="button" class="btn ${danger ? 'btn-danger' : 'btn-ink'}" data-m="ok">${esc(okText)}</button></div></div>`;
    m.classList.add('open');
    m.setAttribute('aria-hidden', 'false');
    const inp = m.querySelector('input');
    setTimeout(() => (inp || m.querySelector('[data-m="ok"]')).focus(), 30);
    const done = v => { m.classList.remove('open'); m.setAttribute('aria-hidden', 'true'); m.onclick = null; m.onkeydown = null; resolve(v); };
    m.onclick = e => {
      const b = e.target.closest('[data-m]');
      if (e.target === m || (b && b.dataset.m === 'no')) return done(null);
      if (b && b.dataset.m === 'ok') return done(onOk ? onOk(m) : true);
      const o = e.target.closest('[data-opt]');
      if (o) { m.querySelectorAll('[data-opt]').forEach(x => x.classList.toggle('on', x === o)); }
    };
    m.onkeydown = e => {
      if (e.key === 'Escape') { e.stopPropagation(); done(null); }
      if (e.key === 'Enter') { e.preventDefault(); done(onOk ? onOk(m) : true); }
    };
  });
}
export function ask(title, label, value = '', okText = 'Kaydet') {
  return modal({
    title, okText,
    body: `<label class="flab">${esc(label)}</label><input class="inp" maxlength="60" value="${esc(value)}" spellcheck="false">`,
    onOk: m => m.querySelector('input').value.trim() || null,
  });
}
export function confirmBox(title, text, okText = 'Sil', danger = true) {
  return modal({ title, okText, danger, body: `<p class="mdl-p">${esc(text)}</p>` });
}
export function choose(title, options, current, okText = 'Taşı') {
  return modal({
    title, okText,
    body: `<div class="mdl-opts">${options.map(o => `<button type="button" class="mdl-opt ${o.v === current ? 'on' : ''}" data-opt="${esc(o.v)}">${ic(o.ic || 'folder', 16)}<span>${esc(o.l)}</span>${ic('check', 14, 'ck')}</button>`).join('')}</div>`,
    onOk: m => { const o = m.querySelector('[data-opt].on'); return o ? o.dataset.opt : null; },
  });
}

/* ---------- misc ---------- */
export const rseed = () => String(Math.floor(1e6 + Math.random() * 9e8));
export function download(url, name) {
  const a = document.createElement('a');
  a.href = url; a.download = name || ''; a.rel = 'noopener';
  document.body.append(a); a.click(); a.remove();
}
export function copyText(txt) {
  if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(txt).catch(() => fallbackCopy(txt));
  fallbackCopy(txt);
  return Promise.resolve();
}
function fallbackCopy(txt) {
  const ta = document.createElement('textarea');
  ta.value = txt; ta.style.position = 'fixed'; ta.style.opacity = '0';
  document.body.append(ta); ta.select();
  try { document.execCommand('copy'); } catch (_) { /* ignore */ }
  ta.remove();
}
