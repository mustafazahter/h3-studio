## H3 · video uzatma (H3 Motion Context)
Kaynak videonun son 3 saniyesi (`h3s_example_tail.mp4`, 24 fps, aynı boyut) ve **kayıpsız** sesi (`h3s_example_tail.flac`) yeni klibin başına sabitlenir (pinned, context_length 22, audio_context_length 18). Trim düğümü bu kareleri (~0,9 sn) sonuçtan keser; sonra kaynağın arkasına ekle.

Profil: **Kalite** (resmi Ref2VA int8 + Pika H3 Flex LoRA 1.0, `lcm` + Pika'nın 6 adımlık sigma listesi, BasicGuider, CFG 1). Ses kayıpsız FLAC olarak ayrıca kaydedilir; H3 Studio son videoyu ffmpeg ile tek seferde AAC 256 kbps olarak birleştirir.

- Turbo/Lightning LoRA ekleme, sigma listesini değiştirme (Pika belgesi).
- Süre `length` ile verilir: 17k+5 kare, 24 fps (5 sn = 125 kare).
- Konuşma satırlarını noktayla bitir; konuşmayan hareketlere "silently" yaz; `overall_soundscape` bölümünü boş bırakma.

_MiniMax H3 · H3 Studio_
