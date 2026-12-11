# ComfyUI iş akışları

Dil: [English](../WORKFLOWS.md) · Türkçe

H3 Studio, ComfyUI'yi `studio/graphs.py` içinde tanımlı grafiklerle sürer. Aynı grafikler `workflows/api/*.json` olarak
dışa aktarılır (API biçimi, asıl kaynak, `scripts/build_workflows.py` üretir). **③ Başlat** hücresi bunları, çalışan
sunucunun `/object_info` bilgisiyle `scripts/api_to_ui.py` kullanarak ComfyUI arayüz biçimine çevirir ve ComfyUI
menüsüne koyar: **İş akışları → H3 Studio**. Yanında `<ad>.note.md` varsa her iş akışına kısa bir Türkçe kullanım notu eklenir.

Senin değiştirdiğin dosyaların üzerine hiçbir zaman yazılmaz: kurucu yazdığının özetini (hash) saklar ve yalnız hâlâ
aynı olan dosyayı yeniler. Birini sıfırlamak için menüden sil ve ③'ü tekrar çalıştır. `workflows/ui/` içindeki elle
yapılmış arayüz iş akışları önceliklidir.

Dosya adları `workflows/api/` içindeki adlardır; aşağıdaki gruplar ne bekleneceğini anlatır.

| Grup | Ne zaman kullan |
|---|---|
| Video, Kalite (Ref2VA + Pika Flex) | temiz sesli varsayılan video; referans, ilk/son kare veya yalnız metin |
| Video, Maksimum (20 adım) | olabilecek en iyi ses, beklemeye razıysan |
| Video, Hızlı (Toybox birleşimi) | hızlı taslak; ses daha zayıf |
| Video uzatma | mevcut klibi sürdür (H3 Motion Context, ses bağlamı 18) |
| Görsel, H3-Image (metin / düzenleme) | en iyi görsel kalitesi, çok referanslı düzenleme (16 referansa kadar) |
| Görsel, P-H3 (hızlı) | hızlı görsel ve düzenleme (8 görsele kadar) |
| Giydirme, H3-Image + Fidelity LoRA | kişi + parçalar tek görselde; ana yöntem |
| Giydirme, FASHN VTON | yalnız üst, alt ve elbise; prompt gerekmez |
| Try-off (giyileni izole et) | üstündeki kıyafeti önce ürün görseline çevir |
| Ses işleme | biten videonun sesine süper çözünürlük + gürültü azaltma (ses eklentisi gerekir) |

## ComfyUI'de kullanım

- **İş akışları (w)** menüsünü aç, *H3 Studio* altındaki dosyayı seç. Eksik model ya da eklenti kırmızı görünür;
  ① ve ② hücreleriyle gider ya da ③'ün yazdığı doctor raporuna bak.
- Girdileri düğümlerin yükleme düğmeleriyle yükle (`Drive'ım/ComfyUI/input` içine gider).
- Çıktılar Studio'yla aynı klasöre yazılır (Drive kaydı açıksa `Drive'ım/H3Studio/output`).
- Studio ve ComfyUI aynı GPU'yu paylaşır: büyük işleri aynı anda çalıştırma.

## Yeniden üretme

```
python3 scripts/build_workflows.py            # studio/graphs.py -> workflows/api/
python3 scripts/api_to_ui.py --object-info http://127.0.0.1:8188/object_info --in workflows/api --out klasor
```

`api_to_ui.py`, `/object_info` içinde olmayan düğüm türlerini bildirir (çıkış kodu 2) ve sunucunun sunmadığı seçenek
değerleri için uyarır (genelde kurulu olmayan bir model).
