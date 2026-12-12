# Kurulum (Google Colab)

Dil: [English](../SETUP.md) · Türkçe

## Gereksinimler

- Colab kullanabilen bir Google hesabı ve yeterli Drive alanı (modeller varsayılan olarak Colab diskinde durur; Drive'da
  eklentiler, iş akışları ve çıktıların olur, birkaç GB; isteğe bağlı model yedeği 60+ GB ister).
- **L4 GPU**'lu Colab çalışma zamanı (A100 de olur, T4 olmaz: int8 modelleri çalıştıramaz). Sürücü 580+.
- Önerilen: Hugging Face hesabı (GitHub hesabı gerekmez; depo herkese açık).

## 1. Hugging Face token'ını oluştur (önerilir)

Hugging Face, **Settings → Access Tokens → Create new token → Read**. Olmazsa indirmeler anonim olur, yoğun saatlerde
yavaşlayabilir. Bir model sayfası lisans kabulü isterse aynı hesapla kabul et.

## 2. Colab sırrı olarak ekle

Colab'da sol kenar çubuğu, anahtar simgesi (**Sırlar**): ad `HF_TOKEN`, değer token, **Notebook erişimi açık**.

`GH_TOKEN` isteğe bağlıdır; yalnız bu deponun bir fork'u ya da özel yansısı için gerekir (fine-grained token, Contents:
Read-only). Defter token'ları yazdırmaz, dosyaya kaydetmez.

## 3. Defteri aç

**Yol A: rozet.** README'deki "Open in Colab" düğmesine tıkla.

**Yol B: bootstrap tek satırı.** Herhangi bir Colab defterinde çalıştır:

```python
import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/mustafazahter/h3-studio/main/colab/bootstrap.py').read().decode())
```

`Drive'ım/Colab Notebooks/H3 Studio.ipynb` dosyasını kaydeder ve bir bağlantı yazar (Drive API ile bulunur; olmazsa dosyayı
Drive'dan açmanı söyler). Defteri `main`'den yenilemek için istediğin zaman tekrar çalıştır.

**Çalışma zamanı → Çalışma zamanı türünü değiştir → L4 GPU** seç.

## 4. Hücreleri çalıştır

| Hücre | Not |
|---|---|
| ⓪ Altyapı | GPU/sürücü kontrolü, Drive, ComfyUI, Studio kodunu indirir. `STUDIO_DALI` alanı dal seçer. |
| ① Eklentiler | H3 Studio eklentileri her açılışta yerel diske klonlanır (Drive içinde git takılıyor). `Drive'ım/ComfyUI/custom_nodes` içindeki kendi eklentilerin bağlanır. İstemediğini işaretleme. |
| ② Modeller | Profilleri işaretle. Önce disk kontrolü, sonra 3 paralel indirme, sonra boyut ve dakikalı tablo. `MODELLERI_DRIVE_YEDEKLE` (varsayılan kapalı) `Drive'ım/H3_models` ile kopyalar. Liste `studio/models_manifest.json`'dan gelir. |
| ③ Başlat | ComfyUI ve Studio'yu açar, ComfyUI iş akışlarını kurar, özellik raporu yazar, iki bağlantı gösterir. `CIKTILARI_DRIVE_KAYDET` (açık) çıktıları `Drive'ım/H3Studio`'da tutar; `API_ANAHTARLARINI_DRIVE_KAYDET` (kapalı) API anahtarlarını da oraya yazar. |
| ③-b | Tarayıcının Google hesabı Colab'dan farklıysa Cloudflare tüneli. Şifresiz, adresi gizli tut. |
| ③-c | İsteğe bağlı **MCP** kapısı ve kendi tüneli: Claude Code / Claude Desktop bu oturumu kullanır. Anahtarlıdır; `claude mcp add` komutunu yazdırır. Bkz. [MCP.md](MCP.md). |
| 🔍 Tanılama | GPU, bellek, kayıt sonları, eksik model ve eklentiler. |

Bağlantı koparsa: ⓪, ①, ③'ü tekrar çalıştır (② yalnız yeni makinede gerekir; modeller çalışma zamanı diskinde durur,
Drive yedeğini açmadıysan).

## Sorun giderme

- **git hatası**: internet bağlantısını ve ⓪ hücresindeki `STUDIO_DALI` dal adını kontrol et.
- **ComfyUI'de iş akışı listesi 404**: Colab proxy'si `%2F`'yi çözüyor; ⓪ küçük bir düzeltme eklentisi kurar, ③'ü yeniden başlat.
- **Studio'da özellik gri**: doctor raporu eksik eklenti/modeli yazar; ①/②'de işaretleyip tekrar çalıştır.
- **Disk doldu**: ②'de grupları azalt ya da çalışma zamanını yeniden oluştur. Hızlı profil + H3-Image + iyileştirici birlikte ~110 GB ister.
