#@title ③ Başlat: ComfyUI + H3 Studio, linkleri aç
#@markdown Çıkan bağlantıda "localhost" yazsa da tıkla; yeni sekmede açılır. Sekmeyi açan tarayıcı bu Colab'la **aynı Google hesabına** girmiş olmalı; değilse ③-b'yi kullan.
#@markdown **Çıktıları Drive'a kaydet** (önerilir): kütüphane, videolar, üretim geçmişi, film çalışmaları `Drive'ım/H3Studio` içinde kalır. Bağlantı koparsa hücreleri tekrar çalıştır, hepsi yerinde.
CIKTILARI_DRIVE_KAYDET = True  #@param {type:"boolean"}
#@markdown API anahtarlarını (Gemini / OpenAI) da Drive'a kaydet (bir dahaki sefere tekrar girmezsin; Drive'da bir anahtar dosyası durur)
API_ANAHTARLARINI_DRIVE_KAYDET = False  #@param {type:"boolean"}
import time, urllib.request, json, hashlib

def wait_http(url, name, log, tries=180):
    for i in range(tries):
        try:
            urllib.request.urlopen(url, timeout=2); print(name, 'çalışıyor'); return
        except Exception:
            time.sleep(2)
    print(open(log, encoding='utf-8', errors='ignore').read()[-3000:])
    raise RuntimeError(name + ' başlamadı, yukarıdaki kayda bak')

if 'studio_proc' in globals() and studio_proc.poll() is None:
    studio_proc.terminate(); studio_proc.wait()
DATA = Path('/content/drive/MyDrive/H3Studio') if CIKTILARI_DRIVE_KAYDET else Path('/content/h3studio_data')
if not CIKTILARI_DRIVE_KAYDET:
    print('⚠️ Drive kapalı: bu oturumun çalışmaları yalnız geçici alanda, çalışma zamanı kapanınca silinir')
DATA.mkdir(parents=True, exist_ok=True)
# ComfyUI output dir = DATA/output (a symlink to another place is refused by ComfyUI: "Saving image outside the output folder")
output_root = DATA / 'output'
output_root.mkdir(parents=True, exist_ok=True)
start_comfy(output_root)

# ---- Studio config: keep the user's settings, overwrite only this machine's paths
cfg_path = DATA / 'config.json'
cfg = json.loads(cfg_path.read_text(encoding='utf-8')) if cfg_path.exists() else {}
cfg.update({
    'comfy_url': 'http://127.0.0.1:8188',
    'comfy_input_dir': str(SHARED / 'input'),      # must equal ComfyUI --input-directory
    'comfy_dir': str(COMFY),
    'skills_dir': '/content/t8-enhancer/directional_skills',
    'free_after_rewrite': True,                    # Colab RAM is small: unload the 9B rewriter after use
})
cfg.pop('guides', None)
cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding='utf-8')
secrets = DATA / 'secrets.json' if API_ANAHTARLARINI_DRIVE_KAYDET else Path('/content/h3studio_secrets.json')
studio_proc = subprocess.Popen(
    [sys.executable, 'studio/server.py'], cwd=str(STUDIO),
    env=dict(os.environ, H3STUDIO_PORT='8190', H3STUDIO_DATA=str(DATA), H3STUDIO_SECRETS=str(secrets),
             H3STUDIO_COMFY_DIR=str(COMFY), H3STUDIO_COMFY_URL='http://127.0.0.1:8188'),
    stdout=open('/content/h3studio.log', 'w'), stderr=subprocess.STDOUT)
wait_http('http://127.0.0.1:8190/api/config', 'H3 Studio', '/content/h3studio.log', tries=60)

# ---- ComfyUI workflows -> left menu "H3 Studio" folder. Files the user changed are never overwritten (hash file).
try:
    import api_to_ui as A
    wf_dest = SHARED / 'user' / 'default' / 'workflows' / 'H3 Studio'
    files = {}
    ui_dir = STUDIO / 'workflows' / 'ui'
    for f in sorted(ui_dir.glob('*.json')) if ui_dir.is_dir() else []:   # hand-made UI workflows win
        files[f.name] = f.read_text(encoding='utf-8')
    api_dir = STUDIO / 'workflows' / 'api'
    if api_dir.is_dir():
        oi = A.load_object_info('http://127.0.0.1:8188/object_info')
        generated, problems = A.convert_dir(api_dir, oi)
        for name, text in generated.items():
            files.setdefault(name, text)
        for p in problems:
            print('  ⚠️ iş akışı atlandı:', p)
    res = A.install_with_hashes(files, wf_dest)
    print(f"📂 İş akışları → ComfyUI sol menü → İş akışları → H3 Studio: {len(res['new'])} yeni, {len(res['updated'])} güncellendi, {len(res['kept'])} sana ait (dokunulmadı)")
except Exception as e:
    print('⚠️ İş akışları kopyalanamadı (Studio yine de çalışır):', type(e).__name__, e)

print('📁 Çalışmaların yeri:', DATA)
try:
    doctor = json.load(urllib.request.urlopen('http://127.0.0.1:8190/api/doctor', timeout=20))
    for k, v in (doctor.get('features') or {}).items():
        print(('  ✓ ' if v.get('ok') else '  ✗ ') + k + ('' if v.get('ok') else ' — eksik: ' + ', '.join(map(str, v.get('missing', [])))[:200]))
except Exception:
    pass
open_ui(8190, "🎬 H3 Studio'yu aç")
open_ui(8188, '🖥 ComfyUI arayüzünü aç')
