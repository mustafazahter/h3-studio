// Görsel, Video and Giydirme tabs: canvas, inspectors, request bodies, validation and submit.
import { $, $$, S, R, esc, api, toast, assetById, trLower, fmtEta, fmtDur, feat, featHint, jobMedia, TASK_TR, MENTION_RE, MENTION_KIND, KIND_LABEL, saveFormSoon, download, fmtAgo } from './core.js';
import { ic } from './icons.js';
import { seg, sw, rng, sel, grp, out, ticks, swrow, arGrid, seedField, chipsSingle, hint, HOOK, setSeg, setKey, syncRange } from './controls.js';
import { artFor, labelsFor, gLimit, tLimit, tItems, SLOTS, place, clearCode, pickAsset, relabel, renderLib } from './library.js';
import { composer, syncPrompt, finalPrompt, markStale, refreshImproveState } from './prompt.js';

export const SIZES = ['1K', '1.3K', '1.6K', '2K', '2.7K'];
const LONG = { '1K': 1024, '1.3K': 1344, '1.6K': 1664, '2K': 2048, '2.7K': 2720 };
const MOT = [{ v: 'off', l: 'Kapalı', s: 'dram' }, { v: 'low', l: 'Düşük' }, { v: 'mid', l: 'Orta' }, { v: 'high', l: 'Yüksek' }];
const RES = ['480P', '720P', '1080P'];
const KEEP = [['face', 'Yüz'], ['hair', 'Saç'], ['pose', 'Poz'], ['background', 'Arka plan'], ['light', 'Işık']];
const MOVES = [{ v: 'runway', l: 'Podyum yürüyüşü' }, { v: 'turn', l: '360° dönüş' }, { v: 'pose', l: 'Poz değişimi' }, { v: 'fabric', l: 'Kumaş hareketi' }, { v: 'free', l: 'Serbest' }];
const CAMS = [{ v: 'static', l: 'Sabit' }, { v: 'push', l: 'Yakınlaş' }, { v: 'orbit', l: 'Çevrele' }];
const PROFILE_FEAT = { quality: 'video_quality', max: 'video_max', fast: 'video_fast' };
const PROFILE_HINT = {
  quality: 'Resmî ref2va + Pika Flex · 6 adım · temiz ses (önerilen)',
  max: 'Hızlandırıcısız 20 adım · en iyi ses referansı · yavaş',
  fast: 'Birleşik model + hızlandırıcı LoRA’lar · ses daha zayıf olabilir',
};
export const imageSizes = () => (S.conf && Array.isArray(S.conf.image_sizes) && S.conf.image_sizes.length ? S.conf.image_sizes : SIZES);

/* ---------- small helpers ---------- */
function setSum(k, v) { $$(`[data-sum="${k}"]`).forEach(e => (e.textContent = v)); }
function px(ar, size) {
  const L = LONG[size] || 2048;
  if (ar === 'auto') return `${L} px · oto`;
  const [x, y] = ar.split(':').map(Number);
  const r = x / y;
  const [w, h] = r >= 1 ? [L, Math.round(L / r / 32) * 32] : [Math.round(L * r / 32) * 32, L];
  return `${w} × ${h}`;
}
// Seconds per image on a Colab L4 (measured at 1.3K: ~32 s per image, ~100 s per try-on).
const IMG_T = { '1K': 22, '1.3K': 32, '1.6K': 45, '2K': 65, '2.7K': 110 };
// Video: same model as the server's estimate (jobs.py): (pre + post) * work + steps * step * work^1.25, work relative to
// 1344x768x124 frames. Defaults are L4 measurements; the server sends its learned pace in config.eta.
const ETA_DEF = { pre: 35, post: 25, step: { quality: 42.8, max: 43.9, fast_low: 12.6, fast_high: 33.2 } };
const REF_WORK = 1344 * 768 * 124;
const r32 = x => Math.max(32, Math.round(x / 32) * 32);
function vEta(res, dur, profile, ar = '16:9', aq = 'standard', fastMode = true) {
  const e = (S.conf && S.conf.eta) || {}, step = { ...ETA_DEF.step, ...(e.step || {}) };
  const short = parseInt(res, 10) || 720;
  const [a, b] = ar && ar !== 'auto' && ar.includes(':') ? ar.split(':').map(Number) : [16, 9];
  const lin = Math.max(0.05, r32(short * Math.max(a, b) / Math.min(a, b)) * r32(short) * (dur * 24 + 1) / REF_WORK);
  const high = aq === 'high';
  let sample;
  if (profile === 'fast') {
    const n = Math.round((fastMode ? 8 : 12) * (high ? 1.5 : 1)), low = Math.floor(n / 2);
    sample = low * step.fast_low + (n - low) * step.fast_high;
  } else sample = (profile === 'max' ? (high ? 30 : 20) : 6) * step[profile];
  return ((e.pre ?? ETA_DEF.pre) + (e.post ?? ETA_DEF.post)) * lin + sample * lin ** 1.25;
}
export function vTask() {
  if (S.v.mode === 'ref') return 'Ref2VA';
  if (S.v.mode === 'text') return 'T2VA';
  const f = S.v.fl !== 'last' && S.v.first, l = S.v.fl !== 'first' && S.v.last;
  return f && l ? 'FL2VA' : l && !f ? 'L2VA' : 'I2VA';
}
function profileOpts(path) {  // small line = estimated time for the current resolution / length (refresh() keeps it current)
  return [{ v: 'quality', l: 'Kalite' }, { v: 'max', l: 'Maksimum' }, { v: 'fast', l: 'Hızlı' }]
    .map(o => ({ ...o, s: `<span data-sum="${path}.peta.${o.v}"></span>`, dis: feat(PROFILE_FEAT[o.v]).ok ? '' : featHint(PROFILE_FEAT[o.v]) }));
}
function goBtnState() {
  const set = (tab, msg) => $$(`[data-go="${tab}"]`).forEach(b => { if (msg) { b.setAttribute('aria-disabled', 'true'); b.dataset.dis = msg; } else { b.removeAttribute('aria-disabled'); delete b.dataset.dis; } });
  set('gorsel', feat(S.g.engine).ok ? '' : featHint(S.g.engine));
  set('video', feat(PROFILE_FEAT[S.v.profile]).ok ? '' : featHint(PROFILE_FEAT[S.v.profile]));
  const tEng = feat(S.t.engine).ok ? '' : featHint(S.t.engine);
  set('giydirme', tEng || (S.t.out === 'video' && !feat(PROFILE_FEAT[S.t.profile]).ok ? featHint(PROFILE_FEAT[S.t.profile]) : ''));
}

/* ---------- inspectors ---------- */
function ipane(tab, body, footer) { const el = $(`[data-ip="${tab}"]`); if (el) el.innerHTML = `<div class="ib">${body}</div>${footer || ''}`; }
function foot(rows, extra = '') { return `<div class="if">${extra}${rows.map(([l, k, c]) => `<div class="sumrow"><span>${l}</span><b class="${c || ''}" data-sum="${k}"></b></div>`).join('')}</div>`; }

export function buildInspectors() {
  const sizes = imageSizes();
  const engOpts = [{ v: 'h3image', l: 'H3-Image', s: 'en iyi' }, { v: 'ph3', l: 'P-H3', s: 'hızlı' }].map(o => ({ ...o, dis: feat(o.v).ok ? '' : featHint(o.v) }));
  ipane('gorsel',
    grp('Motor', seg('g.engine', engOpts, S.g.engine, 'tall'), { attr: 'data-sec="g-engine"', hint: S.g.engine === 'ph3' ? 'P-H3: 8 adım · en fazla 8 görsel · 1. görsel düzenlenir' : 'H3-Image: 6 adım · en fazla 16 referans · L4’te ~4 MP üst sınır' }) +
    grp('En-boy oranı', arGrid('g.ar', S.g.ar)) +
    grp('Görsel boyutu', seg('g.size', sizes, S.g.size, 'mono-l'), { sub: 'uzun kenar', right: '<span class="val" data-sum="g.px"></span>', hint: 'P-H3 2K ve üstünde en iyisi' }) +
    grp('Seed', seedField('g.seed'), { hint: 'Boş bırakırsan her üretimde rastgele seçilir.' }),
    foot([['Görev', 'g.task', 'tag'], ['Motor', 'g.eng'], ['Çıktı', 'g.out'], ['Tahmini süre', 'g.eta']]));

  const skills = [{ v: '', l: 'Kullanma' }, ...(S.skills || []).map(s => ({ v: s.id, l: s.title || s.id }))];
  const apostDis = feat('audio_post').ok ? '' : featHint('audio_post');
  ipane('video',
    grp('Profil', seg('v.profile', profileOpts('v'), S.v.profile, 'tall'), { attr: 'data-sec="v-profile"', hint: `<span data-sum="v.profhint">${PROFILE_HINT[S.v.profile]}</span>` }) +
    `<div class="grp" data-row-wrap="v.fast" ${S.v.profile === 'fast' ? '' : 'hidden'}>${swrow('v.fast', 'Hızlı mod', '', S.v.fast, { subKey: 'v.steps' })}</div>` +
    grp('En-boy oranı', arGrid('v.ar', S.v.ar)) +
    grp('Çözünürlük', seg('v.res', RES, S.v.res, 'mono-l')) +
    grp('Süre', rng('v.dur', 3, 15, 1, S.v.dur, 'sn') + ticks(['3', '6', '9', '12', '15']), { right: out('v.dur', `${S.v.dur} sn`), hint: 'Uzatmada ilk 0,9 sn ek yeri olarak kesilir.' }) +
    grp('Hareket yoğunluğu', seg('v.motion', MOT, S.v.motion, 'tall')) +
    grp('Yönetmen becerisi', sel('v.skill', skills, S.v.skill, 'Kullanma')) +
    grp('Seed', seedField('v.seed')) +
    `<div class="sect">Ses <span class="newtag">yeni</span></div>` +
    grp('Ses kalitesi', seg('v.aq', [{ v: 'standard', l: 'Standart' }, { v: 'high', l: 'Yüksek' }], S.v.aq), { hint: S.v.profile === 'quality' ? 'Kalite profilinde etkisiz (Pika 6 adım sabit) · Maksimum: 30 adım · Hızlı: 12 adım' : 'Yüksek: +%50 adım (Maksimum 30 · Hızlı 12)' }) +
    grp('', swrow('v.apost', 'Ses iyileştirme', 'gürültü azaltma + süper çözünürlük', S.v.apost && !apostDis, { dis: apostDis }), { warn: apostDis }),
    foot([['Görev', 'v.task', 'tag steel'], ['Profil', 'v.prof'], ['Çıktı', 'v.out'], ['Tahmini süre', 'v.eta']]));

  const keep = KEEP.map(([k, l]) => `<button type="button" class="chip ${S.t.keep[k] ? 'on' : ''}" aria-pressed="${!!S.t.keep[k]}" data-keep="${k}"><span class="ck">${ic('check', 10)}</span><span class="led"></span>${l}</button>`).join('');
  const tEng = [{ v: 'h3image', l: 'H3-Image', s: 'çoklu ref' }, { v: 'ph3', l: 'P-H3', s: 'hızlı' }, { v: 'fashn', l: 'FASHN', s: 'üst/alt/elbise' }].map(o => ({ ...o, dis: feat(o.v).ok ? '' : featHint(o.v) }));
  ipane('giydirme',
    grp('Korunacaklar', `<div class="chips">${keep}</div>`, { hint: 'Seçilenler modelden birebir alınır.' }) +
    grp('Uyum', seg('t.fit', [{ v: 'slim', l: 'Dar' }, { v: 'regular', l: 'Normal' }, { v: 'loose', l: 'Bol' }], S.t.fit)) +
    grp('', swrow('t.extract', 'Kıyafeti fotoğraftan ayıkla', 'Giyilmiş fotoğraftaki ürünü önce beyaz fona ayırır', S.t.extract)) +
    grp('Motor', seg('t.engine', tEng, S.t.engine, 'tall'), { attr: 'data-sec="t-engine"' }) +
    grp('Görsel boyutu', seg('t.size', sizes, S.t.size, 'mono-l'), { hint: 'Takı referansları 2048 px ile beslenir.' }) +
    grp('Seed', seedField('t.seed')) +
    `<div class="vid-only"><div class="sect">Video</div>` +
    grp('Süre', rng('t.dur', 3, 15, 1, S.t.dur, 'sn') + ticks(['3', '6', '9', '12', '15']), { right: out('t.dur', `${S.t.dur} sn`) }) +
    grp('Hareket', chipsSingle('t.move', MOVES, S.t.move)) +
    grp('Kamera', seg('t.cam', CAMS, S.t.cam)) +
    grp('Çözünürlük', seg('t.res', RES, S.t.res, 'mono-l')) +
    grp('Profil', seg('t.profile', profileOpts('t'), S.t.profile, 'tall')) +
    grp('Ses kalitesi', seg('t.aq', [{ v: 'standard', l: 'Standart' }, { v: 'high', l: 'Yüksek' }], S.t.aq)) +
    `</div>`,
    foot([['Görev', 't.task', 'tag ink'], ['Çıktı', 't.out'], ['Tahmini süre', 't.eta']],
      `<div class="method">${ic('info', 14)}<div><b>Yöntem</b> · <span data-sum="t.method"></span></div></div>`));
  R.buildFilmInspector && R.buildFilmInspector();
  ipane('projeler', '', '');
  goBtnState();
  refresh();
}

/* ---------- Görsel canvas ---------- */
// One reference tile: a filled asset (label under it) or the single "add" tile of a group.
function rcell(code, id, label, wide = false, extra = '') {
  const a = id && assetById(id);
  if (!a) return `<div class="rcell ${wide ? 'wide' : ''}"><div class="rslot add ${wide ? 'wide' : ''}" data-drop="${code}" title="Ekle — kütüphaneden sürükle ya da tıkla" aria-label="${esc(label)} ekle" role="button" tabindex="0">${ic('plus', 15)}</div></div>`;
  return `<div class="rcell ${wide ? 'wide' : ''}"><div class="rslot filled ${wide ? 'wide' : ''}" data-drop="${code}" data-lbref="${esc(a.id)}" title="${esc(a.name)}">${artFor(a)}${a.duration ? `<span class="it-dur">${fmtDur(a.duration)}</span>` : ''}<button type="button" class="rx" data-clear="${code}" aria-label="Kaldır">${ic('x', 11)}</button></div><span class="rlab">${label}</span>${extra}</div>`;
}
// filled tiles, then one add tile while there is room
function rcells(code, arr, max, label, wide, extraFn) {
  const out = arr.slice(0, max).map((id, i) => rcell(`${code}:${i}`, id, label(id, i), wide, extraFn ? extraFn(id, i) : ''));
  if (arr.length < max) out.push(rcell(`${code}:${arr.length}`, null, label(null, arr.length), wide));
  return out.join('');
}
export function imageResults() { return (R.visibleJobs ? R.visibleJobs() : S.jobs).filter(j => j.status === 'done' && (j.mode === 'image' || j.kind === 'image') && jobMedia(j)); }
export function videoResults() { return (R.visibleJobs ? R.visibleJobs() : S.jobs).filter(j => j.status === 'done' && jobMedia(j) && jobMedia(j).kind === 'video'); }
export function renderG() {
  const lim = gLimit();
  $('#gSlots').innerHTML = S.g.refs.length
    ? rcells('g', S.g.refs, lim, (id, i) => `Görsel ${i + 1}`)
    : `<div class="rslot rempty" data-drop="g:0" role="button" tabindex="0">${ic('plus', 16)}<span><b>Referans görsel ekle</b>Kütüphaneden sürükle ya da tıkla</span></div>`;
  $('#gCount').textContent = `${S.g.refs.length}/${lim}`;
  $('[data-pane="gorsel"]').classList.toggle('t2i', S.g.mode !== 'edit');
  // compact card for the latest picture (the full list is the "Sonuçlar" strip)
  const list = imageResults();
  const j = list[0];
  const box = $('#gPrev');
  box.hidden = !j;
  if (!j) { box.innerHTML = ''; return; }
  const m = jobMedia(j);
  box.innerHTML = `<div class="lo-th" data-lbjob="${esc(j.id)}" data-lblist="image" style="aspect-ratio:${j.width && j.height ? `${j.width}/${j.height}` : '3/4'}"><img src="${esc(m.url)}" alt=""></div>
    <div class="lo-tx"><div class="lo-k">Son görsel · ${TASK_TR[j.task] || j.task || 'Görsel'}</div><b title="${esc(j.prompt)}">${esc(j.prompt || '—')}</b>
      <span class="mono">${j.width ? `${j.width}×${j.height}` : ''} · ${j.engine === 'ph3' ? 'P-H3' : 'H3-Image'} · seed ${esc(j.seed ?? '—')} · ${fmtAgo(j.created)}</span></div>
    <div class="lo-acts">
      <button type="button" class="ibtn" data-jact="tovid" data-jid="${esc(j.id)}" title="Videoya çevir" aria-label="Videoya çevir">${ic('toVideo', 16)}</button>
      <button type="button" class="ibtn" data-jact="dl" data-jid="${esc(j.id)}" title="İndir" aria-label="İndir">${ic('download', 16)}</button>
      <button type="button" class="ibtn" data-lbjob="${esc(j.id)}" data-lblist="image" title="Büyüt" aria-label="Büyüt">${ic('expand', 15)}</button>
    </div>`;
}

/* ---------- Video canvas ---------- */
export function setVMode(m) {
  relabel('video', () => { S.v.mode = m; });
  $$('.vmode').forEach(b => { b.classList.toggle('on', b.dataset.vmode === m); b.setAttribute('aria-pressed', b.dataset.vmode === m); });
  $$('.vpanel').forEach(p => p.classList.toggle('on', p.dataset.vm === m));
  saveFormSoon();
  syncPrompt('video');
  refresh();
}
export function setGMode(m) { setSeg('g.mode', m); }
export function renderV() {
  const nonExt = S.v.vid.filter(id => id !== S.v.extend);
  const grp = (l, n, max, body) => `<div class="rgroup"><div class="rgroup-h">${l} <span class="mono">${n}/${max}</span></div><div class="rslots">${body}</div></div>`;
  const vidLabel = (id, i) => id && id === S.v.extend ? 'Uzatılacak' : id ? `Video ${nonExt.indexOf(id) + 1}` : 'Video';
  const xdis = feat('video_extend').ok ? '' : featHint('video_extend');
  const xt = id => id ? `<button type="button" class="xt ${S.v.extend === id ? 'on' : ''}" data-extend="${esc(id)}"${xdis ? ` aria-disabled="true" data-dis="${esc(xdis)}"` : ''}><span class="cbox">${ic('check', 10)}</span>Uzat</button>` : '';
  $('#vRefPanel').innerHTML = `<div class="rgroups">
    ${grp('Görseller', S.v.img.length, 9, rcells('vimg', S.v.img, 9, (id, i) => `Görsel ${i + 1}`, false))}
    ${grp('Videolar', S.v.vid.length, 3, rcells('vvid', S.v.vid, 3, vidLabel, true, xt))}
    ${grp('Sesler', S.v.aud.length, 3, rcells('vaud', S.v.aud, 3, (id, i) => `Ses ${i + 1}`, true))}
  </div>`;
  const offF = S.v.fl === 'last', offL = S.v.fl === 'first';
  $('#flWrap').innerHTML = [['İlk kare', S.v.first, offF], ['Son kare', S.v.last, offL]].map(([l, id, off], i) => {
    const a = id && assetById(id);
    return `<div class="fl-slot ${a ? 'filled' : ''} ${off ? 'off' : ''}" data-drop="fl:${i}" ${a ? `data-lbref="${esc(a.id)}"` : 'role="button" tabindex="0"'}><span class="fl-lab">${l}</span>${a ? artFor(a) + `<span class="fl-nm mono">${esc(a.name)}</span><button type="button" class="rx" data-clear="fl:${i}" aria-label="Kaldır">${ic('x', 11)}</button>` : `<span class="fl-empty">${ic('plus', 18)}${l}i bırak ya da seç</span>`}</div>`;
  }).join('');
  // compact card for the latest video
  const j = videoResults()[0];
  $('#vPrev').innerHTML = j ? (() => { const m = jobMedia(j); return `<div class="lo-th wide" data-lbjob="${esc(j.id)}" data-lblist="video"${j.width && j.height ? ` style="aspect-ratio:${j.width}/${j.height}"` : ''}>${m.thumb ? `<img src="${esc(m.thumb)}" alt="">` : `<video src="${esc(m.url)}#t=0.1" muted playsinline preload="metadata"></video>`}<span class="jt-play">${ic('play', 11)}</span></div>
      <div class="lo-tx"><div class="lo-k">Son video · ${TASK_TR[j.task] || j.task || ''}</div><b title="${esc(j.prompt)}">${esc(j.prompt || '—')}</b><span class="mono">${j.width ? `${j.width}×${j.height}` : j.resolution || ''}${j.seconds ? ` · ${j.seconds} sn` : ''} · seed ${esc(j.seed ?? '—')}</span></div>
      <div class="lo-acts"><button type="button" class="ibtn" data-jact="ext" data-jid="${esc(j.id)}" title="Uzat" aria-label="Uzat">${ic('extend', 15)}</button><button type="button" class="ibtn" data-jact="dl" data-jid="${esc(j.id)}" title="İndir" aria-label="İndir">${ic('download', 15)}</button><button type="button" class="ibtn" data-lbjob="${esc(j.id)}" data-lblist="video" title="Büyüt" aria-label="Büyüt">${ic('expand', 15)}</button></div>`; })() : '';
  $('#vPrev').hidden = !j;
  syncPrompt('video');
}

/* ---------- Giydirme canvas ---------- */
function slotHTML(c) {
  const list = (S.t.slots[c.k] || []).filter(x => assetById(x.id));
  if (!list.length) return `<div class="slot" data-drop="t:${c.k}" data-fill="${c.k}" role="button" tabindex="0" aria-label="${c.l}"><span class="s-ic">${ic(c.ic, 19)}</span><span class="s-tx"><span class="s-code mono">Y${String(SLOTS.indexOf(c) + 1).padStart(2, "0")}</span><span class="s-lb">${c.l}</span><span class="s-hint">${c.s || 'Sürükle ya da seç'}</span></span></div>`;
  const rows = list.map((x, i) => {
    const a = assetById(x.id), worn = x.kind === 'worn';
    return `<div class="s-it"><span class="s-th" data-lbref="${esc(a.id)}">${artFor(a)}</span><span class="s-meta"><span class="s-fn" title="${esc(a.name)}">${esc(a.name)}</span><button type="button" class="srctag ${worn ? 'worn' : ''}" data-src="${c.k}:${i}" title="Kaynak türünü değiştir">${worn ? 'giyilmiş fotoğraf' : 'ürün görseli'}</button></span><button type="button" class="sx" data-clear="t:${c.k}:${i}" aria-label="Kaldır">${ic('x', 11)}</button></div>`;
  }).join('');
  return `<div class="slot filled" data-drop="t:${c.k}"><div class="s-head"><span class="s-lb">${ic(c.ic, 12)}${c.l}</span>${list.length > 1 ? `<span class="s-n mono">${list.length}</span>` : ''}<button type="button" class="s-add" data-fill="${c.k}" title="${c.l} ekle" aria-label="${c.l} ekle">${ic('plus', 12)}</button></div><div class="s-items">${rows}</div></div>`;
}
export function renderT() {
  $('#tLeft').innerHTML = SLOTS.slice(0, 5).map(slotHTML).join('');
  $('#tRight').innerHTML = SLOTS.slice(5).map(slotHTML).join('');
  $('#tCount').textContent = `${tItems().length}/${tLimit()} ürün · ${S.t.model ? '1 model' : 'model yok'}`;
  const m = S.t.model && assetById(S.t.model);
  $('#tModelName').textContent = m ? m.name : 'Model görseli bırak ya da seç';
  $('#tModel').classList.toggle('filled', !!m);
  $('#figWrap').innerHTML = m ? `<img class="m-img" src="${esc(artSrc(m))}" alt="" data-lbref="${esc(m.id)}" draggable="false">` : figureSVG();
  $('#tModelClear').hidden = !m;
  document.body.classList.toggle('t-video', S.t.out === 'video');
  refresh();
}
const artSrc = a => (a.thumb ? `library/${encodeURIComponent(a.thumb)}` : `library/${encodeURIComponent(a.file)}`);
// Empty-model placeholder: a tailor's dress form (colours from the --df-* theme variables).
function figureSVG() {
  return `<svg class="fig form" viewBox="0 0 200 520" preserveAspectRatio="xMidYMax meet" aria-hidden="true">
  <defs>
    <linearGradient id="dfBody" x1="0" y1="0" x2="1" y2="0"><stop offset="0" style="stop-color:var(--df-edge)"/><stop offset=".34" style="stop-color:var(--df-mid)"/><stop offset=".52" style="stop-color:var(--df-hi)"/><stop offset=".78" style="stop-color:var(--df-mid)"/><stop offset="1" style="stop-color:var(--df-edge)"/></linearGradient>
    <linearGradient id="dfMetal" x1="0" y1="0" x2="1" y2="0"><stop offset="0" style="stop-color:var(--df-metal)"/><stop offset=".5" style="stop-color:var(--df-metal-hi)"/><stop offset="1" style="stop-color:var(--df-metal)"/></linearGradient>
    <radialGradient id="dfShade" cx=".5" cy=".18" r=".9"><stop offset=".55" stop-color="#000" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity=".16"/></radialGradient>
  </defs>
  <circle cx="100" cy="30" r="6" fill="url(#dfMetal)"/>
  <rect x="97.5" y="34" width="5" height="12" rx="1.5" fill="url(#dfMetal)"/>
  <ellipse cx="100" cy="48" rx="13" ry="4" fill="url(#dfMetal)"/>
  <path d="M89 50c1 9 0 18-1 24h24c-1-6-2-15-1-24z" fill="url(#dfBody)"/>
  <path d="M88 74C78 80 60 86 50 94C40 100 37 112 39 124C41 140 47 150 47 164C47 186 58 208 63 226C66 240 58 262 56 282C78 292 122 292 144 282C142 262 134 240 137 226C142 208 153 186 153 164C153 150 159 140 161 124C163 112 160 100 150 94C140 86 122 80 112 74Z" fill="url(#dfBody)"/>
  <path d="M88 74C78 80 60 86 50 94C40 100 37 112 39 124C41 140 47 150 47 164C47 186 58 208 63 226C66 240 58 262 56 282C78 292 122 292 144 282C142 262 134 240 137 226C142 208 153 186 153 164C153 150 159 140 161 124C163 112 160 100 150 94C140 86 122 80 112 74Z" fill="url(#dfShade)"/>
  <g fill="none" style="stroke:var(--df-seam)" stroke-width="1.1" stroke-linecap="round">
    <path d="M100 76C100 150 100 220 100 288"/><path d="M76 86C70 140 80 200 80 287"/><path d="M124 86C130 140 120 200 120 287"/><path d="M58 230C80 238 120 238 142 230"/>
  </g>
  <ellipse cx="100" cy="286" rx="44" ry="6" fill="url(#dfMetal)" opacity=".9"/>
  <rect x="97" y="290" width="6" height="226" rx="2" fill="url(#dfMetal)"/>
  <ellipse cx="100" cy="514" rx="16" ry="4" fill="url(#dfMetal)"/>
</svg>`;
}

/* ---------- summaries ---------- */
export function refresh() {
  const g = S.g, v = S.v, t = S.t;
  setSum('g.task', g.mode === 'edit' ? 'Düzenle' : 'T2I');
  setSum('g.eng', g.engine === 'ph3' ? 'P-H3' : 'H3-Image');
  setSum('g.px', px(g.ar, g.size));
  setSum('g.out', `${px(g.ar, g.size)}${g.ar === 'auto' ? '' : ' · ' + g.ar}`);
  setSum('g.eta', fmtEta((IMG_T[g.size] || 30) * (g.mode === 'edit' ? 1.15 : 1) * (g.engine === 'ph3' ? 1.2 : 1)));
  const vt = vTask();
  setSum('v.task', vt);
  setSum('v.prof', { quality: 'Kalite', max: 'Maksimum', fast: 'Hızlı' }[v.profile]);
  setSum('v.profhint', PROFILE_HINT[v.profile]);
  setSum('v.out', `${v.res} · ${v.ar === 'auto' ? 'oto' : v.ar} · ${v.dur} sn`);
  setSum('v.eta', fmtEta(vEta(v.res, v.dur, v.profile, v.ar, v.aq, v.fast) + (v.apost ? 10 : 0) + (v.extend && v.mode === 'ref' ? 20 : 0)));
  for (const p of ['quality', 'max', 'fast']) setSum(`v.peta.${p}`, fmtEta(vEta(v.res, v.dur, p, v.ar, v.aq, v.fast)));
  setSum('v.steps', v.fast ? '8 adım · hızlı önizleme' : '12 adım · daha iyi kalite');
  setSum('v.chip', `${vt} · ${v.res} · ${v.dur} sn${v.extend && v.mode === 'ref' ? ' · uzatma' : ''}`);
  const flTag = $('#flTag'); if (flTag) flTag.textContent = v.mode === 'frames' ? vt : 'I2VA · FL2VA';
  $$('[data-row-wrap="v.fast"]').forEach(e => (e.hidden = v.profile !== 'fast'));
  const n = tItems().length, isV = t.out === 'video';
  setSum('t.task', isV ? 'Giydirme → Ref2VA' : 'Giydirme');
  setSum('t.out', isV ? `${t.res} · Oto · ${t.dur} sn` : `${px('auto', t.size)}`);
  const tAr = '9:16';  // try-on video follows the (usually portrait) person photo
  setSum('t.eta', fmtEta((IMG_T[t.size] || 30) * 3.2 + (t.extract ? tItems().filter(s => s.kind === 'worn').length * 20 : 0) + (isV ? vEta(t.res, t.dur, t.profile, tAr) : 0)));
  for (const p of ['quality', 'max', 'fast']) setSum(`t.peta.${p}`, fmtEta(vEta(t.res, t.dur, p, tAr)));
  setSum('t.line', `${n} ürün · ${isV ? 'Video' : 'Görsel'} · ${isV ? t.res : t.size}`);
  setSum('t.method', t.engine === 'fashn' ? 'FASHN VTON v1.5 sanal deneme (stil notu kullanılmaz)' + (isV ? ' → H3 Ref2VA' : '') : `${t.engine === 'ph3' ? 'P-H3' : 'H3-Image'} çoklu referans düzenleme${t.engine === 'h3image' ? ' + Reference Fidelity LoRA' : ''}${isV ? ' → H3 Ref2VA ile videoya' : ''}`);
  const om = $('#tOutMeta'); if (om) om.textContent = isV ? `${(MOVES.find(m => m.v === t.move) || {}).l || ''} · ${t.dur} sn` : `${t.size} · oto`;
  const ot = $('#tOutTxt'); if (ot) ot.textContent = isV ? 'Video çıktısı' : 'Görsel çıktısı';
  const kt = $('#tKeepTxt'); if (kt) kt.textContent = KEEP.filter(([k]) => t.keep[k]).map(([, l]) => l).join(' · ') || '—';
  R.refreshFilm && R.refreshFilm();
  markStale('gorsel'); markStale('video');
  goBtnState();
}

/* ---------- request bodies ---------- */
const seedVal = s => (String(s || '').trim() === '' ? null : Number(String(s).replace(/\D/g, '')) || null);
export function reqBody(tab, forSig = false) {
  if (tab === 'gorsel') {
    const b = { mode: 'image', engine: S.g.engine, task: S.g.mode, prompt: S.prompts.gorsel || '', tray: S.g.mode === 'edit' ? S.g.refs.map(id => ({ id })) : [] };
    if (forSig) return b;
    return { ...b, aspect: S.g.ar, image_size: S.g.size, seed: seedVal(S.g.seed), project: S.project };
  }
  if (tab === 'video') {
    const v = S.v;
    const tray = v.mode === 'ref' ? [...v.img.map(id => ({ id, use_audio: true, extend: false })),
      ...v.vid.filter(id => id !== v.extend).map(id => ({ id, use_audio: true, extend: false })),
      ...v.aud.map(id => ({ id, use_audio: true, extend: false })),
      ...(v.extend && v.vid.includes(v.extend) ? [{ id: v.extend, use_audio: true, extend: true }] : [])] : [];
    const b = { mode: v.mode, prompt: S.prompts.video || '', tray,
      first_id: v.mode === 'frames' && v.fl !== 'last' ? v.first : null, last_id: v.mode === 'frames' && v.fl !== 'first' ? v.last : null,
      seconds: v.dur, skill: v.skill || '' };
    if (forSig) return b;
    return { ...b, aspect: v.ar, resolution: v.res, intensity: v.motion, seed: seedVal(v.seed), profile: v.profile, fast: v.profile === 'fast' ? !!v.fast : false,
      audio_quality: v.aq, audio_post: !!v.apost && feat('audio_post').ok, project: S.project };
  }
  return null;
}
export function validate(tab) {
  const b = reqBody(tab);
  if (!b.prompt.trim()) { toast('Önce bir prompt yaz', true); $(`[data-pe="${tab}"]`)?.focus(); return null; }
  if (tab === 'video' && b.mode === 'frames' && !b.first_id && !b.last_id) { toast('İlk / son kare modunda en az bir kare gerekli', true); return null; }
  if (tab === 'gorsel' && S.g.mode === 'edit' && !S.g.refs.length) { toast('Düzenle modunda en az bir referans görsel ekle (ya da “Metinden görsel”e geç)', true); return null; }
  const valid = new Set(labelsFor(tab).map(l => trLower(l.label)));
  for (const m of b.prompt.matchAll(MENTION_RE)) {
    const kind = MENTION_KIND[trLower(m[1])];
    if (!valid.has(trLower(KIND_LABEL[kind] + m[2]))) { toast(`${m[0]} için referans yok`, true); return null; }
  }
  return b;
}
R.reqBody = reqBody;
R.validate = validate;

/* ---------- submit ---------- */
const busy = new Set();
let refWarned = null;
async function withBusy(tab, label, fn) {
  if (busy.has(tab)) return;
  busy.add(tab);
  const btns = $$(`[data-go="${tab}"]`);
  const old = btns.map(b => b.querySelector('.bl')?.textContent);
  btns.forEach(b => { b.classList.add('busy'); const l = b.querySelector('.bl'); if (l) l.textContent = label; });
  try { await fn(); } catch (e) { if (e && e.message) toast(e.message, true); }
  finally { busy.delete(tab); btns.forEach((b, i) => { b.classList.remove('busy'); const l = b.querySelector('.bl'); if (l && old[i]) l.textContent = old[i]; }); }
}
function accepted(job, msg) {
  if (job && job.id) { S.jobs = [job, ...S.jobs.filter(j => j.id !== job.id)]; }
  R.jobs && R.jobs();
  R.pollSoon && R.pollSoon();
  $('#strip')?.classList.remove('collapsed');
  toast(msg);
}
export async function go(tab) {
  if (tab === 'film') return R.filmGo && R.filmGo();
  $(`[data-pane="${tab}"]`)?.classList.remove('drafting');  // show the latest-result card again
  const btn = $(`[data-go="${tab}"]`);
  if (btn && btn.getAttribute('aria-disabled') === 'true') return toast(btn.dataset.dis, true);
  if (tab === 'gorsel' || tab === 'video') {
    const body = validate(tab);
    if (!body) return;
    // ref mode: tray items the prompt never mentions are not used; warn once, a second press sends anyway
    if (tab === 'video' && body.mode === 'ref' && body.tray.some(t => !t.extend) && !body.prompt.match(MENTION_RE)) {
      const key = JSON.stringify([body.prompt, body.tray.map(t => t.id)]);
      if (refWarned !== key) { refWarned = key; return toast('Referanslar prompt’ta anılmadı; @Görsel1 gibi an ya da yine de göndermek için tekrar bas', true); }
    }
    await withBusy(tab, 'Gönderiliyor…', async () => {
      if (S[tab === 'gorsel' ? 'g' : 'v'].imp) {
        const fp = await finalPrompt(tab);
        if (!fp) return;
        body.final_prompt = fp;
      }
      const job = await api('api/generate', body);
      const warn = tab === 'video' && job && Array.isArray(job.warnings) && job.warnings.length ? ` · ${job.warnings[0]}` : '';
      accepted(job, (tab === 'gorsel' ? 'Görsel kuyruğa eklendi' : 'Video kuyruğa eklendi') + warn);
    });
    return;
  }
  if (tab === 'giydirme') {
    const t = S.t;
    if (!t.model) return toast('Önce bir model görseli ekle', true);
    const items = tItems();
    if (!items.length) return toast('En az bir ürün ekle', true);
    if (t.engine === 'fashn' && items.some(i => !['top', 'bottom', 'dress', 'outerwear'].includes(i.slot))) return toast('FASHN VTON yalnız üst, alt, dış giyim ve elbise / tek parça için çalışır', true);
    if (t.slots.dress?.length && (t.slots.top?.length || t.slots.bottom?.length)) return toast('Elbise / tek parça, üst veya alt giyimle birlikte seçilemez', true);
    const body = { model: t.model, items, keep: KEEP.filter(([k]) => t.keep[k]).map(([k]) => k), fit: t.fit, extract_worn: !!t.extract, size: t.size,
      engine: t.engine, seed: seedVal(t.seed), note: t.note || '', output: t.out, project: S.project };
    if (t.out === 'video') Object.assign(body, { seconds: t.dur, motion: t.move, camera: t.cam, resolution: t.res, profile: t.profile, audio_quality: t.aq, audio_post: !!t.apost });
    await withBusy('giydirme', 'Gönderiliyor…', async () => {
      const job = await api('api/tryon', body);
      accepted(job, t.out === 'video' ? 'Giydirme + video kuyruğa eklendi' : 'Giydirme kuyruğa eklendi');
    });
  }
}

/* ---------- reuse / hand-offs from results ---------- */
export function reuse(j) {
  if (j.kind === 'tryon' || j.task === 'tryon') {
    R.nav('giydirme');
    const sp = j.tryon || {};
    if (sp.person && assetById(sp.person)) S.t.model = sp.person;
    if (Array.isArray(sp.items)) { S.t.slots = {}; sp.items.forEach(i => { if (assetById(i.id) && !(S.t.slots[i.slot] || []).some(x => x.id === i.id)) (S.t.slots[i.slot] ||= []).push({ id: i.id, kind: i.kind || 'product' }); }); }
    if (Array.isArray(sp.keep)) S.t.keep = Object.fromEntries(KEEP.map(([k]) => [k, sp.keep.includes(k)]));
    if (sp.fit) S.t.fit = sp.fit;
    if (sp.engine) S.t.engine = sp.engine;
    if (sp.size) S.t.size = sp.size;
    if (sp.output) S.t.out = sp.output;
    if (sp.note != null) { S.t.note = sp.note; const n = $('#tNote'); if (n) n.value = sp.note; }
    buildInspectors(); setSeg('t.out', S.t.out, true); renderT(); renderLib(); saveFormSoon();
    return toast('Giydirme ayarları yüklendi');
  }
  if (j.mode === 'image' || j.kind === 'image') {
    R.nav('gorsel');
    S.prompts.gorsel = j.prompt || '';
    if (j.engine) S.g.engine = j.engine;
    if (j.image_size) S.g.size = j.image_size;
    if (j.aspect) S.g.ar = j.aspect;
    const tray = (j.tray || []).map(t => t.id).filter(id => assetById(id));
    S.g.refs = tray;
    S.g.mode = tray.length ? 'edit' : 't2i';
    buildInspectors(); setSeg('g.mode', S.g.mode, true); renderG(); syncPrompt('gorsel'); renderLib();
    return toast('Prompt ve ayarlar yüklendi');
  }
  R.nav('video');
  S.prompts.video = j.prompt || '';
  const v = S.v;
  if (j.resolution) v.res = j.resolution;
  if (j.aspect) v.ar = j.aspect;
  if (j.seconds) v.dur = Math.round(+j.seconds);
  if (j.intensity) v.motion = j.intensity;
  if (j.skill != null) v.skill = j.skill;
  if (j.profile) v.profile = j.profile;
  const mode = j.mode === 'frames' || j.mode === 'text' ? j.mode : 'ref';
  v.img = []; v.vid = []; v.aud = []; v.extend = null;
  for (const t of j.tray || []) {
    const a = assetById(t.id); if (!a) continue;
    const k = { image: 'img', video: 'vid', audio: 'aud' }[a.kind];
    if (!v[k].includes(a.id)) v[k].push(a.id);
    if (t.extend) v.extend = a.id;
  }
  v.first = j.first_id && assetById(j.first_id) ? j.first_id : null;
  v.last = j.last_id && assetById(j.last_id) ? j.last_id : null;
  buildInspectors(); setVMode(mode); renderV(); syncPrompt('video'); renderLib();
  toast('Prompt ve ayarlar yüklendi');
}
export function useAsFirstFrame(assetId) {
  R.nav('video');
  S.v.first = assetId; S.v.fl = 'first';
  setSeg('v.fl', 'first', true);
  setVMode('frames'); renderV(); renderLib();
  toast('İlk kare olarak eklendi · I2VA');
}
export function useForExtend(assetId) {
  R.nav('video');
  if (!S.v.vid.includes(assetId)) { if (S.v.vid.length >= 3) S.v.vid.pop(); S.v.vid.push(assetId); }
  relabel('video', () => { S.v.extend = assetId; });
  setVMode('ref'); renderV(); renderLib();
  toast('Uzatma için Video olarak eklendi · ilk 0,9 sn ek yeri');
}

/* ---------- init + events ---------- */
export function initCreate() {
  $('#gModeSeg').innerHTML = seg('g.mode', [{ v: 't2i', l: 'Metinden görsel' }, { v: 'edit', l: 'Düzenle' }], S.g.mode);
  $('#tOutSeg').innerHTML = seg('t.out', [{ v: 'image', l: 'Görsel', ic: 'image', s: 'H3-Image', hl: 1 }, { v: 'video', l: 'Video', ic: 'video', s: '+ H3 hareket', hl: 1 }], S.t.out, 'hero');
  $('#flSeg').innerHTML = seg('v.fl', [{ v: 'first', l: 'İlk kare' }, { v: 'last', l: 'Son kare' }, { v: 'both', l: 'İkisi' }], S.v.fl);
  $('[data-cmp="gorsel"]').innerHTML = composer('gorsel', 'Görsel oluştur', 'image');
  $('[data-cmp="video"]').innerHTML = composer('video', 'Video oluştur', 'video');
  $('#tNote').value = S.t.note || '';
  R.g = renderG; R.v = renderV; R.t = renderT; R.refresh = refresh;
  R.setVMode = setVMode; R.setGMode = setGMode; R.reuse = reuse; R.useAsFirstFrame = useAsFirstFrame; R.useForExtend = useForExtend;
  R.buildInspectors = buildInspectors;

  Object.assign(HOOK, {
    'g.mode': () => { renderG(); syncPrompt('gorsel'); refresh(); },
    'g.engine': v => { if (S.g.refs.length > gLimit()) { relabel('gorsel', () => { S.g.refs = S.g.refs.slice(0, gLimit()); }); toast(`P-H3 en fazla ${gLimit()} görsel alır; fazlası çıkarıldı`); } buildInspectors(); renderG(); },
    'v.profile': () => { refresh(); },
    'v.fl': () => { renderV(); refresh(); },
    't.out': () => { renderT(); },
    't.engine': () => refresh(),
    'libFilter': () => renderLib(),
    '*': () => refresh(),
  });

  document.addEventListener('click', async e => {
    const T = e.target;
    let el;
    if ((el = T.closest('.vmode'))) { setVMode(el.dataset.vmode); return; }
    if ((el = T.closest('[data-extend]'))) {
      const id = el.dataset.extend;
      relabel('video', () => { S.v.extend = S.v.extend === id ? null : id; });
      renderV(); refresh(); saveFormSoon();
      toast(S.v.extend ? 'Bu video uzatılacak · ilk 0,9 sn ek yeri' : 'Uzatma kapatıldı');
      return;
    }
    if ((el = T.closest('[data-clear]'))) { e.stopPropagation(); clearCode(el.dataset.clear); return; }
    if ((el = T.closest('[data-src]'))) { const [k, i] = el.dataset.src.split(':'); const s = (S.t.slots[k] || [])[+i]; if (s) { s.kind = s.kind === 'worn' ? 'product' : 'worn'; renderT(); saveFormSoon(); } return; }
    if ((el = T.closest('[data-keep]'))) { const k = el.dataset.keep; S.t.keep[k] = !S.t.keep[k]; el.classList.toggle('on', S.t.keep[k]); el.setAttribute('aria-pressed', S.t.keep[k]); refresh(); saveFormSoon(); return; }
    if ((el = T.closest('[data-go]'))) { go(el.dataset.go); return; }
    if ((el = T.closest('[data-lbref]'))) {
      if (T.closest('button')) return;
      const a = assetById(el.dataset.lbref);
      if (a) R.lightbox([{ type: 'asset', a }], 0);
      return;
    }
    if ((el = T.closest('[data-fill]'))) {
      const k = el.dataset.fill;
      const id = await pickAsset('image', `${SLOTS.find(c => c.k === k).l} için görsel seç`);
      if (id) place('t:' + k, id);
      return;
    }
    if ((el = T.closest('.rslot:not(.filled),.fl-slot:not(.filled)'))) {
      const code = el.dataset.drop;
      const need = { g: 'image', vimg: 'image', vvid: 'video', vaud: 'audio', fl: 'image' }[code.split(':')[0]];
      const id = await pickAsset(need);
      if (id) place(code, id);
      return;
    }
    if (T.closest('#tModelSwap') || (T.closest('#tModel') && !S.t.model && !T.closest('button'))) {
      const id = await pickAsset('image', 'Model görseli seç (kişi)');
      if (id) place('model', id);
      return;
    }
    if (T.closest('#tModelClear')) { clearCode('model'); toast('Model kaldırıldı'); return; }
    if (T.closest('#tClearAll')) { S.t.slots = {}; renderT(); renderLib(); saveFormSoon(); toast('Ürünler temizlendi'); }
  });
  document.addEventListener('keydown', e => {
    if ((e.key === 'Enter' || e.key === ' ') && e.target.matches && e.target.matches('.slot[data-fill],.rslot:not(.filled),.fl-slot:not(.filled)')) { e.preventDefault(); e.target.click(); }
  });
  $('#tNote').addEventListener('input', e => { S.t.note = e.target.value; saveFormSoon(); });
  renderG(); renderV(); renderT();
  setVMode(S.v.mode);
  refreshImproveState();
}
