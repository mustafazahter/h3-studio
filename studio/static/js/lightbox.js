// Lightbox viewer: large image / video / audio with prev-next (keys + swipe), info strip and card actions.
import { $, S, R, esc, assetUrl, jobMedia, fmtDur, fmtAgo, TASK_TR, download, toast } from './core.js';
import { ic } from './icons.js';
import { metaOf, addRef, waveSVG } from './library.js';

const LB = { list: [], i: 0, open: false, prevFocus: null };

function norm(it) {
  if (it.type === 'asset') {
    const a = it.a;
    const acts = [['dl', 'download', 'İndir'], ['ref', 'plus', 'Referans olarak ekle']];
    if (a.kind === 'image') acts.push(['tovidA', 'toVideo', 'Videoya çevir']);
    if (a.kind === 'video') acts.push(['extA', 'extend', 'Uzat']);
    return { kind: a.kind, url: assetUrl(a), name: a.name, meta: [metaOf(a), a.created ? fmtAgo(a.created) : ''].filter(Boolean).join(' · '), prompt: '', acts, it };
  }
  if (it.type === 'job') {
    const j = it.j, m = jobMedia(j) || {};
    const acts = [['dl', 'download', 'İndir'], ['lib', 'libAdd', 'Kütüphaneye ekle'], ['reuse', 'reuse', 'Promptu yeniden kullan']];
    if (m.kind === 'image') acts.push(['tovid', 'toVideo', 'Videoya çevir']);
    if (m.kind === 'video') acts.push(['ext', 'extend', 'Uzat']);
    const meta = [TASK_TR[j.task] || j.task, j.width ? `${j.width}×${j.height}` : j.resolution, j.seconds && m.kind === 'video' ? fmtDur(+j.seconds) : '', j.seed != null ? `seed ${j.seed}` : '', fmtAgo(j.created)].filter(Boolean).join(' · ');
    return { kind: m.kind, url: m.url, name: m.name || j.id, meta, prompt: j.prompt || '', acts, it };
  }
  return { kind: it.kind, url: it.url, name: it.name || '', meta: it.meta || '', prompt: it.prompt || '', acts: [['dl', 'download', 'İndir']], it };
}

function render() {
  const el = $('#lightbox');
  const n = norm(LB.list[LB.i]);
  const stage = el.querySelector('.lb-stage');
  stage.querySelectorAll('video,audio').forEach(v => { try { v.pause(); } catch (_) { /* ignore */ } });
  stage.innerHTML = n.kind === 'video' ? `<video src="${esc(n.url)}" controls autoplay playsinline preload="auto"></video>`
    : n.kind === 'audio' ? `<div class="lb-audio"><div class="art art-wave">${waveSVG(7, 64)}</div><audio src="${esc(n.url)}" controls autoplay></audio></div>`
    : `<img src="${esc(n.url)}" alt="${esc(n.name)}">`;
  el.querySelector('.lb-count').textContent = LB.list.length > 1 ? `${LB.i + 1} / ${LB.list.length}` : '';
  el.querySelector('.lb-name').textContent = n.name;
  el.querySelector('.lb-meta').textContent = n.meta;
  const p = el.querySelector('.lb-prompt');
  p.textContent = n.prompt.length > 320 ? n.prompt.slice(0, 320) + '…' : n.prompt;
  p.hidden = !n.prompt;
  el.querySelector('.lb-acts').innerHTML = n.acts.map(([k, icn, l]) => `<button type="button" class="btn ${k === 'dl' ? 'btn-ink' : 'btn-soft'}" data-lbact="${k}">${ic(icn, 15)}${l}</button>`).join('');
  el.classList.toggle('single', LB.list.length < 2);
  // preload neighbours (images only)
  for (const d of [-1, 1]) {
    const x = LB.list[(LB.i + d + LB.list.length) % LB.list.length];
    if (x) { const nn = norm(x); if (nn.kind === 'image') { const im = new Image(); im.src = nn.url; } }
  }
}
export function openLightbox(list, i = 0) {
  if (!list || !list.length) return;
  LB.list = list; LB.i = Math.max(0, Math.min(i, list.length - 1));
  const el = $('#lightbox');
  if (!LB.open) LB.prevFocus = document.activeElement;
  LB.open = true;
  el.classList.add('open');
  el.setAttribute('aria-hidden', 'false');
  document.body.classList.add('lb-on');
  render();
  setTimeout(() => el.querySelector('.lb-x').focus(), 20);
}
export function closeLightbox() {
  if (!LB.open) return;
  const el = $('#lightbox');
  el.querySelectorAll('video,audio').forEach(v => { try { v.pause(); } catch (_) { /* ignore */ } });
  el.classList.remove('open');
  el.setAttribute('aria-hidden', 'true');
  document.body.classList.remove('lb-on');
  LB.open = false;
  setTimeout(() => { if (!LB.open) el.querySelector('.lb-stage').innerHTML = ''; }, 300);
  if (LB.prevFocus && LB.prevFocus.focus) LB.prevFocus.focus();
}
function step(d) {
  if (LB.list.length < 2) return;
  LB.i = (LB.i + d + LB.list.length) % LB.list.length;
  render();
}
export const lightboxState = () => ({ open: LB.open, i: LB.i, n: LB.list.length });

async function act(k) {
  const n = norm(LB.list[LB.i]);
  const it = n.it;
  if (k === 'dl') { download(n.url, n.name); toast('İndiriliyor'); return; }
  if (it.type === 'job') {
    if (['tovid', 'ext'].includes(k)) closeLightbox();
    return R.jobAct(k, it.j);
  }
  if (it.type === 'asset') {
    if (k === 'ref') return addRef(it.a.id);
    if (k === 'tovidA') { closeLightbox(); return R.useAsFirstFrame(it.a.id); }
    if (k === 'extA') { closeLightbox(); return R.useForExtend(it.a.id); }
  }
}

export function initLightbox() {
  R.lightbox = openLightbox;
  R.lightboxClose = closeLightbox;
  const el = $('#lightbox');
  el.addEventListener('click', e => {
    let b;
    if (e.target.closest('[data-lbclose]') || e.target === el || e.target.classList.contains('lb-stage')) return closeLightbox();
    if ((b = e.target.closest('[data-lbnav]'))) return step(+b.dataset.lbnav);
    if ((b = e.target.closest('[data-lbact]'))) return act(b.dataset.lbact);
  });
  document.addEventListener('keydown', e => {
    if (!LB.open) return;
    if (e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); closeLightbox(); }
    else if (e.key === 'ArrowRight') { e.preventDefault(); e.stopImmediatePropagation(); step(1); }
    else if (e.key === 'ArrowLeft') { e.preventDefault(); e.stopImmediatePropagation(); step(-1); }
    else if (e.key === 'Tab') {
      // keep focus inside the viewer
      const f = [...el.querySelectorAll('button,video,audio,[tabindex]')].filter(x => x.offsetParent !== null);
      if (!f.length) return;
      const first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  }, true);
  let sx = null, sy = null;
  el.addEventListener('touchstart', e => { const t = e.touches[0]; sx = t.clientX; sy = t.clientY; }, { passive: true });
  el.addEventListener('touchend', e => {
    if (sx == null) return;
    const t = e.changedTouches[0];
    const dx = t.clientX - sx, dy = t.clientY - sy;
    if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy) * 1.4) step(dx < 0 ? 1 : -1);
    else if (dy > 90 && Math.abs(dy) > Math.abs(dx) * 1.4) closeLightbox();
    sx = sy = null;
  });
}
