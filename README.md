# H3 Studio

[English](README.md) · [Türkçe](README.tr.md)

[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/mustafazahter/h3-studio/blob/main/colab/H3_Studio.ipynb)

A web studio for **MiniMax H3** (joint video + audio generation) and the **H3-Image** models. It runs next to ComfyUI in
Google Colab (L4, 24 GB VRAM) and is a rebuild of *H3 Toybox* with a luxury UI, a Virtual Try-On tab, a much richer
Film Agent, cleaner audio and ready-made ComfyUI workflows. The interface is Turkish; code and docs are English.

> **H3 Studio started from [H3 Toybox](https://github.com/dseditor/minimax-h3-colab) by dseditor — all credit for the
> original work goes to its author.** The server and UI were rebuilt for this project; a renamed reference snapshot
> of the original lives in `vendor/h3-studio-upstream/` (see its NOTICE.md and [LICENSE-NOTICE.md](LICENSE-NOTICE.md)).

![Light theme](design/screenshots/porcelain.png) <!-- placeholder: add a screenshot of design/b-porcelain.html -->
![Dark theme](design/screenshots/graphite.png) <!-- placeholder: add a screenshot of design/c-graphite.html -->

## Features

| Tab | What it does |
|---|---|
| **Görsel** | Text-to-image and multi-reference editing with H3-Image (best) or P-H3 (fast). Prompt improvement works with the local 9B model, Gemini or an OpenAI-compatible endpoint. |
| **Video** | Reference (Ref2VA: 9 images / 3 videos / 3 audio), first/last frame, and text modes; video extension; motion intensity and director skills; **audio quality** and optional audio post-processing. |
| **Giydirme** | Virtual Try-On: pick a person and up to ten items (top, bottom, dress, outerwear, shoes, bag, jewelry, watch, eyewear, hat); output as an image or a short video. |
| **Film Ajanı** | Turns an idea into a multi-shot film: plan, character sheet, keyframes, storyboard approval, shots, join with audio. Templates: default and director's shotlist. |
| **Projeler** | Groups library folders, jobs and film runs. |
| Library | Drag and drop images, videos and audio, folders, lightbox viewer with sound. |

Two themes (light Porcelain, dark Graphite). Everything is also available as plain ComfyUI workflows, see
[docs/WORKFLOWS.md](docs/WORKFLOWS.md).

## Quick start

1. Click the **Open in Colab** badge above (the repository is public, no authorization needed).
2. Runtime: **L4 GPU**.
3. Optional but recommended: in Colab's left menu, key icon (Secrets), add `HF_TOKEN` (Hugging Face, read-only) and
   switch on "Notebook access". Details: [docs/SETUP.md](docs/SETUP.md).
4. Run the cells top to bottom: **⓪ Altyapı**, **① Eklentiler**, **② Modeller** (tick the groups you want),
   **③ Başlat**. Click "H3 Studio'yu aç". If your browser uses another Google account than Colab, run **③-b**
   (Cloudflare link, no password, careful).
5. Something wrong? Run the **🔍 Tanılama** cell.

### Alternative: bootstrap one-liner

Paste this into any Colab cell (no secret needed). It saves the notebook to
`MyDrive/Colab Notebooks/H3 Studio.ipynb` and prints a link:

```python
import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/mustafazahter/h3-studio/main/colab/bootstrap.py').read().decode())
```

## Drive layout

```
MyDrive/
  ComfyUI/            shared infrastructure (also used by the other H3 notebooks)
    custom_nodes/     your own node packs          user/    workflows + settings (H3 Studio/ folder inside)
    pip_cache/        pip cache                    input/   ComfyUI inputs
    extra_requirements.txt
  H3Studio/           "Save outputs to Drive" (default on)
    library/ outputs/ output/ film/ jobs.json stats.json config.json
  H3_models/          optional model backup ("Modelleri Drive'a yedekle", default off)
```

## Model profiles and why

Toybox stacked three accelerators (a turbo-baked merge, the Pika distilled adapter and a turbo LoRA) at 8 steps with a
two-stage SelfLift sampler. That is the main cause of robotic, noisy audio (details in
[design/RESEARCH.md](design/RESEARCH.md)). H3 Studio offers profiles; the default is **Kalite**.

| Profile | Model | Accelerators | Use |
|---|---|---|---|
| **Kalite** (default) | official Ref2VA int8 | Pika Flex LoRA only, exactly as the ComfyUI docs describe (lcm, 6 Pika sigmas, CFG 1) | everyday, clean audio |
| **Maksimum** | same base | none, 20 steps `res_multistep` | best audio, slow |
| **Hızlı** | Singularity x 10Eros merge | Toybox stack (8 steps) | quick drafts, audio weaker |

Audio is decoded from the final full-resolution latent, saved lossless and muxed once (AAC 256 kbps). The optional
**Ses iyileştirme** pass (super-resolution 32 to 48 kHz, then denoise) needs its node pack, which the doctor report
checks. Speeds on L4 are not measured yet; the notebook prints download and start times.

## Try-on method

Best available method as of today (there is no dedicated H3 try-on LoRA): one multi-reference edit with
**H3-Image** and the **Reference Fidelity LoRA** (strength 1.0). Picture 1 is the person, each item is its own
picture, the prompt names subjects and says to keep face, hair, body, pose, hands, background and light exactly the
same; the prompt expander is off for identity safety. Worn items can be isolated first ("try-off"). For tops,
bottoms and dresses there is a **FASHN VTON v1.5** engine (Apache-2.0). For video output the try-on still becomes the
first frame of a Ref2VA shot with the products as subject references.

## Film Agent

Templates **default** (Toybox behaviour, up to 60 s) and **shotlist** (director's shotlist with a global style
prefix and numbered scenes split into prompts of 15 s or less). Stages: plan, character sheet, keyframes, storyboard
approval, shots, join with audio; run state is saved so a dropped runtime can resume.

## Use it from Claude (MCP)

Run cell **③-c** and the Colab session becomes a remote MCP server: Claude Code or Claude Desktop can generate videos
and pictures, run try-on and the Film Agent, and run ComfyUI workflows in it. The cell prints a ready
`claude mcp add --scope user --transport http h3-studio <url>/mcp --header "Authorization: Bearer <token>"` command. The tunnel reaches
only a small token-protected gateway, never the studio UI. Tools, setup and the security model:
[docs/MCP.md](docs/MCP.md).
The Claude Code skill in [skills/h3-studio](skills/h3-studio/SKILL.md) makes Claude use it like a hosted
generator (prompts, settings, waiting, results); install steps are in the same doc.

## Licenses and limits

- **MiniMax H3 / H3-Image Community License**: not allowed in the EU, UK, South Korea and USA without a separate
  agreement; the UI shows "MiniMax H3"; disclose AI-generated content; no impersonation without consent.
- FLUX models are not used. FASHN VTON v1.5 is Apache-2.0.
- H3 Toybox (the starting point) has no license file; its code is not included here.

More in [LICENSE-NOTICE.md](LICENSE-NOTICE.md).

## Credits

[H3 Toybox](https://github.com/dseditor/minimax-h3-colab) by dseditor (the base this was rebuilt from), MiniMax (H3),
Comfy-Org (ComfyUI, H3 packaging), Pika (Flex Ref2VA LoRA), PrunaAI (P-H3-Image), FASHN AI (VTON), T8mars (audio
bridge and prompt skills), NikoDemon80 (H3 Motion Context), facok (SelfLift), banyenbkk (Reference Fidelity LoRA).

## Repository

`studio/` web app · `workflows/` ComfyUI graphs · `colab/` notebook and bootstrap · `scripts/` converters ·
`docs/` documentation (`docs/tr/` Turkish) · `design/` UI designs and research · `vendor/` reference only.
Rebuild the notebook after editing a cell: `python3 colab/build_notebook.py`.
