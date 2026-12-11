#@title ① Eklentiler: H3 Studio'nun kullandığı ComfyUI eklentileri (yerel diske klonlanır, Drive'daki eklentilerin de eklenir)
#@markdown Hepsi PyTorch'a dokunmaz. Her açılışta yerel diske hızlıca klonlanır; Drive'daki kendi eklentilerin de eklenir.
#@markdown
#@markdown **Video uzatma** (H3 Motion Context) ve **SelfLift** (Hızlı profil) her zaman kurulur.
HIZLI_PROFIL_ANLAM_KOPRUSU = True  #@param {type:"boolean"}
#@markdown Sanal deneme için **FASHN VTON** eklentisi (yalnız üst / alt / elbise)
FASHN_VTON = True  #@param {type:"boolean"}
#@markdown **Ses iyileştirme** eklentileri (süper çözünürlük + gürültü azaltma; ② Ses iyileştirme ile birlikte işaretle)
SES_IYILESTIRME = False  #@param {type:"boolean"}
import json
if shutil.disk_usage('/content').free < 30 * 2**30:
    raise RuntimeError("Diskte 30 GiB'den az boş yer var. Çalışma zamanını silip yeniden bağlan.")

# Fallback list; the repo manifest (studio/models_manifest.json, key "custom_nodes": {name: url}) overrides/extends it at runtime
NODES = {
    'ComfyUI-H3-Motion-Context': ('https://github.com/NikoDemon80/ComfyUI-H3-Motion-Context', True),   # video extension
    'comfyui-SelfLift': ('https://github.com/facok/comfyui-SelfLift', True),                           # low-res -> latent upscale -> high-res (fast profile)
    'minimax-h3-audio-t8': ('https://github.com/T8mars/comfyui-minimax-h3-audio-T8', HIZLI_PROFIL_ANLAM_KOPRUSU),  # semantic bridge (fast profile)
    'ComfyUI-FASHN-VTON': ('https://github.com/drphero/ComfyUI-FASHN-VTON', FASHN_VTON),              # try-on (tops / bottoms / dresses)
}
# audio post packs are listed in the manifest (their repositories are chosen by the backend); none hard-coded here
_mf = STUDIO / 'studio' / 'models_manifest.json'
MANIFEST = json.loads(_mf.read_text(encoding='utf-8')) if _mf.is_file() else {}
for name, url in (MANIFEST.get('custom_nodes') or {}).items():
    group = None
    if isinstance(url, dict):                        # {"url": ..., "group": "audio_post"}
        url, group = url.get('url'), url.get('group')
    if group == 'audio_post' and not SES_IYILESTIRME:
        continue
    if group == 'fashn' and not FASHN_VTON:
        continue
    NODES[name] = (url, True)   # the manifest is the source of truth
for name, (url, wanted) in NODES.items():
    if not wanted:
        continue
    try:
        clone(url, cn / name); print('  ✓', name)
    except Exception as e:
        print('  ⚠️', name, 'indirilemedi:', type(e).__name__, '— ComfyUI Manager ile elle kurabilirsin')
# T8 director skills are plain text files: keep them outside custom_nodes so they are not loaded as a node pack
clone('https://github.com/T8mars/comfyui-minimax-h3-prompt-enhancer-T8', '/content/t8-enhancer')
link_drive_nodes(skip=set(NODES))
print('Eklenti bağımlılıkları kuruluyor…'); install_node_requirements()
print('ffmpeg:', shutil.which('ffmpeg') or 'yok (video uzatma ve ses birleştirme çalışmaz)')
print('✅ Eklentiler hazır')
