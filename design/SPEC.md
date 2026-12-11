# H3 Studio — demo UI spec (shared by all design directions)

H3 Studio is the luxury, modern-minimalist rebuild of "H3 Toybox": a web front end that runs next to ComfyUI
in Google Colab and drives MiniMax H3 (joint video + audio model) and P-H3-Image (image generation/editing on
the same model). These demos are **static, clickable HTML mockups** (no backend). All UI text is **Turkish**
(correct diacritics: ç ğ ı İ ö ş ü). Code comments in English.

## Hard rules
- One self-contained `.html` file per direction (inline CSS + JS). Fonts: Google Fonts only (e.g. Geist, Geist Mono,
  Manrope, Plus Jakarta Sans, Space Grotesk, Sora). **Banned:** Inter, Roboto, Arial, Helvetica, Open Sans, any serif
  display font, emoji as icons, toy/cute/rainbow styling, gold / tan / beige / coffee / orange accents.
  Luxury here = restraint: platinum, graphite, ink black, porcelain white, one cool accent at most.
- Icons: inline SVG, thin 1.25–1.5px strokes, drawn by you (no icon CDNs).
- No external images. Media thumbnails = tasteful CSS (layered gradients, subtle noise via inline SVG data URI,
  silhouettes made with CSS shapes) so the page works offline. Show realistic labels (file names, durations, sizes).
- Motion: custom cubic-bezier (e.g. `cubic-bezier(.32,.72,0,1)`), transform/opacity only, 200–500ms.
- Desktop-first app layout at 1440×900, must still be usable at 1024 wide; at < 768 collapse panels into a stack.
- Everything clickable should respond: top-level tabs switch content, segmented controls toggle, sliders move
  and update their value labels, switches flip, settings dialog opens/closes, the "✨ İyileştir" (prompt
  improve) button shows a short fake progress then fills the improved-prompt box, "Oluştur" adds a job card with an
  animated progress bar and ETA to the results panel.

## Information architecture (must ALL be present)

### Global chrome
- Brand: "H3 Studio" (wordmark; no mascot). Status pill: "ComfyUI · bağlı" with a dot. GPU pill: "L4 · 24 GB".
- Settings button (opens the Settings dialog). A small "Drive" indicator showing output is being saved to Drive.

### Left: Kütüphane (media library)
- Buttons: "Yeni klasör", "Yükle" (images, videos, audio). Breadcrumb for folders (one level deep).
- Filter tabs: Tümü / Görsel / Video / Ses. Drop zone text: "Görsel, video veya ses dosyalarını buraya bırak".
- Grid of items; each item has a "+ Referans" action and kind badge. Video items have duration; audio items show a
  small waveform.

### Center: top-level tabs
1. **Görsel** (P-H3-Image)
   - Mode: Metinden görsel / Düzenle (referanslarla, en fazla 8 görsel; 1. görsel düzenlenen görsel).
   - Reference tray (chips: Görsel 1..8), prompt editor with `@Görsel1` mention highlighting.
   - Options: En-boy oranı (Otomatik, 16:9, 9:16, 1:1, 4:3, 3:4, 21:9); Görsel boyutu / uzun kenar
     (1K, 1.3K, 1.6K, 2K, 2.7K — hint "P-H3 2K ve üstünde en iyisi"); Seed (boş = rastgele).
   - Prompt improve: switch "✨ Prompt iyileştirme" + button "İyileştir (önizleme)" + collapsible
     "İyileştirilmiş prompt" box (editable, with a "değişti, yeniden iyileştirilecek" stale badge).
   - Primary button: "Görsel oluştur". Result card action: "Videoya çevir" (image → first frame of a video).
2. **Video** (MiniMax H3)
   - Mode cards: **Referans** (Ref2VA: 9 görsel / 3 video / 3 ses referans, a tray video can be marked
     "Bu videoyu uzat"), **İlk / son kare** (first frame, last frame, or both), **Metin** (text only).
   - Options: En-boy oranı; Çözünürlük 480P / 720P / 1080P; Süre slider 3–15 sn (default 10) with note
     "uzatmada ilk 0,9 sn ek yeri olarak kesilir"; Hareket yoğunluğu Kapalı (dram) / Düşük / Orta / Yüksek;
     Yönetmen becerisi (select: Kullanma, Dövüş sahnesi, Yoğun aksiyon, Uzun plan aksiyon, Sinematik çatışma,
     Dram sahnesi, Durum draması, POV anlatım); Hızlı mod switch (8 adım vs 12 adım); Seed.
   - Same prompt-improve row; primary button "Video oluştur".
   - Add an **Ses (Audio)** option group (new in H3 Studio): "Ses kalitesi" segmented Standart / Yüksek
     (Yüksek = more audio steps + 48 kHz output + higher AAC bitrate), and a switch "Ses iyileştirme (gürültü
     azaltma + süper çözünürlük)". Keep it compact.
3. **Giydirme** (Virtual Try-On, NEW — the hero feature of the demo, design it with the most care)
   - Output selector: **Görsel** / **Video** (segmented, prominent).
   - Model slot (the person) — large.
   - Item slots, each a drop target with a label and small category icon: Üst giyim, Alt giyim, Elbise / tek parça,
     Dış giyim, Ayakkabı, Çanta, Takı (kolye, küpe, yüzük, bilezik), Saat, Gözlük, Şapka / aksesuar.
     Filled slots show a thumbnail + "ürün görseli" / "giyilmiş fotoğraf" tag and a small × to clear.
   - Options: "Korunacaklar" chips (Yüz, Saç, Poz, Arka plan, Işık) toggleable; Uyum (Dar / Normal / Bol);
     "Kıyafeti fotoğraftan ayıkla" switch (extract the outfit from a worn photo first); Görsel boyutu.
   - When Video is selected show extra: Süre 3–15 sn, Hareket (Podyum yürüyüşü, 360° dönüş, Poz değişimi,
     Kumaş hareketi, Serbest), Kamera (Sabit, Yakınlaş, Çevrele), Çözünürlük.
   - A small "Yöntem" info line: "P-H3-Image çoklu referans düzenleme → isteğe bağlı H3 ile videoya" (placeholder,
     final method decided after research).
   - Primary button: "Giydir".
4. **Film Ajanı** (tab name exactly "Film Ajanı"; hash #film) — the second hero feature, much richer than before.
   One idea / script + reference images → a film planned into scenes and 15-second shots, then produced by a pipeline.
   - **Planlama şablonu** (prominent selector, cards):
     a) "Varsayılan" — current behaviour: a ≤60 s short film split into segments, generated and joined.
     b) "Yönetmen shotlist'i" — director's shotlist pipeline: a global **Stil öneki** (editable block, default:
        photoreal, natural contre-jour light, physical cine lens, 180° shutter, pore-level skin, Hollywood acting,
        real physics, continuity, 24fps; audio line: ambient SFX + dialogue, optional music), then numbered
        **Sahne**s, each split into **15 sn prompt**s (3a, 3b…) with the fixed structure
        Characters → Scene (geo-spatial blocking) → CUT 1/2/3 (shot type, lens, movement). Continuity of characters,
        wardrobe, props and state carried across shots. Each scene has a done checkbox and a copy button per prompt.
   - Inputs: idea / script textarea (can paste a full script), reference tray (characters, locations, products).
   - Controls: Toplam süre slider 10–180 sn (step 5, default 30; Varsayılan şablon max 60); Planlayıcı
     (Gemini / OpenAI uyumlu uç nokta / Yerel); Çözünürlük; Hareket yoğunluğu; En-boy oranı.
   - **Optional pipeline switches** (each with a one-line hint, all off by default except where noted):
     "Önce referans kareleri üret" (P-H3-Image makes a key frame per shot from the refs),
     "Storyboard oluştur ve onay bekle" (enabled only when key frames are on; shows a storyboard grid of frames with
     shot numbers, durations and an approve / regenerate-this-frame action before any video is made),
     "Kareleri ilk kare olarak kullan" (I2VA) vs "referans olarak kullan" (Ref2VA) — a small segmented choice,
     "Karakter sayfası üret" (consistent character sheet from refs, used in every shot),
     "Sahneler arası geçiş": Kesme / Uzatma (motion context) / Otomatik,
     "Müzik" (Yok / Sahne başına / Tüm filme tek parça), "Diyalog" switch (on),
     "Son birleştirmede ses dengeleme" switch (on).
   - A **pipeline view** (the production line) shown as horizontal stages with status: Plan → Karakter sayfası →
     Referans kareler → Storyboard onayı → Video çekimleri → Birleştirme / ses. Stages that are switched off appear
     skipped (dimmed).
   - Show sample output: a scene list (2 scenes, 3 prompts: 1, 2a, 2b) with the shotlist structure, and a storyboard
     strip of 3–4 frames. Each shot row status: Bekliyor / Prompt hazırlanıyor / Kare üretiliyor / Video üretiliyor /
     Tamam. Buttons: "Planı oluştur", "Üretimi başlat", and a "Tek cümleyle düzelt" revise input.
5. **Projeler**: grid of projects (Dizi, Radyo tiyatrosu, Görsel roman) + "Yeni proje" button. Light treatment.

### Right: Sonuçlar (jobs)
- Job cards newest first: thumbnail, task tag (Ref2VA / I2VA / FL2VA / T2VA / Düzenle / T2I / Giydirme), prompt
  excerpt, seed, size, duration. Running job: stage text (Sırada → Hazırlanıyor → Düşük çözünürlük → Yüksek
  çözünürlük → Çözülüyor / kaydediliyor → (uzatma) birleştiriliyor) + progress bar + "kalan ~1 dk 40 sn".
- Actions: İndir, Kütüphaneye ekle, Promptu yeniden kullan, Videoya çevir (images), Uzat (videos), Sil.

### Settings dialog (Ayarlar) — sections
- **Prompt iyileştirme sağlayıcısı**: Yerel model (H3 resmi 9B, ComfyUI içinde, anahtar gerekmez) / Gemini (API
  anahtarı) / OpenAI uyumlu uç nokta (OpenAI, OpenRouter, LM Studio, vLLM). Per provider: model select or input;
  Yerel: MTP (auto/off/2/3/4), Maks. uzunluk, Düşünme modu switch; Gemini: API anahtarı (password + Temizle), Model,
  "Doğrula"; OpenAI: Uç nokta URL, API anahtarı, Model, "Doğrula". Shared: Sıcaklık, top_p, Referans görsel kenarı.
  Note: "Görsel sekmesinde de çalışır" (the fix).
- **LoRA grupları**: Dram LoRA'ları (always on) and Aksiyon LoRA'ları (scaled by intensity), each LoRA a row with
  name + strength slider. Use names: pika_h3_flex_ref2va, MysticXXX_MMH3-V2 (rename in UI to "Stil LoRA"),
  turbo_v4 (Hız), H3_Combat_V2, Motion_Repair, H3_SPEED_slider.
- **Depolama (Google Drive)**: "Çıktıları Drive'a kaydet" (default ON), "Modelleri Drive'a yedekle ve oradan
  kullan" (default OFF, hint: ~60 GB Drive alanı), "API anahtarlarını Drive'a kaydet" (default OFF), path display
  `Drive'ım/H3Studio`.
- **Bağlantı**: ComfyUI adresi; "ComfyUI arayüzünü aç" link.
- Footer: İptal / Kaydet.

## Demo content (use these)
Library items: `model_ayse.jpg` (portrait), `elbise_saten_siyah.png`, `kolye_ince_zincir.png`, `ayakkabi_stiletto.png`,
`studio_bg.jpg`, `podyum_yuruyus.mp4` (0:08), `ambiyans_sehir.wav` (0:30), `sahne_01.mp4` (0:10).
Sample prompt (video): "@Görsel1 gece İstanbul'da bir çatı katında, rüzgârda saçları uçuşuyor; kamera yavaşça
etrafında dönüyor; uzaktan şehir uğultusu ve hafif piyano."
Sample improved prompt: a 4–6 line structured English prompt (subject_definitions / scene / camera / soundscape).
