#@title ⓪ Ortak altyapı: GPU kontrolü + ComfyUI kurulumu (eklentiler, iş akışları ve pip önbelleği Drive'da kalıcı)
#@markdown Video ve Görsel defterleri **aynı** altyapıyı kullanır: `Drive'ım/ComfyUI/`
#@markdown - `custom_nodes/` → Manager'dan kurduğun eklentiler (kalıcı)
#@markdown - `user/` → iş akışların, ComfyUI ayarların (kalıcı)
#@markdown - `pip_cache/` → indirilen Python paketleri (her açılışta buradan hızlı kurulur)
#@markdown - `extra_requirements.txt` → kendi eklemek istediğin Python kütüphaneleri (her satıra bir paket)
import torch, shutil, subprocess, sys, os, json
from pathlib import Path

# ---- 1) GPU kontrolü: uygun değilse hiçbir şey kurmadan dur
if not torch.cuda.is_available():
    raise RuntimeError('GPU yok: "Çalışma zamanı → Çalışma zamanı türünü değiştir" menüsünden L4 GPU seç, sonra bu hücreyi tekrar çalıştır.')
cap = torch.cuda.get_device_capability(0)
drv = subprocess.run(['nvidia-smi', '--query-gpu=driver_version', '--format=csv,noheader'], capture_output=True, text=True).stdout.strip()
print('GPU:', torch.cuda.get_device_name(0), '| capability', cap, '| VRAM', round(torch.cuda.get_device_properties(0).total_memory / 2**30, 1), 'GiB',
      '| sürücü', drv, '| boş disk', round(shutil.disk_usage('/content').free / 2**30), 'GiB')
if cap < (8, 0):
    raise RuntimeError(f'Bu kart (capability {cap}) int8 modelleri çalıştıramaz. L4 veya A100 seç.')
if int(drv.split('.')[0]) < 580:
    raise RuntimeError(f'Sürücü {drv} CUDA 13 desteklemiyor (580+ gerekli). Çalışma zamanını silip yeniden bağlan.')

# ---- 2) Drive: kalıcı klasörler
from google.colab import drive
drive.mount('/content/drive')
SHARED = Path('/content/drive/MyDrive/ComfyUI')
for d in ('custom_nodes', 'user/default/workflows', 'pip_cache', 'output', 'input'):
    (SHARED / d).mkdir(parents=True, exist_ok=True)
EXTRA_REQ = SHARED / 'extra_requirements.txt'
if not EXTRA_REQ.exists():
    EXTRA_REQ.write_text('# Buraya her açılışta kurulmasını istediğin Python paketlerini yaz (her satıra bir tane)\n', encoding='utf-8')
os.environ['PIP_CACHE_DIR'] = str(SHARED / 'pip_cache')
try:
    from google.colab import userdata
    os.environ['HF_TOKEN'] = userdata.get('HF_TOKEN'); print('HF_TOKEN okundu')
except Exception:
    print('HF_TOKEN yok: anonim indirilecek (yoğun saatlerde yavaşlayabilir)')

def pip(*args):
    subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', *args], check=True)

def clone(url, dest):
    dest = Path(dest)
    if not (dest / '.git').exists():
        subprocess.run(['git', 'clone', '-q', '--depth', '1', url, str(dest)], check=True)
    else:
        subprocess.run(['git', '-C', str(dest), 'pull', '-q', '--ff-only'], check=False)

# ---- 3) ComfyUI (her açılışta güncel sürüm; eklentiler Drive'dan bağlanır)
COMFY = Path('/content/ComfyUI')
clone('https://github.com/Comfy-Org/ComfyUI.git', COMFY)
if not (torch.version.cuda or '').startswith('13'):
    print('CUDA 13 PyTorch kuruluyor (int8 ConvRot modelleri için gerekli)…')
    pip('torch', 'torchvision', 'torchaudio', '--index-url', 'https://download.pytorch.org/whl/cu130')
pip('-r', str(COMFY / 'requirements.txt'), 'huggingface_hub', 'hf_xet')
if (COMFY / 'manager_requirements.txt').exists():
    pip('-r', str(COMFY / 'manager_requirements.txt'))
cn = COMFY / 'custom_nodes'
if cn.is_symlink() or not cn.exists():
    cn.unlink(missing_ok=True)
else:
    # ComfyUI'nin kendi örnek dosyalarını Drive klasörüne taşı, sonra klasörü Drive'a bağla
    for f in cn.iterdir():
        if not (SHARED / 'custom_nodes' / f.name).exists():
            shutil.move(str(f), str(SHARED / 'custom_nodes' / f.name))
    shutil.rmtree(cn)
cn.symlink_to(SHARED / 'custom_nodes', target_is_directory=True)

# Colab proxy'si adresteki %2F'yi çözüyor → iş akışı açma/kaydetme 404 verir. Bu küçük node
# çözülmüş yolları (alt klasörler ve taşıma/yeniden adlandırma dahil) ComfyUI'nin beklediği gibi karşılar.
FIX = cn / 'colab_userdata_slash_fix'; FIX.mkdir(exist_ok=True)
(FIX / '__init__.py').write_text('''import os
from aiohttp import web
import folder_paths
from server import PromptServer
routes = PromptServer.instance.routes
BASE = os.path.abspath(os.path.join(folder_paths.get_user_directory(), 'default'))
def _abs(rel):
    p = os.path.abspath(os.path.join(BASE, rel))
    if not p.startswith(BASE + os.sep):
        raise web.HTTPForbidden()
    return p
def _info(p, full):
    rel = os.path.relpath(p, BASE).replace(os.sep, '/')
    if full:
        st = os.stat(p)
        return web.json_response({'path': rel, 'size': st.st_size, 'modified': st.st_mtime})
    return web.json_response(rel)
@routes.get('/userdata/{sub}/{tail:.+}')
async def _get(req):
    p = _abs(req.match_info['sub'] + '/' + req.match_info['tail'])
    return web.FileResponse(p) if os.path.isfile(p) else web.Response(status=404)
@routes.post('/userdata/{sub}/{tail:.+}')
async def _post(req):
    full = req.match_info['sub'] + '/' + req.match_info['tail']
    if '/move/' in full:  # yeniden adlandır / taşı
        src, dst = (_abs(x) for x in full.split('/move/', 1))
        if not os.path.isfile(src):
            return web.Response(status=404)
        if os.path.exists(dst) and req.query.get('overwrite', 'true') == 'false':
            return web.Response(status=409, text='File already exists')
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        os.replace(src, dst)
        return _info(dst, req.query.get('full_info', 'false') == 'true')
    p = _abs(full)
    if os.path.exists(p) and req.query.get('overwrite', 'true') == 'false':
        return web.Response(status=409, text='File already exists')
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'wb') as fh:
        fh.write(await req.read())
    return _info(p, req.query.get('full_info', 'false') == 'true')
@routes.delete('/userdata/{sub}/{tail:.+}')
async def _delete(req):
    p = _abs(req.match_info['sub'] + '/' + req.match_info['tail'])
    if not os.path.isfile(p):
        return web.Response(status=404)
    os.remove(p)
    return web.Response(status=204)
NODE_CLASS_MAPPINGS = {}
''', encoding='utf-8')

# Manager güvenlik seviyesi: listeden ve Git adresinden eklenti kurulabilsin
mcfg = SHARED / 'user' / '__manager' / 'config.ini'
mcfg.parent.mkdir(parents=True, exist_ok=True)
if not mcfg.exists():
    mcfg.write_text('[default]\nsecurity_level = normal-\n', encoding='utf-8')

# Eklentiler PyTorch'u değiştiremesin (yanlış torch = GPU'suz ComfyUI)
import importlib.metadata as _md
CONSTRAINTS = Path('/content/pip_constraints.txt')
CONSTRAINTS.write_text(''.join(f'{p}=={_md.version(p)}\n' for p in ('torch', 'torchvision', 'torchaudio')))

def install_node_requirements():
    """Drive'daki her eklentinin bağımlılıklarını kur (pip önbelleğinden, hızlı)."""
    for d in sorted(p for p in cn.iterdir() if p.is_dir()):
        req = d / 'requirements.txt'
        if req.is_file():
            r = subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '-r', str(req), '-c', str(CONSTRAINTS)], capture_output=True, text=True)
            print(('  ✓ ' if r.returncode == 0 else '  ⚠️ ') + d.name + ('' if r.returncode == 0 else ': ' + r.stderr.strip().splitlines()[-1][:200]))
    lines = [l.strip() for l in EXTRA_REQ.read_text(encoding='utf-8').splitlines() if l.strip() and not l.startswith('#')]
    if lines:
        print('extra_requirements.txt:', lines); pip(*lines)

def fetch_models(files, cache_dir):
    """files: [(hf_repo, dosya_yolu, models/ altındaki klasör)]. Önce Hugging Face (en hızlı),
    hata olursa Drive yedeği; Drive'da olmayan dosya Drive'a da yedeklenir."""
    from huggingface_hub import hf_hub_download
    import time
    cache_dir = Path(cache_dir); cache_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.time(); backups = []
    for repo, name, folder in files:
        target = COMFY / 'models' / folder / Path(name).name
        target.parent.mkdir(parents=True, exist_ok=True)
        cached = cache_dir / Path(name).name
        if not target.is_file():
            try:
                got = Path(hf_hub_download(repo_id=repo, filename=name, local_dir='/content/hf'))
                shutil.move(str(got), str(target))
            except Exception as e:
                if cached.is_file():
                    print(f'⚠️ HF hata verdi ({type(e).__name__}), Drive yedeğinden:', cached.name)
                    shutil.copy(str(cached), str(target))
                else:
                    raise
        if not cached.is_file() or cached.stat().st_size != target.stat().st_size:
            backups.append((target, cached))
        print(f'  {folder:<20} {target.name[:64]:<64} {target.stat().st_size / 2**30:5.1f} GiB')
    print(f'✅ Modeller hazır ({(time.time() - t0) / 60:.1f} dk)')
    if backups:
        import threading
        def _backup():
            with open('/content/drive_backup.log', 'a') as log:
                for t, c in backups:
                    log.write(f'kopyalanıyor {c.name}\n'); log.flush()
                    shutil.copy(str(t), str(c) + '.part'); Path(str(c) + '.part').rename(c)
                log.write('BITTI\n')
        threading.Thread(target=_backup, daemon=True).start()
        print(f'💾 {len(backups)} dosya arka planda Drive\'a yedekleniyor (ilerleme: /content/drive_backup.log). Bitmeden çalışma zamanını kapatma.')

def start_comfy(output_dir, sage=False, extra_args=()):
    """ComfyUI'yi arka planda başlat. İş akışları/ayarlar Drive'daki ortak user klasöründe."""
    import time, urllib.request
    g = globals()
    if 'server' in g and g['server'].poll() is None:
        g['server'].terminate(); g['server'].wait()
    args = [sys.executable, 'main.py', '--listen', '127.0.0.1', '--port', '8188',
            '--user-directory', str(SHARED / 'user'), '--input-directory', str(SHARED / 'input'),
            '--output-directory', str(output_dir),
            '--enable-manager', '--enable-cors-header', '--enable-compress-response-body', *extra_args]
    if sage:
        args.append('--use-sage-attention')
    g['server'] = subprocess.Popen(args, cwd=str(COMFY), stdout=open('/content/comfyui.log', 'w'), stderr=subprocess.STDOUT)
    for _ in range(240):
        try:
            urllib.request.urlopen('http://127.0.0.1:8188/system_stats', timeout=2); print('✅ ComfyUI çalışıyor' + (' (SageAttention açık)' if sage else '')); return
        except Exception:
            time.sleep(2)
    print(open('/content/comfyui.log', encoding='utf-8', errors='ignore').read()[-3000:])
    raise RuntimeError('ComfyUI açılmadı, yukarıdaki log\'a bak')

def install_sage():
    try:
        import sageattention  # noqa
    except ImportError:
        pip('sageattention', '-c', str(CONSTRAINTS))

def open_ui(port=8188, text='🖥 ComfyUI arayüzünü aç'):
    from google.colab import output
    output.serve_kernel_port_as_window(port, anchor_text=text)

print('✅ Ortak altyapı hazır →', SHARED)
