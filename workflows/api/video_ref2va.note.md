## H3 · referanstan video (Ref2VA)
En fazla 9 görsel, 3 video, 3 ses referansı (`ref_images.ref_image_0` …). Prompt resmi altı bölümlü biçimde.

Profil: **Kalite** (resmi Ref2VA int8 + Pika H3 Flex LoRA 1.0, `lcm` + Pika'nın 6 adımlık sigma listesi, BasicGuider, CFG 1). Ses kayıpsız FLAC olarak ayrıca kaydedilir; H3 Studio son videoyu ffmpeg ile tek seferde AAC 256 kbps olarak birleştirir.

- Turbo/Lightning LoRA ekleme, sigma listesini değiştirme (Pika belgesi).
- Süre `length` ile verilir: 17k+5 kare, 24 fps (5 sn = 125 kare).
- Konuşma satırlarını noktayla bitir; konuşmayan hareketlere "silently" yaz; `overall_soundscape` bölümünü boş bırakma.

_MiniMax H3 · H3 Studio_
