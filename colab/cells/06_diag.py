#@title 🔍 Tanılama: bir şey çalışmazsa bu hücreyi çalıştır (GPU, kayıtlar, eksik model/eklenti)
import subprocess, json, urllib.request
from pathlib import Path
print(subprocess.run(['nvidia-smi'], capture_output=True, text=True).stdout)
print(subprocess.run(['free', '-g'], capture_output=True, text=True).stdout)
print(subprocess.run(['df', '-h', '/content'], capture_output=True, text=True).stdout)
def tail(path, n=3000, keys=None):
    try:
        txt = open(path, encoding='utf-8', errors='ignore').read()
    except OSError:
        return '(kayıt yok: ' + path + ')'
    if keys:
        txt = '\n'.join(l for l in txt.splitlines() if any(k in l for k in keys))
    return txt[-n:]
print('---- ComfyUI (hata satırları) ----')
print(tail('/content/comfyui.log', 4000, ('error', 'Error', 'Traceback', 'out of memory', 'SelfLift timing', 'Prompt executed', 'IMPORT FAILED')))
print('---- H3 Studio ----')
print(tail('/content/h3studio.log', 3000))
print('---- MCP kapısı (③-c) ----')
print(tail('/content/h3studio_mcp.log', 1500))
print('---- Doctor (eksik model / eklenti) ----')
try:
    d = json.load(urllib.request.urlopen('http://127.0.0.1:8190/api/doctor', timeout=20))
    print('ComfyUI bağlı:', d.get('comfy'))
    for k, v in (d.get('features') or {}).items():
        print(('✓ ' if v.get('ok') else '✗ ') + k, '' if v.get('ok') else '→ eksik: ' + ', '.join(map(str, v.get('missing', []))))
except Exception as e:
    print('Studio /api/doctor yanıt vermedi:', type(e).__name__, e)
