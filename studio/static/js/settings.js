// Ayarlar dialog: rewriter providers, LoRA groups, Drive storage, ComfyUI connection, theme.
import { $, $$, S, R, esc, api, toast, dec, store } from './core.js';
import { ic } from './icons.js';
import { seg, sw, rng, sel, swrow, out, HOOK, syncRange } from './controls.js';

// Fallback when the server sends no lora_nodes (node ids are those of WF_fast.json).
const DEFAULT_LORAS = [
  { id: '53', name: 'pika_h3_flex_ref2va_v1_bf16.safetensors', strength: 1, group: 'drama' },
  { id: '400', name: 'MysticXXX_MMH3-V2.safetensors', strength: 0.35, group: 'drama' },
  { id: '404', name: 'turbo_v4.safetensors', strength: 1, group: 'drama' },
  { id: '342', name: 'H3_Combat_V2.safetensors', strength: 0.65, group: 'action' },
  { id: '344', name: 'Motion_Repair.safetensors', strength: 0.35, group: 'action' },
  { id: '343', name: 'H3_SPEED_slider.safetensors', strength: 2, group: 'action' },
];
const LORA_GROUP = { drama: ["Dram LoRA'ları", 'her zaman açık'], action: ["Aksiyon LoRA'ları", 'hareket yoğunluğuyla ölçeklenir'] };
const loraLabel = n => String(n || '').replace(/\.safetensors$/i, '').replace(/_bf16$|_v1_bf16$/i, '');
const OA_PRESETS = [['OpenAI', 'https://api.openai.com/v1'], ['OpenRouter', 'https://openrouter.ai/api/v1'], ['LM Studio', 'http://localhost:1234/v1'], ['vLLM', 'http://localhost:8000/v1']];
let geminiModels = [], openaiModels = [];

/* ---------- OpenRouter model picker (Model field of the OpenAI-compatible panel) ----------
   The catalogue comes from GET api/llm/models (fetched and cached by the server; no key reaches the browser). */
const OR = { models: null, loading: null, err: '', act: -1, rows: [] };
const nf2 = new Intl.NumberFormat('tr-TR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const nf3 = new Intl.NumberFormat('tr-TR', { minimumFractionDigits: 2, maximumFractionDigits: 3 });
const nf1 = new Intl.NumberFormat('tr-TR', { maximumFractionDigits: 1 });
const PRICE_TITLE = 'Giriş / çıkış fiyatı, 1M token başına (USD)';
export function isOpenRouter(url) {
  try { const h = new URL(String(url || '').trim()).hostname.toLowerCase(); return h === 'openrouter.ai' || h.endsWith('.openrouter.ai'); } catch (_) { return false; }
}
const usd = v => (v == null ? '?' : '$' + (v > 0 && v < 0.1 ? nf3 : nf2).format(v));
export function priceText(m) {
  if (m.prompt === 0 && m.completion === 0) return 'ücretsiz';
  if (m.prompt == null && m.completion == null) return 'fiyat bilinmiyor';
  return `${usd(m.prompt)} / ${usd(m.completion)} · 1M`;
}
const ctxText = n => (!n ? '' : n >= 1e6 ? `${nf1.format(n / 1e6)}M` : `${Math.round(n / 1000)}K`);
const priceKey = m => (m.prompt == null && m.completion == null ? Infinity : (m.prompt || 0) + (m.completion || 0));
function orOpts() {
  if (!S.orp) S.orp = { q: '', sort: store.get('h3s-or-sort', 'name') === 'price' ? 'price' : 'name', vision: store.get('h3s-or-vision', true) !== false };
  return S.orp;
}
function orFiltered() {
  const o = orOpts();
  const words = o.q.toLocaleLowerCase('tr').split(/\s+/).filter(Boolean);
  const list = (OR.models || []).filter(m => (!o.vision || m.vision) &&
    words.every(w => `${m.id} ${m.name}`.toLocaleLowerCase('tr').includes(w)));
  return list.sort(o.sort === 'price' ? (a, b) => priceKey(a) - priceKey(b) || a.id.localeCompare(b.id) : (a, b) => a.id.localeCompare(b.id));
}
function orPicker() {
  const o = orOpts();
  return `<div class="full orp" id="orPick" hidden>
    <div class="orp-bar"><input class="inp" id="orQ" type="search" role="combobox" aria-expanded="true" aria-controls="orList" aria-autocomplete="list" aria-label="OpenRouter modellerinde ara" placeholder="Model ara — ad ya da kimlik" value="${esc(o.q)}" autocomplete="off" spellcheck="false">
      ${seg('orp.sort', [{ v: 'name', l: 'Ad' }, { v: 'price', l: 'Fiyat' }], o.sort, 'sm orp-sort')}</div>
    <div class="orp-opts"><label class="orp-vis">${sw('orp.vision', o.vision, '', 'Yalnız görsel destekli')}<span>Yalnız görsel destekli</span></label><span class="orp-n mono faint" id="orCount"></span></div>
    <div class="orp-list" id="orList" role="listbox" aria-label="OpenRouter modelleri"></div>
  </div>`;
}
function renderOR() {
  const list = $('#orList');
  if (!list) return;
  const cnt = $('#orCount');
  if (OR.loading && !OR.models) {
    list.innerHTML = `<div class="orp-msg busy">${ic('spinner', 13)}Model listesi yükleniyor…</div>`;
    cnt.textContent = '';
    return;
  }
  if (OR.err && !OR.models) {
    list.innerHTML = `<div class="orp-msg bad">${ic('warn', 13)}<span>${esc(OR.err)}</span><button type="button" class="btn btn-soft" data-or-retry>Tekrar dene</button></div>`;
    cnt.textContent = '';
    return;
  }
  OR.rows = orFiltered();
  const cur = (S.set && S.set.oamodel || '').trim();
  OR.act = OR.rows.findIndex(m => m.id === cur);
  cnt.textContent = `${OR.rows.length} / ${(OR.models || []).length} model · giriş / çıkış, 1M token`;
  list.innerHTML = OR.rows.length ? OR.rows.map((m, i) => {
    const ctx = ctxText(m.context_length);
    const pt = priceText(m);
    return `<div class="orm ${i === OR.act ? 'act' : ''}" role="option" id="orm-${i}" data-i="${i}" aria-selected="${m.id === cur}">
      <div class="orm-m"><div class="orm-id mono"><b>${esc(m.id)}</b>${m.vision ? '<span class="tag steel">görsel</span>' : ''}</div><div class="orm-n">${esc(m.name)}${ctx ? ` · ${ctx} bağlam` : ''}</div></div>
      <div class="orm-p mono ${pt === 'ücretsiz' ? 'free' : ''}" title="${PRICE_TITLE}">${pt}</div></div>`;
  }).join('') : `<div class="orp-msg">${ic('info', 13)}Eşleşen model yok${orOpts().vision ? ' — “Yalnız görsel destekli” kapatılabilir' : ''}</div>`;
  setActive(OR.act, false);
}
function setActive(i, scroll = true) {
  const list = $('#orList');
  if (!list || !OR.rows.length) return;
  OR.act = Math.max(0, Math.min(OR.rows.length - 1, i));
  if (i < 0) OR.act = -1;
  list.querySelectorAll('.orm').forEach(r => r.classList.toggle('act', +r.dataset.i === OR.act));
  const q = $('#orQ');
  if (OR.act >= 0) { q && q.setAttribute('aria-activedescendant', `orm-${OR.act}`); if (scroll) $(`#orm-${OR.act}`).scrollIntoView({ block: 'nearest' }); }
  else if (q) q.removeAttribute('aria-activedescendant');
}
function updatePrice() {
  const el = $('#oaPrice');
  if (!el) return;
  const id = (S.set.oamodel || '').trim();
  const m = isOpenRouter(S.set.oaurl) && OR.models ? OR.models.find(x => x.id === id) : null;
  el.textContent = m ? priceText(m) + (m.vision ? '' : ' · görsel yok') : '';
  el.title = m ? PRICE_TITLE : '';
}
function pickModel(i) {
  const m = OR.rows[i];
  if (!m) return;
  S.set.oamodel = m.id;
  const inp = $('[data-bind="set.oamodel"]');
  if (inp) inp.value = m.id;
  const list = $('#orList');
  list.querySelectorAll('.orm').forEach(r => r.setAttribute('aria-selected', +r.dataset.i === i));
  setActive(i, false);
  updatePrice();
}
function loadOR(force = false) {
  if (OR.loading || (OR.models && !force)) { renderOR(); updatePrice(); return; }
  OR.err = '';
  if (force) OR.models = null;
  OR.loading = api('api/llm/models?provider=openrouter' + (force ? '&refresh=1' : ''))
    .then(r => { OR.models = (r && r.models) || []; })
    .catch(e => { OR.err = e.message; })
    .finally(() => { OR.loading = null; renderOR(); updatePrice(); });
  renderOR();
}
// Show the picker when the endpoint is OpenRouter; other endpoints keep the plain field + Doğrula datalist.
function syncOR() {
  const box = $('#orPick');
  if (!box || !S.set) return;
  const on = isOpenRouter(S.set.oaurl);
  box.hidden = !on;
  const inp = $('[data-bind="set.oamodel"]');
  if (inp) { if (on) inp.removeAttribute('list'); else inp.setAttribute('list', 'oaModels'); }
  if (on && S.set.provider === 'openai') loadOR();
  else updatePrice();
}

function loraGroups() {
  const nodes = S.conf && Array.isArray(S.conf.lora_nodes) && S.conf.lora_nodes.length ? S.conf.lora_nodes : DEFAULT_LORAS;
  return ['drama', 'action'].map(g => ({ id: g, title: LORA_GROUP[g][0], note: LORA_GROUP[g][1],
    items: nodes.filter(n => (n.group || 'drama') === g).map(n => ({ id: String(n.id), label: loraLabel(n.name), file: n.name, strength: +n.strength })) }))
    .filter(g => g.items.length);
}
// Draft of the settings while the dialog is open (S.set / S.lora are bound to the controls).
function draft() {
  const c = S.cfg || {};
  const rw = c.rewriter || {};
  const st = c.storage || {};
  void st;
  S.set = {
    provider: rw.provider || 'local', lmodel: rw.model || '', mtp: String(rw.mtp ?? 'auto'), maxlen: +rw.max_length || 2048, think: !!rw.thinking,
    temp: rw.temperature ?? 0.7, topp: rw.top_p ?? 0.8, edge: String(rw.image_side || 768),
    gmodel: (rw.gemini && rw.gemini.model) || 'gemini-2.5-flash', gkey: '', ghas: !!(rw.gemini && rw.gemini.has_key),
    oaurl: (rw.openai && rw.openai.base_url) || '', oakey: '', oamodel: (rw.openai && rw.openai.model) || '', oahas: !!(rw.openai && rw.openai.has_key),
    dataDir: (S.conf && S.conf.data_dir) || st.data_dir || '—',
    comfy: c.comfy_url || 'http://127.0.0.1:8188', theme: store.get('h3s-theme', 'system') || 'system',
  };
  S.lora = {};
  for (const g of loraGroups()) for (const l of g.items) S.lora[l.id] = +l.strength;
}

function build() {
  const d = S.set;
  const models = (S.models && S.models.length ? S.models : [d.lmodel]).filter(Boolean);
  const lmOpts = models.map(m => ({ v: m, l: m }));
  const gOpts = [...new Set([d.gmodel, ...geminiModels, 'gemini-2.5-flash', 'gemini-2.5-pro', 'gemini-2.5-flash-lite'])].map(m => ({ v: m, l: m }));
  const lrow = l => `<div class="lrow"><div class="ln"><b>${esc(l.label || l.name)}</b><span>${esc(l.file || l.name || '')}</span></div>${rng('lora.' + l.id, 0, 2, 0.05, S.lora[l.id], 'dec')}<span class="lv mono" data-out="lora.${l.id}">${dec(S.lora[l.id])}</span></div>`;
  const localDis = R.feat && !R.feat('rewriter_local').ok;
  $('#setBody').innerHTML = `
  <section class="ssec" id="s-prompt"><h3>${ic('sparkle', 17)}Prompt iyileştirme sağlayıcısı</h3><p>İyileştir düğmesi ve Film Ajanı planlayıcısı bu sağlayıcıyı kullanır.</p>
    <div class="provs">
      <button type="button" class="prov ${d.provider === 'local' ? 'on' : ''}" data-prov="local"><span class="rad"></span><span class="led"></span><span class="pr-ic">${ic('chip', 16)}</span><b>Yerel model</b><small>H3 resmi 9B · ComfyUI içinde · anahtar gerekmez</small>${localDis ? '<small class="warn-t">kurulu değil</small>' : ''}</button>
      <button type="button" class="prov ${d.provider === 'gemini' ? 'on' : ''}" data-prov="gemini"><span class="rad"></span><span class="led"></span><span class="pr-ic">${ic('sparkle', 16)}</span><b>Gemini</b><small>Google AI Studio API anahtarı ile</small></button>
      <button type="button" class="prov ${d.provider === 'openai' ? 'on' : ''}" data-prov="openai"><span class="rad"></span><span class="led"></span><span class="pr-ic">${ic('link', 16)}</span><b>OpenAI uyumlu uç nokta</b><small>OpenAI, OpenRouter, LM Studio, vLLM</small></button>
    </div>
    <div class="ppanel ${d.provider === 'local' ? 'on' : ''}" data-pp="local"><div class="fgrid">
      <div class="full"><div class="flab">Model</div>${lmOpts.length ? sel('set.lmodel', lmOpts, d.lmodel) : '<div class="inp mono ro">ComfyUI’den model listesi alınamadı</div>'}</div>
      <div><div class="flab">MTP</div>${seg('set.mtp', [{ v: 'auto', l: 'Oto' }, { v: 'off', l: 'Kapalı' }, '2', '3', '4'], d.mtp, 'sm')}</div>
      <div><div class="flab">Maks. uzunluk ${out('set.maxlen', `${d.maxlen} token`)}</div>${rng('set.maxlen', 256, 8192, 128, d.maxlen, 'tok')}</div>
      <div class="full">${swrow('set.think', 'Düşünme modu', 'Daha yavaş, daha tutarlı yapı', d.think)}</div>
    </div>${localDis ? `<div class="hint warn">${ic('warn', 13)}<span>${esc(R.featHint('rewriter_local'))}</span></div>` : ''}</div>
    <div class="ppanel ${d.provider === 'gemini' ? 'on' : ''}" data-pp="gemini"><div class="fgrid">
      <div class="full"><div class="flab">API anahtarı <span class="mono faint">${d.ghas ? 'kayıtlı anahtar var · boş bırakırsan korunur' : 'kayıtlı anahtar yok'}</span></div><div class="rowc"><input class="inp mono" type="password" data-bind="set.gkey" placeholder="${d.ghas ? '•••••••• (kayıtlı)' : 'API anahtarını yapıştır'}" autocomplete="off" spellcheck="false"><button type="button" class="btn btn-soft" data-clearkey="gemini">Temizle</button></div></div>
      <div class="full"><div class="flab">Model</div>${sel('set.gmodel', gOpts, d.gmodel)}</div>
    </div><div class="verify"><button type="button" class="btn btn-ink" data-verify="gemini">Doğrula</button><span class="vstat" data-vstat="gemini"></span></div></div>
    <div class="ppanel ${d.provider === 'openai' ? 'on' : ''}" data-pp="openai"><div class="fgrid">
      <div class="full"><div class="flab">Uç nokta URL</div><input class="inp mono" data-bind="set.oaurl" value="${esc(d.oaurl)}" placeholder="https://…/v1" spellcheck="false"><div class="chips oa-pre">${OA_PRESETS.map(([n, u]) => `<button type="button" class="chip single ${d.oaurl === u ? 'on' : ''}" data-url="${u}"><span class="led"></span>${n}</button>`).join('')}</div></div>
      <div><div class="flab">API anahtarı <span class="mono faint">${d.oahas ? 'kayıtlı' : ''}</span></div><div class="rowc"><input class="inp mono" type="password" data-bind="set.oakey" placeholder="${d.oahas ? '•••••••• (kayıtlı)' : 'sk-…'}" autocomplete="off" spellcheck="false"><button type="button" class="btn btn-soft" data-clearkey="openai">Temizle</button></div></div>
      <div><div class="flab">Model <span class="mono faint" id="oaPrice"></span></div><input class="inp mono" data-bind="set.oamodel" value="${esc(d.oamodel)}" placeholder="qwen/qwen3-vl-32b-instruct" spellcheck="false" list="oaModels" aria-label="Model"><datalist id="oaModels">${openaiModels.map(m => `<option value="${esc(m)}">`).join('')}</datalist></div>
      ${orPicker()}
    </div><div class="verify"><button type="button" class="btn btn-ink" data-verify="openai">Doğrula</button><span class="vstat" data-vstat="openai"></span></div></div>
    <div class="shared">
      <div><div class="flab">Sıcaklık ${out('set.temp', dec(d.temp))}</div>${rng('set.temp', 0, 1.5, 0.05, d.temp, 'dec')}</div>
      <div><div class="flab">top_p ${out('set.topp', dec(d.topp))}</div>${rng('set.topp', 0, 1, 0.05, d.topp, 'dec')}</div>
      <div><div class="flab">Referans görsel kenarı</div>${seg('set.edge', ['512', '768', '1024'], d.edge, 'sm mono-l')}</div>
    </div>
    <span class="note">${ic('check', 14)}Görsel sekmesinde de çalışır — üç sağlayıcının hepsi</span>
  </section>
  <section class="ssec" id="s-lora"><h3>${ic('layers', 17)}LoRA grupları</h3><p>Video grafiğine uygulanan LoRA’lar ve güçleri. “Kalite” ve “Maksimum” profilleri yalnızca resmî Pika Flex LoRA’sını kullanır.</p>
    ${loraGroups().map(g => `<div class="lgroup"><div class="lg-h"><b>${esc(g.title)}</b>${g.note ? `<span class="tag ${g.id === 'drama' ? 'ink' : 'steel'}">${esc(g.note)}</span>` : ''}</div>${g.items.map(lrow).join('')}</div>`).join('')}
  </section>
  <section class="ssec" id="s-drive"><h3>${ic('cloud', 17)}Depolama (Google Drive)</h3><p>Kütüphane, sonuçlar, film çalışmaları ve ayarlar bu klasörde tutulur. Drive bağlıysa Colab oturumu kapansa da kalır.</p>
    <div class="srow"><div><div class="lbl">Veri klasörü</div><div class="sub">Sunucunun kullandığı klasör</div></div><span class="path">${ic('folder', 15)}${esc(d.dataDir)}</span></div>
    <div class="srow"><div><div class="lbl">Drive seçenekleri</div><div class="sub">Çıktıları, modelleri ve API anahtarlarını Drive'a kaydetmek Colab ① hücresinde seçilir; değişiklik bir sonraki başlatmada uygulanır.</div></div></div>
  </section>
  <section class="ssec" id="s-conn"><h3>${ic('link', 17)}Bağlantı</h3><p>Studio, aynı Colab’daki ComfyUI sunucusuna bağlanır. Adres güvenlik için yalnız sunucu tarafında (Colab hücresi / config.json) değiştirilir.</p>
    <div class="fgrid"><div class="full"><div class="flab">ComfyUI adresi <span class="mono faint" id="connStat">${S.doctor ? (S.doctor.comfy ? 'bağlı' : 'bağlantı yok') : ''}</span></div><div class="rowc"><input class="inp mono" data-bind="set.comfy" value="${esc(d.comfy)}" spellcheck="false" readonly title="Adres sunucu tarafında ayarlanır (Colab hücresi / config.json / H3STUDIO_COMFY_URL)"><button type="button" class="btn btn-soft" id="testConn">Test et</button></div></div></div>
    <div class="conn-l"><a class="a-link" href="${esc((S.conf && S.conf.comfy_public_url) || d.comfy)}" target="_blank" rel="noopener" id="comfyLink">ComfyUI arayüzünü aç ${ic('ext', 14)}</a></div>
  </section>
  <section class="ssec" id="s-theme"><h3>${ic('sun', 17)}Görünüm</h3><p>Porselen (açık) ya da Grafit (koyu) tema. “Sistem” işletim sisteminin tercihini izler.</p>
    <div style="max-width:360px">${seg('set.theme', [{ v: 'light', l: 'Açık', s: 'Porselen' }, { v: 'dark', l: 'Koyu', s: 'Grafit' }, { v: 'system', l: 'Sistem' }], d.theme, 'tall')}</div>
  </section>`;
  syncOR();
}

export function openSettings() {
  draft();
  build();
  const s = $('#settings');
  s.classList.add('open');
  s.setAttribute('aria-hidden', 'false');
  setTimeout(() => $('.dlg', s).focus(), 30);
}
export function closeSettings(back = true) {
  const s = $('#settings');
  if (!s.classList.contains('open')) return;
  s.classList.remove('open');
  s.setAttribute('aria-hidden', 'true');
  if (back && location.hash === '#ayarlar') R.nav(S.tab, true);
}
async function save() {
  const d = S.set;
  const key = (v, has) => (v === '__CLEAR__' ? '__CLEAR__' : (v || '').trim());
  const payload = {
    rewriter: {
      provider: d.provider, model: d.lmodel, mtp: d.mtp, max_length: +d.maxlen, thinking: !!d.think, temperature: +d.temp, top_p: +d.topp, image_side: +d.edge,
      gemini: { api_key: key(d.gkey), model: d.gmodel },
      openai: { base_url: d.oaurl.trim(), api_key: key(d.oakey), model: d.oamodel.trim() },
    },
    lora_strengths: { ...S.lora },
  };
  const btn = $('#saveSet');
  btn.disabled = true;
  try {
    await api('api/config', payload);
    await R.loadConfig();
    closeSettings();
    toast('Ayarlar kaydedildi');
  } catch (e) { toast(e.message, true); }
  finally { btn.disabled = false; }
}

export function initSettings() {
  Object.assign(HOOK, {
    'set.provider': v => {
      $$('.prov').forEach(p => p.classList.toggle('on', p.dataset.prov === v));
      $$('.ppanel').forEach(p => p.classList.toggle('on', p.dataset.pp === v));
      syncOR();
    },
    'set.theme': v => R.setTheme(v),
    'set.oaurl': () => syncOR(),
    'set.oamodel': () => { updatePrice(); $$('#orList .orm').forEach(r => r.setAttribute('aria-selected', !!OR.rows[+r.dataset.i] && OR.rows[+r.dataset.i].id === S.set.oamodel.trim())); },
    'orp.sort': v => { store.set('h3s-or-sort', v); renderOR(); },
    'orp.vision': v => { store.set('h3s-or-vision', !!v); renderOR(); },
  });
  document.addEventListener('input', e => {
    if (e.target.id === 'orQ') { orOpts().q = e.target.value; renderOR(); $('#orList').scrollTop = 0; }
  });
  document.addEventListener('keydown', e => {
    if (e.target.id !== 'orQ' || !OR.rows.length) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); setActive(OR.act < 0 ? 0 : OR.act + (e.key === 'ArrowDown' ? 1 : -1)); }
    else if (e.key === 'PageDown' || e.key === 'PageUp') { e.preventDefault(); setActive((OR.act < 0 ? 0 : OR.act) + (e.key === 'PageDown' ? 8 : -8)); }
    else if (e.key === 'Enter' && OR.act >= 0) { e.preventDefault(); pickModel(OR.act); }
  });
  // lora.* keys are not "a.b" state paths of S; bind them here
  document.addEventListener('input', e => {
    const r = e.target;
    if (r.matches('.rng[data-key^="lora."]')) S.lora[r.dataset.key.slice(5)] = +r.value;
  });
  document.addEventListener('click', async e => {
    const T = e.target;
    let el;
    if (T.closest('[data-open-settings]')) { R.nav('ayarlar'); return; }
    if (T.closest('[data-close-set]') || T.id === 'settings') { closeSettings(); return; }
    if (T.closest('#saveSet')) { save(); return; }
    if ((el = T.closest('.prov'))) { S.set.provider = el.dataset.prov; HOOK['set.provider'](el.dataset.prov); return; }
    if ((el = T.closest('[data-go-sec]'))) { const s = $('#' + el.dataset.goSec); $('#setBody').scrollTo({ top: s.offsetTop - 8, behavior: 'smooth' }); return; }
    if ((el = T.closest('[data-clearkey]'))) {
      const p = el.dataset.clearkey;
      if (p === 'gemini') { S.set.gkey = '__CLEAR__'; S.set.ghas = false; } else { S.set.oakey = '__CLEAR__'; S.set.oahas = false; }
      const inp = el.previousElementSibling; inp.value = ''; inp.placeholder = 'Kaydedince anahtar silinecek';
      toast('Anahtar kaydedince silinecek');
      return;
    }
    if ((el = T.closest('[data-url]'))) {
      S.set.oaurl = el.dataset.url;
      $('[data-bind="set.oaurl"]').value = el.dataset.url;
      el.parentElement.querySelectorAll('.chip').forEach(c => c.classList.toggle('on', c === el));
      syncOR();
      return;
    }
    if ((el = T.closest('#orList .orm'))) { pickModel(+el.dataset.i); return; }
    if (T.closest('[data-or-retry]')) { loadOR(true); return; }
    if ((el = T.closest('[data-verify]'))) {
      const p = el.dataset.verify;
      const st = $(`[data-vstat="${p}"]`);
      const d = S.set;
      const conf = p === 'gemini' ? { api_key: d.gkey === '__CLEAR__' ? '' : d.gkey, model: d.gmodel } : { api_key: d.oakey === '__CLEAR__' ? '' : d.oakey, base_url: d.oaurl, model: d.oamodel };
      if (p === 'gemini' && !conf.api_key && !d.ghas) { st.className = 'vstat'; st.innerHTML = ic('info', 13) + 'Önce API anahtarını gir'; return; }
      if (p === 'openai' && !conf.base_url) { st.className = 'vstat'; st.innerHTML = ic('info', 13) + 'Önce uç nokta URL’sini gir'; return; }
      st.className = 'vstat busy'; st.innerHTML = ic('spinner', 13) + 'Doğrulanıyor…';
      try {
        const r = await api('api/rewriter/test', { provider: p, conf });
        st.className = 'vstat ok';
        st.innerHTML = `${ic('check', 13)}Bağlantı doğrulandı · ${r.ms ?? '—'} ms${r.models && r.models.length ? ` · ${r.models.length} model` : ''}`;
        if (p === 'gemini' && r.models && r.models.length) { geminiModels = r.models; const cur = d.gmodel; build(); S.set.gmodel = cur; }
        if (p === 'openai' && r.models && r.models.length) { openaiModels = r.models; const dl = $('#oaModels'); if (dl) dl.innerHTML = r.models.map(m => `<option value="${esc(m)}">`).join(''); }
      } catch (err) { st.className = 'vstat bad'; st.innerHTML = ic('warn', 13) + esc(err.message); }
      return;
    }
    if (T.closest('#testConn')) {
      const t0 = performance.now();
      try {
        const d = await api('api/doctor');
        S.doctor = d; R.applyDoctor && R.applyDoctor();
        const ms = Math.round(performance.now() - t0);
        $('#connStat').textContent = d.comfy ? `bağlı · ${ms} ms` : 'ComfyUI yanıt vermiyor';
        toast(d.comfy ? `ComfyUI yanıt verdi · ${ms} ms` : 'ComfyUI yanıt vermiyor — adresi ve hücreyi kontrol et', !d.comfy);
      } catch (err) { toast(err.message, true); }
    }
  });
  $('#setBody').addEventListener('scroll', e => {
    const b = e.target;
    let cur = 's-prompt';
    $$('.ssec', b).forEach(sec => { if (sec.offsetTop - 60 <= b.scrollTop) cur = sec.id; });
    if (b.scrollTop + b.clientHeight >= b.scrollHeight - 4) cur = 's-theme';
    $$('.dn').forEach(d => d.classList.toggle('on', d.dataset.goSec === cur));
  });
}
