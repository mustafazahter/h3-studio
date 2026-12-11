#@title ③-b (Yedek) Cloudflare bağlantısıyla aç: tarayıcıdaki Google hesabı Colab'dan farklıysa bunu kullan
#@markdown ⚠️ **Bu adreste şifre yok**: adresi bilen herkes GPU'nu ve Drive'daki çalışmalarını kullanabilir. Herkese açık bir yere yapıştırma, işin bitince çalışma zamanını kapat.
import subprocess, re, time
if not Path('/content/cloudflared').exists():
    subprocess.run(['wget', '-q', '-O', '/content/cloudflared',
                    'https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64'], check=True)
    subprocess.run(['chmod', '+x', '/content/cloudflared'], check=True)
# Tunnel output goes to a file, not a PIPE: an unread PIPE fills up and stalls the tunnel
if 'tun' in globals() and tun.poll() is None:
    tun.terminate(); tun.wait()
open('/content/cloudflared.log', 'w').close()
tun = subprocess.Popen(['/content/cloudflared', 'tunnel', '--no-autoupdate', '--url', 'http://127.0.0.1:8190'],
                       stdout=open('/content/cloudflared.log', 'a'), stderr=subprocess.STDOUT)
url = None
for i in range(60):
    time.sleep(1)
    m = re.search(r'https://[a-z0-9-]+\.trycloudflare\.com', open('/content/cloudflared.log').read())
    if m:
        url = m.group(0); break
print('👉 H3 Studio:', url or '(adres alınamadı, /content/cloudflared.log dosyasına bak)')
