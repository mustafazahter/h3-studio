# H3 Studio

[English](README.md) · [Türkçe](README.tr.md)

[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/mustafazahter/h3-studio/blob/main/colab/H3_Studio.ipynb)

**MiniMax H3** (ses ve görüntüyü birlikte üreten video modeli) ve **H3-Image** modelleri için web stüdyosu. Google
Colab'da (L4, 24 GB VRAM) ComfyUI'nin yanında çalışır. *H3 Toybox*'ın lüks arayüzlü, sanal deneme sekmeli, çok daha
güçlü Film Ajanlı, daha temiz sesli ve hazır ComfyUI iş akışlı yeniden yapımıdır. Arayüz Türkçedir; kod ve İngilizce
belgeler İngilizcedir.

> **H3 Studio, dseditor'un [H3 Toybox](https://github.com/dseditor/minimax-h3-colab) projesinden yola çıktı; özgün işin
> tüm emeği yazarına aittir.** Sunucu ve arayüz bu proje için yeniden yapıldı; özgün projenin yeniden adlandırılmış bir
> referans kopyası `vendor/h3-studio-upstream/` içindedir (bkz. oradaki NOTICE.md ve [LICENSE-NOTICE.md](LICENSE-NOTICE.md)).

![Açık tema](design/screenshots/porcelain.png) <!-- yer tutucu: design/b-porcelain.html ekran görüntüsü -->
![Koyu tema](design/screenshots/graphite.png) <!-- yer tutucu: design/c-graphite.html ekran görüntüsü -->

## Özellikler

| Sekme | Ne yapar |
|---|---|
| **Görsel** | H3-Image (en iyi) veya P-H3 (hızlı) ile metinden görsel ve çok referanslı düzenleme. Prompt iyileştirme yerel 9B, Gemini veya OpenAI uyumlu uç noktayla çalışır. |
| **Video** | Referans (Ref2VA: 9 görsel / 3 video / 3 ses), ilk/son kare ve metin modları; video uzatma; hareket yoğunluğu ve yönetmen becerileri; **ses kalitesi** ve isteğe bağlı ses iyileştirme. |
| **Giydirme** | Sanal deneme: bir kişi ve en fazla on parça (üst, alt, elbise, dış giyim, ayakkabı, çanta, takı, saat, gözlük, şapka); çıktı görsel ya da kısa video. |
| **Film Ajanı** | Fikri çok planlı filme çevirir: plan, karakter sayfası, ana kareler, storyboard onayı, planlar, sesle birleştirme. Şablonlar: varsayılan ve yönetmen shotlist'i. |
| **Projeler** | Kütüphane klasörlerini, işleri ve film çalışmalarını gruplar. |
| Kütüphane | Görsel, video, ses sürükle-bırak, klasörler, sesli büyük görüntüleyici. |

İki tema (açık Porcelain, koyu Graphite). Her şey düz ComfyUI iş akışı olarak da var:
[docs/tr/WORKFLOWS.md](docs/tr/WORKFLOWS.md).

## Hızlı başlangıç

1. Yukarıdaki **Open in Colab** düğmesine tıkla (depo herkese açık, yetki gerekmez).
2. Çalışma zamanı: **L4 GPU**.
3. İsteğe bağlı ama önerilir: Colab sol menüsünde anahtar simgesi (Sırlar), `HF_TOKEN` (Hugging Face, salt-okunur) ekle ve
   "Notebook erişimi"ni aç. Ayrıntı: [docs/tr/SETUP.md](docs/tr/SETUP.md).
4. Hücreleri yukarıdan aşağıya çalıştır: **⓪ Altyapı**, **① Eklentiler**, **② Modeller** (istediğin grupları işaretle),
   **③ Başlat**. "H3 Studio'yu aç" bağlantısına tıkla. Tarayıcın Colab'dan farklı Google hesabındaysa **③-b**'yi çalıştır
   (Cloudflare bağlantısı, şifresiz, dikkat).
5. Sorun olursa **🔍 Tanılama** hücresini çalıştır.

### Alternatif: bootstrap tek satırı

Herhangi bir Colab hücresine yapıştır (sır gerekmez). Defteri `Drive'ım/Colab Notebooks/H3 Studio.ipynb`
olarak kaydeder ve açma bağlantısını yazar:

```python
import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/mustafazahter/h3-studio/main/colab/bootstrap.py').read().decode())
```

## Drive düzeni

```
Drive'ım/
  ComfyUI/            ortak altyapı (diğer H3 defterleriyle paylaşılır)
    custom_nodes/     kendi eklentilerin           user/    iş akışları + ayarlar (içinde H3 Studio/ klasörü)
    pip_cache/        pip önbelleği                input/   ComfyUI girdileri
    extra_requirements.txt
  H3Studio/           "Çıktıları Drive'a kaydet" (varsayılan açık)
    library/ outputs/ output/ film/ jobs.json stats.json config.json
  H3_models/          isteğe bağlı model yedeği ("Modelleri Drive'a yedekle", varsayılan kapalı)
```

## Model profilleri ve nedeni

Toybox üç hızlandırıcıyı üst üste kullanıyordu (turbo pişirilmiş birleşim, Pika damıtılmış adaptör, turbo LoRA), üstüne
8 adım ve iki aşamalı SelfLift. Robotik ve gürültülü sesin ana nedeni bu ([design/RESEARCH.md](design/RESEARCH.md)).
H3 Studio profil sunar; varsayılan **Kalite**.

| Profil | Model | Hızlandırıcı | Kullanım |
|---|---|---|---|
| **Kalite** (varsayılan) | resmi Ref2VA int8 | yalnız Pika Flex LoRA, ComfyUI belgesindeki gibi (lcm, 6 Pika sigması, CFG 1) | günlük iş, temiz ses |
| **Maksimum** | aynı taban | yok, 20 adım `res_multistep` | en iyi ses, yavaş |
| **Hızlı** | Singularity x 10Eros birleşimi | Toybox yığını (8 adım) | hızlı taslak, ses daha zayıf |

Ses, son tam çözünürlüklü gizil (latent) uzaydan çözülür, kayıpsız saklanır ve tek seferde birleştirilir (AAC 256 kbps).
İsteğe bağlı **Ses iyileştirme** (32 → 48 kHz süper çözünürlük, sonra gürültü azaltma) kendi eklentisini ister; doctor
raporu bunu denetler. L4 hızları henüz ölçülmedi; defter indirme ve başlatma sürelerini yazdırır.

## Giydirme yöntemi

Bugün bilinen en iyi yöntem (H3'e özel bir giydirme LoRA'sı yok): **H3-Image** + **Reference Fidelity LoRA** (güç 1.0)
ile tek çok-referanslı düzenleme. Görsel 1 kişi, her parça ayrı görsel; prompt özneleri adlandırır ve yüz, saç, vücut,
poz, eller, arka plan ve ışığın aynen kalmasını söyler; kimlik güvenliği için prompt genişletici kapalıdır. Üzerindeki
kıyafet önce izole edilebilir ("try-off"). Üst, alt ve elbise için **FASHN VTON v1.5** motoru da var (Apache-2.0). Video
çıktısında giydirilmiş görsel, ürünler özne referansı olarak, bir Ref2VA planının ilk karesi olur.

## Film Ajanı

Şablonlar: **default** (Toybox davranışı, 60 sn'ye kadar) ve **shotlist** (genel stil öneki, numaralı sahneler, her biri
en çok 15 sn'lik prompt'lara bölünür). Aşamalar: plan, karakter sayfası, ana kareler, storyboard onayı, planlar, sesle
birleştirme. Çalışma durumu kaydedilir; çalışma zamanı kopsa devam edilir.

## Claude'dan kullan (MCP)

**③-c** hücresini çalıştırınca Colab oturumu uzak bir MCP sunucusu olur: Claude Code ya da Claude Desktop bu oturumda video
ve görsel üretir, giydirme ve Film Ajanı'nı, ComfyUI iş akışlarını çalıştırır. Hücre hazır bir
`claude mcp add --scope user --transport http h3-studio <adres>/mcp --header "Authorization: Bearer <anahtar>"` komutu yazar. Tünel
yalnız anahtarla korunan küçük bir kapıya ulaşır, stüdyo arayüzüne asla. Araçlar, kurulum ve güvenlik modeli:
[docs/tr/MCP.md](docs/tr/MCP.md).
[skills/h3-studio](skills/h3-studio/SKILL.md) içindeki Claude Code skill'i, Claude'un bunu barındırılan bir üretim
servisi gibi kullanmasını sağlar (prompt, ayarlar, bekleme, sonuçlar); kurulumu aynı belgede.

## Lisanslar ve sınırlar

- **MiniMax H3 / H3-Image Community License**: AB, Birleşik Krallık, Güney Kore ve ABD'de ayrı anlaşma olmadan kullanılamaz;
  arayüz "MiniMax H3" gösterir; yapay zekâ içeriği belirtilmeli; rıza olmadan taklit yok.
- FLUX modelleri kullanılmaz. FASHN VTON v1.5 Apache-2.0.
- H3 Toybox'ın (çıkış noktası) lisans dosyası yok; kodu bu depoya dahil değil.

Ayrıntı: [LICENSE-NOTICE.md](LICENSE-NOTICE.md).

## Teşekkürler

[H3 Toybox](https://github.com/dseditor/minimax-h3-colab) (dseditor, temel alınan proje), MiniMax (H3), Comfy-Org (ComfyUI,
H3 paketleme), Pika (Flex Ref2VA LoRA), PrunaAI (P-H3-Image), FASHN AI (VTON), T8mars (ses köprüsü ve prompt becerileri),
NikoDemon80 (H3 Motion Context), facok (SelfLift), banyenbkk (Reference Fidelity LoRA).

## Depo

`studio/` web uygulaması · `workflows/` ComfyUI grafikleri · `colab/` defter ve bootstrap · `scripts/` dönüştürücüler ·
`docs/` belgeler (`docs/tr/` Türkçe) · `design/` arayüz tasarımları ve araştırma · `vendor/` yalnız referans.
Bir hücreyi düzenledikten sonra defteri yeniden üret: `python3 colab/build_notebook.py`.
