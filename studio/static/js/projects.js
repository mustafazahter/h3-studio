// Projeler: list / create / rename / delete; opening a project filters the library and results.
import { $, $$, S, R, esc, api, toast, ask, confirmBox, store, fmtAgo, assetById, thumbUrl } from './core.js';
import { ic } from './icons.js';
import { artFor, renderLib } from './library.js';

function applyList(res) {
  if (Array.isArray(res)) S.projects = res;
  else if (res && Array.isArray(res.projects)) S.projects = res.projects;
  else if (res && res.id) S.projects = [res, ...S.projects.filter(p => p.id !== res.id)];
}
export async function loadProjects() {
  try { applyList(await api('api/projects')); } catch (_) { /* keep */ }
  if (S.project && !S.projects.some(p => p.id === S.project)) S.project = null;
  renderProjects();
  renderProjBtn();
}
function counts(p) {
  const items = p.folder ? S.library.filter(a => a.folder === p.folder) : [];
  const jobs = S.jobs.filter(j => (p.jobs || []).includes(j.id) || j.project === p.id).length;
  const runs = (p.film_runs || p.runs || []).length;
  return { items, jobs, runs };
}
export function renderProjects() {
  const g = $('#pgrid');
  if (!g) return;
  g.innerHTML = `<button type="button" class="pnew" id="newProj2"><span class="pi">${ic('plus', 20)}</span>Yeni proje<span class="mono faint">dizi · radyo tiyatrosu · görsel roman · lookbook</span></button>` +
    S.projects.map(p => {
      const c = counts(p);
      const cov = c.items.filter(a => a.kind !== 'audio').slice(0, 3);
      const covers = cov.length ? cov.map(a => `<span class="fr">${artFor(a)}</span>`).join('') : `<span class="fr empty">${ic('folder', 22)}</span>`;
      return `<div class="pcard ${S.project === p.id ? 'on' : ''}" data-proj="${esc(p.id)}">
        <button type="button" class="pcov" data-popen="${esc(p.id)}" aria-label="${esc(p.name)} projesini aç">${covers}</button>
        <div class="pbody"><div class="ptop">${p.type ? `<span class="tag">${esc(p.type)}</span>` : '<span class="tag">proje</span>'}${S.project === p.id ? '<span class="tag steel">açık</span>' : ''}<span class="spacer"></span>
          <button type="button" class="mini sq" data-pren="${esc(p.id)}" title="Yeniden adlandır" aria-label="Yeniden adlandır">${ic('pencil', 13)}</button>
          <button type="button" class="mini sq" data-pdel="${esc(p.id)}" title="Sil" aria-label="Sil">${ic('trash', 13)}</button></div>
          <h4>${esc(p.name)}</h4><p>${c.items.length} öğe · ${c.jobs} sonuç · ${c.runs} film${p.updated || p.created ? ` · ${fmtAgo(p.updated || p.created)}` : ''}</p>
          <button type="button" class="btn ${S.project === p.id ? 'btn-soft' : 'btn-ink'} popen" data-popen="${esc(p.id)}">${S.project === p.id ? ic('x', 14) + 'Projeyi kapat' : ic('open', 14) + 'Aç'}</button></div></div>`;
    }).join('');
}
export function renderProjBtn() {
  const p = S.project && S.projects.find(x => x.id === S.project);
  $('#projName').textContent = p ? p.name : 'Tüm çalışmalar';
  $('#projKind').textContent = p ? 'proje' : 'proje yok';
  document.body.classList.toggle('in-proj', !!p);
  const m = $('#projMenu');
  m.innerHTML = `<button type="button" class="sel-opt ${!p ? 'on' : ''}" data-popen=""><span class="led"></span><span class="ot">Tüm çalışmalar</span>${ic('check', 14)}</button>` +
    S.projects.map(x => `<button type="button" class="sel-opt ${p && p.id === x.id ? 'on' : ''}" data-popen="${esc(x.id)}"><span class="led"></span><span class="ot">${esc(x.name)}</span>${ic('check', 14)}</button>`).join('') +
    `<div class="menu-sep"></div><button type="button" class="sel-opt" id="newProj3"><span class="led"></span><span class="ot">${ic('plus', 13)} Yeni proje</span></button>`;
}
export function openProject(id) {
  const prev = S.project;
  S.project = id || null;
  store.set('h3s-project', S.project);
  const p = S.project && S.projects.find(x => x.id === S.project);
  S.folder = p && p.folder ? p.folder : (prev ? null : S.folder);
  renderLib(); R.jobs && R.jobs(); R.g && R.g(); R.v && R.v();
  renderProjects(); renderProjBtn();
  toast(p ? `“${p.name}” açıldı · kütüphane ve sonuçlar bu projeye göre süzülüyor` : 'Tüm çalışmalar gösteriliyor');
}
async function create() {
  const name = await ask('Yeni proje', 'Proje adı', 'Adsız proje', 'Oluştur');
  if (!name) return;
  try {
    const known = new Set(S.projects.map(x => x.id));
    const res = await api('api/projects', { action: 'create', name });
    applyList(res);
    const p = (res && res.id) ? res : S.projects.find(x => !known.has(x.id)) || S.projects.find(x => x.name === name);
    if (p) { await R.reloadLibrary?.(); openProject(p.id); } else renderProjects();
  } catch (e) { toast(e.message, true); }
}
export function initProjects() {
  S.project = store.get('h3s-project', null);
  R.projectsRefresh = renderProjects;
  document.addEventListener('click', async e => {
    const T = e.target;
    let el;
    if (T.closest('#newProj,#newProj2,#newProj3')) { $('#projWrap').classList.remove('open'); create(); return; }
    if (T.closest('#projBtn')) {
      const w = $('#projWrap'), m = $('#projMenu');
      w.classList.toggle('open');
      // keep the menu inside the screen on narrow layouts
      m.style.left = '';
      const over = m.getBoundingClientRect().right - (innerWidth - 12);
      if (over > 0) m.style.left = `${-over}px`;
      return;
    }
    if (!T.closest('#projWrap')) $('#projWrap')?.classList.remove('open');
    if ((el = T.closest('[data-popen]'))) {
      $('#projWrap').classList.remove('open');
      const id = el.dataset.popen;
      openProject(id && id === S.project && el.classList.contains('popen') ? null : id || null);
      return;
    }
    if ((el = T.closest('[data-pren]'))) {
      const p = S.projects.find(x => x.id === el.dataset.pren);
      const name = await ask('Projeyi yeniden adlandır', 'Proje adı', p.name);
      if (!name) return;
      try { applyList(await api('api/projects', { action: 'rename', id: p.id, name })); p.name = name; renderProjects(); renderProjBtn(); toast('Proje yeniden adlandırıldı'); } catch (err) { toast(err.message, true); }
      return;
    }
    if ((el = T.closest('[data-pdel]'))) {
      const p = S.projects.find(x => x.id === el.dataset.pdel);
      if (!(await confirmBox('Projeyi sil', `“${p.name}” silinecek. Kütüphanedeki dosyalar ve sonuçlar silinmez.`))) return;
      try {
        applyList(await api('api/projects', { action: 'delete', id: p.id }));
        S.projects = S.projects.filter(x => x.id !== p.id);
        if (S.project === p.id) openProject(null); else { renderProjects(); renderProjBtn(); }
        toast('Proje silindi');
      } catch (err) { toast(err.message, true); }
    }
  });
  loadProjects();
}
