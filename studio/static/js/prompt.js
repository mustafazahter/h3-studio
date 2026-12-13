// Prompt editor: @mention highlighting + mention menu, and the "improve" (rewrite) preview box.
import { $, $$, S, R, esc, api, toast, trLower, assetById, MENTION_RE, MENTION_KIND, KIND_LABEL, feat, featHint, saveFormSoon, fmtEta } from './core.js';
import { ic } from './icons.js';
import { sw } from './controls.js';
import { labelsFor, artFor } from './library.js';

const PH = {
  gorsel: 'Görseli anlat… @Görsel1 ile referans ver',
  video: 'Sahneyi, kamerayı ve sesi anlat… @Görsel1, @Video1, @Ses1 ile referans ver',
};

export function composer(tab, btn, btnIc) {
  const key = tab === 'gorsel' ? 'g' : 'v';
  return `<div class="impbox" data-imp="${tab}">
    <button type="button" class="imp-h" data-imptoggle="${tab}">${ic('sparkle', 14)}<span>İyileştirilmiş prompt</span><span class="imp-meta mono" data-impmeta="${tab}"></span><span class="stale">${ic('refresh', 11)}değişti, yeniden iyileştirilecek</span><span class="prev" data-impprev="${tab}">Henüz yok — “İyileştir (önizleme)” ile oluştur</span>${ic('chev', 14, 'chev')}</button>
    <div class="imp-b"><textarea spellcheck="false" data-impta="${tab}" aria-label="İyileştirilmiş prompt" placeholder="İyileştirilmiş prompt burada görünür; dilediğin gibi düzenleyebilirsin."></textarea></div>
  </div>
  <div class="cmp cmp-pe">
    <div class="pe"><div class="pe-hl" aria-hidden="true"></div><textarea class="pe-ta" data-pe="${tab}" spellcheck="false" placeholder="${PH[tab]}" aria-label="Prompt"></textarea></div>
    <div class="cmp-bar">
      <div class="imp-sw">${sw(key + '.imp', S[key].imp, '', 'Prompt iyileştirme')}<span>${ic('sparkle', 14)}Prompt iyileştirme</span></div>
      <button type="button" class="btn-imp" data-improve="${tab}">${ic('sparkle', 13)}<span class="l">İyileştir (önizleme)</span><i class="prog"></i></button>
      <span class="at-hint"><b>@</b> ile referans</span>
      <span class="spacer"></span>
      <span class="cc mono" data-cc="${tab}"></span>
      <button type="button" class="btn-go" data-go="${tab}">${ic(btnIc, 16)}<span class="bl">${btn}</span><span class="kbd">⌘↵</span></button>
    </div>
    <div class="cmp-warn" data-impwarn="${tab}"></div>
  </div>`;
}

/* ---------- highlighting ---------- */
function hlHTML(tab, t) {
  const valid = new Set(labelsFor(tab).map(l => trLower(l.label)));
  return esc(t).replace(/@(Görsel|Gorsel|Image|Picture|Video|Ses|Audio)\s?(\d+)/gi, (m, k, n) => {
    const kind = MENTION_KIND[trLower(k)];
    return `<mark class="${valid.has(trLower(KIND_LABEL[kind] + n)) ? '' : 'bad'}">${m}</mark>`;
  }) + (t.endsWith('\n') ? ' ' : '');
}
export function syncPrompt(tab) {
  const ta = $(`[data-pe="${tab}"]`);
  if (!ta) return;
  if (ta.value !== S.prompts[tab]) ta.value = S.prompts[tab] || '';
  const h = ta.previousElementSibling;
  h.innerHTML = hlHTML(tab, ta.value);
  h.scrollTop = ta.scrollTop;
  const cc = $(`[data-cc="${tab}"]`);
  if (cc) cc.textContent = `${ta.value.length} / 4000`;
  markStale(tab);
}
R.promptSync = syncPrompt;

/* ---------- improve (rewrite) ---------- */
export const sigOf = tab => JSON.stringify(R.reqBody ? R.reqBody(tab, true) : S.prompts[tab]);
export function markStale(tab) {
  const box = $(`[data-imp="${tab}"]`);
  if (!box) return;
  const st = S.imp[tab];
  box.classList.toggle('stale', !!st.text && st.sig !== sigOf(tab));
  box.classList.toggle('has', !!st.text);  // the bar shows only once there is an improved prompt
}
function rewriterOk() {
  const p = (S.cfg && S.cfg.rewriter && S.cfg.rewriter.provider) || 'local';
  if (p === 'local' && !feat('rewriter_local').ok) return featHint('rewriter_local');
  return '';
}
export function refreshImproveState() {
  for (const tab of ['gorsel', 'video']) {
    const w = rewriterOk();
    const b = $(`[data-improve="${tab}"]`);
    if (b) { if (w) { b.setAttribute('aria-disabled', 'true'); b.dataset.dis = w; } else { b.removeAttribute('aria-disabled'); delete b.dataset.dis; } }
    const warn = $(`[data-impwarn="${tab}"]`);
    if (warn) warn.innerHTML = w ? `${ic('warn', 13)}<span>${esc(w)}</span>` : '';
    const prov = (S.cfg && S.cfg.rewriter && S.cfg.rewriter.provider) || 'local';
    const m = $(`[data-impmeta="${tab}"]`);
    if (m && !S.imp[tab].text) m.textContent = { local: 'yerel 9B', gemini: 'Gemini', openai: 'OpenAI uyumlu' }[prov] || '';
  }
}

export async function improve(tab) {
  const b = $(`[data-improve="${tab}"]`);
  if (b.classList.contains('busy')) return null;
  const w = rewriterOk();
  if (w) { toast(w, true); return null; }
  const body = R.validate(tab);
  if (!body) return null;
  const sig = sigOf(tab);
  b.classList.add('busy');
  const expect = Math.max(6, (S.conf && S.conf.rewrite_seconds) || 20);
  const t0 = Date.now();
  const lab = b.querySelector('.l');
  const prog = b.querySelector('.prog');
  const tick = () => {
    const el = (Date.now() - t0) / 1000;
    prog.style.transform = `scaleX(${Math.min(0.95, 1 - Math.exp(-el / expect * 1.6))})`;
    lab.textContent = `İyileştiriliyor… ${fmtEta(Math.max(0, expect - el))}`;
  };
  tick();
  const timer = setInterval(tick, 400);
  try {
    const r = await api('api/rewrite', body);
    const box = $(`[data-imp="${tab}"]`);
    const ta = box.querySelector('textarea');
    S.imp[tab] = { text: r.prompt || '', sig, open: true };
    ta.value = S.imp[tab].text;
    box.classList.add('open');
    $(`[data-impprev="${tab}"]`).textContent = (r.prompt || '').split('\n')[0];
    const prov = { local: 'yerel 9B', gemini: 'Gemini', openai: 'OpenAI uyumlu' }[r.provider] || r.provider || '';
    $(`[data-impmeta="${tab}"]`).textContent = [r.task, prov, r.seconds_used != null ? `${String(r.seconds_used).replace('.', ',')} sn` : ''].filter(Boolean).join(' · ');
    if (S.conf && r.seconds_used) S.conf.rewrite_seconds = r.seconds_used;
    markStale(tab);
    toast('Prompt iyileştirildi' + (prov ? ` · ${prov}` : ''));
    return S.imp[tab].text;
  } catch (e) {
    toast(e.message, true);
    throw e;
  } finally {
    clearInterval(timer);
    b.classList.remove('busy');
    prog.style.transform = '';
    lab.textContent = 'İyileştir (önizleme)';
  }
}
// The final prompt to send when improvement is on: the preview if it is fresh, otherwise a new rewrite.
export async function finalPrompt(tab) {
  const st = S.imp[tab];
  if (st.text && st.sig === sigOf(tab) && st.text.trim()) return st.text;
  return improve(tab);
}

/* ---------- mention menu ---------- */
const menu = { open: false, tab: null, items: [], index: 0, start: 0 };
function caretCoords(ta) {
  const div = document.createElement('div');
  const cs = getComputedStyle(ta);
  for (const p of ['fontFamily', 'fontSize', 'fontWeight', 'lineHeight', 'letterSpacing', 'paddingTop', 'paddingLeft', 'paddingRight', 'paddingBottom', 'borderTopWidth', 'borderLeftWidth', 'whiteSpace', 'wordWrap', 'overflowWrap', 'boxSizing'])
    div.style[p] = cs[p];
  Object.assign(div.style, { position: 'absolute', visibility: 'hidden', whiteSpace: 'pre-wrap', width: ta.clientWidth + 'px', top: '0', left: '-9999px' });
  div.textContent = ta.value.slice(0, ta.selectionStart);
  const span = document.createElement('span');
  span.textContent = '​';
  div.append(span);
  document.body.append(div);
  const top = span.offsetTop - ta.scrollTop, left = span.offsetLeft;
  const lh = parseFloat(cs.lineHeight) || 20;
  div.remove();
  return { top: top + lh, left };
}
function closeMenu() { const m = $('#mentionMenu'); m.classList.remove('open'); menu.open = false; menu.index = 0; }
function renderMenu() {
  const m = $('#mentionMenu');
  m.innerHTML = menu.items.length
    ? menu.items.map((t, i) => { const a = assetById(t.id) || {}; return `<button type="button" class="mi ${i === menu.index ? 'on' : ''}" data-mi="${i}"><span class="mi-th">${artFor(a)}</span><span class="mi-tx"><b>@${esc(t.label)}</b><small>${esc(a.name || '')}</small></span></button>`; }).join('')
    : `<div class="mi-empty">${labelsFor(menu.tab).length ? 'Eşleşen referans yok' : 'Önce kütüphaneden “+ Referans” ile öğe ekle'}</div>`;
}
function updateMenu(ta) {
  const tab = ta.dataset.pe;
  const upto = ta.value.slice(0, ta.selectionStart);
  const mm = upto.match(/@([^\s@]{0,14})$/);
  if (!mm) return closeMenu();
  const q = trLower(mm[1]);
  menu.tab = tab;
  menu.items = labelsFor(tab).filter(t => !q || trLower(t.label).includes(q) || trLower((assetById(t.id) || {}).name || '').includes(q));
  menu.start = ta.selectionStart - mm[0].length;
  menu.index = Math.min(menu.index, Math.max(0, menu.items.length - 1));
  renderMenu();
  const m = $('#mentionMenu');
  const r = ta.getBoundingClientRect();
  const pos = caretCoords(ta);
  const left = Math.min(r.left + pos.left, window.innerWidth - 270);
  let top = r.top + pos.top + 4;
  m.classList.add('open');
  const mh = m.offsetHeight;
  if (top + mh > window.innerHeight - 8) top = r.top + pos.top - mh - 26;
  Object.assign(m.style, { top: Math.max(8, top) + 'px', left: Math.max(8, left) + 'px' });
  menu.open = true;
}
function insertMention(ta, label) {
  const from = menu.start;
  const text = `@${label} `;
  ta.value = ta.value.slice(0, from) + text + ta.value.slice(ta.selectionStart);
  ta.selectionStart = ta.selectionEnd = from + text.length;
  ta.focus();
  closeMenu();
  S.prompts[ta.dataset.pe] = ta.value;
  syncPrompt(ta.dataset.pe);
  saveFormSoon();
}

export function initPrompt() {
  $$('.pe-ta').forEach(ta => {
    const tab = ta.dataset.pe;
    ta.value = S.prompts[tab] || '';
    ta.addEventListener('input', () => {
      S.prompts[tab] = ta.value; syncPrompt(tab); updateMenu(ta); saveFormSoon(); R.refresh && R.refresh();
      ta.closest('.pane')?.classList.toggle('drafting', !!ta.value.trim());  // writing: the latest-result card steps aside
    });
    ta.addEventListener('scroll', () => { ta.previousElementSibling.scrollTop = ta.scrollTop; });
    ta.addEventListener('click', () => updateMenu(ta));
    ta.addEventListener('blur', () => setTimeout(closeMenu, 160));
    ta.addEventListener('keydown', e => {
      if (!menu.open) return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (!menu.items.length) return;
        menu.index = (menu.index + (e.key === 'ArrowDown' ? 1 : -1) + menu.items.length) % menu.items.length;
        renderMenu();
      } else if ((e.key === 'Enter' || e.key === 'Tab') && menu.items.length && !(e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        insertMention(ta, menu.items[menu.index].label);
      } else if (e.key === 'Escape') { e.stopPropagation(); closeMenu(); }
    });
    syncPrompt(tab);
  });
  $$('[data-impta]').forEach(ta => {
    const tab = ta.dataset.impta;
    ta.value = S.imp[tab].text || '';
    ta.closest('.impbox').classList.toggle('has', !!ta.value);
    ta.addEventListener('input', () => { S.imp[tab].text = ta.value; });
  });
  $('#mentionMenu').addEventListener('mousedown', e => {
    const b = e.target.closest('[data-mi]');
    if (!b) return;
    e.preventDefault();
    const ta = $(`[data-pe="${menu.tab}"]`);
    insertMention(ta, menu.items[+b.dataset.mi].label);
  });
  document.addEventListener('click', e => {
    let el;
    if ((el = e.target.closest('[data-imptoggle]'))) { const box = el.closest('.impbox'); box.classList.toggle('open'); const t = el.dataset.imptoggle; if (S.imp[t]) S.imp[t].open = box.classList.contains('open'); return; }
    if ((el = e.target.closest('[data-improve]'))) { improve(el.dataset.improve).catch(() => {}); }
  });
  refreshImproveState();
}
