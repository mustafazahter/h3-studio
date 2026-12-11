// Custom controls (segmented, switch, fader, dropdown, aspect pad, chips) + delegated wiring.
import { $, $$, S, esc, dec, toast, saveFormSoon, rseed } from './core.js';
import { ic } from './icons.js';

export const HOOK = {};        // key -> fn(value) called after a control changes the state
export const ARS = ['auto', '16:9', '9:16', '1:1', '4:3', '3:4', '21:9'];

function norm(o) { return typeof o === 'string' ? { v: o, l: o } : { l: o.v, ...o }; }

export function seg(key, opts, val, cls = '') {
  const list = opts.map(norm);
  const i = Math.max(0, list.findIndex(o => o.v === val));
  return `<div class="seg ${cls}" data-key="${key}" style="--n:${list.length};--i:${i}" role="radiogroup"><span class="seg-thumb"></span>${list.map(o => {
    const inner = o.hl
      ? `<span class="hl"><span>${o.l}</span>${o.s ? `<small>${o.s}</small>` : ''}</span>`
      : `<span class="sl">${o.l}</span>${o.s ? `<small>${o.s}</small>` : ''}`;
    return `<button type="button" role="radio" aria-checked="${o.v === val}" data-v="${esc(o.v)}" class="${o.v === val ? 'on' : ''}"${o.dis ? ` aria-disabled="true" data-dis="${esc(o.dis)}" title="${esc(o.dis)}"` : ''}>${o.ic ? ic(o.ic, 18) : ''}${inner}</button>`;
  }).join('')}</div>`;
}
export const sw = (key, on, dis = '', label = '') =>
  `<button type="button" class="sw" role="switch" aria-checked="${!!on}" data-key="${key}"${label ? ` aria-label="${esc(label)}"` : ''}${dis ? ` aria-disabled="true" data-dis="${esc(dis)}" title="${esc(dis)}"` : ''}></button>`;
export function rng(key, min, max, step, val, fmt) {
  const p = (val - min) / (max - min) * 100;
  return `<input type="range" class="rng" data-key="${key}" data-fmt="${fmt}" min="${min}" max="${max}" step="${step}" value="${val}" style="--p:${p}%" aria-label="${esc(key)}">`;
}
export const fmtVal = (v, f) => f === 'sn' ? `${v} sn` : f === 'dec' ? dec(v) : f === 'tok' ? `${v} token` : String(v);
export function sel(key, opts, val, placeholder = '') {
  const list = opts.map(norm);
  const cur = list.find(o => o.v === val);
  return `<div class="sel" data-key="${key}"><button type="button" class="sel-btn" aria-haspopup="listbox"><span class="sel-v">${esc(cur ? cur.l : (placeholder || val || ''))}</span>${ic('chev', 15)}</button><div class="sel-menu" role="listbox">${list.map(o => `<button type="button" role="option" class="sel-opt ${o.v === val ? 'on' : ''}" data-v="${esc(o.v)}"${o.dis ? ` aria-disabled="true" data-dis="${esc(o.dis)}"` : ''}><span class="led"></span><span class="ot">${esc(o.l)}</span>${ic('check', 14)}</button>`).join('')}</div></div>`;
}
export const hint = (t, warn = false) => t ? `<div class="hint ${warn ? 'warn' : ''}">${ic(warn ? 'warn' : 'info', 13)}<span>${t}</span></div>` : '';
export function grp(label, body, o = {}) {
  return `<div class="grp ${o.cls || ''}" ${o.attr || ''}>${label ? `<div class="glabel"><span>${label}${o.sub ? ` <em>${o.sub}</em>` : ''}</span>${o.right || ''}</div>` : ''}${body}${o.hint ? hint(o.hint) : ''}${o.warn ? hint(o.warn, true) : ''}</div>`;
}
export const out = (k, v) => `<span class="val" data-out="${k}">${v}</span>`;
export const ticks = a => `<div class="ticks">${a.map(t => `<span>${t}</span>`).join('')}</div>`;
export function swrow(key, label, sub, on, o = {}) {
  return `<div class="swrow ${o.dis ? 'dis' : ''}" data-row="${key}"><div><div class="lbl">${label}</div>${sub ? `<div class="sub" ${o.subKey ? `data-sum="${o.subKey}"` : ''}>${sub}</div>` : ''}</div>${sw(key, on, o.dis || '', label)}</div>`;
}
export function arGrid(key, val, list = ARS) {
  return `<div class="ar" data-ar="${key}">${list.map(a => {
    let w = 22, h = 22, cls = '';
    if (a === 'auto') { w = 18; h = 18; cls = 'auto'; } else {
      const [x, y] = a.split(':').map(Number);
      if (x >= y) { w = 24; h = Math.max(9, Math.round(24 * y / x)); } else { h = 24; w = Math.round(24 * x / y); }
    }
    return `<button type="button" data-v="${a}" class="${a === val ? 'on' : ''}" aria-pressed="${a === val}"><span class="shape ${cls}" style="width:${w}px;height:${h}px"></span>${a === 'auto' ? 'Oto' : a}</button>`;
  }).join('')}</div>`;
}
export const seedField = path => `<div class="seed"><input class="inp mono" data-bind="${path}" value="${esc(getPath(path) || '')}" placeholder="boş = rastgele" inputmode="numeric" aria-label="Seed"><button type="button" class="ibtn sq-b" data-rand="${path}" title="Rastgele seed üret" aria-label="Rastgele seed">${ic('shuffle', 16)}</button></div>`;
export function chipsSingle(key, opts, val) {
  return `<div class="chips" data-single="${key}">${opts.map(norm).map(o => `<button type="button" class="chip single ${o.v === val ? 'on' : ''}" aria-pressed="${o.v === val}" data-v="${esc(o.v)}"><span class="led"></span>${o.l}</button>`).join('')}</div>`;
}

/* ---------- state plumbing ---------- */
export function getPath(path) { const [a, b] = path.split('.'); if (!b) return S[a]; return S[a] ? S[a][b] : undefined; }
export function setPath(path, v) { const [a, b] = path.split('.'); if (!b) S[a] = v; else if (S[a]) S[a][b] = v; }
export function setKey(path, v) {
  setPath(path, v);
  const h = HOOK[path];
  if (h) h(v);
  (HOOK['*'] || (() => {}))(path, v);
  saveFormSoon();
}
export function setSeg(key, val, silent = false) {
  $$(`.seg[data-key="${key}"]`).forEach(s => {
    const bs = [...s.querySelectorAll('button')];
    const i = bs.findIndex(b => b.dataset.v === val);
    if (i < 0) return;
    bs.forEach((b, j) => { b.classList.toggle('on', j === i); b.setAttribute('aria-checked', j === i); });
    s.style.setProperty('--i', i);
  });
  if (!silent) setKey(key, val); else setPath(key, val);
}
export function setSw(key, on, silent = false) {
  $$(`.sw[data-key="${key}"]`).forEach(s => s.setAttribute('aria-checked', !!on));
  if (!silent) setKey(key, on); else setPath(key, on);
}
export function syncRange(r) {
  const p = (r.value - r.min) / (r.max - r.min) * 100;
  r.style.setProperty('--p', p + '%');
  $$(`[data-out="${r.dataset.key}"]`).forEach(o => (o.textContent = fmtVal(r.value, r.dataset.fmt)));
}

export function closeMenus(except) { $$('.sel.open').forEach(s => s !== except && s.classList.remove('open')); }

/* ---------- delegated events for all controls ---------- */
export function wireControls() {
  document.addEventListener('click', e => {
    const T = e.target;
    if (!T.closest('.sel')) closeMenus();
    let el;
    if ((el = T.closest('[aria-disabled="true"][data-dis]'))) { e.stopPropagation(); e.preventDefault(); toast(el.dataset.dis, true); return; }
    if ((el = T.closest('.seg button'))) {
      const s = el.parentElement;
      if (s.classList.contains('dis')) return;
      const bs = [...s.querySelectorAll('button')];
      const i = bs.indexOf(el);
      bs.forEach(b => { b.classList.toggle('on', b === el); b.setAttribute('aria-checked', b === el); });
      s.style.setProperty('--i', i);
      if (s.dataset.key) setKey(s.dataset.key, el.dataset.v);
      return;
    }
    if ((el = T.closest('.sw'))) {
      const on = el.getAttribute('aria-checked') !== 'true';
      el.setAttribute('aria-checked', on);
      if (el.dataset.key) setKey(el.dataset.key, on);
      return;
    }
    if ((el = T.closest('.sel-btn'))) { const s = el.parentElement; const o = s.classList.contains('open'); closeMenus(s); s.classList.toggle('open', !o); return; }
    if ((el = T.closest('.sel-opt'))) {
      const s = el.closest('.sel');
      if (!s) return;
      s.querySelectorAll('.sel-opt').forEach(o => o.classList.toggle('on', o === el));
      s.querySelector('.sel-v').textContent = el.querySelector('.ot').textContent;
      s.classList.remove('open');
      if (s.dataset.key) setKey(s.dataset.key, el.dataset.v);
      return;
    }
    if ((el = T.closest('.ar button'))) {
      const g = el.parentElement;
      g.querySelectorAll('button').forEach(b => { b.classList.toggle('on', b === el); b.setAttribute('aria-pressed', b === el); });
      setKey(g.dataset.ar, el.dataset.v);
      return;
    }
    if ((el = T.closest('[data-single] .chip'))) {
      const g = el.parentElement;
      g.querySelectorAll('.chip').forEach(c => { c.classList.toggle('on', c === el); c.setAttribute('aria-pressed', c === el); });
      setKey(g.dataset.single, el.dataset.v);
      return;
    }
    if ((el = T.closest('[data-rand]'))) {
      const i = $(`[data-bind="${el.dataset.rand}"]`);
      const v = rseed();
      if (i) i.value = v;
      setKey(el.dataset.rand, v);
    }
  }, true);
  document.addEventListener('input', e => {
    const r = e.target;
    if (r.matches('.rng')) { syncRange(r); if (r.dataset.key) setKey(r.dataset.key, +r.value); }
    else if (r.matches('[data-bind]')) setKey(r.dataset.bind, r.value);
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') closeMenus();
  });
}
