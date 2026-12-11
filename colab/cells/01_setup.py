#@title ⓪ Altyapı: GPU kontrolü + ComfyUI + H3 Studio kodu (eklentiler ve iş akışları Drive'da kalıcı)
#@markdown Ortak altyapı `Drive'ım/ComfyUI/` altındadır (diğer H3 defterleriyle paylaşılır):
#@markdown - `custom_nodes/` eklentiler · `user/` iş akışları ve ayarlar · `pip_cache/` paket önbelleği · `extra_requirements.txt` kendi paketlerin
#@markdown
#@markdown H3 Studio kodu herkese açık depodan (`mustafazahter/h3-studio`) indirilir; token gerekmez. (İsteğe bağlı `GH_TOKEN` sırrı yalnız fork / özel yansı içindir.)
#@markdown
#@markdown Sürüm / dal (boş bırak = `main`):
STUDIO_DALI = "main"  #@param {type:"string"}
import torch, shutil, subprocess, sys, os, json, base64, re
from pathlib import Path

# ---- 1) GPU check: stop before installing anything on an unsuitable machine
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

# ---- 2) Drive: persistent shared folders
from google.colab import drive
drive.mount('/content/drive')
SHARED = Path('/content/drive/MyDrive/ComfyUI')
for d in ('custom_nodes', 'user/default/workflows', 'pip_cache', 'output', 'input'):
    (SHARED / d).mkdir(parents=True, exist_ok=True)
EXTRA_REQ = SHARED / 'extra_requirements.txt'
if not EXTRA_REQ.exists():
    EXTRA_REQ.write_text('# Buraya her açılışta kurulmasını istediğin Python paketlerini yaz (her satıra bir tane)\n', encoding='utf-8')
os.environ['PIP_CACHE_DIR'] = str(SHARED / 'pip_cache')

# ---- 3) Colab secrets
try:
    from google.colab import userdata
except Exception:
    userdata = None

def secret(name):
    try:
        return userdata.get(name) or None
    except Exception:
        return None

HF_TOKEN = secret('HF_TOKEN')
if HF_TOKEN:
    os.environ['HF_TOKEN'] = HF_TOKEN; print('HF_TOKEN okundu')
else:
    print('HF_TOKEN yok: anonim indirilecek (yoğun saatlerde yavaşlayabilir)')

def pip(*args):
    subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', *args], check=True)

GIT_ENV = {**os.environ, 'GIT_TERMINAL_PROMPT': '0'}   # never wait for a username prompt

def clone(url, dest):
    """Shallow clone, or update an existing checkout; gives up after 5 minutes instead of hanging."""
    dest = Path(dest)
    if not (dest / '.git').exists():
        subprocess.run(['git', 'clone', '-q', '--depth', '1', url, str(dest)], check=True, env=GIT_ENV, timeout=300)
    else:
        try:
            subprocess.run(['git', '-C', str(dest), 'pull', '-q', '--ff-only'], check=False, env=GIT_ENV, timeout=300)
        except subprocess.TimeoutExpired:
            print('  ⚠️', dest.name, 'güncellenemedi (zaman aşımı), mevcut sürüm kullanılıyor')

# ---- 4) H3 Studio code (public repo, cloned anonymously). GH_TOKEN is optional (forks / private mirrors):
# if present it is passed as an HTTP header, never printed, never stored in .git/config.
STUDIO = Path('/content/h3-studio')
GH_TOKEN = secret('GH_TOKEN')
REPO_URL = 'https://github.com/mustafazahter/h3-studio'
_auth = ('-c', 'http.extraheader=Authorization: Basic ' + base64.b64encode(f'x-access-token:{GH_TOKEN}'.encode()).decode()) if GH_TOKEN else ()

def _git(*args, cwd=None):
    r = subprocess.run(['git', *_auth, *args], cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        err = (r.stderr or r.stdout)
        if GH_TOKEN:
            err = err.replace(GH_TOKEN, '***')
        raise RuntimeError('git hatası: ' + err.strip()[-600:] + '\n→ İnternet bağlantısını ve dal adını (STUDIO_DALI) kontrol et.')
    return r.stdout

_branch = (STUDIO_DALI or 'main').strip()
if (STUDIO / '.git').exists():
    _git('fetch', '-q', 'origin', _branch, cwd=STUDIO)
    _git('checkout', '-q', '-B', _branch, 'FETCH_HEAD', cwd=STUDIO)   # pull, but robust against branch switches
    print('H3 Studio güncellendi:', _git('log', '-1', '--format=%h %s', cwd=STUDIO).strip())
else:
    _git('clone', '-q', '--depth', '1', '--branch', _branch, REPO_URL, str(STUDIO))
    print('H3 Studio indirildi:', _git('log', '-1', '--format=%h %s', cwd=STUDIO).strip())
sys.path.insert(0, str(STUDIO / 'scripts'))

# ---- 5) ComfyUI (latest each start; custom nodes are linked from Drive)
COMFY = Path('/content/ComfyUI')
clone('https://github.com/Comfy-Org/ComfyUI.git', COMFY)
if not (torch.version.cuda or '').startswith('13'):
    print('CUDA 13 PyTorch kuruluyor (int8 ConvRot modelleri için gerekli)…')
    pip('torch', 'torchvision', 'torchaudio', '--index-url', 'https://download.pytorch.org/whl/cu130')
pip('-r', str(COMFY / 'requirements.txt'), 'huggingface_hub', 'hf_xet')
if (COMFY / 'manager_requirements.txt').exists():
    pip('-r', str(COMFY / 'manager_requirements.txt'))
# custom_nodes is a LOCAL folder: running git inside Google Drive hangs, so the packs H3 Studio needs are
# cloned locally on every start (a few seconds). Your own packs in Drive'ım/ComfyUI/custom_nodes are linked in.
cn = COMFY / 'custom_nodes'
if cn.is_symlink():
    cn.unlink()
cn.mkdir(exist_ok=True)

def link_drive_nodes(skip=()):
    """Link each pack from the Drive folder into custom_nodes, except the ones H3 Studio clones itself."""
    linked = []
    for d in sorted((SHARED / 'custom_nodes').iterdir()):
        if d.is_dir() and not d.name.startswith(('.', '__')) and d.name not in skip and not (cn / d.name).exists():
            (cn / d.name).symlink_to(d, target_is_directory=True); linked.append(d.name)
    if linked:
        print('  Drive eklentileri bağlandı:', ', '.join(linked))

# Colab's proxy decodes %2F in URLs, which breaks opening/saving workflows (404). This tiny node answers the decoded paths.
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
    if '/move/' in full:  # rename / move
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

# Manager security level: allow installing nodes from the list and from git URLs
mcfg = SHARED / 'user' / '__manager' / 'config.ini'
mcfg.parent.mkdir(parents=True, exist_ok=True)
if not mcfg.exists():
    mcfg.write_text('[default]\nsecurity_level = normal-\n', encoding='utf-8')

# Keep node packs from replacing PyTorch (a wrong torch = ComfyUI without GPU)
import importlib.metadata as _md
CONSTRAINTS = Path('/content/pip_constraints.txt')
PINNED = ('torch', 'torchvision', 'torchaudio', 'numpy')   # node packs must never replace these
CONSTRAINTS.write_text(''.join(f'{p}=={_md.version(p)}\n' for p in PINNED))

def install_node_requirements():
    """Install requirements of every custom node on Drive (fast, from the pip cache)."""
    for d in sorted(p for p in cn.iterdir() if p.is_dir()):
        req = d / 'requirements.txt'
        if req.is_file():
            # drop lines that pin the core packages (e.g. numpy<=1.26 would break ComfyUI); the constraints keep them as they are
            keep = [l for l in req.read_text(encoding='utf-8', errors='ignore').splitlines()
                    if re.split(r'[<>=!~;\[\s]', l.strip().lower(), maxsplit=1)[0] not in PINNED]
            tmp = Path('/content/_req_' + d.name + '.txt'); tmp.write_text('\n'.join(keep) + '\n', encoding='utf-8')
            r = subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '-r', str(tmp), '-c', str(CONSTRAINTS)], capture_output=True, text=True)
            print(('  ✓ ' if r.returncode == 0 else '  ⚠️ ') + d.name + ('' if r.returncode == 0 else ': ' + r.stderr.strip().splitlines()[-1][:200]))
    lines = [l.strip() for l in EXTRA_REQ.read_text(encoding='utf-8').splitlines() if l.strip() and not l.startswith('#')]
    if lines:
        print('extra_requirements.txt:', lines); pip(*lines)

def start_comfy(output_dir, sage=False, extra_args=()):
    """Start ComfyUI in the background. Workflows/settings live in the shared user folder on Drive."""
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
            urllib.request.urlopen('http://127.0.0.1:8188/system_stats', timeout=2); print('✅ ComfyUI çalışıyor'); return
        except Exception:
            time.sleep(2)
    print(open('/content/comfyui.log', encoding='utf-8', errors='ignore').read()[-3000:])
    raise RuntimeError("ComfyUI açılmadı, yukarıdaki log'a bak")

def open_ui(port=8188, text='🖥 ComfyUI arayüzünü aç'):
    from google.colab import output
    output.serve_kernel_port_as_window(port, anchor_text=text)

print('✅ Altyapı hazır →', SHARED, '| H3 Studio →', STUDIO)
