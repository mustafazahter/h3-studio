// Self-test (?selftest=1): clicks through the UI against the dev mock server and logs
// "SELFTEST PASS n/m" or console.error("SELFTEST FAIL: ...") lines. Dev only.
import { $, $$, S, sleep, store } from './core.js';
import { renderLib } from './library.js';

const results = [];
const errors = [];
const log = (...a) => console.log('[selftest]', ...a);

async function waitFor(fn, ms = 6000, step = 80) {
  const t0 = performance.now();
  while (performance.now() - t0 < ms) {
    try { const v = fn(); if (v) return v; } catch (_) { /* keep waiting */ }
    await sleep(step);
  }
  return null;
}
function expect(cond, msg) { if (!cond) throw new Error(msg); }
const click = sel => { const el = typeof sel === 'string' ? $(sel) : sel; if (!el) throw new Error('missing element ' + sel); el.click(); return el; };
const key = (k, opts = {}) => document.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true, cancelable: true, ...opts }));
function typeInto(el, text) {
  el.focus();
  el.value = text;
  el.setSelectionRange(text.length, text.length);
  el.dispatchEvent(new Event('input', { bubbles: true }));
}
async function nav(tab) { location.hash = '#' + tab; await waitFor(() => S.tab === tab || tab === 'ayarlar', 2000); await sleep(120); }

async function step(name, fn) {
  try {
    await fn();
    results.push([name, true]);
    log('ok  ', name);
  } catch (e) {
    results.push([name, false, e.message]);
    console.error('SELFTEST FAIL: ' + name + ' — ' + e.message);
  }
}

export async function run() {
  const origErr = console.error.bind(console);
  console.error = (...a) => { if (!String(a[0]).startsWith('SELFTEST')) errors.push(a.map(String).join(' ')); origErr(...a); };
  window.addEventListener('error', e => errors.push('error: ' + e.message));
  window.addEventListener('unhandledrejection', e => errors.push('rejection: ' + (e.reason && e.reason.message || e.reason)));
  window.confirm = () => true;

  await waitFor(() => document.body.classList.contains('ready') && S.library.length, 8000);
  // start from a known layout
  try { localStorage.removeItem('h3s-left'); localStorage.removeItem('h3s-right'); } catch (_) { /* ignore */ }
  if (document.body.classList.contains('lc')) key('[');
  if (document.body.classList.contains('rc')) key(']');

  await step('tabs route by hash', async () => {
    for (const t of ['video', 'giydirme', 'film', 'projeler', 'gorsel']) {
      await nav(t);
      expect($(`.pane[data-pane="${t}"]`).classList.contains('on'), 'pane not shown: ' + t);
      expect($(`.rbtn[data-tab="${t}"]`).classList.contains('on'), 'rail not active: ' + t);
    }
  });

  await step('theme toggle + persistence', async () => {
    const before = document.documentElement.dataset.theme;
    click('#themeBtn');
    await sleep(50);
    const after = document.documentElement.dataset.theme;
    expect(after && after !== before, 'theme did not change');
    expect(store.get('h3s-theme', null) === after, 'theme not stored');
    click('#themeBtn');
    await sleep(50);
    expect(document.documentElement.dataset.theme === before, 'theme did not toggle back');
  });

  await step('status pills have no pulse animation', async () => {
    for (const d of $$('.pills .dot, .pills .led, .status .led, .runpill .dot')) {
      for (const el of [d, ...['::before', '::after']]) {
        const cs = typeof el === 'string' ? getComputedStyle(d, el) : getComputedStyle(el);
        expect(cs.animationName === 'none' || !cs.animationName, 'pulsing dot found: ' + (d.id || d.className));
      }
    }
  });

  await step('collapse panels with [ and ]', async () => {
    const lw0 = $('#lib').getBoundingClientRect().width;
    key('[');
    await sleep(520);
    expect(document.body.classList.contains('lc'), 'left not collapsed');
    expect(store.get('h3s-left', null) === true || store.get('h3s-left', null) === 'true' || localStorage.getItem('h3s-left') !== null, 'left state not stored');
    if (innerWidth > 1023) expect($('#lib').getBoundingClientRect().width < lw0 || innerWidth <= 1180, 'library did not shrink');
    click('#libExpand');
    await sleep(520);
    expect(!document.body.classList.contains('lc'), 'left not re-opened by strip button');
    const cw0 = $('.canvas').getBoundingClientRect().width;
    key(']');
    await sleep(520);
    expect(document.body.classList.contains('rc'), 'right not collapsed');
    if (innerWidth > 1023) expect($('.canvas').getBoundingClientRect().width > cw0, 'canvas did not grow');
    click('#inspExpand');
    await sleep(520);
    expect(!document.body.classList.contains('rc'), 'right not re-opened');
    click('#libCollapse'); await sleep(100);
    expect(document.body.classList.contains('lc'), '#libCollapse did not collapse');
    click('#libToggle'); await sleep(100);
    expect(!document.body.classList.contains('lc'), 'rail library button did not re-open');
    // typing a bracket inside a text field must not toggle
    const ta = $('[data-pe="gorsel"]');
    ta.focus();
    ta.dispatchEvent(new KeyboardEvent('keydown', { key: '[', bubbles: true }));
    expect(!document.body.classList.contains('lc'), '[ toggled while typing');
    ta.blur();
  });

  await step('segments, switches and selects respond', async () => {
    await nav('gorsel');
    click('#gModeSeg [data-v="t2i"]');
    expect(S.g.mode === 't2i', 'g.mode not t2i');
    click('#gModeSeg [data-v="edit"]');
    expect(S.g.mode === 'edit', 'g.mode not edit');
    const sw = $('.ipane.on .sw:not([aria-disabled="true"])') || $('[data-pane="gorsel"] .sw');
    const st = sw.getAttribute('aria-checked');
    click(sw); expect(sw.getAttribute('aria-checked') !== st, 'switch did not toggle');
    click(sw);
    const ar = $('.ipane.on .ar button:not(.on)');
    if (ar) { click(ar); expect(ar.classList.contains('on') || $('.ipane.on .ar button.on'), 'aspect not set'); }
    await nav('video');
    const sel = $('.ipane.on .sel');
    if (sel) {
      click(sel.querySelector('.sel-btn'));
      expect(sel.classList.contains('open'), 'select did not open');
      const opts = sel.querySelectorAll('.sel-opt:not([aria-disabled="true"])');
      const opt = opts[1] || opts[0];
      click(opt);
      expect(!sel.classList.contains('open'), 'select did not close');
    }
    for (const m of ['frames', 'text', 'ref']) { click(`[data-vmode="${m}"]`); await sleep(40); expect(S.v.mode === m, 'vmode ' + m); }
  });

  await step('library: add reference + mention menu + highlight', async () => {
    await nav('gorsel');
    const img = S.library.find(a => a.kind === 'image' && !S.g.refs.includes(a.id));
    S.folder = img.folder || null; renderLib();
    const btn = $(`[data-ref="${img.id}"]`);
    expect(btn, 'library ref button not visible');
    click(btn);
    await waitFor(() => S.g.refs.includes(img.id), 1500);
    expect(S.g.refs.includes(img.id), 'reference not added');
    const ta = $('[data-pe="gorsel"]');
    typeInto(ta, '@');
    const open = await waitFor(() => $('#mentionMenu').classList.contains('open'), 1500);
    expect(open, 'mention menu did not open');
    expect($$('#mentionMenu .mi').length > 0, 'mention menu empty');
    ta.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
    await sleep(60);
    expect(/@Görsel\s?1/.test(ta.value), 'mention not inserted: ' + ta.value);
    typeInto(ta, ta.value.trim() + ' saten elbiseyi koru, fonu gece mavisi stüdyo yap. @Görsel9');
    await sleep(60);
    expect($('[data-pane="gorsel"] .pe-hl mark'), 'no mention highlight');
    expect($('[data-pane="gorsel"] .pe-hl mark.bad'), 'invalid mention not flagged');
    typeInto(ta, ta.value.replace(' @Görsel9', ''));
  });

  await step('improve prompt in Görsel (preview box + stale badge)', async () => {
    const box = $('[data-pane="gorsel"] .impbox');
    click('[data-improve="gorsel"]');
    const filled = await waitFor(() => !box.hidden && $('[data-impta="gorsel"]').value.length > 20, 8000);
    expect(filled, 'improved prompt not shown');
    const ta = $('[data-pe="gorsel"]');
    typeInto(ta, ta.value + ' ince grenli');
    await sleep(80);
    expect(box.classList.contains('stale'), 'stale badge not shown after edit');
  });

  await step('generate image -> result card', async () => {
    const n0 = S.jobs.length;
    click('[data-go="gorsel"]');
    const ok = await waitFor(() => S.jobs.length > n0, 6000);
    expect(ok, 'no new job');
    expect($('#track .job'), 'no job card rendered');
  });

  await step('lightbox from library: open, next, Esc', async () => {
    const th = $('#libGrid [data-lbitem]');
    click(th);
    await waitFor(() => $('#lightbox').classList.contains('open'), 1500);
    expect($('#lightbox').classList.contains('open'), 'lightbox not open');
    expect($('#lightbox .lb-stage img, #lightbox .lb-stage video, #lightbox .lb-stage audio'), 'no media in lightbox');
    const c0 = $('#lightbox .lb-count').textContent;
    key('ArrowRight');
    await sleep(80);
    expect($('#lightbox .lb-count').textContent !== c0, 'ArrowRight did not move');
    expect($('#lightbox .lb-name').textContent.length, 'info strip missing name');
    expect($$('#lightbox [data-lbact]').length >= 2, 'lightbox actions missing');
    key('Escape');
    await sleep(80);
    expect(!$('#lightbox').classList.contains('open'), 'Esc did not close');
  });

  await step('lightbox from results: video plays with controls, close button', async () => {
    const card = await waitFor(() => $('#track .job [data-lbjob]'), 4000);
    expect(card, 'no clickable result');
    click(card);
    await sleep(80);
    expect($('#lightbox').classList.contains('open'), 'lightbox not open from result');
    let v = $('#lightbox video');
    for (let i = 0; i < 12 && !v; i++) { key('ArrowRight'); await sleep(60); v = $('#lightbox video'); }
    if (v) { expect(v.controls && !v.muted, 'video must have controls and sound'); }
    click('#lightbox .lb-x');
    await sleep(80);
    expect(!$('#lightbox').classList.contains('open'), 'close button did not close');
  });

  await step('video: profile + generate', async () => {
    await nav('video');
    click('[data-vmode="ref"]');
    Object.assign(S.v, { img: [], vid: [], aud: [], extend: null });  // no unmentioned refs: that asks to confirm
    const ta = $('[data-pe="video"]');
    typeInto(ta, 'Gece çatı katında rüzgâr, kamera yavaşça dönüyor; uzaktan şehir uğultusu.');
    const fast = $('.ipane.on [data-key="v.profile"] [data-v="fast"], .ipane.on [data-v="fast"]');
    if (fast) { click(fast); expect(S.v.profile === 'fast', 'profile fast'); const q = $('.ipane.on [data-v="quality"]'); if (q) click(q); }
    const n0 = S.jobs.length;
    click('[data-go="video"]');
    expect(await waitFor(() => S.jobs.length > n0, 6000), 'no new video job');
  });

  await step('giydirme: model + item -> try-on job', async () => {
    await nav('giydirme');
    const lib = S.library.filter(a => a.kind === 'image');
    const model = lib.find(a => /model/.test(a.name));
    const dress = lib.find(a => /elbise/.test(a.name));
    S.folder = model.folder || null; renderLib();
    await sleep(30);
    if (!S.t.model) click(`[data-ref="${model.id}"]`);
    await sleep(60);
    if (!Object.values(S.t.slots).some(Boolean)) click(`[data-ref="${dress.id}"]`);
    await sleep(60);
    expect(S.t.model, 'model not placed');
    expect(Object.values(S.t.slots).some(Boolean), 'no product slot filled');
    const chip = $('.ipane.on [data-keep]');
    if (chip) { click(chip); click(chip); }
    click('#tOutSeg [data-v="video"]');
    expect(document.body.classList.contains('t-video'), 'video output class not set');
    click('#tOutSeg [data-v="image"]');
    const n0 = S.jobs.length;
    click('[data-go="giydirme"]');
    expect(await waitFor(() => S.jobs.length > n0, 6000), 'no try-on job');
  });

  await step('settings dialog: providers, verify, close', async () => {
    location.hash = '#ayarlar';
    await waitFor(() => $('#settings').classList.contains('open'), 1500);
    expect($('#settings').classList.contains('open'), 'settings not open');
    for (const p of ['gemini', 'local', 'openai']) {
      click(`.prov[data-prov="${p}"]`);
      expect($(`.ppanel[data-pp="${p}"]`).classList.contains('on'), 'panel ' + p);
    }
    click('.ppanel.on [data-verify]');
    expect(await waitFor(() => /ok|bad/.test($('.ppanel.on [data-vstat]').className), 5000), 'verify gave no result');
    click('[data-close-set]');
    await sleep(80);
    expect(!$('#settings').classList.contains('open'), 'settings not closed');
  });

  await step('film: plan -> scenes, start, approve, revise, stop', async () => {
    await nav('film');
    click('.tpl[data-tpl="shotlist"]');
    typeInto($('#fIdea'), 'Ayşe gece İstanbul\'da bir çatı katında şehre veda eder, merdivenlerden iner ve taksiye biner.');
    const pl = $('.ipane.on [data-key="f.planner"] [data-v="openai"]'); if (pl) click(pl);
    for (const k of ['f.keys', 'f.sb']) { const sw = $(`.ipane.on [data-key="${k}"]`); if (sw && sw.getAttribute('aria-checked') !== 'true') click(sw); }
    expect(S.f.keys && S.f.sb, 'storyboard switches not on');
    const prevRun = S.run;
    click('#planBtn');
    expect(await waitFor(() => S.run && S.run !== prevRun && !$('#planBtn').classList.contains('busy') && $$('#scenes .scene').length > 0, 8000), 'no scenes after plan');
    expect($('#scenes [data-copy]'), 'no copy buttons');
    const done = $('#scenes .done-btn');
    if (done) { click(done); expect($('#scenes .scene.done'), 'done toggle'); click($('#scenes .done-btn')); }
    click('[data-go="film"]');
    expect(await waitFor(() => /running|waiting_approval/.test(runNow()?.status), 6000), 'run did not start');
    const ap = await waitFor(() => runNow()?.status === 'waiting_approval' && $('#sb [data-approve]:not([disabled])'), 20000);
    expect(ap, 'storyboard never asked for approval');
    expect($('.pst.hold'), 'approval stage not highlighted');
    click(ap);
    expect(await waitFor(() => $('#sb .sbf.approved'), 4000), 'approve not reflected');
    const rg = $('#sb [data-regen]');
    if (rg) click(rg);
    const stop = $('[data-go="film"]');
    if (stop.classList.contains('stop')) { click(stop); expect(await waitFor(() => runNow()?.status === 'stopped', 6000), 'stop failed'); }
    await sleep(300);
    typeInto($('#reviseInp'), 'İkinci sahnede taksi sarı olsun.');
    click('#reviseBtn');
    expect(await waitFor(() => /taksi/.test(JSON.stringify(runNow()?.log || '')), 8000), 'revision not logged');
  });

  await step('projects: create + open filters library', async () => {
    await nav('projeler');
    click('#newProj2');
    const inp = await waitFor(() => $('#modal.open input'), 1500);
    expect(inp, 'name dialog missing');
    inp.value = 'Selftest projesi';
    click('#modal [data-m="ok"]');
    expect(await waitFor(() => S.project && S.projects.some(p => p.name === 'Selftest projesi'), 4000), 'project not created/opened');
    expect($('#projName').textContent.includes('Selftest'), 'project name not in top bar');
    click('#projBtn');
    click('#projMenu [data-popen=""]');
    expect(!S.project, 'project not closed');
  });

  await step('results filter + collapse strip', async () => {
    const seg = $('#resFilter');
    const b = seg.querySelectorAll('button')[1];
    click(b); await sleep(40);
    click(seg.querySelectorAll('button')[0]);
    click('#colBtn'); expect($('#strip').classList.contains('collapsed'), 'strip collapse');
    click('#colBtn');
  });

  await step('no console errors', async () => {
    expect(!errors.length, errors.slice(0, 3).join(' | '));
  });

  const pass = results.filter(r => r[1]).length;
  const msg = `SELFTEST ${pass === results.length ? 'PASS' : 'DONE'} ${pass}/${results.length}`;
  console.log(msg);
  document.title = msg;
  document.body.dataset.selftest = pass === results.length ? 'pass' : 'fail';
  window.__selftest = { results, errors };
  return results;
}

const runNow = () => S.runs.find(x => x.id === S.run);
