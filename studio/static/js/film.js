// Film Ajanı: templates, plan/start/stop/revise, production line, storyboard approval, scene list.
import { $, $$, S, R, esc, api, toast, assetById, viewUrl, fmtAgo, fmtEta, store, copyText, trUpper, saveFormSoon, download, feat } from './core.js';
import { ic } from './icons.js';
import { seg, sel, rng, grp, out, swrow, HOOK, setSw, syncRange, hint } from './controls.js';
import { artFor, pickAsset, place, renderLib } from './library.js';

export const DEFAULT_PREFIX = `photoreal, natural contre-jour light, physical cine lens (35 / 50 / 85 mm), 180° shutter, pore-level skin texture, Hollywood-level acting, real-world physics, strict continuity of characters, wardrobe, props and state between shots, 24fps.
audio: ambient SFX + dialogue, music optional, no subtitles.`;
const PIPE = [['plan', 'Plan'], ['character_sheet', 'Karakter sayfası'], ['keyframes', 'Referans kareler'], ['storyboard_approval', 'Storyboard onayı'], ['shots', 'Video çekimleri'], ['join_audio', 'Birleştirme / ses']];
const ROLE = { character: ['Karakter', 'user'], location: ['Mekân', 'pin'], product: ['Ürün', 'tagI'] };
const SHOT_ST = {
  waiting: ['Bekliyor', 'wait', ''], queued: ['Bekliyor', 'wait', ''], prompting: ['Prompt hazırlanıyor', 'prep', 'spinner'], rewriting: ['Prompt hazırlanıyor', 'prep', 'spinner'],
  frame: ['Kare üretiliyor', 'frame', 'spinner'], video: ['Video üretiliyor', 'vid', 'video'], generating: ['Video üretiliyor', 'vid', 'video'],
  done: ['Tamam', 'ok', 'check'], error: ['Hata', 'err', 'warn'], skipped: ['Atlandı', 'wait', ''],
};
const ACTIVE = ['planning', 'running', 'waiting_approval'];
let runObj = null;       // full current run
let pollT = null;
const regenBusy = new Set();
let lastRaw = '';

const curRun = () => runObj;
const isRunning = r => r && ACTIVE.includes(r.status);

/* ---------- server run -> view model ----------
   The server keeps stages as [{id, label, status}], the plan as scenes -> prompts -> cuts, and per-shot state in
   shots[] {id, scene, seconds, prompt_data, status, frame {asset, thumb, approved}, video {url}, text}. The
   renderers below read one flat shape; this folds the server's shape into it (and leaves an already-flat run alone). */
const relUrl = u => (typeof u === 'string' && u[0] === '/' && u[1] !== '/' ? u.slice(1) : u);
function normRun(r) {
  if (!r || typeof r !== 'object') return r;
  const o = { ...r };
  const opts = r.options || {};
  o.aspect = r.aspect || opts.aspect; o.resolution = r.resolution || opts.resolution;
  if (Array.isArray(r.stages)) { o.stages = {}; r.stages.forEach(x => { o.stages[x.id] = x.status; }); }
  if (r.final && r.final.url) o.final = { ...r.final, url: relUrl(r.final.url) };
  if (Array.isArray(r.shots) && r.shots.length && typeof r.shots[0] === 'object' && r.plan && Array.isArray(r.plan.scenes)) {
    const names = {};
    (r.plan.characters || []).forEach(c => { names[c.id] = c.name || c.id; });
    const view = sh => {
      const pd = sh.prompt_data || {};
      const fr = sh.frame || {};
      const cuts = (pd.cuts || []).map(c => (typeof c === 'string' ? c : { shot: c.shot || '', action: c.action || '', dialogue: c.dialogue || [] }));
      return { id: String(sh.id), seconds: sh.seconds ?? pd.seconds, status: sh.status, status_label: sh.status_label,
        characters: (pd.characters || []).map(c => names[c] || c).join(', '), scene_text: pd.scene || '', cuts,
        audio: pd.audio || '', end_state: pd.end_state || '', text: sh.text || '', transition: sh.transition,
        frame: fr.thumb ? relUrl(fr.thumb) : null, approved: !!fr.approved, frame_status: sh.frame && !fr.thumb && sh.status === 'frame' ? 'running' : '',
        video: sh.video && sh.video.url ? relUrl(sh.video.url) : null };
    };
    const byScene = {};
    r.shots.forEach(sh => { (byScene[sh.scene] = byScene[sh.scene] || []).push(view(sh)); });
    const scenes = r.plan.scenes.map((sc, si) => {
      const n = sc.number ?? si + 1;
      return { n, title: sc.description || sc.title || '', continuity: [sc.location, sc.music].filter(Boolean), prompts: byScene[n] || [] };
    });
    const plan = { ...r.plan, scenes };
    if (r.plan.source === 'default' || r.template === 'default') {
      plan.segments = scenes.flatMap(sc => sc.prompts.map(p => ({ ...p, title: sc.title, summary: (p.cuts[0] && p.cuts[0].action) || sc.title })));
    }
    o.plan = plan;
  }
  return o;
}

/* ---------- inspector ---------- */
export function buildFilmInspector() {
  const f = S.f;
  const MOT = [{ v: 'off', l: 'Kapalı', s: 'dram' }, { v: 'low', l: 'Düşük' }, { v: 'mid', l: 'Orta' }, { v: 'high', l: 'Yüksek' }];
  const max = f.tpl === 'default' ? 60 : 180;
  if (f.dur > max) f.dur = max;
  const plannerOpts = [{ v: 'gemini', l: 'Gemini', s: 'API' }, { v: 'openai', l: 'OpenAI uyumlu', s: 'uç nokta' }, { v: 'local', l: 'Yerel', s: '9B', dis: feat('rewriter_local').ok ? '' : 'Yerel planlayıcı için yerel prompt modeli kurulu değil — Colab ① hücresinde “Yerel prompt iyileştirici” seçeneğini işaretle.' }];
  const el = $('[data-ip="film"]');
  if (!el) return;
  el.innerHTML = `<div class="ib">` +
    `<div class="sect first">Plan</div>` +
    grp('Toplam süre', rng('f.dur', 10, max, 5, f.dur, 'sn') + `<div class="ticks"><span>10</span><span>${max} sn</span></div>`, { right: out('f.dur', `${f.dur} sn`), hint: f.tpl === 'default' ? 'Varsayılan şablonda en fazla 60 sn.' : 'Çekimler en fazla 15 sn; sahneler otomatik bölünür.' }) +
    grp('Planlayıcı', seg('f.planner', plannerOpts, f.planner, 'tall')) +
    grp('En-boy oranı', seg('f.ar', ['16:9', '9:16', '1:1', '21:9'], f.ar, 'mono-l')) +
    grp('Çözünürlük', seg('f.res', ['480P', '720P', '1080P'], f.res, 'mono-l')) +
    grp('Hareket yoğunluğu', seg('f.motion', MOT, f.motion, 'tall')) +
    `<div class="sect">Üretim hattı · isteğe bağlı</div>` +
    grp('',
      swrow('f.keys', 'Önce referans kareleri üret', 'Görsel motoru her çekim için referanslardan bir anahtar kare üretir', f.keys) +
      swrow('f.sb', 'Storyboard oluştur ve onay bekle', 'Kareler onaylanmadan video üretilmez · anahtar kareler gerekir', f.sb && f.keys, { dis: f.keys ? '' : 'Önce “referans kareleri üret” seçeneğini aç' }) +
      `<div class="swrow col" data-row="f.use"><div class="lbl">Kareleri kullan</div>${seg('f.use', [{ v: 'first_frame', l: 'İlk kare olarak', s: 'I2VA' }, { v: 'reference', l: 'Referans olarak', s: 'Ref2VA' }], f.use, 'tall' + (f.keys ? '' : ' dis'))}</div>` +
      swrow('f.char', 'Karakter sayfası üret', 'Referanslardan tutarlı karakter sayfası; her çekimde kullanılır', f.char)) +
    grp('Sahneler arası geçiş', seg('f.trans', [{ v: 'cut', l: 'Kesme' }, { v: 'extend', l: 'Uzatma', s: 'hareket bağlamı' }, { v: 'auto', l: 'Otomatik' }], f.trans, 'tall')) +
    grp('Müzik', seg('f.music', [{ v: 'none', l: 'Yok' }, { v: 'per_scene', l: 'Sahne başına' }, { v: 'whole_film', l: 'Tek parça', s: 'tüm film' }], f.music, 'tall')) +
    grp('', swrow('f.dialog', 'Diyalog', 'Replikler karakter sesleriyle üretilir', f.dialog) + swrow('f.level', 'Son birleştirmede ses dengeleme', 'Sahneler arası ses seviyesi −14 LUFS’e eşitlenir', f.level)) +
    `</div><div class="if"><div class="sumrow"><span>Plan</span><b data-sum="f.plan"></b></div><div class="sumrow"><span>Aşamalar</span><b data-sum="f.stages"></b></div><div class="sumrow"><span>Tahmini süre</span><b data-sum="f.eta"></b></div></div>`;
}

const pipeEnabled = k => k === 'character_sheet' ? S.f.char : k === 'keyframes' ? S.f.keys : k === 'storyboard_approval' ? (S.f.keys && S.f.sb) : true;
function stageState(k, r) {
  if (!r) return pipeEnabled(k) ? 'wait' : 'skip';
  const st = r.stages && r.stages[k];
  const map = { done: 'ok', ok: 'ok', running: 'run', waiting: 'wait', pending: 'wait', hold: 'hold', skipped: 'skip', skip: 'skip', error: 'err' };
  if (st) {
    let v = map[st.status || st] || 'wait';
    if (k === 'storyboard_approval' && v === 'run' && r.status === 'waiting_approval') v = 'hold';
    // a stopped / failed run leaves its last stage marked running on the server
    if ((v === 'run' || v === 'hold') && !isRunning(r)) return r.status === 'error' ? 'err' : 'wait';
    return v;
  }
  if (k === 'plan') return r.status === 'planning' ? 'run' : r.plan ? 'ok' : 'wait';
  const opts = r.options || {};
  const en = k === 'character_sheet' ? opts.character_sheet : k === 'keyframes' ? opts.keyframes : k === 'storyboard_approval' ? opts.storyboard : true;
  if (!en) return 'skip';
  if (r.status === 'done') return 'ok';
  if (k === 'storyboard_approval' && r.status === 'waiting_approval') return 'hold';
  return 'wait';
}
function allPrompts(r) {
  const p = r && r.plan;
  if (!p) return [];
  if (Array.isArray(p.scenes)) return p.scenes.flatMap(s => (s.prompts || s.shots || []).map(x => ({ ...x, scene: s })));
  if (Array.isArray(p.segments)) return p.segments.map((s, i) => ({ ...s, id: s.id || String(i + 1) }));
  return [];
}
function stageStat(k, st, r) {
  const L = { ok: 'Tamam', wait: 'Bekliyor', run: 'Sürüyor', hold: 'Onay bekleniyor', skip: 'Atlandı', err: 'Hata' }[st];
  const ps = allPrompts(r);
  if (k === 'plan' && st === 'ok' && r && r.plan) { const sc = (r.plan.scenes || []).length; return sc ? `${sc} sahne · ${ps.length} çekim` : `${ps.length} bölüm`; }
  if (k === 'shots' && r && (st === 'run' || st === 'ok')) return `${ps.filter(p => p.status === 'done').length}/${ps.length} çekim`;
  if (k === 'keyframes' && r && st === 'run') return `${ps.filter(p => p.frame).length}/${ps.length} kare`;
  if (k === 'join_audio' && st === 'wait') return S.f.level ? 'dengeleme açık' : 'Bekliyor';
  return L;
}
function renderPipe() {
  const r = curRun();
  $('#pipe').innerHTML = PIPE.map(([k, l], i) => {
    const st = stageState(k, r);
    return `<div class="pst ${st}"><span class="pnode">${st === 'ok' ? ic('check', 13) : st === 'skip' ? ic('x', 11) : st === 'err' ? ic('warn', 12) : String(i + 1).padStart(2, '0')}</span><span class="wire"><b></b></span><span class="pname">${l}</span><span class="pstat">${esc(stageStat(k, st, r))}</span></div>`;
  }).join('');
}

/* ---------- storyboard ---------- */
const frameUrl = p => (p.frame ? viewUrl(p.frame) : '');
function renderSB() {
  const r = curRun();
  const ps = allPrompts(r);
  const sbOn = r ? !!(r.options && r.options.storyboard) : S.f.keys && S.f.sb;
  const waiting = r && r.status === 'waiting_approval';
  const frames = ps.filter(p => frameUrl(p) || (r && r.options && r.options.keyframes));
  $('#sb').classList.toggle('locked', !sbOn);
  if (!r || !frames.length) {
    $('#sb').innerHTML = `<div class="sb-empty">${ic('frames', 20)}<div><b>${r ? 'Anahtar kareler kapalı' : 'Henüz plan yok'}</b><p>${r ? 'Bu çalışmada anahtar kare üretilmiyor; çekimler doğrudan referanslardan üretilir.' : '“Önce referans kareleri üret” açıksa her çekim için bir kare burada belirir; “Storyboard … onay bekle” ile video öncesi onay istenir.'}</p></div></div>`;
    $('#sbMeta').textContent = r ? '0 kare' : 'plan bekleniyor';
    return;
  }
  const appr = frames.filter(p => p.approved).length;
  $('#sb').innerHTML = frames.map(p => {
    const u = frameUrl(p);
    const busy = regenBusy.has(p.id) || p.frame_status === 'running';
    return `<div class="sbf ${p.approved ? 'approved' : ''} ${busy ? 'busy' : ''}" data-frame="${esc(p.id)}">
      <div class="sbimg" ${u ? `data-lbframe="${esc(p.id)}"` : ''}>${u ? `<div class="art"><img src="${esc(u)}" alt="" loading="lazy"></div>` : `<div class="art art-run"><span class="spin">${ic('spinner', 18)}</span></div>`}<span class="shotno">${esc(p.id)}</span>${p.seconds ? `<span class="shotdur">${p.seconds} sn</span>` : ''}<span class="regen"></span><span class="okmark">${ic('check', 12)}</span></div>
      <div class="sbf-b"><span class="st-t">${p.approved ? ic('check', 12) + 'Onaylandı' : sbOn ? ic('clock', 13) + 'Onay bekliyor' : 'Anahtar kare'}</span><span class="spacer"></span>
        <span class="sbf-act">${p.approved || !u ? '' : `<button type="button" class="mini ink" data-approve="${esc(p.id)}">${ic('check', 12)}Onayla</button>`}${u ? `<button type="button" class="mini sq" data-regen="${esc(p.id)}" title="Bu kareyi yeniden üret" aria-label="Bu kareyi yeniden üret">${ic('refresh', 13)}</button>` : ''}</span></div></div>`;
  }).join('') + `<div class="sb-all"><div><b>Onay</b><p>${sbOn ? (waiting ? 'Video çekimleri onaydan sonra başlar.' : 'Onay adımı açık.') : 'Onay adımı kapalı — kareler yalnızca önizleme.'}</p></div><div class="big mono">${appr}/${frames.length}</div><button type="button" class="mini ${sbOn ? 'ink' : ''}" id="approveAll" ${sbOn && appr < frames.length ? '' : 'disabled'}>${ic('check', 12)}Tümünü onayla</button></div>`;
  $('#sbMeta').textContent = `${frames.length} kare · ${sbOn ? (waiting ? 'onay bekleniyor' : `${appr} onaylı`) : 'onaysız devam'}`;
}

/* ---------- scenes ---------- */
const doneKey = id => `h3s-done-${id}`;
function stPill(status, p) {
  const [l, cls, icn] = SHOT_ST[status] || SHOT_ST.waiting;
  return `<span class="st ${cls}">${icn ? ic(icn, 12) : ''}${l}</span>${cls === 'vid' && p != null ? `<div class="shot-bar"><i style="transform:scaleX(${Math.max(0.03, p / 100)})"></i></div>` : ''}`;
}
function cutHTML(c, i) {
  if (typeof c === 'string') return `<span class="cut"><b>CUT ${i + 1}</b>${esc(c)}</span>`;
  if (c.action) return `<span class="cut cut-l"><b>CUT ${i + 1}</b><span>${esc(c.shot || '')}</span><em>${esc(c.action)}${(c.dialogue || []).map(d => ` “${esc(d.line || '')}”`).join('')}</em></span>`;
  return `<span class="cut"><b>CUT ${i + 1}</b>${esc(c.shot || c.type || '')} <span class="mono">${esc(c.lens || '')}</span>${c.move || c.movement ? ' · ' + esc(c.move || c.movement) : ''}</span>`;
}
export function promptText(p) {
  if (p.text) return p.text;
  const prefix = (curRun() && curRun().style_prefix) || S.f.prefix || DEFAULT_PREFIX;
  const cuts = (p.cuts || []).map((c, i) => `CUT ${i + 1}: ${typeof c === 'string' ? c : [c.shot || c.type, c.lens, c.move || c.movement].filter(Boolean).join(', ')}`).join('\n');
  return `${prefix}\n\nCharacters: ${p.characters || ''}\nScene: ${p.scene_text || p.blocking || (typeof p.scene === 'string' ? p.scene : '') || ''}\n${cuts}`.trim();
}
function renderScenes() {
  const r = curRun();
  const isDef = S.f.tpl === 'default';
  $('[data-pane="film"]').classList.toggle('tpl-def', isDef);
  if (!r || !r.plan) {
    const empty = `<div class="f-empty">${ic('clap', 22)}<div><b>Henüz plan yok</b><p>Fikrini ya da senaryonu aşağıya yaz, referansları ekle ve “Planı oluştur”a bas. Planlayıcı ${isDef ? 'filmi ≤ 15 sn’lik bölümlere' : 'sahneleri 15 sn’lik promptlara (Karakterler → Sahne → CUT 1/2/3)'} ayırır.</p></div></div>`;
    $('#scenes').innerHTML = empty; $('#defRows').innerHTML = empty;
    $('#shotMeta').textContent = '—'; $('#defMeta').textContent = '—';
    return;
  }
  const done = new Set(store.get(doneKey(r.id), []));
  const scenes = r.plan.scenes || [];
  const ps = allPrompts(r);
  const total = ps.reduce((a, p) => a + (+p.seconds || 0), 0);
  $('#shotMeta').textContent = `${scenes.length} sahne · ${ps.length} çekim · ${total} sn`;
  $('#scenes').innerHTML = scenes.map((sc, si) => {
    const n = sc.n ?? si + 1;
    const shots = sc.prompts || sc.shots || [];
    return `<div class="scene ${done.has(String(n)) ? 'done' : ''}" data-scene="${esc(n)}">
      <div class="scene-h"><span class="sn">Sahne ${esc(n)}</span><h4>${esc(sc.title || '')}</h4><span class="mono faint">${shots.length} çekim · ${shots.reduce((a, b) => a + (+b.seconds || 0), 0)} sn</span><span class="spacer"></span><button type="button" class="done-btn ${done.has(String(n)) ? 'on' : ''}" data-done="${esc(n)}" role="checkbox" aria-checked="${done.has(String(n))}"><span class="cbox ${done.has(String(n)) ? 'on' : ''}">${ic('check', 10)}</span>Tamamlandı</button></div>
      ${(sc.continuity || []).length ? `<div class="cont"><span class="kick">Süreklilik</span>${sc.continuity.map(c => `<span class="cchip">${esc(c)}</span>`).join('')}</div>` : ''}
      ${shots.map(sh => `<div class="shot" data-shot="${esc(sh.id)}">
        <div class="shot-id"><b>${esc(sh.id)}</b><span>${sh.seconds ? sh.seconds + ' sn' : ''}</span></div>
        <dl class="sl"><dt>Karakterler</dt><dd>${esc(sh.characters || '—')}</dd><dt>Sahne</dt><dd>${esc(sh.scene_text || sh.blocking || (typeof sh.scene === 'string' ? sh.scene : '') || '—')}</dd><dt>Çekimler</dt><dd><div class="cuts">${(sh.cuts || []).map(cutHTML).join('')}</div></dd></dl>
        <div class="shot-r"><span class="stw">${stPill(sh.status, sh.progress)}</span><button type="button" class="mini" data-copy="${esc(sh.id)}">${ic('copy', 12)}Kopyala</button></div>
      </div>`).join('')}
    </div>`;
  }).join('');
  const segs = r.plan.segments || [];
  let t0 = 0;
  const fmt = s => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`;
  $('#defMeta').textContent = `${segs.length} bölüm · ${segs.reduce((a, s) => a + (+s.seconds || 0), 0)} sn · otomatik birleştirme`;
  $('#defRows').innerHTML = segs.map((s, i) => {
    const a = t0; t0 += +s.seconds || 0;
    const u = frameUrl(s);
    return `<div class="segrow" data-shot="${esc(s.id || i + 1)}"><span class="mono faint">${String(i + 1).padStart(2, '0')}</span><span class="seg-th">${u ? `<img src="${esc(u)}" alt="">` : ic('film', 16)}</span><div class="seg-tx"><b>${esc(s.title || s.beat || `Bölüm ${i + 1}`)}</b><p title="${esc(s.summary || s.description || s.prompt || '')}">${esc(s.summary || s.description || s.prompt || '')}</p></div><span class="mono seg-t">${fmt(a)}–${fmt(t0)}</span><span class="stw">${stPill(s.status, s.progress)}</span><button type="button" class="mini sq" data-copy="${esc(s.id || i + 1)}" title="Kopyala" aria-label="Kopyala">${ic('copy', 12)}</button></div>`;
  }).join('');
}

function renderFinal() {
  const r = curRun();
  const box = $('#filmFinal');
  const fin = r && r.final;
  const url = fin ? (fin.full_video ? viewUrl(`outputs/${fin.full_video}`) : fin.video ? viewUrl(fin.video) : viewUrl(fin.url) || '') : '';
  box.hidden = !url;
  if (!url) { box.innerHTML = ''; return; }
  box.innerHTML = `<div class="ff-th" data-lbfinal>${fin.thumb ? `<img src="${esc(viewUrl(fin.thumb))}" alt="">` : `<video src="${esc(url)}#t=0.5" muted playsinline preload="metadata"></video>`}<span class="jt-play big">${ic('play', 14)}</span></div>
    <div class="ff-tx"><div class="kick">Film hazır</div><b>${esc(r.plan && r.plan.title || (r.idea || '').slice(0, 60))}</b><span class="mono">${r.seconds || ''} sn · ${esc(r.resolution || S.f.res)} · ${esc(r.aspect || S.f.ar)}</span>
      <div class="g-acts"><button type="button" class="btn btn-ink" data-lbfinal>${ic('play', 14)}İzle</button><button type="button" class="btn btn-soft" data-fdl>${ic('download', 15)}İndir</button></div></div>`;
}

function renderRunBar() {
  const r = curRun();
  const opts = S.runs.map(x => ({ v: x.id, l: `${x.title || (x.plan && x.plan.title) || (x.idea || x.instruction || 'Adsız').slice(0, 34)} · ${fmtAgo(x.created)}` }));
  const stTxt = r ? ({ planning: 'Planlanıyor', planned: 'Plan hazır', running: 'Üretim sürüyor', waiting_approval: 'Storyboard onayı bekleniyor', done: 'Tamamlandı', error: 'Hata', stopped: 'Durduruldu' }[r.status] || r.status) : 'Yeni çalışma';
  const last = r && Array.isArray(r.log) && r.log.length ? r.log[r.log.length - 1] : null;
  $('#runBar').innerHTML = `<span class="rb-st ${r ? 'st-' + r.status : ''}"><span class="led ${isRunning(r) ? 'on' : r && r.status === 'done' ? 'plat' : ''}"></span>${esc(stTxt)}</span>
    ${r && r.error ? `<span class="rb-err">${ic('warn', 12)}${esc(r.error)}</span>` : last ? `<span class="rb-log mono" title="${esc(last[1])}">${esc(last[1])}</span>` : '<span class="rb-log"></span>'}
    <span class="spacer"></span>
    ${opts.length ? `<div class="rb-sel">${sel('f.runSel', [{ v: '', l: 'Yeni çalışma' }, ...opts], r ? r.id : '', 'Önceki çalışmalar')}</div>` : ''}`;
  // start / stop button
  const go = $('[data-go="film"]');
  if (go) {
    const running = isRunning(r);
    go.classList.toggle('stop', running);
    const cont = r && r.plan && ['error', 'stopped'].includes(r.status);
    go.innerHTML = running ? `${ic('stop', 14)}<span class="bl">Durdur</span>` : `${ic('play', 14)}<span class="bl">${cont ? 'Üretimi sürdür' : 'Üretimi başlat'}</span>`;
  }
  const rv = $('#reviseBtn'); if (rv) rv.disabled = !r || !r.plan;
}

export function renderFilm() {
  renderRunBar(); renderPipe(); renderFinal(); renderSB(); renderScenes(); renderRefs(); refreshFilm();
}
function renderRefs() {
  $('#fRefs').innerHTML = S.f.refs.map((r, i) => {
    const a = assetById(r.id);
    if (!a) return '';
    const [l, icn] = ROLE[r.role] || ROLE.product;
    return `<span class="fref" data-drop="f:${i}"><span class="ft" data-lbref="${esc(a.id)}">${artFor(a)}</span><button type="button" class="fr-role" data-role="${i}" title="Rolü değiştir">${ic(icn, 11)}<small>${trUpper(l)}</small></button><em title="${esc(a.name)}">${esc(a.name)}</em><button type="button" class="fx" data-clear="f:${i}" aria-label="Kaldır">${ic('x', 11)}</button></span>`;
  }).join('') + `<button type="button" class="fadd" data-drop="f:${S.f.refs.length}" id="fAdd" title="Referans ekle (karakter, mekân, ürün)" aria-label="Referans ekle">${ic('plus', 15)}</button>`;
  const v = $('#fIdea').value;
  $('#fChars').textContent = `${v.length} karakter · tam senaryo da yapıştırabilirsin`;
}

export function refreshFilm() {
  const f = S.f;
  const shots = Math.max(1, Math.ceil(f.dur / 12)), scenes = Math.max(1, Math.round(shots / 1.6));
  const set = (k, v) => $$(`[data-sum="${k}"]`).forEach(e => (e.textContent = v));
  set('f.plan', f.tpl === 'default' ? `~${Math.ceil(f.dur / 10)} bölüm · ${f.dur} sn` : `~${scenes} sahne · ~${shots} çekim · ${f.dur} sn`);
  set('f.stages', `${PIPE.filter(([k]) => pipeEnabled(k)).length}/6 aşama`);
  const per = { '480P': 45, '720P': 80, '1080P': 150 }[f.res] || 80;
  set('f.eta', fmtEta(per * (f.dur / 10) * 1.1 + (f.keys ? shots * 30 : 0) + (f.char ? 40 : 0) + 30));
  if (!curRun()) renderPipe();
}

/* ---------- API actions ---------- */
function planBody() {
  const f = S.f;
  return {
    template: f.tpl, idea: $('#fIdea').value.trim(), tray: f.refs.map(r => ({ id: r.id, role: r.role })), seconds: f.dur, planner: f.planner,
    style_prefix: f.tpl === 'shotlist' ? ($('#prefixTa').value.trim() || DEFAULT_PREFIX) : '',
    options: { keyframes: f.keys, storyboard: f.keys && f.sb, keyframe_use: f.use, character_sheet: f.char, transition: f.trans, music: f.music, dialogue: f.dialog, audio_level: f.level },
    resolution: f.res, aspect: f.ar, intensity: f.motion, project: S.project,
  };
}
async function setRun(r) {
  if (!r) { runObj = null; S.run = null; renderFilm(); return; }
  lastRaw = JSON.stringify(r);
  r = normRun(r);
  runObj = r; S.run = r.id;
  const i = S.runs.findIndex(x => x.id === r.id);
  if (i >= 0) S.runs[i] = r; else S.runs.unshift(r);
  renderFilm();
}
export async function plan() {
  const b = planBody();
  if (!b.idea) { toast('Önce fikrini ya da senaryonu yaz', true); $('#fIdea').focus(); return null; }
  const btn = $('#planBtn');
  btn.classList.add('busy'); btn.disabled = true;
  $('#scenes').classList.add('dim'); $('#defRows').classList.add('dim');
  runObj = { status: 'planning', options: b.options, stages: { plan: 'running' } };
  renderPipe();
  try {
    const r = await api('api/film/plan', b);
    await setRun(r);
    const ps = allPrompts(r);
    toast(r.plan && r.plan.scenes ? `Plan hazır · ${r.plan.scenes.length} sahne · ${ps.length} çekim` : `Plan hazır · ${ps.length} bölüm`);
    schedule(true);
    return r;
  } catch (e) { toast(e.message, true); runObj = S.runs.find(x => x.id === S.run) || null; renderFilm(); return null; }
  finally { btn.classList.remove('busy'); btn.disabled = false; $('#scenes').classList.remove('dim'); $('#defRows').classList.remove('dim'); }
}
export async function filmGo() {
  const r = curRun();
  if (isRunning(r)) {
    try { await api('api/film/stop', { run_id: r.id }); toast('Durdurma isteği gönderildi · mevcut çekim bitince durur'); loadRun(); } catch (e) { toast(e.message, true); }
    return;
  }
  let run = r;
  // error / stopped runs resume with the same plan (finished shots are kept); a new plan only via “Planı oluştur”
  const resume = !!(run && run.plan && ['error', 'stopped'].includes(run.status));
  if (!run || !run.plan || run.status === 'done') {
    run = await plan();
    if (!run) return;
  }
  try {
    const s = await api('api/film/start', { run_id: run.id });
    await setRun(s && s.id ? s : { ...run, status: 'running' });
    toast(resume ? 'Üretim kaldığı yerden sürüyor · biten çekimler korunur' : 'Üretim başladı · ' + (S.f.keys ? 'önce anahtar kareler' : 'doğrudan video çekimleri'));
    schedule(true);
  } catch (e) { toast(e.message, true); }
}
export async function loadRuns() {
  try { const list = await api('api/film/runs'); S.runs = Array.isArray(list) ? list : []; } catch (_) { /* offline */ }
  if (!S.run && S.runs.length) S.run = S.runs[0].id;
  if (S.run) await loadRun(); else renderFilm();
}
export async function loadRun() {
  clearTimeout(pollT);
  if (!S.run) { schedule(false); return; }
  try {
    const raw = await api(`api/film/run?id=${encodeURIComponent(S.run)}`);
    const txt = JSON.stringify(raw);
    const changed = txt !== lastRaw;
    lastRaw = txt;
    const r = normRun(raw);
    runObj = r;
    const i = S.runs.findIndex(x => x.id === r.id);
    if (i >= 0) S.runs[i] = r; else S.runs.unshift(r);
    if (changed) renderFilm();
  } catch (_) { /* keep last state */ }
  schedule(isRunning(runObj));
}
function schedule(active) {
  clearTimeout(pollT);
  if (document.hidden) return;
  const onTab = S.tab === 'film';
  if (!active && !onTab) return;
  pollT = setTimeout(loadRun, active ? 2500 : 15000);
}

/* ---------- init + events ---------- */
export function initFilm() {
  R.buildFilmInspector = buildFilmInspector;
  R.refreshFilm = refreshFilm;
  R.filmGo = filmGo;
  R.f = renderRefs;
  R.filmTab = () => { loadRuns(); };
  if (!S.f.prefix) S.f.prefix = DEFAULT_PREFIX;
  $('#prefixTa').value = S.f.prefix;
  $('#prefixPrev').textContent = S.f.prefix.split('\n')[0];
  $('#fIdea').value = S.f.idea || '';
  setTpl(S.f.tpl, true);
  Object.assign(HOOK, {
    'f.keys': v => { if (!v) S.f.sb = false; buildFilmInspector(); renderSB(); renderPipe(); },
    'f.sb': () => { renderSB(); renderPipe(); },
    'f.char': () => renderPipe(),
    'f.level': () => renderPipe(),
    'f.runSel': v => { S.run = v || null; if (!v) { setRun(null); } else loadRun(); },
  });
  $('#prefixTa').addEventListener('input', e => { S.f.prefix = e.target.value; $('#prefixPrev').textContent = e.target.value.split('\n')[0]; saveFormSoon(); });
  $('#fIdea').addEventListener('input', e => { S.f.idea = e.target.value; renderRefs(); saveFormSoon(); });
  $('#reviseInp').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); $('#reviseBtn').click(); } });
  document.addEventListener('click', async e => {
    const T = e.target;
    let el;
    if ((el = T.closest('.tpl[data-tpl]'))) { setTpl(el.dataset.tpl); return; }
    if (T.closest('#planBtn')) { plan(); return; }
    if ((el = T.closest('[data-role]'))) {
      const r = S.f.refs[+el.dataset.role];
      const order = ['character', 'location', 'product'];
      r.role = order[(order.indexOf(r.role) + 1) % 3];
      renderRefs(); saveFormSoon();
      return;
    }
    if (T.closest('#fAdd')) { const id = await pickAsset('image', 'Film referansı seç'); if (id) place('f:' + S.f.refs.length, id); return; }
    if ((el = T.closest('[data-done]'))) {
      const r = curRun(); if (!r || !r.id) return;
      const set = new Set(store.get(doneKey(r.id), []));
      const k = String(el.dataset.done);
      set.has(k) ? set.delete(k) : set.add(k);
      store.set(doneKey(r.id), [...set]);
      renderScenes();
      return;
    }
    if ((el = T.closest('[data-copy]'))) {
      const p = allPrompts(curRun()).find(x => String(x.id) === el.dataset.copy);
      if (p) { await copyText(promptText(p)); toast(`Prompt ${p.id} kopyalandı`); }
      return;
    }
    if (T.closest('#copyAll')) {
      const ps = allPrompts(curRun());
      if (!ps.length) return toast('Kopyalanacak prompt yok', true);
      await copyText(ps.map(p => `## ${p.id}\n${promptText(p)}`).join('\n\n'));
      toast(`${ps.length} prompt kopyalandı`);
      return;
    }
    if ((el = T.closest('[data-approve]'))) {
      const r = curRun();
      try { await api('api/film/approve', { run_id: r.id, shot: el.dataset.approve, approve: true }); await loadRun(); } catch (err) { toast(err.message, true); }
      return;
    }
    if (T.closest('#approveAll')) {
      const r = curRun();
      const ps = allPrompts(r).filter(p => !p.approved && frameUrl(p));
      try { for (const p of ps) await api('api/film/approve', { run_id: r.id, shot: p.id, approve: true }); await loadRun(); toast('Tüm kareler onaylandı'); } catch (err) { toast(err.message, true); }
      return;
    }
    if ((el = T.closest('[data-regen]'))) {
      const r = curRun(), id = el.dataset.regen;
      regenBusy.add(id); renderSB();
      try { await api('api/film/regen_frame', { run_id: r.id, shot: id }); toast(`Kare ${id} yeniden üretiliyor`); } catch (err) { toast(err.message, true); }
      setTimeout(() => { regenBusy.delete(id); loadRun(); }, 2500);
      return;
    }
    if (T.closest('#reviseBtn')) {
      const r = curRun();
      const text = $('#reviseInp').value.trim();
      if (!r) return toast('Önce bir plan oluştur', true);
      if (!text) { $('#reviseInp').focus(); return toast('Düzeltmeyi tek cümleyle yaz', true); }
      try { const nr = await api('api/film/revise', { run_id: r.id, text }); $('#reviseInp').value = ''; if (nr && nr.id) await setRun(nr); toast(`Plan güncelleniyor: “${text}”`); schedule(true); } catch (err) { toast(err.message, true); }
      return;
    }
    if ((el = T.closest('[data-lbframe]'))) {
      const ps = allPrompts(curRun()).filter(p => frameUrl(p));
      R.lightbox(ps.map(p => ({ type: 'url', kind: 'image', url: frameUrl(p), name: `Kare ${p.id}`, meta: p.seconds ? `${p.seconds} sn` : '', prompt: p.characters ? `${p.characters} ${p.scene_text || p.blocking || ''}` : (p.summary || p.prompt || '') })), Math.max(0, ps.findIndex(p => String(p.id) === el.dataset.lbframe)));
      return;
    }
    if (T.closest('[data-lbfinal]')) {
      const r = curRun(), fin = r.final;
      const url = fin.full_video ? viewUrl(`outputs/${fin.full_video}`) : viewUrl(fin.video || fin.url);
      R.lightbox([{ type: 'url', kind: 'video', url, name: (r.plan && r.plan.title) || 'Film', meta: `${r.seconds || ''} sn`, prompt: r.idea || '' }], 0);
      return;
    }
    if (T.closest('[data-fdl]')) {
      const fin = curRun().final;
      download(fin.full_video ? viewUrl(`outputs/${fin.full_video}`) : viewUrl(fin.video || fin.url), fin.full_video || 'film.mp4');
      toast('İndiriliyor');
    }
  });
  document.addEventListener('visibilitychange', () => { if (!document.hidden && (S.tab === 'film' || isRunning(runObj))) loadRun(); });
  renderFilm();
  loadRuns();
}
function setTpl(t, silent = false) {
  if (t === 'def') t = 'default';
  if (t === 'shot') t = 'shotlist';
  S.f.tpl = t;
  $$('.tpl[data-tpl]').forEach(b => { b.classList.toggle('on', b.dataset.tpl === t); b.setAttribute('aria-pressed', b.dataset.tpl === t); });
  $('[data-pane="film"]').classList.toggle('tpl-def', t === 'default');
  buildFilmInspector();
  if (!silent) { renderScenes(); refreshFilm(); saveFormSoon(); }
}
