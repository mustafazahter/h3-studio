# MCP: H3 Studio'yu Claude'dan kullan

Dil: [English](../MCP.md) · Türkçe

**③-c** hücresi Colab oturumunu uzak bir [MCP](https://modelcontextprotocol.io) sunucusuna çevirir. Claude Code'a ya
da Claude Desktop'a eklediğinde Claude, Colab GPU'sunda doğrudan video ve görsel üretir, sanal giydirmeyi ve Film
Ajanı'nı, ComfyUI iş akışlarını çalıştırır, sonra sana indirme bağlantılarını verir.

③-c'yi çalıştırana kadar kapalıdır. Hücre küçük bir kapı (`studio/mcp_gateway.py`, port 8192) ve **yalnız** o kapıya
giden bir Cloudflare hızlı tüneli başlatır. Stüdyo arayüzüne (port 8190) bu yoldan asla ulaşılmaz.

## Kurulum

1. ⓪, ①, ②, ③'ü her zamanki gibi çalıştır ([SETUP.md](SETUP.md)).
2. **③-c MCP** hücresini çalıştır. Şunları yazar:
   - adres, `https://<rastgele>.trycloudflare.com/mcp`
   - Claude Code için hazır komut
   - Claude Desktop için bir JSON parçası
3. **Claude Code**: yazılan komutu bilgisayarındaki terminale yapıştır:

   ```
   claude mcp add --scope user --transport http h3-studio https://<rastgele>.trycloudflare.com/mcp --header "Authorization: Bearer <anahtar>"
   ```

   `claude mcp list` ile ya da Claude Code içinde `/mcp` ile kontrol et. Eski bir kayıt varsa önce
   `claude mcp remove h3-studio -s user` çalıştır.
4. **Claude Desktop**: ayar dosyası yalnız yerel programları başlatır, bu yüzden parça `mcp-remote` köprüsünü kullanır
   (Node.js gerekir). `claude_desktop_config.json` içinde `"mcpServers"` altına ekle, Claude Desktop'ı yeniden başlat:

   ```json
   {
     "mcpServers": {
       "h3-studio": {
         "command": "npx",
         "args": ["-y", "mcp-remote", "https://<rastgele>.trycloudflare.com/mcp", "--header", "Authorization:${H3_AUTH}"],
         "env": {"H3_AUTH": "Bearer <anahtar>"}
       }
     }
   }
   ```

   claude.ai (web) özel bağlayıcıları OAuth ister; bu kapı OAuth sunmaz.

Her yeni Colab çalışma zamanı **yeni bir adres** alır: ③-c'yi tekrar çalıştır ve kaydı güncelle. Anahtar çalışmaların
klasöründe durur ("Çıktıları Drive'a kaydet" açıksa `Drive'ım/H3Studio/mcp_token`) ve çalışma zamanları arasında
aynı kalır. Yenisi için **YENI_ANAHTAR**'ı işaretleyip ③-c'yi tekrar çalıştır (sonra işareti kaldır).

Sonra Claude'a örneğin şunları söyle: "H3 Studio'nun durumuna bak", "Şafakta bir balıkçı teknesinin 10 saniyelik
720p videosunu yap, martı ve motor sesi olsun", "Bu fotoğrafı yükle ve şu bağlantıdaki elbiseyi giydir, podyum videosu
olsun", "… hakkında 30 saniyelik shotlist filmi planla".

## Claude Code skill'i

`skills/h3-studio`, Claude'un bu araçları barındırılan bir üretim servisi gibi kullanmasını sağlayan bir Claude Code
skill'idir: `status`'a bakar, ayarları ve süre tahminini seçer, H3'e uygun prompt yazar (ses, diyalog, kesmeler,
referanslar), işi kuyruğa koyar, bitmesini bekler, önizleme ve bağlantıları getirir. İçindeki `scripts/h3_upload.py`
bilgisayarındaki dosyaları yükler (Claude Code yerel bir dosyayı araç çağrısıyla verimli gönderemez). Bir kez kur:

```
mkdir -p ~/.claude/skills && ln -s "$PWD/skills/h3-studio" ~/.claude/skills/h3-studio
```

Depo klasöründen çalıştır. Sonra düz cümleyle iste ("… 10 saniyelik dikey bir video yap"); Claude skill'i kendisi yükler.

## Araçlar

| Araç | Ne yapar |
|---|---|
| `status` | ComfyUI bağlantısı, kurulu özellikler (video profilleri, H3-Image, P-H3, FASHN, uzatma, ses iyileştirme), GPU, kuyruk, kabul edilen seçenekler. |
| `upload_asset` | Herkese açık bir `https://` adresinden (≤ 300 MB) ya da base64'ten (≤ 32 MB) kütüphaneye görsel, video veya ses ekler; asset id döndürür. |
| `list_assets` | Kütüphane, en yeni önce (`kind`, `search`, `limit`). |
| `generate_video` | Sesli MiniMax H3 videosu. `mode` text / ref / frames, `prompt`, `seconds` (3–15), `resolution` (480P/720P/1080P), `aspect`, `profile` (quality / max / fast), `seed`, `references` (asset id'ler; prompt'ta `@Image1`, `@Video1`, `@Audio1` diye anılır), `first_frame`, `last_frame`, `extend_video`, `audio_quality`, `use_rewriter`. |
| `generate_image` | H3-Image veya P-H3: `prompt`, `engine`, `references`, `size` (1K … 2.7K), `aspect`, `image_to_image_strength`, `seed`, `use_rewriter`. |
| `tryon` | Sanal giydirme: `person` + `items` (`slot`, `asset`, `kind` product / worn, `label`), `output` image / video, motor, korunacaklar, kalıp, video hareketi / kamera / süre. |
| `job_status` | Durum, aşama, yüzde ve kalan süre; `wait_seconds` (≤ 50) bitişi bekler. `task_…` kimliklerini de alır. |
| `list_jobs` | Son işler (`status` all / active / done / error). |
| `get_result` | Bitmiş işin indirme bağlantıları (1 saat geçerli, başlık gerekmez) ve küçük JPEG önizlemeleri. |
| `cancel_job` | İşi ComfyUI kuyruğundan çıkarır ya da keser; giydirmenin alt işlerini de. |
| `film_plan` | Fikirden Film Ajanı planı (`template` default / shotlist, `seconds`, rollü `references`, `planner`, `options`). |
| `film_start` / `film_stop` | Film çalışmasını başlatır ya da sürdürür / durdurur. |
| `film_approve` | Storyboard karelerini onaylar (tek `shot` ya da hepsi). |
| `film_status` | Aşamalar, çekimler, kareler ve son bağlantılar; `wait_seconds` planlarken / üretirken bekler. |
| `list_workflows` | `workflows/api` içindeki hazır ComfyUI iş akışları, notları ve değiştirilebilen alanları. |
| `run_workflow` | Listedeki bir iş akışını `name` ile ya da ham bir ComfyUI API `graph`'ını çalıştırır; değişiklikler: `prompt`, `seed`, `images` / `videos` / `audios` (asset id'ler, graph sırasıyla LoadImage / LoadVideo / LoadAudio düğümlerine) ve `inputs` (`{düğüm: {alan: değer}}`). Graph'ın kaydettiği her dosya sonuç olur. |

### Bir istek nasıl akar

Girdiler kütüphane dosyalarıdır: önce `upload_asset` ya da `list_assets`. Üretim araçları iş kimliğini hemen döndürür
(L4'te 10 sn 720p bir video birkaç dakika sürer ve işler sırayla çalışır). Claude sonra iş bitene kadar `job_status`'u
`wait_seconds` ile çağırır, bağlantılar için `get_result`'ı. Prompt iyileştirici (`use_rewriter`) ve film planlama bir
isteğin süresinden uzun sürebilir; bunlar bir `task_…` kimliği verir, gerçek iş ya da çalışma oluşana kadar
`job_status` / `film_status` bunu kabul eder. Hata mesajları arayüzdeki gibi Türkçedir.

MCP ile başlatılan işler stüdyo arayüzünde de görünür; arayüzde yapılanlar da MCP'den okunabilir.

## Güvenlik modeli

- **Ayrı dinleyici.** Kapı `127.0.0.1:8192`'de dinler ve yalnız `POST /mcp`, `GET /dl` (indirmeler) ve `GET /healthz`
  (`{"ok": true}`) sunar. Diğer her yol, tüm stüdyo sayfaları ve `/api/*` dahil, 404'tür. ③-c tüneli yalnız bu porta gider.
- **Bearer anahtarı.** Her `/mcp` isteği `Authorization: Bearer <anahtar>` ister; eksik ya da yanlış anahtar 401 alır.
  Anahtar ilk başlangıçta üretilen 32 rastgele bayttır (`secrets.token_urlsafe(32)`), `DATA/mcp_token` içinde durur
  (izin 600); depoda, `config.json`'da ya da arayüzün okuduğu bir yerde asla bulunmaz ve sabit zamanda karşılaştırılır
  (`hmac.compare_digest`). Kapı onu kayda yazmaz; yalnız ③-c hücresinin çıktısı gösterir.
- **İndirmeler.** Sonuç bağlantıları `/dl?p=<dosya>&e=<bitiş>&s=<imza>` biçimindedir: yol ve bitiş zamanı üzerinde,
  anahtardan türetilen HMAC-SHA256; 1 saat geçerli (`H3STUDIO_MCP_LINK_TTL`). Bir dosyanın bağlantısı başka bir
  dosyaya çevrilemez, süresi uzatılamaz; yeni anahtar tüm bağlantıları geçersiz kılar. İmzasız `/dl` bearer anahtarı
  ister. Yalnız kütüphane ve çıktı dosyaları indirilebilir.
- **Ham ComfyUI graph'ları** stüdyonun `POST /api/workflows/run` ucundan geçer; o da MCP anahtarını ister, yani ③-b'nin
  şifresiz arayüz tüneli bunları çalıştıramaz.
- **Adresten yükleme** yalnız herkese açık IP'lere çözülen `https://` adreslerini kabul eder (localhost, özel ağ,
  link-local ya da metadata adresleri yok; her yönlendirmede yeniden denetlenir ve bağlantı o IP'ye sabitlenir), boyut
  sınırı vardır.
- **Origin denetimi.** Başka bir siteden tarayıcı `Origin` başlığıyla gelen istek 403 alır (MCP belirtimindeki
  DNS-rebinding koruması).
- **Anahtarın verdiği yetki**: araçların yaptığı her şey; buna GPU'nda herhangi bir ComfyUI graph'ını çalıştırmak, kütüphaneni
  ve çıktılarını okumak da dahil. Şifre gibi sakla. Sızarsa: ③-c'de YENI_ANAHTAR'ı işaretleyip tekrar çalıştır ya da
  çalışma zamanını kapat.

## Sınırlar

- Cloudflare hızlı tünelleri yanıtsız kalan isteği yaklaşık 100 sn sonra keser; bu yüzden hiçbir araç 50 sn'den fazla beklemez.
- Tek L4 GPU: işler sırayla çalışır.
- `joining` (son ses birleştirme) aşamasındaki iş iptal edilemez; saniyeler içinde biter.
- Çıktının yapay zekâ ürünü olduğu belirtilmeli (MiniMax H3 Community License); lisansın bölge sınırları geçerlidir.

## Başka yerde çalıştırma

Colab dışında önce stüdyoyu başlat, sonra:

```
H3STUDIO_DATA=/veri/yolu python3 studio/mcp_gateway.py --port 8192
```

Seçenekler: `--studio http://127.0.0.1:8190`, `--host`, `--rotate` (yeni anahtar). Ortam değişkenleri:
`H3STUDIO_MCP_PORT`, `H3STUDIO_MCP_HOST`, `H3STUDIO_URL`, `H3STUDIO_MCP_TOKEN_FILE`, `H3STUDIO_MCP_LINK_TTL`,
`H3STUDIO_MCP_PUBLIC_URL` (vekil `Host` / `X-Forwarded-Proto` geçirmiyorsa bağlantıların temel adresi). Önüne
koyacağın HTTPS tüneli ya da ters vekil yalnız 8192 portuna gitmeli.

## Sorun giderme

- Claude'da **401**: başlık eksik ya da anahtar değişti (YENI_ANAHTAR). Kaydı yazılan komutla yeniden ekle.
- **Bağlanamıyor**: çalışma zamanı yeniden başladı, adres değişti; ③-c'yi tekrar çalıştır. Yeni tünelin açılması 10–30 sn sürebilir.
- **ComfyUI ya da eksik özellik hataları**: `status` aracını ya da 🔍 Tanılama hücresini çalıştır (kapının kaydını da gösterir).
