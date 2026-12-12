#@title ③-c MCP: Claude Code / Claude Desktop bu Colab'da video, görsel, giydirme, film ve iş akışı çalıştırsın
#@markdown Önce ③'ü çalıştır. Bu hücreyi çalıştırmadıkça MCP kapalıdır. Cloudflare bağlantısı yalnız MCP kapısına (8192) açılır; stüdyo arayüzü o adresten **açılmaz**.
#@markdown ⚠️ Çıkan **anahtar bir şifredir**: bilen herkes GPU'nu ve Drive'daki çalışmalarını kullanabilir. Kimseyle paylaşma, herkese açık yere yapıştırma. Sızdıysa **YENI_ANAHTAR**'ı işaretleyip hücreyi tekrar çalıştır (eski anahtar ve bağlantılar geçersiz olur), sonra işareti kaldır.
#@markdown Her yeni çalışma zamanı **yeni bir adres** verir: Claude'daki kaydı o zaman yenile. Anahtar çalışmaların klasöründe (`H3Studio/mcp_token`) durur, değişmez.
YENI_ANAHTAR = False  #@param {type:"boolean"}
import subprocess, re, time, json, sys, os, urllib.request
from pathlib import Path

try:
    urllib.request.urlopen('http://127.0.0.1:8190/api/config', timeout=10)
except Exception:
    raise RuntimeError('H3 Studio çalışmıyor: önce ③ Başlat hücresini çalıştır')

# ---- the MCP gateway (only /mcp and signed downloads; the studio UI stays on 8190, not tunnelled)
if 'mcp_proc' in globals() and mcp_proc.poll() is None:
    mcp_proc.terminate(); mcp_proc.wait()
mcp_proc = subprocess.Popen(
    [sys.executable, 'studio/mcp_gateway.py', '--port', '8192'], cwd=str(STUDIO),
    env=dict(os.environ, H3STUDIO_DATA=str(DATA), H3STUDIO_URL='http://127.0.0.1:8190',
             H3STUDIO_MCP_ROTATE='1' if YENI_ANAHTAR else '0'),
    stdout=open('/content/h3studio_mcp.log', 'w'), stderr=subprocess.STDOUT)
for i in range(30):
    try:
        urllib.request.urlopen('http://127.0.0.1:8192/healthz', timeout=2); break
    except Exception:
        time.sleep(1)
else:
    print(open('/content/h3studio_mcp.log', encoding='utf-8', errors='ignore').read()[-2000:])
    raise RuntimeError('MCP kapısı başlamadı, yukarıdaki kayda bak')

# ---- Cloudflare quick tunnel to the gateway port only
if not Path('/content/cloudflared').exists():
    subprocess.run(['wget', '-q', '-O', '/content/cloudflared',
                    'https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64'], check=True)
    subprocess.run(['chmod', '+x', '/content/cloudflared'], check=True)
if 'mcp_tun' in globals() and mcp_tun.poll() is None:
    mcp_tun.terminate(); mcp_tun.wait()
open('/content/cloudflared_mcp.log', 'w').close()
mcp_tun = subprocess.Popen(['/content/cloudflared', 'tunnel', '--no-autoupdate', '--url', 'http://127.0.0.1:8192'],
                           stdout=open('/content/cloudflared_mcp.log', 'a'), stderr=subprocess.STDOUT)
mcp_url = None
for i in range(60):
    time.sleep(1)
    m = re.search(r'https://[a-z0-9-]+\.trycloudflare\.com', open('/content/cloudflared_mcp.log').read())
    if m:
        mcp_url = m.group(0) + '/mcp'; break
if not mcp_url:
    raise RuntimeError('Cloudflare adresi alınamadı, /content/cloudflared_mcp.log dosyasına bak')

mcp_token = (DATA / 'mcp_token').read_text(encoding='utf-8').strip()
print('✅ MCP hazır:', mcp_url, '(adresin açılması 10-30 sn sürebilir)\n')
print('1) Claude Code: bilgisayarının terminalinde çalıştır (eski kayıt varsa önce: claude mcp remove h3-studio -s user)\n')
print(f'claude mcp add --scope user --transport http h3-studio {mcp_url} --header "Authorization: Bearer {mcp_token}"\n')
print('2) Claude Desktop: claude_desktop_config.json içindeki "mcpServers"a ekle (Node.js gerekir), Claude Desktop\'ı yeniden başlat\n')
print(json.dumps({'mcpServers': {'h3-studio': {
    'command': 'npx', 'args': ['-y', 'mcp-remote', mcp_url, '--header', 'Authorization:${H3_AUTH}'],
    'env': {'H3_AUTH': 'Bearer ' + mcp_token}}}}, indent=2))
print('\n⚠️ Anahtar bir şifredir: paylaşma. Yeni çalışma zamanında adres değişir, kaydı yenile. '
      'Kapatmak için: çalışma zamanını kapat (ya da mcp_tun.terminate()).')
