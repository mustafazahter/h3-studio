# H3 Studio · Colab

**MiniMax H3** (ses ve görüntüyü birlikte üreten video modeli) ve **H3-Image** için lüks arayüzlü bir stüdyo: Görsel, Video, **Giydirme** (sanal deneme), **Film Ajanı** ve Projeler sekmeleri. ComfyUI arka planda motor olarak çalışır; istersen hazır iş akışlarını ComfyUI arayüzünden de açabilirsin.

Hücreleri **yukarıdan aşağıya** çalıştır. Çalışma zamanı: **L4 GPU** (A100 de olur, T4 olmaz).

| Adım | Ne yapar |
|---|---|
| ⓪ Altyapı | GPU/sürücü kontrolü, Drive, ComfyUI, H3 Studio kodunu indirir |
| ① Eklentiler | Gerekli ComfyUI eklentilerini ortak Drive klasörüne kurar |
| ② Modeller | Seçtiğin profillerin modellerini indirir (disk kontrolü, tablo, süre) |
| ③ Başlat | ComfyUI + H3 Studio'yu açar, iş akışlarını ComfyUI menüsüne koyar |
| ③-b | Google hesabı farklıysa Cloudflare bağlantısı (şifresiz, dikkat) |
| ③-c | İsteğe bağlı **MCP**: Claude Code / Claude Desktop bu Colab'da video, görsel, giydirme, film ve iş akışı çalıştırır (anahtarlı) |
| 🔍 Tanılama | Bir şey çalışmazsa: GPU, kayıtlar, eksik model/eklenti raporu |

**Colab sırları** (sol menü 🔑 → "Notebook erişimi" açık):
- `HF_TOKEN` — Hugging Face indirmeleri için (önerilir, salt-okunur)
- `GH_TOKEN` — isteğe bağlı; yalnız fork / özel yansı için

**Model profilleri**
- **Video Kalite** (varsayılan): resmi Ref2VA int8 + yalnız Pika Flex LoRA. Tek hızlandırıcı olduğu için ses temiz kalır.
- **Video Hızlı**: Toybox birleşimi + LoRA'lar (8 adım). Hızlıdır ama ses daha robotik olabilir.
- **H3-Image** (en iyi görsel, + Reference Fidelity LoRA), **P-H3** (hızlı görsel), **FASHN VTON** (yalnız üst/alt/elbise), yerel prompt iyileştirici (9B), ses iyileştirme.
- Hız ölçümleri henüz yok; ilk koşularda süreleri ② ve ③ çıktılarından not al.

**Lisans ve sınırlar.** MiniMax H3 / H3-Image **Community License**: AB, Birleşik Krallık, Güney Kore ve ABD'de ayrı anlaşma olmadan kullanılamaz. Arayüzde "MiniMax H3" atfı gösterilir, üretilen içeriğin yapay zekâ ürünü olduğu belirtilmelidir, rızası olmayan kişilerin taklidi yasaktır. Ayrıntı: depodaki `LICENSE-NOTICE.md`.

H3 Studio, dseditor'un **H3 Toybox** projesinden yola çıktı; özgün işin tüm emeği yazarına aittir. Teşekkürler: MiniMax, Comfy-Org, Pika, PrunaAI, FASHN, T8mars, NikoDemon80, facok.
