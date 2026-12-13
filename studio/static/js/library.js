// Media library: list, folders (one level), upload (picker + drag-drop), move, delete, references.
import { $, $$, S, R, esc, api, toast, assetById, assetUrl, thumbUrl, fmtDur, fmtBytes, KIND_TR, KIND_LABEL,
  MENTION_RE, MENTION_KIND, ask, confirmBox, choose, modal, saveFormSoon, trLower } from './core.js';
import { ic } from './icons.js';
import { seg } from './controls.js';

/* ---------- thumbnails ---------- */
function hash(s) { let h = 7; for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) >>> 0; return h; }
export function waveSVG(seed = 1, n = 34) {
  let s = '';
  for (let i = 0; i < n; i++) {
    const h = 10 + Math.abs(Math.sin(i * 1.7 + seed) * Math.cos(i * 0.43 + seed * 0.3)) * 78 + (i % 6 === 0 ? 8 : 0);
    s += `<rect x="${(i * (100 / n) + 0.7).toFixed(2)}" y="${((100 - h) / 2).toFixed(2)}" width="${(100 / n - 1.5).toFixed(2)}" height="${h.toFixed(2)}" rx=".8"/>`;
  }
  return `<svg class="a-wave" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">${s}</svg>`;
}
// Media thumbnail markup for a library asset (absolute-fill element).
export function artFor(a, opts = {}) {
  if (!a) return `<div class="art art-ico">${ic('image', 22)}</div>`;
  if (a.kind === 'audio') return `<div class="art art-wave">${waveSVG(hash(a.id) % 97)}</div>`;
  const t = thumbUrl(a);
  if (t) return `<div class="art"><img src="${esc(t)}" alt="" loading="lazy" decoding="async" draggable="false"></div>`;
  if (a.kind === 'video') return `<div class="art"><video src="${esc(assetUrl(a))}#t=0.1" muted playsinline preload="metadata"></video></div>`;
  return `<div class="art art-ico">${ic(opts.icon || 'image', 22)}</div>`;
}
export function metaOf(a) {
  const parts = [];
  if (a.width && a.height) parts.push(`${a.width}×${a.height}`);
  if (a.duration) parts.push(fmtDur(a.duration));
  if (a.size) parts.push(fmtBytes(a.size));
  if (!parts.length) parts.push(KIND_TR[a.kind] || '');
  return parts.join(' · ');
}

/* ---------- load / render ---------- */
export async function loadLibrary() {
  try {
    const [lib, folders] = await Promise.all([api('api/library'), api('api/folders')]);
    S.library = Array.isArray(lib) ? lib : [];
    S.folders = Array.isArray(folders) ? folders : [];
  } catch (e) { toast(e.message, true); return; }
  if (S.folder && !S.folders.some(f => f.id === S.folder)) S.folder = null;
  pruneRefs();
  renderLib();
  if (R.projectsRefresh) R.projectsRefresh();
  ['g', 'v', 't', 'f'].forEach(k => R[k] && R[k]());
}

function pruneRefs() {
  const ok = id => !id || assetById(id);
  S.g.refs = S.g.refs.filter(ok);
  for (const k of ['img', 'vid', 'aud']) S.v[k] = S.v[k].filter(ok);
  if (!ok(S.v.extend)) S.v.extend = null;
  if (!ok(S.v.first)) S.v.first = null;
  if (!ok(S.v.last)) S.v.last = null;
  if (!ok(S.t.model)) S.t.model = null;
  for (const k of Object.keys(S.t.slots)) { S.t.slots[k] = S.t.slots[k].filter(x => ok(x.id)); if (!S.t.slots[k].length) delete S.t.slots[k]; }
  S.f.refs = S.f.refs.filter(r => ok(r.id));
}

export function usedIds() {
  const u = new Set([...S.g.refs, ...S.v.img, ...S.v.vid, ...S.v.aud, S.v.first, S.v.last, S.t.model,
    ...Object.values(S.t.slots).flat().map(s => s.id), ...S.f.refs.map(r => r.id)]);
  u.delete(null); u.delete(undefined);
  return u;
}

export function visibleItems() {
  const map = { image: 'image', video: 'video', audio: 'audio' };
  let items = S.library.filter(a => (a.folder || null) === (S.folder || null));
  if (S.libFilter !== 'all') items = items.filter(a => a.kind === map[S.libFilter]);
  return items;
}

export function renderLib() {
  const g = $('#libGrid');
  if (!g) return;
  const used = usedIds();
  const folder = S.folders.find(f => f.id === S.folder);
  const proj = S.project && S.projects.find(p => p.id === S.project);
  if (!folder) {
    $('#crumbs').innerHTML = `<b>Kütüphane</b><span class="spacer"></span><span class="mono faint">${S.folders.length} klasör</span>`;
  } else {
    $('#crumbs').innerHTML = `${proj && proj.folder === folder.id ? '' : `<button type="button" data-folder="">Kütüphane</button>${ic('chevR', 12)}`}<b>${esc(folder.name)}</b><span class="spacer"></span>
      <button type="button" class="mini sq" data-frename="${folder.id}" title="Klasörü yeniden adlandır" aria-label="Klasörü yeniden adlandır">${ic('pencil', 13)}</button>
      ${proj && proj.folder === folder.id ? '' : `<button type="button" class="mini sq" data-fdel="${folder.id}" title="Klasörü sil" aria-label="Klasörü sil">${ic('trash', 13)}</button>`}`;
  }
  const all = S.library.filter(a => (a.folder || null) === (S.folder || null));
  const items = visibleItems();
  $('#libCount').textContent = `${all.length} öğe`;
  $('#libStripCount').textContent = S.library.length;
  const folders = folder ? '' : S.folders.map(f => {
    const n = S.library.filter(a => a.folder === f.id).length;
    return `<button type="button" class="folder" data-folder="${esc(f.id)}" data-fdrop="${esc(f.id)}">${ic('folder', 18)}<span><b>${esc(f.name)}</b><small>${n} öğe</small></span>${ic('chevR', 15)}</button>`;
  }).join('');
  const cards = items.map(a => {
    const on = used.has(a.id);
    return `<div class="it" draggable="true" data-item="${esc(a.id)}">
      <div class="it-th" data-lbitem="${esc(a.id)}" title="Büyüt">${artFor(a)}<span class="it-badge">${KIND_TR[a.kind] || ''}</span>${a.duration ? `<span class="it-dur">${fmtDur(a.duration)}</span>` : ''}
        <button type="button" class="it-ref ${on ? 'on' : ''}" data-ref="${esc(a.id)}">${on ? ic('check', 11) + 'Referansta' : ic('plus', 11) + 'Referans'}</button>
        <span class="it-acts"><button type="button" class="it-a" data-move="${esc(a.id)}" title="Klasöre taşı" aria-label="Klasöre taşı">${ic('move', 13)}</button><button type="button" class="it-a" data-adel="${esc(a.id)}" title="Sil" aria-label="Sil">${ic('trash', 13)}</button></span></div>
      <div class="it-nm" title="${esc(a.name)}">${esc(a.name)}</div><div class="it-mt">${esc(metaOf(a))}</div></div>`;
  }).join('');
  const empty = !items.length ? `<div class="lib-empty">${all.length ? 'Bu filtrede öğe yok' : folder ? 'Bu klasör boş — dosyaları buraya bırak' : 'Kütüphane boş — görsel, video veya ses yükle'}</div>` : '';
  g.innerHTML = folders + cards + empty;
}

/* ---------- folders ---------- */
async function folderAction(body) {
  S.folders = await api('api/folders', body);
  if (body.action === 'delete') S.library = await api('api/library');
  renderLib();
}
export async function newFolder() {
  const name = await ask('Yeni klasör', 'Klasör adı', 'Yeni klasör', 'Oluştur');
  if (!name) return;
  try { await folderAction({ action: 'create', name }); toast(`“${name}” oluşturuldu`); } catch (e) { toast(e.message, true); }
}

/* ---------- upload ---------- */
export async function uploadFiles(files) {
  files = [...files];
  if (!files.length) return;
  const drop = $('#dropZone');
  drop.classList.add('busy');
  let ok = 0;
  for (const [i, f] of files.entries()) {
    $('#dropTxt').textContent = `Yükleniyor ${i + 1}/${files.length} · ${f.name}`;
    try {
      const item = await api('api/upload', f, { 'X-Filename': encodeURIComponent(f.name), 'X-Folder': encodeURIComponent(S.folder || ''), 'Content-Type': f.type || 'application/octet-stream' });
      if (item && item.id) { S.library = [item, ...S.library.filter(x => x.id !== item.id)]; ok++; }
    } catch (e) { toast(`${f.name}: ${e.message}`, true); }
  }
  drop.classList.remove('busy');
  $('#dropTxt').textContent = 'Görsel, video veya ses dosyalarını buraya bırak';
  renderLib();
  if (ok) toast(`${ok} dosya yüklendi`);
}

/* ---------- placement ---------- */
const NEED = { g: 'image', vimg: 'image', vvid: 'video', vaud: 'audio', t: 'image', model: 'image', fl: 'image', f: 'image' };
export const gLimit = () => (S.g.engine === 'ph3' ? 8 : 16);
// try-on: the person is picture 1, so H3-Image takes 15 items and P-H3 7
export const tLimit = () => (S.t.engine === 'ph3' ? 7 : 15);
// every try-on item in slot order: [{slot, id, kind}]
export const tItems = () => SLOTS.flatMap(c => (S.t.slots[c.k] || []).map(x => ({ slot: c.k, id: x.id, kind: x.kind || 'product' })));
const LIMIT = { vimg: 9, vvid: 3, vaud: 3 };

// Mention labels per tab: [{label, id}] in numbering order.
export function labelsFor(tab) {
  if (tab === 'gorsel') return S.g.mode === 'edit' ? S.g.refs.map((id, i) => ({ label: `Görsel${i + 1}`, id })) : [];
  if (tab === 'video') {
    if (S.v.mode !== 'ref') return [];
    return [...S.v.img.map((id, i) => ({ label: `Görsel${i + 1}`, id })),
      ...S.v.vid.filter(id => id !== S.v.extend).map((id, i) => ({ label: `Video${i + 1}`, id })),
      ...S.v.aud.map((id, i) => ({ label: `Ses${i + 1}`, id }))];
  }
  return [];
}
// Renumber @mentions after the numbered references change, so they keep pointing at the same assets.
export function relabel(tab, mutate) {
  const before = labelsFor(tab);
  mutate();
  if (tab !== 'gorsel' && tab !== 'video') return;
  const after = Object.fromEntries(labelsFor(tab).map(t => [t.id, t.label]));
  const map = Object.fromEntries(before.map(t => [trLower(t.label), after[t.id] ? after[t.id] : `“${(assetById(t.id) || {}).name || t.label}”`]));
  const txt = S.prompts[tab] || '';
  const next = txt.replace(MENTION_RE, (m, k, n) => {
    const kind = MENTION_KIND[trLower(k)];
    const key = trLower(KIND_LABEL[kind] + n);
    if (!(key in map)) return m;
    return map[key].startsWith('“') ? map[key] : '@' + map[key];
  });
  if (next !== txt) { S.prompts[tab] = next; R.promptSync && R.promptSync(tab); }
}

export function place(code, id, quiet = false) {
  const a = assetById(id);
  if (!a) return false;
  const [k, i] = code.split(':');
  if (a.kind !== NEED[k]) { toast(`Bu yuva yalnızca ${trLower(KIND_TR[NEED[k]])} alır`, true); return false; }
  const putAt = (arr, idx, lim) => {
    if (arr.includes(id)) { if (!quiet) toast('Zaten referanslarda'); return false; }
    if (idx >= arr.length) { if (arr.length >= lim) { toast(`En fazla ${lim} öğe`, true); return false; } arr.push(id); } else arr[idx] = id;
    return true;
  };
  let ok = true;
  if (k === 'g') { relabel('gorsel', () => { ok = putAt(S.g.refs, +i, gLimit()); }); if (ok && S.g.mode !== 'edit') R.setGMode && R.setGMode('edit'); R.g && R.g(); }
  else if (k === 'vimg' || k === 'vvid' || k === 'vaud') { const arr = S.v[k.slice(1)]; relabel('video', () => { ok = putAt(arr, +i, LIMIT[k]); }); R.v && R.v(); }
  else if (k === 'fl') { if (+i === 0) S.v.first = id; else S.v.last = id; R.v && R.v(); }
  else if (k === 't') {
    const where = SLOTS.find(c => (S.t.slots[c.k] || []).some(x => x.id === id));
    if (where) { toast(`Zaten ${where.l} yuvasında`, true); return false; }
    if (tItems().length >= tLimit()) { toast(`En fazla ${tLimit()} ürün`, true); return false; }
    (S.t.slots[i] ||= []).push({ id, kind: 'product' });
    R.t && R.t();
  }
  else if (k === 'model') { S.t.model = id; R.t && R.t(); }
  else if (k === 'f') {
    if (S.f.refs.some(r => r.id === id)) { if (!quiet) toast('Zaten referanslarda'); return false; }
    const role = guessRole(a);
    if (+i < S.f.refs.length) S.f.refs[+i] = { id, role }; else S.f.refs.push({ id, role });
    R.f && R.f();
  }
  if (!ok) return false;
  saveFormSoon();
  renderLib();
  R.refresh && R.refresh();
  if (!quiet) toast(`${a.name} eklendi`);
  return true;
}

export function clearCode(code) {
  const [k, i] = code.split(':');
  if (k === 'g') { relabel('gorsel', () => S.g.refs.splice(+i, 1)); R.g && R.g(); }
  else if (k === 'vimg' || k === 'vvid' || k === 'vaud') {
    const arr = S.v[k.slice(1)];
    relabel('video', () => { if (arr[+i] === S.v.extend) S.v.extend = null; arr.splice(+i, 1); });
    R.v && R.v();
  }
  else if (k === 'fl') { if (+i === 0) S.v.first = null; else S.v.last = null; R.v && R.v(); }
  else if (k === 't') {  // t:slot:index removes one item, t:slot the whole slot
    const n = code.split(':')[2];
    if (n === undefined) delete S.t.slots[i];
    else { (S.t.slots[i] || []).splice(+n, 1); if (!(S.t.slots[i] || []).length) delete S.t.slots[i]; }
    R.t && R.t();
  }
  else if (k === 'model') { S.t.model = null; R.t && R.t(); }
  else if (k === 'f') { S.f.refs.splice(+i, 1); R.f && R.f(); }
  saveFormSoon();
  renderLib();
  R.refresh && R.refresh();
}

export const SLOTS = [
  { k: 'top', l: 'Üst giyim', ic: 'top' }, { k: 'bottom', l: 'Alt giyim', ic: 'pants' }, { k: 'dress', l: 'Elbise / tek parça', ic: 'dress' },
  { k: 'outerwear', l: 'Dış giyim', ic: 'coat' }, { k: 'shoes', l: 'Ayakkabı', ic: 'heel' }, { k: 'bag', l: 'Çanta', ic: 'bag' },
  { k: 'jewelry', l: 'Takı', s: 'kolye, küpe, yüzük, bilezik', ic: 'jewel' }, { k: 'watch', l: 'Saat', ic: 'watch' },
  { k: 'eyewear', l: 'Gözlük', ic: 'glasses' }, { k: 'hat', l: 'Şapka / aksesuar', ic: 'hat' },
];
export function guessSlot(a) {
  const n = trLower(a.name);
  const rules = [[/elbise|dress|tulum|jumpsuit/, 'dress'], [/kolye|küpe|kupe|yüzük|yuzuk|bilezik|necklace|earring|ring|bracelet|taki|takı/, 'jewelry'],
    [/ayakkab|stiletto|topuk|bot|sneaker|shoe|heel/, 'shoes'], [/çanta|canta|bag/, 'bag'], [/saat|watch/, 'watch'], [/gözlük|gozluk|glasses|eyewear/, 'eyewear'],
    [/şapka|sapka|hat|bere|cap/, 'hat'], [/ceket|mont|kaban|coat|jacket|blazer/, 'outerwear'], [/etek|pantolon|jean|şort|sort|skirt|pants|trouser/, 'bottom'],
    [/gömlek|gomlek|bluz|tişört|tisort|kazak|shirt|blouse|top|sweater/, 'top']];
  for (const [re, k] of rules) if (re.test(n)) return k;
  return null;
}
const isPortrait = a => /model|portre|portrait|kişi|kisi|person|ayse|ayşe|yuz|yüz|face/.test(trLower(a.name));
export function guessRole(a) {
  const n = trLower(a.name);
  if (isPortrait(a) || /karakter|character/.test(n)) return 'character';
  if (/bg|studio|stüdyo|sahne|mekan|mekân|location|oda|sokak|street|roof|çatı/.test(n)) return 'location';
  return 'product';
}

// "+ Referans": route an asset into the current tab's references.
export function addRef(id) {
  const a = assetById(id);
  if (!a) return;
  const t = S.tab;
  if (t === 'gorsel') {
    if (a.kind !== 'image') return toast('Görsel sekmesi yalnızca görsel referans alır', true);
    if (S.g.refs.includes(id)) return toast('Zaten referanslarda');
    if (place('g:' + S.g.refs.length, id, true)) toast(`Görsel ${S.g.refs.indexOf(id) + 1} olarak eklendi`);
  } else if (t === 'video') {
    const g = { image: 'img', video: 'vid', audio: 'aud' }[a.kind];
    if (S.v.mode === 'frames' && a.kind === 'image') {
      const slot = !S.v.first ? 0 : !S.v.last ? 1 : 0;
      if (place('fl:' + slot, id, true)) toast(slot === 0 ? 'İlk kare olarak eklendi' : 'Son kare olarak eklendi');
      return;
    }
    if (S.v[g].includes(id)) return toast('Zaten referanslarda');
    if (S.v.mode !== 'ref') R.setVMode && R.setVMode('ref');
    if (place(`v${g}:${S.v[g].length}`, id, true)) toast(`${KIND_TR[a.kind]} ${S.v[g].indexOf(id) + 1} olarak eklendi`);
  } else if (t === 'giydirme') {
    if (a.kind !== 'image') return toast('Giydirme yalnızca görsel alır', true);
    if (!S.t.model && isPortrait(a)) { place('model', id, true); return toast('Model olarak eklendi'); }
    const k = guessSlot(a) || SLOTS.find(c => !S.t.slots[c.k])?.k;
    if (!k) return toast('Ürünü bir yuvaya sürükle', true);
    if (!S.t.model && !guessSlot(a)) { place('model', id, true); return toast('Model olarak eklendi'); }
    if (place('t:' + k, id, true)) toast(`${SLOTS.find(c => c.k === k).l} yuvasına eklendi`);
  } else if (t === 'film') {
    if (a.kind !== 'image') return toast('Film Ajanı referansları görsel olmalı', true);
    if (place('f:' + S.f.refs.length, id, true)) toast('Film referanslarına eklendi');
  } else toast('Referans eklemek için bir üretim sekmesi aç');
}

/* ---------- picker: choose a library asset of a kind ---------- */
export function pickAsset(kind, title) {
  const items = S.library.filter(a => a.kind === kind);
  if (!items.length) { toast(`Kütüphanede ${trLower(KIND_TR[kind])} yok — önce yükle`, true); return Promise.resolve(null); }
  return modal({
    title: title || `Kütüphaneden ${trLower(KIND_TR[kind])} seç`, okText: 'Seç',
    body: `<div class="pick">${items.map(a => `<button type="button" class="pk" data-opt="${esc(a.id)}" title="${esc(a.name)}"><span class="pk-th">${artFor(a)}</span><span class="pk-nm">${esc(a.name)}</span></button>`).join('')}</div>`,
    onOk: m => { const o = m.querySelector('[data-opt].on'); return o ? o.dataset.opt : null; },
  });
}

/* ---------- wiring ---------- */
export function initLibrary() {
  $('#libFilterWrap').innerHTML = seg('libFilter', [{ v: 'all', l: 'Tümü' }, { v: 'image', l: 'Görsel' }, { v: 'video', l: 'Video' }, { v: 'audio', l: 'Ses' }], S.libFilter, 'sm');
  $('#fileInp').addEventListener('change', e => { uploadFiles(e.target.files); e.target.value = ''; });

  document.addEventListener('click', async e => {
    const T = e.target;
    let el;
    if ((el = T.closest('[data-ref]'))) { e.stopPropagation(); addRef(el.dataset.ref); return; }
    if ((el = T.closest('[data-move]'))) {
      e.stopPropagation();
      const a = assetById(el.dataset.move);
      const opts = [{ v: '', l: 'Kütüphane (kök)', ic: 'library' }, ...S.folders.map(f => ({ v: f.id, l: f.name }))];
      const to = await choose(`“${a.name}” taşı`, opts, a.folder || '');
      if (to === null) return;
      try { S.library = await api('api/library/move', { ids: [a.id], folder: to || null }); renderLib(); toast('Taşındı'); } catch (err) { toast(err.message, true); }
      return;
    }
    if ((el = T.closest('[data-adel]'))) {
      e.stopPropagation();
      const a = assetById(el.dataset.adel);
      if (!(await confirmBox('Öğeyi sil', `“${a.name}” kütüphaneden ve ComfyUI girdilerinden silinecek.`))) return;
      try { await api('api/library/delete', { id: a.id }); S.library = S.library.filter(x => x.id !== a.id); pruneRefs(); renderLib(); ['g', 'v', 't', 'f'].forEach(k => R[k] && R[k]()); toast('Silindi'); } catch (err) { toast(err.message, true); }
      return;
    }
    if ((el = T.closest('[data-folder]'))) { S.folder = el.dataset.folder || null; renderLib(); return; }
    if ((el = T.closest('[data-frename]'))) {
      const f = S.folders.find(x => x.id === el.dataset.frename);
      const name = await ask('Klasörü yeniden adlandır', 'Klasör adı', f.name);
      if (name) try { await folderAction({ action: 'rename', id: f.id, name }); } catch (err) { toast(err.message, true); }
      return;
    }
    if ((el = T.closest('[data-fdel]'))) {
      const f = S.folders.find(x => x.id === el.dataset.fdel);
      if (!(await confirmBox('Klasörü sil', `“${f.name}” silinecek; içindeki öğeler kütüphanenin köküne taşınır.`))) return;
      try { S.folder = null; await folderAction({ action: 'delete', id: f.id }); toast('Klasör silindi'); } catch (err) { toast(err.message, true); }
      return;
    }
    if (T.closest('#newFolder')) { newFolder(); return; }
    if (T.closest('#uploadBtn') || T.closest('#dropZone')) { $('#fileInp').click(); return; }
    if ((el = T.closest('[data-lbitem]'))) {
      const list = visibleItems();
      R.lightbox && R.lightbox(list.map(a => ({ type: 'asset', a })), Math.max(0, list.findIndex(a => a.id === el.dataset.lbitem)));
    }
  });

  // drag & drop: library -> slots / folders; OS files -> library
  document.addEventListener('dragstart', e => {
    const it = e.target.closest && e.target.closest('.it');
    if (it) { e.dataTransfer.setData('text/h3-asset', it.dataset.item); e.dataTransfer.setData('text/plain', it.dataset.item); e.dataTransfer.effectAllowed = 'copyMove'; }
  });
  const target = e => e.target.closest && e.target.closest('[data-drop],[data-fdrop],#dropZone,#lib');
  document.addEventListener('dragover', e => {
    const d = target(e);
    if (!d) return;
    e.preventDefault();
    $$('.over').forEach(o => o !== d && o.classList.remove('over'));
    if (d.id !== 'lib') d.classList.add('over');
  });
  document.addEventListener('dragleave', e => { const d = target(e); if (d && !d.contains(e.relatedTarget)) d.classList.remove('over'); });
  document.addEventListener('drop', async e => {
    const d = target(e);
    $$('.over').forEach(o => o.classList.remove('over'));
    if (!d) return;
    e.preventDefault();
    if (e.dataTransfer.files && e.dataTransfer.files.length) {
      if (d.dataset.drop || d.dataset.fdrop) toast('Dosya önce kütüphaneye yükleniyor');
      return uploadFiles(e.dataTransfer.files);
    }
    const id = e.dataTransfer.getData('text/h3-asset') || e.dataTransfer.getData('text/plain');
    if (!id || !assetById(id)) return;
    if (d.dataset.fdrop) {
      try { S.library = await api('api/library/move', { ids: [id], folder: d.dataset.fdrop }); renderLib(); toast('Klasöre taşındı'); } catch (err) { toast(err.message, true); }
      return;
    }
    if (d.dataset.drop) place(d.dataset.drop, id);
  });
}
