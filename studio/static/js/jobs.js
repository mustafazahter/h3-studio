// Results: job cards (filmstrip / render queue), polling, ETA ticking and card actions.
import { $, $$, S, R, esc, api, toast, jobMedia, jobKind, isActive, TASK_TR, STAGE_TR, STATUS_TR, fmtEta, fmtAgo, fmtDur, download } from './core.js';
import { ic } from './icons.js';
import { seg, HOOK } from './controls.js';
import { renderLib } from './library.js';

const IMAGE_STAGES = ['queued', 'prepare', 'draw', 'decode'];
const eta = {};          // job id -> {eta, at}
let pollT = null, lastActive = false;

export function visibleJobs() {
  const ids = new Set(S.jobs.map(j => j.id));
  const proj = S.project && S.projects.find(p => p.id === S.project);
  return S.jobs.filter(j => {
    if (j.parent && ids.has(j.parent)) return false;
    if (proj) return (proj.jobs || []).includes(j.id) || j.project === proj.id;
    return true;
  });
}
R.visibleJobs = visibleJobs;

function stagesOf(j) {
  // try-on parents carry their own step list [{id, label, status}]
  if (Array.isArray(j.stages) && j.stages.length) return j.stages.map(x => (typeof x === 'string' ? { id: x, label: STAGE_TR[x] || x } : { id: x.id, label: x.label || STAGE_TR[x.id] || x.id, status: x.status }));
  let base;
  if (jobKind(j) === 'image' && j.kind !== 'tryon') base = [...IMAGE_STAGES];
  else {
    base = j.profile === 'fast' ? ['queued', 'prepare', 'low', 'high'] : ['queued', 'prepare', 'sample'];
    base.push('decode', j.extend ? 'join' : 'mux');
  }
  return base.map(id => ({ id, label: STAGE_TR[id] || id }));
}
function stageIndex(st, p) {
  if (st.some(x => x.status)) {
    let i = st.findIndex(x => x.status === 'running');
    if (i < 0) i = st.findIndex(x => x.status !== 'done' && x.status !== 'skipped');
    return i < 0 ? st.length - 1 : i;
  }
  const i = st.findIndex(x => x.id === p.stage);
  if (i >= 0) return i;
  if (p.stage === 'draw' || p.stage === 'sample') return Math.min(2, st.length - 1);
  return 0;
}
// Active child of a parent (try-on) job, for stage text.
function activeChild(j) {
  if (!Array.isArray(j.children)) return null;
  const kids = j.children.map(c => S.jobs.find(x => x.id === (c.id || c))).filter(Boolean);
  return { kids, cur: kids.find(isActive) || null, idx: Math.max(0, kids.findIndex(isActive)) };
}
function progressOf(j) {
  let p = j.progress || {};
  let prefix = '';
  const ac = activeChild(j);
  if (ac && ac.cur && !j.progress) {
    p = ac.cur.progress || {};
    prefix = `Adım ${ac.idx + 1}/${ac.kids.length} · `;
  } else if (ac && ac.kids.length && j.progress && j.progress.step) {
    prefix = `Adım ${j.progress.step}/${ac.kids.length} · `;
  }
  const stage = p.stage || (j.status === 'joining' ? 'join' : j.status === 'queued' ? 'queued' : 'prepare');
  return { stage, label: prefix + (p.stage_label || p.label || STAGE_TR[stage] || stage), percent: p.percent ?? 0, eta: p.eta, live: p.live };
}

const TAGCLS = j => (j.kind === 'tryon' ? 'ink' : (j.mode === 'image' || j.kind === 'image') ? '' : 'steel');
function tagOf(j) {
  if (j.kind === 'tryon') return j.output === 'video' ? 'Giydirme → Ref2VA' : 'Giydirme';
  if (j.kind === 'film_shot') return j.shot ? `Film · ${j.shot}` : `Film · ${TASK_TR[j.task] || j.task || 'çekim'}`;
  if (j.kind === 'tryoff') return 'Ayıklama';
  return TASK_TR[j.task] || j.task || (j.mode === 'image' ? 'Görsel' : 'Video');
}
function metaOf(j) {
  const parts = [];
  if (j.seed != null) parts.push(`seed ${j.seed}`);
  if (j.width) parts.push(`${j.width}×${j.height}`); else if (j.resolution) parts.push(j.resolution);
  if (j.seconds && jobKind(j) === 'video') parts.push(fmtDur(+j.seconds));
  if (j.profile) parts.push({ quality: 'Kalite', max: 'Maksimum', fast: 'Hızlı' }[j.profile] || j.profile);
  return parts.join(' · ');
}

function thumbHTML(j, m) {
  if (!m) {
    if (j.status === 'error') return `<div class="art art-ico err">${ic('warn', 22)}</div>`;
    return `<div class="art art-run"><span class="spin">${ic('spinner', 20)}</span></div>`;
  }
  const inner = m.kind === 'image' ? `<img src="${esc(m.url)}" alt="" loading="lazy">`
    : m.thumb ? `<img src="${esc(m.thumb)}" alt="" loading="lazy">` : `<video src="${esc(m.url)}#t=0.1" muted playsinline preload="metadata"></video>`;
  return `<div class="art">${inner}</div>${m.kind === 'video' ? `<span class="jt-play">${ic('play', 9)}</span>` : ''}`;
}

function cardHTML(j) {
  const m = j.status === 'done' ? jobMedia(j) : null;
  const kind = jobKind(j);
  const running = isActive(j);
  const th = `<div class="job-th" ${m ? `data-lbjob="${esc(j.id)}" data-lblist="results" title="Büyüt"` : ''}>${thumbHTML(j, m)}${j.seconds && kind === 'video' && m ? `<span class="it-dur">${fmtDur(+j.seconds)}</span>` : ''}</div>`;
  const top = `<div class="job-top"><span class="tag ${TAGCLS(j)}">${esc(tagOf(j))}</span>${j.extend ? '<span class="tag">uzatma</span>' : ''}<span class="job-when">${running ? `<span class="led on"></span>${STATUS_TR[j.status]}` : fmtAgo(j.created)}</span></div>`;
  const meta = `<div class="job-mt">${esc(metaOf(j))}</div>`;
  if (running) {
    const p = progressOf(j);
    const st = stagesOf(j);
    const ci = stageIndex(st, p);
    return `${th}<div class="job-bd">${top}<p class="job-pr one" title="${esc(j.prompt)}">${esc(j.prompt || '')}</p>${meta}
      <div class="job-stage"><b>${esc(p.label)}</b><span data-eta="${esc(j.id)}">${p.eta != null ? 'kalan ' + fmtEta(p.eta) : ''}</span></div>
      <div class="stg-bars" style="--n:${st.length}">${st.map((s, i) => `<i class="${i < ci ? 'd' : i === ci ? 'c' : ''}"><b style="${i === ci ? `width:${Math.max(6, Math.min(100, p.percent))}%` : ''}"></b></i>`).join('')}</div>
      <div class="stg-lbl">${st.map((s, i) => `<span class="${i <= ci ? 'on' : ''}">${esc(s.label)}</span>`).join('')}</div>
      <div class="bar"><i style="transform:scaleX(${Math.max(0.02, (p.percent || 0) / 100)})"></i></div>
      ${p.live === false ? '<div class="job-note">ilerleme tahmini — canlı izleme bağlı değil</div>' : ''}</div>`;
  }
  if (j.status === 'error') {
    return `${th}<div class="job-bd">${top}<p class="job-pr one">${esc(j.prompt || '')}</p><div class="job-err" title="${esc(j.error || '')}">${ic('warn', 12)}${esc(j.error || 'Üretim başarısız')}</div>
      <div class="job-act"><span class="spacer"></span><button type="button" class="jb" data-jact="reuse" data-jid="${esc(j.id)}" title="Promptu yeniden kullan" aria-label="Promptu yeniden kullan">${ic('reuse', 15)}</button><button type="button" class="jb del" data-jact="del" data-jid="${esc(j.id)}" title="Listeden kaldır" aria-label="Listeden kaldır">${ic('trash', 15)}</button></div></div>`;
  }
  const ctx = m ? (m.kind === 'video'
    ? `<button type="button" class="jb-txt" data-jact="ext" data-jid="${esc(j.id)}">${ic('extend', 13)}Uzat</button>`
    : `<button type="button" class="jb-txt" data-jact="tovid" data-jid="${esc(j.id)}">${ic('toVideo', 13)}Videoya çevir</button>`) : '<span class="spacer"></span>';
  return `${th}<div class="job-bd">${top}<p class="job-pr" title="${esc(j.prompt)}">${esc(j.prompt || '')}</p>${meta}${(j.warnings || []).length ? `<div class="job-note warn" title="${esc(j.warnings.join('\n'))}">${ic('warn', 11)} ${esc(j.warnings[0])}</div>` : ''}
    <div class="job-act">${ctx}
      ${m ? `<button type="button" class="jb" data-jact="dl" data-jid="${esc(j.id)}" title="İndir" aria-label="İndir">${ic('download', 15)}</button>
      <button type="button" class="jb" data-jact="lib" data-jid="${esc(j.id)}" title="Kütüphaneye ekle" aria-label="Kütüphaneye ekle">${ic('libAdd', 15)}</button>` : ''}
      <button type="button" class="jb" data-jact="reuse" data-jid="${esc(j.id)}" title="Promptu yeniden kullan" aria-label="Promptu yeniden kullan">${ic('reuse', 15)}</button>
      <button type="button" class="jb del" data-jact="del" data-jid="${esc(j.id)}" title="Listeden kaldır" aria-label="Listeden kaldır">${ic('trash', 15)}</button></div></div>`;
}

export function renderJobs() {
  const track = $('#track');
  if (!track) return;
  let list = visibleJobs();
  if (S.resFilter !== 'all') list = list.filter(j => jobKind(j) === S.resFilter);
  const html = list.map(j => ({ id: j.id, cls: `job${isActive(j) ? ' running' : ''}${j.status === 'error' ? ' error' : ''}`, kind: jobKind(j), h: cardHTML(j) }));
  const cards = [...track.querySelectorAll('.job')];
  const same = cards.length === html.length && cards.every((c, i) => c.dataset.job === html[i].id);
  if (!same) {
    track.innerHTML = html.length ? html.map(x => `<article class="${x.cls}" data-job="${esc(x.id)}" data-kind="${x.kind}">${x.h}</article>`).join('')
      : `<div class="track-empty">${ic('frames', 18)}<span>${S.project ? 'Bu projede henüz sonuç yok.' : 'Henüz sonuç yok — bir şey üret, burada görünsün.'}</span></div>`;
    [...track.querySelectorAll('.job')].forEach((c, i) => { c.dataset.html = html[i].h; });
  } else {
    html.forEach((x, i) => {
      const c = cards[i];
      if (c.dataset.html !== x.h) { c.className = x.cls; c.dataset.kind = x.kind; c.innerHTML = x.h; c.dataset.html = x.h; }
    });
  }
  const all = visibleJobs();
  const run = all.filter(isActive).length;
  $('#jobCount').textContent = all.length;
  $('#runPill').hidden = !run;
  $('#runTxt').textContent = `${run} çalışıyor`;
  const queued = all.filter(j => j.status === 'queued').length;
  const sq = $('#sbQueue');
  if (sq) sq.textContent = run ? `${run - queued} çalışıyor · ${queued} sırada` : 'boşta';
}
R.jobs = renderJobs;

/* ---------- polling ---------- */
export async function loadJobs() {
  clearTimeout(pollT);
  let jobs;
  try { jobs = await api('api/jobs'); } catch (_) { schedule(true); return; }
  if (!Array.isArray(jobs)) jobs = [];
  const prev = Object.fromEntries(S.jobs.map(j => [j.id, j.status]));
  let newImage = false, newVideo = false;
  for (const j of jobs) {
    const p = j.progress;
    if (isActive(j) && p && p.eta != null) eta[j.id] = { eta: p.eta, at: Date.now() };
    if (prev[j.id] && prev[j.id] !== 'done' && j.status === 'done' && !j.parent) {
      toast(`${tagOf(j)} tamamlandı`);
      if (jobKind(j) === 'image') newImage = true; else newVideo = true;
    }
    if (prev[j.id] && prev[j.id] !== 'error' && j.status === 'error' && !j.parent) toast(`${tagOf(j)} başarısız: ${j.error || ''}`, true);
  }
  const changed = JSON.stringify(jobs) !== JSON.stringify(S.jobs);
  S.jobs = jobs;
  if (changed) {
    renderJobs();
    if (newImage || !R._gInit) { R.g && R.g(); R._gInit = true; }
    if (newVideo) R.v && R.v();
    R.projectsRefresh && R.projectsRefresh();
  }
  lastActive = jobs.some(isActive);
  schedule(lastActive);
}
function schedule(active) {
  clearTimeout(pollT);
  if (document.hidden) return;
  pollT = setTimeout(loadJobs, active ? 2000 : 15000);
}
R.pollSoon = () => { clearTimeout(pollT); pollT = setTimeout(loadJobs, 600); };

function tickEta() {
  for (const el of $$('[data-eta]')) {
    const e = eta[el.dataset.eta];
    if (!e) continue;
    const left = e.eta - (Date.now() - e.at) / 1000;
    el.textContent = 'kalan ' + fmtEta(left);
  }
}

/* ---------- actions ---------- */
async function toLibrary(j) {
  const item = await api('api/library/from_job', { id: j.id, folder: S.folder });
  if (item && item.id) { S.library = [item, ...S.library.filter(a => a.id !== item.id)]; renderLib(); }
  return item;
}
export async function jobAct(act, j) {
  if (!j) return;
  const m = jobMedia(j);
  try {
    if (act === 'dl') {
      if (!m) return;
      download(m.url, m.name || `h3_${j.id}.${m.kind === 'video' ? 'mp4' : 'png'}`);
      toast('İndiriliyor');
    } else if (act === 'lib') { const it = await toLibrary(j); toast(`Kütüphaneye eklendi · ${it.name}`); }
    else if (act === 'reuse') R.reuse(j);
    else if (act === 'tovid') { const it = await toLibrary(j); R.lightboxClose && R.lightboxClose(); R.useAsFirstFrame(it.id); }
    else if (act === 'ext') { const it = await toLibrary(j); R.lightboxClose && R.lightboxClose(); R.useForExtend(it.id); }
    else if (act === 'del') {
      const card = $(`.job[data-job="${CSS.escape(j.id)}"]`);
      if (card) card.classList.add('out');
      await api('api/jobs/delete', { id: j.id });
      S.jobs = S.jobs.filter(x => x.id !== j.id && x.parent !== j.id);
      setTimeout(() => { renderJobs(); R.g && R.g(); R.v && R.v(); }, 260);
      toast('Sonuç listeden kaldırıldı · dosyası Drive\'daki çıktılarda duruyor');
    }
  } catch (e) { toast(e.message, true); }
}
R.jobAct = jobAct;

export function initJobs() {
  $('#resFilter').innerHTML = seg('resFilter', [{ v: 'all', l: 'Tümü' }, { v: 'image', l: 'Görsel' }, { v: 'video', l: 'Video' }], S.resFilter, 'sm');
  document.addEventListener('click', e => {
    let el;
    if ((el = e.target.closest('[data-jact]'))) { e.stopPropagation(); jobAct(el.dataset.jact, S.jobs.find(j => j.id === el.dataset.jid)); return; }
    if ((el = e.target.closest('[data-lbjob]'))) {
      const which = el.dataset.lblist;
      let list = visibleJobs().filter(j => j.status === 'done' && jobMedia(j));
      if (S.resFilter !== 'all' && which === 'results') list = list.filter(j => jobKind(j) === S.resFilter);
      if (which === 'image') list = list.filter(j => jobKind(j) === 'image');
      if (which === 'video') list = list.filter(j => jobKind(j) === 'video');
      R.lightbox(list.map(j => ({ type: 'job', j })), Math.max(0, list.findIndex(j => j.id === el.dataset.lbjob)));
      return;
    }
    if (e.target.closest('#colBtn')) { $('#strip').classList.toggle('collapsed'); }
  });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) loadJobs(); else clearTimeout(pollT); });
  setInterval(tickEta, 1000);
  HOOK.resFilter = () => renderJobs();
  renderJobs();
  loadJobs();
}
