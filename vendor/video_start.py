#@title ③ ComfyUI + H3 Toybox'u başlat, linkleri aç
#@markdown Aşağıda iki link çıkar; "localhost" görünse de tıkla, yeni sekmede açılır. Sekmeyi açan tarayıcı bu Colab'la **aynı Google hesabına** girmiş olmalı; değilse ③-b'yi kullan.
#@markdown **Toybox çalışmaları Drive'da**: medya kütüphanesi, klasörler, videolar ve üretim geçmişi `Drive'ım/H3Toybox` içinde. Bağlantı koparsa hücreleri tekrar çalıştır, hepsi yerinde.
SAVE_TO_DRIVE = True  #@param {type:"boolean"}
#@markdown API anahtarlarını da Drive'a kaydet (bir dahaki sefere tekrar yapıştırmazsın; ama Drive'da bir anahtar dosyası durur)
SAVE_API_KEYS = False  #@param {type:"boolean"}
import time, urllib.request, json
def wait_http(url, name, log, tries=180):
    for i in range(tries):
        try:
            urllib.request.urlopen(url, timeout=2); print(name, 'çalışıyor'); return
        except Exception:
            time.sleep(2)
    print(open(log, encoding='utf-8', errors='ignore').read()[-3000:])
    raise RuntimeError(name + " başlamadı, yukarıdaki kayda bak")

if 'toybox' in globals() and toybox.poll() is None:
    toybox.terminate(); toybox.wait()
# Çalışmalar nerede duracak: Drive (⓪ bağladı) veya bu makinenin geçici alanı
DATA = Path('/content/drive/MyDrive/H3Toybox') if SAVE_TO_DRIVE else Path('/content/h3toybox_data')
if not SAVE_TO_DRIVE:
    print('⚠️ Drive kapalı: bu oturumun çalışmaları yalnız geçici alanda, çalışma zamanı kapanınca silinir')
DATA.mkdir(parents=True, exist_ok=True)
# ComfyUI çıktı klasörü doğrudan DATA/output. Sembolik link kullanılamaz: ComfyUI kaydederken ve /view'da
# gerçek yolu kontrol eder, output dışını gösteriyorsa "Saving image outside the output folder is not allowed" verir.
output_root = DATA / 'output'
videos, out_dir = output_root / 'H3Toybox', COMFY / 'output' / 'H3Toybox'
videos.mkdir(parents=True, exist_ok=True)
# Eski sürümden kalanları taşı, önceki videolar da görünsün: DATA/videos, eski linkin gösterdiği klasör, makinedeki output/H3Toybox
old_dirs = [DATA / 'videos']
if out_dir.is_symlink():
    old_dirs.append(out_dir.resolve())
    out_dir.unlink()
elif out_dir.is_dir():
    old_dirs.append(out_dir)
for old in old_dirs:
    if old.is_dir() and old.resolve() != videos.resolve():
        for f in old.iterdir():
            if f.is_file() and not (videos / f.name).exists():
                shutil.move(str(f), str(videos / f.name))
start_comfy(output_root)
print('🎬 Videolar buraya yazılır:', videos)
# H3 iş akışlarını ComfyUI sol menüsüne koy (Drive'daki "Video" klasörü; sen değiştirdiysen üzerine yazmaz)
wfv = SHARED / 'user' / 'default' / 'workflows' / 'Video'; wfv.mkdir(parents=True, exist_ok=True)
for src, name in ((Path('/content/minimax-h3-colab/workflows/H3_digital_human.json'), 'H3 Dijital İnsan.json'),
                  (APP / 'WF.json', 'H3 Toybox İş Akışı.json')):
    if src.is_file() and not (wfv / name).exists():
        shutil.copy(str(src), str(wfv / name))
# H3 Toybox'un Colab ayarları (Toybox ayar sayfasında değiştirdiklerin korunur, yalnız bu makinenin yolları yazılır)
cfg_path = DATA / 'config.json'
cfg = json.loads(cfg_path.read_text(encoding='utf-8')) if cfg_path.exists() else {}
cfg.update({
    'comfy_url': 'http://127.0.0.1:8188',
    'comfy_input_dir': str(SHARED / 'input'),   # ComfyUI --input-directory ile aynı olmalı
    'skills_dir': '/content/t8-enhancer/directional_skills',
    'free_after_rewrite': True,   # Colab'da RAM az: prompt geliştirme bitince 9B modeli bellekten at
})
cfg.pop('guides', None)
# 🖼 Görsel sekmesi: Colab'da P-H3-Image (PRISM üzerinde); kurulu mu, dosyaların gerçekten varlığına bakılır
PH3 = ('loras/p-h3-image_lora_bf16.safetensors', 'text_encoders/p-h3-image_text_encoder_int8_convrot.safetensors',
       'vae/p-h3-image_vae_int8_convrot.safetensors')
# 🤖 Kısa film ajanı: Colab'da yerel büyük model yok, varsayılan Gemini (anahtarı Toybox ⚙ Ayarlar'dan gir)
cfg['agent'] = dict(cfg.get('agent') or {}, provider=(cfg.get('agent') or {}).get('provider', 'gemini'))
cfg['image'] = dict(cfg.get('image') or {}, engine='ph3',
                    installed=all((COMFY / 'models' / f).is_file() for f in PH3))
print('🖼 Görsel üretimi:', 'kurulu' if cfg['image']['installed'] else "kurulu değil (②'de INSTALL_IMAGE işaretlenmeli)")
cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding='utf-8')
secrets = DATA / 'secrets.json' if SAVE_API_KEYS else Path('/content/h3toybox_secrets.json')
toybox = subprocess.Popen([sys.executable, 'server.py'], cwd=str(APP),
                          env=dict(os.environ, H3TOYBOX_PORT='8190', H3TOYBOX_DATA=str(DATA), H3TOYBOX_SECRETS=str(secrets)),
                          stdout=open('/content/toybox.log', 'w'), stderr=subprocess.STDOUT)
wait_http('http://127.0.0.1:8190/api/config', 'H3 Toybox', '/content/toybox.log', tries=30)
print('📁 Çalışmaların yeri:', DATA)
open_ui(8190, "🧸 H3 Toybox'u aç")
open_ui(8188, '🖥 ComfyUI arayüzünü aç')
