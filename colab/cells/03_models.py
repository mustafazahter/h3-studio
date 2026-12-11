#@title ② Modeller: profilleri seç, indir (paralel, disk kontrolü, tablo)
#@markdown Sadece kullanacağın grupları işaretle. İşaretlediklerin ComfyUI/models altına indirilir; zaten olan dosya atlanır.
#@markdown
#@markdown **Video**
VIDEO_KALITE = True  #@param {type:"boolean"}
#@markdown   ↳ resmi Ref2VA int8 + Pika Flex LoRA (varsayılan profil; "Maksimum" profili de bunu kullanır). Ses en temiz bu profilde.
VIDEO_HIZLI = False  #@param {type:"boolean"}
#@markdown   ↳ Toybox birleşimi + hızlandırıcı LoRA'lar + SelfLift (8 adım; hızlı ama ses daha zayıf, ~30 GB ek)
#@markdown
#@markdown **Görsel**
H3_IMAGE = True  #@param {type:"boolean"}
#@markdown   ↳ H3-Image (en iyi görsel/düzenleme) + Reference Fidelity LoRA (giydirme için)
P_H3 = False  #@param {type:"boolean"}
#@markdown   ↳ P-H3 hızlı görsel (8 adım)
#@markdown
#@markdown **Diğer**
FASHN_VTON_MODELI = True  #@param {type:"boolean"}
#@markdown   ↳ FASHN VTON v1.5 ağırlıkları (Apache-2.0; üst/alt/elbise için)
YEREL_PROMPT_IYILESTIRICI = True  #@param {type:"boolean"}
#@markdown   ↳ 9B yerel prompt iyileştirici (~7 GB). Kapalıysa Ayarlar'dan Gemini/OpenAI kullan.
SES_IYILESTIRME_MODELI = False  #@param {type:"boolean"}
#@markdown   ↳ ses süper çözünürlük + gürültü azaltma modelleri (① hücresinde eklentiyi de işaretle)
#@markdown
#@markdown **Drive yedeği** (varsayılan kapalı). Açıksa: `Drive'ım/H3_models` içinde varsa oradan kopyalar, yoksa indirir ve oraya da kaydeder (Drive'ın kotasını yer).
MODELLERI_DRIVE_YEDEKLE = False  #@param {type:"boolean"}
import time, threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from huggingface_hub import hf_hub_download, HfApi, snapshot_download

ASSETS = 'dseditor/minimax-h3-studio-assets'
H3 = 'Comfy-Org/MiniMax-H3'
# Fallback list used when studio/models_manifest.json is missing or unreadable.
# (group, repo, file, models/ subfolder, estimated GiB). File paths are resolved by basename if the repo layout differs.
FALLBACK = [
    ('quality', H3, 'diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors', 'diffusion_models', 21),
    ('quality', H3, 'text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors', 'text_encoders', 33),
    ('quality', H3, 'vae/minimax_h3_video_vae_int8_convrot.safetensors', 'vae', 1),
    ('quality', H3, 'vae/minimax_h3_audio_vae_fp32.safetensors', 'vae', 1),
    ('quality', H3, 'loras/pika_h3_flex_ref2va_v1_bf16.safetensors', 'loras', 1),
    ('fast', 'OliviaRossi/Minimax-h3_Singularity-x-10Eros-Max_PRISM', 'Minimax-h3_Singularity_x_10Eros-Max_PRISM_int8.safetensors', 'diffusion_models', 21),
    ('fast', H3, 'text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors', 'text_encoders', 20),
    ('fast', H3, 'vae/minimax_h3_video_vae_int8_convrot.safetensors', 'vae', 1),
    ('fast', H3, 'vae/minimax_h3_audio_vae_fp32.safetensors', 'vae', 1),
    ('fast', H3, 'loras/pika_h3_flex_ref2va_v1_bf16.safetensors', 'loras', 1),
    ('fast', ASSETS, 'loras/minimax_h3_turbo_v4_step600_ema_DasiwaREF2VAHybridV1_0_curveproj1025_compat_v001.safetensors', 'loras', 1),
    ('fast', ASSETS, 'loras/MysticXXX_MMH3-V2.safetensors', 'loras', 1),
    ('fast', ASSETS, 'loras/H3_Combat_V2.safetensors', 'loras', 1),
    ('fast', ASSETS, 'loras/Motion_Repair.safetensors', 'loras', 1),
    ('fast', ASSETS, 'loras/H3_SPEED_slider.safetensors', 'loras', 1),
    ('fast', ASSETS, 'semantic_bridge/t8_compat/BUNNY_H3_ActionLogic_Bridge_V1_T8_Compat.safetensors', 'semantic_bridge/t8_compat', 1),
    ('fast', ASSETS, 'latent_upscale_models/minimax_h3_latent_upscaler_3d_fp16_V2.safetensors', 'latent_upscale_models', 1),
    ('h3image', 'Comfy-Org/MiniMax-H3-Image', 'diffusion_models/minimax_h3_image_pruned_w4a8.safetensors', 'diffusion_models', 13),
    ('h3image', 'Comfy-Org/MiniMax-H3-Image', 'vae/minimax_h3_image_vae_fp16.safetensors', 'vae', 2),
    ('h3image', H3, 'text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors', 'text_encoders', 33),
    ('h3image', 'banyenbkk/H3_Image_Reference_Fidelity', 'H3_Image_Fidelity_E10.safetensors', 'loras', 1),
    ('ph3', 'PrunaAI/P-H3-Image-Comfy', 'loras/p-h3-image_lora_bf16.safetensors', 'loras', 1),
    ('ph3', 'PrunaAI/P-H3-Image-Comfy', 'text_encoders/p-h3-image_text_encoder_int8_convrot.safetensors', 'text_encoders', 4),
    ('ph3', 'PrunaAI/P-H3-Image-Comfy', 'vae/p-h3-image_vae_int8_convrot.safetensors', 'vae', 1),
    ('rewriter', ASSETS, 'text_encoders/minimax_h3_rewriter_ref2va_qwen3.5_9b_w4a8.safetensors', 'text_encoders', 7),
]
WANT = {'quality': VIDEO_KALITE, 'fast': VIDEO_HIZLI, 'h3image': H3_IMAGE, 'ph3': P_H3,
        'rewriter': YEREL_PROMPT_IYILESTIRICI, 'audio_post': SES_IYILESTIRME_MODELI, 'fashn': FASHN_VTON_MODELI}

def _manifest_entries(mf):
    """Accept {'models': [...]} / {'files': [...]} / a bare list; entry keys are matched loosely."""
    items = mf if isinstance(mf, list) else (mf.get('models') or mf.get('files') or [])
    out = []
    for e in items:
        if not isinstance(e, dict):
            continue
        repo = e.get('repo') or e.get('repo_id')
        name = e.get('file') or e.get('path') or e.get('filename')
        folder = e.get('folder') or e.get('dir') or e.get('dest')
        groups = e.get('groups') or e.get('group') or e.get('profiles') or e.get('profile') or []
        groups = [groups] if isinstance(groups, str) else list(groups)
        if repo and name and folder:
            out.append((groups, repo, name, folder, float(e.get('size_gb') or e.get('gib') or 0), e.get('snapshot', False), e.get('repo_type')))
    return out

entries, source = [], 'yedek liste (ARCHITECTURE.md)'
_mf = STUDIO / 'studio' / 'models_manifest.json'
if _mf.is_file():
    try:
        entries = _manifest_entries(json.loads(_mf.read_text(encoding='utf-8')))
        source = 'studio/models_manifest.json'
    except Exception as e:
        print('⚠️ models_manifest.json okunamadı, yedek liste kullanılıyor:', e)
if not entries:
    entries = [([g], r, f, d, s, False, None) for g, r, f, d, s in FALLBACK]
    # FASHN VTON weights are a whole repo that the node loads through the HF cache
    entries.append((['fashn'], 'fashn-ai/fashn-vton-1.5', 'fashn-vton-1.5', 'fashn', 3, True, None))
print('Model listesi kaynağı:', source)

# The max profile shares the quality files; keep only the selected groups, deduplicate by target file
todo, seen = [], set()
for groups, repo, name, folder, gib, snap, rtype in entries:
    if not any(WANT.get(g) for g in groups):
        continue
    key = (folder, Path(name).name)
    if key in seen:
        continue
    seen.add(key); todo.append(dict(repo=repo, name=name, folder=folder, gib=gib, snap=snap, rtype=rtype))
if not todo:
    print('Hiçbir grup seçilmedi ya da listede eşleşen dosya yok.')

api = HfApi()
_repo_files = {}
def resolve(repo, name, rtype=None):
    """Exact path if it exists, else the file with the same basename anywhere in the repo."""
    if repo not in _repo_files:
        try:
            _repo_files[repo] = api.list_repo_files(repo, repo_type=rtype)
        except Exception:
            _repo_files[repo] = None
    files = _repo_files[repo]
    if files is None or name in files:
        return name
    same = [f for f in files if Path(f).name == Path(name).name]
    return same[0] if same else name

def remote_size_gib(repo, name, rtype=None):
    try:
        return api.get_paths_info(repo, [name], repo_type=rtype)[0].size / 2**30
    except Exception:
        return None

CACHE = None
if MODELLERI_DRIVE_YEDEKLE:
    CACHE = Path('/content/drive/MyDrive/H3_models'); CACHE.mkdir(parents=True, exist_ok=True)

# ---- disk check (real sizes when the Hub tells us, else the estimates), only for files not yet present
need = 0.0
for t in todo:
    t['target'] = COMFY / 'models' / t['folder'] / Path(t['name']).name
    t['target'].parent.mkdir(parents=True, exist_ok=True)
    if t['snap'] or t['target'].is_file():
        t['need'] = 0.0 if t['target'].is_file() else t['gib']
    else:
        t['name'] = resolve(t['repo'], t['name'], t['rtype'])
        t['need'] = remote_size_gib(t['repo'], t['name'], t['rtype']) or t['gib']
    need += t['need']
free = shutil.disk_usage('/content').free / 2**30
print(f'İndirilecek ≈ {need:.1f} GiB, boş disk {free:.1f} GiB')
if need + 8 > free:
    raise RuntimeError(f'Disk yetmiyor: ≈{need:.1f} GiB gerekli (+8 GiB pay), {free:.1f} GiB boş. Daha az grup seç ya da çalışma zamanını silip yeniden bağlan.')

def fetch(t):
    t0 = time.time(); how = 'indirildi'
    target, cached = t['target'], (CACHE / Path(t['name']).name if CACHE else None)
    if t['snap']:                                   # whole-repo weights cached by the HF library (e.g. FASHN VTON)
        snapshot_download(repo_id=t['repo'], repo_type=t['rtype']); return t, 'önbellek (HF)', time.time() - t0
    if target.is_file():
        return t, 'zaten var', 0.0
    if cached and cached.is_file():
        part = Path(str(target) + '.part')           # a cut copy must never look like a finished model file
        shutil.copy(str(cached), str(part)); part.rename(target); how = "Drive'dan"
    else:
        got = Path(hf_hub_download(repo_id=t['repo'], filename=t['name'], repo_type=t['rtype'], local_dir='/content/hf'))
        shutil.move(str(got), str(target))
        if cached and not cached.is_file():
            shutil.copy(str(target), str(cached) + '.part'); Path(str(cached) + '.part').rename(cached); how += " + Drive'a yedeklendi"
    return t, how, time.time() - t0

rows, errors, t_all = [], [], time.time()
with ThreadPoolExecutor(3) as ex:
    futs = {ex.submit(fetch, t): t for t in todo}
    for f in as_completed(futs):
        t = futs[f]
        try:
            _, how, secs = f.result()
            size = t['target'].stat().st_size / 2**30 if t['target'].is_file() else 0
            rows.append((t['folder'], t['target'].name, size, secs / 60, how)); print('  ✓', t['target'].name, how)
        except Exception as e:
            errors.append((t['repo'], t['name'], f'{type(e).__name__}: {str(e)[:160]}')); print('  ✗', t['name'], type(e).__name__)
print(f"\n{'klasör':<26}{'dosya':<62}{'GiB':>6}{'dk':>6}  durum")
for folder, name, size, mins, how in sorted(rows):
    print(f'{folder:<26}{name[:60]:<62}{size:6.1f}{mins:6.1f}  {how}')
print(f'\nToplam süre: {(time.time() - t_all) / 60:.1f} dk')

# Official prompt-writing guides (small): the local rewriter and the Film Agent read them from studio/guides
GUIDES = STUDIO / 'studio' / 'guides'; GUIDES.mkdir(parents=True, exist_ok=True)
for g in ('VIDEO_PROMPT_WRITING_GUIDE_ref_en.md', 'VIDEO_PROMPT_WRITING_GUIDE_base_en.md'):
    try:
        got = Path(hf_hub_download(repo_id='MiniMaxAI/MiniMax-H3', filename='docs/' + g, local_dir='/content/hf'))
        shutil.copy(str(got), str(GUIDES / g))
    except Exception as e:
        print('⚠️ rehber indirilemedi:', g, type(e).__name__)
if errors:
    for r, n, e in errors:
        print('✗', r, n, '→', e)
    raise RuntimeError(f'{len(errors)} dosya indirilemedi (yukarıya bak). Hücreyi tekrar çalıştır; inenler atlanır. Kapalı/lisans gerektiren depo için HF_TOKEN sırrını ve model sayfasındaki lisansı kabul ettiğini kontrol et.')
print('✅ Modeller hazır')
