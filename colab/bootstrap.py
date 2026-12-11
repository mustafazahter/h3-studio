# H3 Studio bootstrap: run this in ANY Colab cell (no secret needed; GH_TOKEN is optional for forks).
# It downloads colab/H3_Studio.ipynb from the repo, saves it to Drive as
# "Colab Notebooks/H3 Studio.ipynb" and prints a link that opens it in Colab.
import os, json, time, urllib.request, urllib.error, urllib.parse
from pathlib import Path

REPO, BRANCH, NB_PATH = 'mustafazahter/h3-studio', 'main', 'colab/H3_Studio.ipynb'
DRIVE_NAME = 'H3 Studio.ipynb'

try:
    from google.colab import drive
except ImportError:
    raise SystemExit('Bu betik yalnız Google Colab içinde çalışır.')
try:                                   # optional: only for forks / private mirrors
    from google.colab import userdata
    token = userdata.get('GH_TOKEN')
except Exception:
    token = None

# 1) download the notebook: public raw URL, or the contents API when a token is present
if token:
    req = urllib.request.Request(
        f'https://api.github.com/repos/{REPO}/contents/{NB_PATH}?ref={urllib.parse.quote(BRANCH)}',
        headers={'Authorization': f'Bearer {token}', 'Accept': 'application/vnd.github.raw+json',
                 'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'h3-studio-bootstrap'})
else:
    req = urllib.request.Request(f'https://raw.githubusercontent.com/{REPO}/{BRANCH}/{NB_PATH}',
                                 headers={'User-Agent': 'h3-studio-bootstrap'})
try:
    data = urllib.request.urlopen(req, timeout=60).read()
except urllib.error.HTTPError as e:
    raise SystemExit(f'GitHub {e.code}: defter indirilemedi ({REPO}, dal {BRANCH}). Depo/dal adını ve bağlantını kontrol et.')
json.loads(data)  # must be a valid notebook

# 2) save to Drive
drive.mount('/content/drive')
dest_dir = Path('/content/drive/MyDrive/Colab Notebooks'); dest_dir.mkdir(parents=True, exist_ok=True)
dest = dest_dir / DRIVE_NAME
dest.write_bytes(data)
print('Kaydedildi:', dest)

# 3) find the Drive file id (Drive API through the Colab login) and print a Colab link
link = None
try:
    from google.colab import auth
    from googleapiclient.discovery import build
    auth.authenticate_user()
    svc = build('drive', 'v3', cache_discovery=False)
    q = f"name = '{DRIVE_NAME}' and trashed = false and mimeType != 'application/vnd.google-apps.folder'"
    for _ in range(10):                       # Drive for desktop syncs a few seconds after the write
        files = svc.files().list(q=q, orderBy='modifiedTime desc', pageSize=5, fields='files(id,name,modifiedTime)').execute()['files']
        if files:
            link = f"https://colab.research.google.com/drive/{files[0]['id']}"; break
        time.sleep(3)
except Exception as e:
    print('Drive API kullanılamadı:', type(e).__name__)
from IPython.display import HTML, display
if link:
    print('Aç:', link)
    display(HTML(f'<a href="{link}" target="_blank" style="font-size:16px">▶ H3 Studio defterini aç</a>'))
else:
    print("Bağlantı üretilemedi. Drive'ı aç → 'Colab Notebooks' → 'H3 Studio.ipynb' dosyasına çift tıkla (Colab ile aç).")
