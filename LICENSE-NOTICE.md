# Third-party licenses and notices

This file summarizes the licenses of everything H3 Studio uses or downloads. It is a convenience summary, not legal
advice; the license text of each source is authoritative.

## Origin: H3 Toybox

H3 Studio started from **H3 Toybox** (`dseditor/minimax-h3-colab`, by dseditor), which ships no license file.
`vendor/h3-studio-upstream/` is a renamed reference snapshot of that project (Toybox renamed to H3 Studio, old web UI and
mascot images removed); see `vendor/h3-studio-upstream/NOTICE.md`. It has no upstream license file, is credited to its
author, and is for reference only (not imported). H3 Studio's own server and UI were rewritten for this project. If the
upstream author objects, contact the repository owner and the affected parts will be adjusted or removed.

## Models (downloaded at runtime, never stored in this repository)

| Component | Source | License / terms |
|---|---|---|
| MiniMax H3 (video + audio), MiniMax H3-Image, Qwen3-VL text encoder, VAEs (`Comfy-Org/MiniMax-H3`, `Comfy-Org/MiniMax-H3-Image`) | MiniMax, packaged by Comfy-Org | **MiniMax H3 Community License**: not usable in the EU, UK, South Korea or USA without a separate agreement with MiniMax; the product must show "MiniMax H3"; AI-generated content must be disclosed; no impersonation of real people without consent |
| Pika H3 Flex Ref2VA LoRA | Pika (in `Comfy-Org/MiniMax-H3`) | follows the MiniMax H3 terms |
| Singularity x 10Eros Max PRISM merge (fast profile) | OliviaRossi | community merge of H3; follows the H3 terms plus the author's page |
| Turbo / MysticXXX / Combat / Motion_Repair / SPEED LoRAs, latent upscaler, semantic bridge, 9B rewriter | `dseditor/minimax-h3-studio-assets` | per source of each file (see that page); derived from H3 |
| P-H3-Image | PrunaAI (`PrunaAI/P-H3-Image-Comfy`) | see model card; derived from H3 |
| Reference Fidelity LoRA | `banyenbkk/H3_Image_Reference_Fidelity` | see model card; derived from H3 |
| FASHN VTON v1.5 | FASHN AI | Apache-2.0 |
| Audio post-processing models | chosen in `studio/models_manifest.json` | see each model card |

FLUX models are not used.

## ComfyUI custom nodes (cloned into your Drive at runtime)

| Node pack | Author | License |
|---|---|---|
| ComfyUI | Comfy-Org | GPL-3.0 |
| ComfyUI-H3-Motion-Context | NikoDemon80 | see repository |
| comfyui-SelfLift | facok | see repository |
| comfyui-minimax-h3-audio-T8, comfyui-minimax-h3-prompt-enhancer-T8 | T8mars | see repository |
| ComfyUI-FASHN-VTON | FASHN AI | see repository (weights Apache-2.0) |

Check each repository before redistributing anything derived from it.

## Credits

H3 Toybox by dseditor (base and reference), MiniMax (H3), Comfy-Org (ComfyUI and H3 packaging), Pika (Flex LoRA),
PrunaAI (P-H3-Image), FASHN AI (VTON), T8mars, NikoDemon80, facok.

## Your responsibilities as a user

- Show "MiniMax H3" attribution when you publish results (the app footer does this).
- Mark AI-generated content as such.
- Do not use real people's likeness without their consent.
- Respect the regional limits above.
