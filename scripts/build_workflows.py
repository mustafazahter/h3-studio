#!/usr/bin/env python3
"""Write ready ComfyUI API-format workflows to workflows/api/ from studio/graphs.py (+ a Turkish .note.md each).

    python3 scripts/build_workflows.py [--out workflows/api]

Input files are placeholders named ``h3s_example_*`` (person, garment, frames, tail clip ...). The Colab cell copies
example files with these names into ComfyUI's input folder; replace them in ComfyUI with your own files.
Graphs assume every optional node is installed except the audio post-pass (kept off, so a basic install runs them).
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "studio"))

import graphs  # noqa: E402
import tryon  # noqa: E402

EX = "h3s_example_"
PERSON, GARMENT, NECKLACE = EX + "person.png", EX + "garment.png", EX + "necklace.png"
FIRST, LAST, REF, TAIL_V, TAIL_A, AUDIO = (EX + "first_frame.png", EX + "last_frame.png", EX + "reference.png",
                                          EX + "tail.mp4", EX + "tail.flac", EX + "audio.flac")
BASIC = graphs.Env(nodes={"SaveAudioAdvanced", "TextGenerate", "ModelAttentionBackend"})  # no audio post / refine nodes required
VIDEO_PROMPT = ("integrated_multimodal_description: [Shot 1] A young woman in a black satin dress stands on an "
                "Istanbul rooftop at night, the wind lifting her hair. The camera orbits her slowly at chest height. "
                "She turns to the camera and says: \"Bu şehir hiç uyumuyor.\"\n\n"
                "overall_soundscape: Distant city hum, wind across the parapet, a far ferry horn.\n\n"
                "non_diegetic_music: Soft, sparse piano.")
REF_PROMPT = ("subject_definitions:\n<Subject 1> is the woman in <Picture 1>.\n\nsummary:\n[reference generation] "
              "<Subject 1> walks across a night rooftop.\n\nretention_analysis:\n<Subject 1> (appears in [Shot 1]): "
              "fully_preserved - face, hair and outfit.\n\ndetailed_description:\n[Shot 1] <Subject 1> walks toward "
              "the camera along the rooftop edge; the city glows behind her. The camera tracks backward.\n\n"
              "overall_soundscape:\nFootsteps on concrete, wind, distant traffic.\n\nnon_diegetic_music:\nN/A")
FL_PROMPT = ("How the reference pictures align with the target video — Picture 1 (from Shot 1) aligns with the "
             "0.00-second mark of the target video; Picture 2 (from Shot 1) aligns with the 8.00-second mark of the "
             "target video.\n\n" + VIDEO_PROMPT)
I2V_PROMPT = ("For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully "
              "referenced.\n\n" + VIDEO_PROMPT)
EXT_PROMPT = REF_PROMPT.replace("<Subject 1> is the woman in <Picture 1>.",
                                "<Subject 1> is the woman in <Picture 1>.\n<Picture 2> is the last frame of the "
                                "previous clip; the video continues directly from it.")

COMMON_VIDEO = ("Profil: **Kalite** (resmi Ref2VA int8 + Pika H3 Flex LoRA 1.0, `lcm` + Pika'nın 6 adımlık sigma "
                "listesi, BasicGuider, CFG 1). Ses kayıpsız FLAC olarak ayrıca kaydedilir; H3 Studio son videoyu "
                "ffmpeg ile tek seferde AAC 256 kbps olarak birleştirir.\n\n"
                "- Turbo/Lightning LoRA ekleme, sigma listesini değiştirme (Pika belgesi).\n"
                "- Süre `length` ile verilir: 17k+5 kare, 24 fps (5 sn = 125 kare).\n"
                "- Konuşma satırlarını noktayla bitir; konuşmayan hareketlere \"silently\" yaz; `overall_soundscape` "
                "bölümünü boş bırakma.")


MAX_VIDEO = ("Profil: **Maksimum** (resmi H3 modeli, hızlandırıcı LoRA yok, `res_multistep` / simple, 20 adım, CFG 1). "
             "En az kestirmeli kurgu; Kalite'den yaklaşık 3 kat yavaş (L4'te ölçülmedi). Ses kayıpsız FLAC olarak "
             "ayrıca kaydedilir.\n\n"
             "- Adımı 30'a çıkarmak H3 Studio'daki \"Yüksek ses kalitesi\" ile aynıdır.\n"
             "- Süre `length` ile verilir: 17k+5 kare, 24 fps.")
FAST_VIDEO = ("Profil: **Hızlı** (Toybox yığını: PRISM birleşik model + Pika/turbo/stil LoRA'ları, SelfLift iki "
              "aşama, seyrek dikkat, 8 adım). L4'te 10 sn 720p ≈ 7,6 dk (ölçüldü).\n\n"
              "⚠️ Ölçümde seste belirgin alçak frekans uğultusu ve kırpılma vardı (design/RESEARCH.md). Temiz ses için "
              "Kalite profilini kullan.")


def tagged(text):
    return re.sub(r"@Görsel(\d+)", lambda m: f"<Picture {m.group(1)}>", text)


def build():
    items = [{"slot": "dress", "kind": "product", "label": "black satin slip dress"},
             {"slot": "jewelry", "kind": "product", "label": "thin gold chain necklace"}]
    tryon_prompt = tryon.build_prompt(items, fit="regular", person="woman")
    v = graphs.build_video
    wfs = {
        "image_t2i_h3image": (graphs.build_image_h3(BASIC, prompt=(
            "Editorial fashion photo, full body, a woman in a black satin slip dress on an Istanbul rooftop at blue "
            "hour, soft contre-jour light, 50mm lens, shallow depth of field."), width=1536, height=2048, seed=1)[0],
            "## H3-Image · metinden görsel\n6 adım, euler / simple, CFG 1. L4'te en fazla ~4 MP (ör. 1536×2048).\n\n"
            "- Ne istediğini kamera gözüyle anlat; \"masterpiece, 8k\" gibi kelimeler kaliteyi düşürür.\n"
            "- Kısa yazıları tırnak içinde ver."),
        "image_edit_h3image": (graphs.build_image_h3(BASIC, prompt=(
            "<Subject 1> is the woman in <Picture 1>. Change the background to a sunlit Galata street. Keep her face, "
            "hair, outfit, pose and hands exactly the same."), width=1536, height=2048, refs=[PERSON], seed=1)[0],
            "## H3-Image · düzenleme\n**<Picture 1>** düzenlenen görsel (`images.image_1`), diğerleri referans "
            "(16'ya kadar).\n\n- Önce neyin değişeceğini, sonra neyin aynı kalacağını yaz.\n"
            "- Kimlik için referans kısa kenarı ≥1024 px (yüz için 2048 px)."),
        "image_i2i_h3image": (graphs.build_image_h3(BASIC, prompt=(
            "<Subject 1> is the scene in <Picture 1>. Repaint it as an oil painting with thick brush strokes; keep "
            "the composition."), width=1536, height=1536, refs=[PERSON], i2i={"image": PERSON, "denoise": 0.6},
            seed=1)[0],
            "## H3-Image · görselden görsel\nKaynak görsel hem `<Picture 1>` olarak koşula girer hem de VAEEncode ile "
            "başlangıç latent'i olur. **KSampler → denoise**: 0.4 = kaynağa çok yakın, 0.6 = dengeli, 0.85 = büyük "
            "değişim.\n\n⚠️ Bu kurgu resmi şablonda yok (doğrulanmadı); beklenmedik sonuçta denoise'u 1.0 yapıp "
            "düzenleme olarak kullan."),
        "image_t2i_ph3": (graphs.build_image_ph3(BASIC, prompt=(
            "Product photo of a black leather handbag on a white marble plinth, soft window light from the left."),
            width=2048, height=2048, seed=1)[0],
            "## P-H3 · metinden görsel\nP-Image-OSS birleşik model, MiniMaxH3SigmaShift 1/1, 8 adımlık ManualSigmas, "
            "er_sde, BasicGuider. 2K ve üstünde en iyisi."),
        "image_edit_ph3": (graphs.build_image_ph3(BASIC, prompt=(
            "Change the lighting of <Picture 1> to night time with warm street lamps; keep the people and the "
            "composition the same."), width=2048, height=2048, refs=[PERSON], seed=1)[0],
            "## P-H3 · düzenleme\n<Picture 1> düzenlenen görsel; en fazla 8 görsel. 8 adım."),
        "tryon_image_h3image": (graphs.build_image_h3(BASIC, prompt=tryon_prompt, width=1536, height=2048,
                                                      refs=[PERSON, GARMENT, NECKLACE], fidelity=True, seed=1)[0],
            "## Giydirme · H3-Image + Reference Fidelity LoRA\n**Picture 1 = kişi**, sonra her görselde tek parça "
            "(slot sırasıyla). LoRA gücü 1.0. Prompt genişletici kapalı (kimlik hassas).\n\n"
            "- Takı/saat referanslarını 2048 px ver.\n- Prompt kalıbı: `<Subject 2> is the … in <Picture 2>` + "
            "`Keep face, hair, body shape, pose, hands, background and lighting exactly the same.`"),
        "tryon_image_ph3": (graphs.build_image_ph3(BASIC, prompt=tryon_prompt, width=2048, height=2048,
                                                   refs=[PERSON, GARMENT, NECKLACE], seed=1)[0],
            "## Giydirme · P-H3 (hızlı)\nAynı prompt kalıbı, 8 adım. En fazla 8 görsel (1. görsel kişi)."),
        "tryon_image_fashn": (graphs.build_fashn(BASIC, person=PERSON, garments=[{"image": GARMENT, "slot": "dress"}],
                                                 seed=1)[0],
            "## Giydirme · FASHN VTON v1.5 (Apache-2.0)\nPrompt yok: kişi + kıyafet görseli.\n\n"
            "- **category**: tops (üst), bottoms (alt), one-pieces (elbise/tulum)\n"
            "- **garment_photo_type**: flat-lay (ürün fotoğrafı) veya model (kıyafet birinin üstündeyse)\n"
            "- **steps**: 20 hızlı · 30 dengeli · 50 kaliteli. İlk çalıştırmada model kendini indirir."),
        "video_t2v": (v(BASIC, profile="quality", task="T2VA", prompt=VIDEO_PROMPT, width=1344, height=768,
                        seconds=8, seed=1)[0],
                      "## H3 · metinden video (T2VA)\n" + COMMON_VIDEO),
        "video_i2v": (v(BASIC, profile="quality", task="I2VA", prompt=I2V_PROMPT, width=1344, height=768, seconds=8,
                        frames=[FIRST], seed=1)[0],
                      "## H3 · ilk kareden video (I2VA)\nİlk satır hizalama cümlesidir, silme.\n\n" + COMMON_VIDEO),
        "video_first_last": (v(BASIC, profile="quality", task="FL2VA", prompt=FL_PROMPT, width=1344, height=768,
                               seconds=8, frames=[FIRST, LAST], seed=1)[0],
                             "## H3 · ilk ve son kare (FL2VA)\nİlk satır hizalama cümlesidir; saniyeyi süreye göre "
                             "düzelt.\n\n" + COMMON_VIDEO),
        "video_ref2va": (v(BASIC, profile="quality", task="Ref2VA", prompt=REF_PROMPT, width=1344, height=768,
                           seconds=8, refs={"images": [REF]}, seed=1)[0],
                         "## H3 · referanstan video (Ref2VA)\nEn fazla 9 görsel, 3 video, 3 ses referansı "
                         "(`ref_images.ref_image_0` …). Prompt resmi altı bölümlü biçimde.\n\n" + COMMON_VIDEO),
        "video_extend": (v(BASIC, profile="quality", task="Ref2VA", prompt=EXT_PROMPT, width=1344, height=768,
                           seconds=8, refs={"images": [REF, EX + "last_frame_of_source.png"]},
                           extend={"video": TAIL_V, "audio": TAIL_A}, seed=1)[0],
                         "## H3 · video uzatma (H3 Motion Context)\nKaynak videonun son 3 saniyesi "
                         "(`h3s_example_tail.mp4`, 24 fps, aynı boyut) ve **kayıpsız** sesi (`h3s_example_tail.flac`) "
                         "yeni klibin başına sabitlenir (pinned, context_length 22, audio_context_length 18). Trim "
                         "düğümü bu kareleri (~0,9 sn) sonuçtan keser; sonra kaynağın arkasına ekle.\n\n" + COMMON_VIDEO),
        "tryon_video": (v(BASIC, profile="quality", task="Ref2VA", prompt=tagged(tryon.video_prompt(
            1, items[:1], "runway", "push", 8)), width=768, height=1344, seconds=8,
            refs={"images": [EX + "tryon_still.png", GARMENT]}, seed=1)[0],
            "## Giydirme · videoya çevir\nGiydirme sonucu **<Picture 1>** ve [Shot 1]'in ilk karesi; ürün görselleri "
            "<Subject 2…> referansı. Hareket: podyum yürüyüşü, kamera: yakınlaş.\n\n" + COMMON_VIDEO),
    }
    # Maksimum and Hızlı profiles for the four plain video tasks (extend and try-on video stay on Kalite)
    tasks = {"t2v": ("T2VA", VIDEO_PROMPT, {}, "metinden video (T2VA)"),
             "i2v": ("I2VA", I2V_PROMPT, {"frames": [FIRST]}, "ilk kareden video (I2VA)"),
             "first_last": ("FL2VA", FL_PROMPT, {"frames": [FIRST, LAST]}, "ilk ve son kare (FL2VA)"),
             "ref2va": ("Ref2VA", REF_PROMPT, {"refs": {"images": [REF]}}, "referanstan video (Ref2VA)")}
    for key, (task, prompt, kw, title) in tasks.items():
        wfs[f"video_{key}_max"] = (v(BASIC, profile="max", task=task, prompt=prompt, width=1344, height=768,
                                     seconds=8, seed=1, **kw)[0],
                                   f"## H3 · {title} · Maksimum\n" + MAX_VIDEO)
        wfs[f"video_{key}_fast"] = (v(BASIC, profile="fast", task=task, prompt=prompt, width=1344, height=768,
                                      seconds=8, seed=1, **kw)[0],
                                    f"## H3 · {title} · Hızlı (Toybox)\n" + FAST_VIDEO)
    wfs.update({
        "audio_refine": (graphs.build_audio_refine(graphs.Env(nodes={"SaveAudioAdvanced", "EgregoraAudioUpscaler",
                                                                     "Egregora_DeepFilterNet_Denoise"}),
                                                   audio=AUDIO)[0],
                         "## Ses iyileştirme\nFlashSR ile 32 → 48 kHz süper çözünürlük, ardından DeepFilterNet3 "
                         "konuşma gürültü azaltma (strength 0.65, yumuşak karışım). Sonuç FLAC.\n\n"
                         "Gerekli eklenti: ComfyUI-Egregora-Audio-Super-Resolution (Colab ① → SES_IYILESTIRME). "
                         "Modeller ilk çalıştırmada iner."),
    })
    return wfs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "workflows" / "api"))
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for name, (graph, note) in build().items():
        (out / f"{name}.json").write_text(json.dumps(graph, ensure_ascii=False, indent=1), encoding="utf-8")
        (out / f"{name}.note.md").write_text(note + "\n\n_MiniMax H3 · H3 Studio_\n", encoding="utf-8")
        print("wrote", name)


if __name__ == "__main__":
    main()
