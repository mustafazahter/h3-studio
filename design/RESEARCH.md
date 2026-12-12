# H3 Studio — research notes (2026-12-11)

## Toybox findings (dseditor/minimax-h3-colab @ 44708d4)
- Prompt-improve button dead in image tab: `checkRewriter()` (app.js ~672) disables it when provider == local,
  and `rewrite_image_prompt()` (server.py ~1400) refuses local. Fix: allow local 9B with the P-H3 spec as system
  prompt (or another local LLM), keep Gemini/OpenAI as options.
- Default video graph (WF.json): unet `Minimax-h3_Singularity_x_10Eros-Max_PRISM_int8` (community merge, turbo baked),
  always-on LoRAs pika_h3_flex_ref2va 1.0 + turbo_v4 1.0 + MysticXXX 0.35; action LoRAs (Combat .65, Motion_Repair .35,
  SPEED_slider 2.0) only when intensity on. euler/simple, SigmaShift 12/3, SelfLiftH3Sampler lowres 0.6,
  fast 8 steps (4+4) default, normal 12 (6+6). BlockSparseAttention sol-attn + comfy kitchen attention.
  SemanticBridge T8 alpha 0.1. SaveVideo mp4/h264 (AAC no bitrate). Extension re-encodes AAC 192k 48 kHz each time.

## Why audio is bad (ranked)
1. Stacked accelerators: turbo-baked merge + Pika distilled adapter + turbo LoRA. Pika docs: never add a turbo LoRA;
   needs lcm + Pika ManualSigmas 6 steps + BasicGuider CFG1. 10Eros author: turbo audio always worse.
2. Too few steps: audio robotic ≤7 steps; ComfyUI docs say speech needs ≥12. Fast mode = 8 (4+4).
3. SelfLift: audio not regenerated at the high-res switch; denoised with 0.6-scale latent (experimental for H3).
4. Fine-tune/LoRA drift (merge + MysticXXX) — breathy/ASMR noise reports.
5. ComfyUI version sampler regressions (PR #15243 etc.); avoid ancestral/SDE; no double shift.
6. Sparse attention untested for audio.
7. Extension chain: treble loss each hop; H3 is 32 kHz not 48; audio_context_length 18 recommended (Toybox 24);
   repeated AAC re-encode.
8. Model ceiling: 32 kHz stereo, opening gibberish ~0.5 s, quiet ambience under dialogue, pulsed hiss (also hosted).
Fixes: one accelerator only (A: official ref2va int8 + Pika exactly per docs; B: merge alone 8+ steps euler/beta57;
C: official base 20 steps res_multistep = quality reference); "Yüksek ses kalitesi" = more steps / audio refine pass
(H3AudioRefineSampler); decode audio from full-res pass; lossless audio + single mux; post: FlashSR/NovaSR 32→48 kHz,
DeepFilterNet/Resemble Enhance; optional HunyuanVideo-Foley/MMAudio for SFX. Prompt: overall_soundscape field,
end lines with period, "silently", voice ref ~4 s.

## Try-on (best method)
- No dedicated H3 try-on LoRA exists.
- Image: MiniMax-H3-Image edit (Comfy-Org/MiniMax-H3-Image, w4a8 12.55 GB or int8 20.98 GB, VAE fp16 1.17 GB,
  text encoder = same qwen3vl_32b as H3 video) + Reference Fidelity LoRA (banyenbkk/H3_Image_Reference_Fidelity,
  H3_Image_Fidelity_E10, 149 MB, strength 1.0). Person = Picture 1, one item per picture, 2–5 refs ideal (up to 16),
  2048 px refs for jewelry, expander OFF, prompt: Subject labels + "keep face, hair, body, pose, hands, background,
  light exactly the same". 6 steps euler/simple CFG1, ~4 MP on L4. Optional segment+composite back for pixel-exact rest.
- Fast option: P-H3-Image (P-Image-OSS) fused w4a8 set (13.36 + 3.58 + 3.15 GB), 8 steps, Picture 1 = edited image.
- Garment-only accurate fallback: FASHN VTON v1.5 (Apache-2.0).
- Video: try-on still first → Ref2VA with still as "first frame of [Shot 1]" + product shots as Subject refs
  (Pika Flex 6 steps or base 20–25 steps, no turbo); or FL2VA I2V; own video: MTVEdit-H3 / Character Swap V1.5 + SAM3.
- Segmentation: ComfyUI-RMBG (clothes/fashion/accessories segment), ComfyUI-SAM3.
- License: H3 excludes EU/UK/KR/US; show "MiniMax H3" in UI; disclose AI content; no impersonation without consent.

## Measured on Colab L4 (2026-12-12)

Same T2VA prompt (dialogue + rain/engine/seagull soundscape), seed 424242, 10 s, 720p. Mono analysis of the
lossless FLAC that ComfyUI wrote (dB values are shares of total spectral energy; "floor" = 10th percentile of 50 ms RMS).

| Profile | Render | Peak | Noise floor | Dynamics | 40–160 Hz hum share | Speech band 300–3k | 95% roll-off |
|---|---|---|---|---|---|---|---|
| fast (Toybox stack, 8 steps) | 7.6 min | +2.3 dB (clips) | -14.5 dB | 6.4 dB | -1.0 dB (~80%) | -10.1 dB (~10%) | 883 Hz |
| quality (ref2va/fl2va + Pika, 6 steps) | 15.8 min | -8.5 dB | -43.2 dB | 23.5 dB | -16.0 dB (~2.5%) | -0.2 dB (~95%) | 1640 Hz |
| quality + comfy kitchen attention | ~10 min (83 s/step vs 127) | -8.0 dB | -43.0 dB | 23.2 dB | -15.6 dB | -0.2 dB | 1642 Hz |
| max (official base, res_multistep 20 steps, no LoRA) | 30.1 min (~85 s/step) | -12.7 dB | -43.2 dB | 17.7 dB | -11.2 dB (~8%) | -0.9 dB | 2239 Hz |
| fast again (second run, same seed) | 7.5 min | +1.4 dB | -14.3 dB | 6.2 dB | -1.0 dB | -10.3 dB | 885 Hz |

- The user's complaint ("constant AI hum, only speech, no ambience") is the fast/Toybox stack: a loud low-frequency bed
  under everything, almost no dynamics, clipping. The official quality profile removes it. Faster attention kernels do
  not change the audio.
- ffmpeg one-pass `loudnorm` (dynamic) raised the hum share from ~3% to ~38% and overshot 0 dBFS, so the final mp4 is
  now normalised with one measured constant gain (true peak ≤ -1.5 dBTP).
- Ambience is weak in quality and fast (treble 6–16 kHz ≈ -26 to -29 dB); max carries the most ambience (treble -19.7 dB,
  roll-off 2.2 kHz) at three times the render time and a little more low hum than quality.
- Fast is reproducible: a second run gave the same hum share and clipping.
- Try-on (H3-Image + Fidelity LoRA, 1.3K): 1.7 min. Try-on video (6 s, 720p, quality): 7.1 min, portrait output
  follows the person photo. Film (shotlist template, local 9B planner, keyframe + storyboard approval, 14 s @ 480p): plan
  1 min, render 9 min.
- Film, default template with character sheet (local planner, 2 shots x 15 s @ 480p, keyframes, whole-film music):
  plan 44 s, sheet + keyframes + shots + join 24.7 min in all. The local planner left out the whole-film music line;
  the default template never asked for it, which is now fixed (one correction round, then a fallback description).
- MCP gateway on the L4 (local JSON-RPC, no tunnel): 401 without / with a wrong token, studio paths 404 through the
  gateway, 17 tools, generate_image -> job_status -> get_result with preview, signed download 200 / tampered 403,
  run_workflow image_t2i_h3image with prompt + seed overrides 18 s.

