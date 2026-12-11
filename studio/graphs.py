"""Every ComfyUI graph H3 Studio queues, in API format.

All node class names, input names and model file names live here. Sources (checked 2026-12-11):
  - docs.comfy.org tutorials video/pika/pika-h3-flex, video/minimax/minimax-h3, image/minimax/minimax-h3-image,
    image/pruna/p-h3-image and the matching Comfy-Org/workflow_templates JSONs
    (video_pika_h3_flex_ref2va, video_minimax_h3_r2v, image_minimax_h3_image_edit, image_p_h3_image_edit ...)
  - Comfy-Org/ComfyUI comfy_extras/nodes_minimax_h3.py, nodes_audio.py, nodes_video.py, nodes_textgen (TextGenerate)
  - NikoDemon80/ComfyUI-H3-Motion-Context nodes.py, facok/comfyui-SelfLift nodes.py,
    T8mars/comfyui-minimax-h3-audio-T8 (semantic bridge), drphero/ComfyUI-FASHN-VTON nodes.py,
    Adudeguyman/ComfyUI-H3-AudioRefine nodes.py, lucasgattas/ComfyUI-Egregora-Audio-Super-Resolution
  - Hugging Face tree API for every file in MODELS (paths and sizes verified).

Not verified on a live GPU install (each is also marked where it is used):
  # UNVERIFIED: MiniMaxH3ImageConditioning wired from images.image_1 (as the official edit template) although the
  #             node's autogrow names start at image_0 (it sorts by number, lowest = edited picture).
  # UNVERIFIED: H3-Image img2img (VAEEncode latent + denoise < 1) - no official template does this.
  # UNVERIFIED: the quality / max profiles use the int8_convrot text encoder (templates ship nvfp4_awq, which L4 can
  #             only emulate); both are accepted candidates.
  # UNVERIFIED: H3AudioRefineSampler on the base unet as the "Yüksek ses kalitesi" pass for quality / max.
  # UNVERIFIED: TextGenerateV2 fallback input names (images.imageN, system_prompt); TextGenerate (Toybox) is preferred.
  # UNVERIFIED: Egregora FlashSR / DeepFilterNet3 first-run downloads and its numpy<=1.26.4 pin on Colab.
  # UNVERIFIED: SaveVideo nested key "format.codec" (Toybox sent it and it ran).

Builders never talk to ComfyUI. They take an `Env` that answers two questions: which installed file fills a
model role (`pick`) and whether a node class exists (`has`). The server builds the Env from the doctor report;
tests and scripts/build_workflows.py use the default Env (first candidate, every node present).
"""
import copy
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FAST_TEMPLATE = ROOT / "WF_fast.json"
FPS = 24
PREFIX = "H3Studio"

# ---------------------------------------------------------------------------------------------- models
H3 = "Comfy-Org/MiniMax-H3"
H3I = "Comfy-Org/MiniMax-H3-Image"
PRUNA = "PrunaAI/P-Image-OSS-Comfy"
ASSETS = "dseditor/minimax-h3-studio-assets"
PRISM = "OliviaRossi/Minimax-h3_Singularity-x-10Eros-Max_PRISM"

# One row per file: role -> candidates, first = the one we download. `groups` are the Colab download groups
# (quality, fast, h3image, ph3, rewriter, audio_post, fashn; profile `max` reuses `quality`).
MODELS = {
    # ---- H3 video (quality / max profiles)
    "unet_ref2va": {"folder": "diffusion_models", "groups": ["quality"], "candidates": [
        {"file": "minimax_h3_ref2va_pruned_int8_convrot.safetensors", "repo": H3,
         "path": "diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors", "size_gb": 20.97},
        {"file": "minimax_h3_ref2va_pruned_w6a8.safetensors", "repo": H3,
         "path": "diffusion_models/minimax_h3_ref2va_pruned_w6a8.safetensors", "size_gb": 15.98},
        {"file": "minimax_h3_ref2va_pruned_fp8_scaled.safetensors", "repo": H3,
         "path": "diffusion_models/minimax_h3_ref2va_pruned_fp8_scaled.safetensors", "size_gb": 20.96}]},
    # The official Pika / base templates run T2VA, I2VA, FL2VA on the fl2va checkpoint. Optional: without it the
    # ref2va checkpoint drives MiniMaxH3ImageToVideo (what Toybox did with its merge).
    "unet_fl2va": {"folder": "diffusion_models", "groups": ["quality"], "optional": True, "candidates": [
        {"file": "minimax_h3_fl2va_pruned_int8_convrot.safetensors", "repo": H3,
         "path": "diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors", "size_gb": 20.97},
        {"file": "minimax_h3_fl2va_pruned_w6a8.safetensors", "repo": H3,
         "path": "diffusion_models/minimax_h3_fl2va_pruned_w6a8.safetensors", "size_gb": 15.98}]},
    "pika_ref2va": {"folder": "loras", "groups": ["quality"], "candidates": [
        {"file": "pika_h3_flex_ref2va_v1_bf16.safetensors", "repo": H3,
         "path": "loras/pika_h3_flex_ref2va_v1_bf16.safetensors", "size_gb": 1.96}]},
    "pika_fl2va": {"folder": "loras", "groups": ["quality"], "optional": True, "candidates": [
        {"file": "pika_h3_flex_fl2va_v1_bf16.safetensors", "repo": H3,
         "path": "loras/pika_h3_flex_fl2va_v1_bf16.safetensors", "size_gb": 1.96}]},
    # int8 text encoder: shared with H3-Image, so one 27 GB file serves video and pictures
    "h3_text_encoder": {"folder": "text_encoders", "groups": ["quality", "h3image"], "candidates": [
        {"file": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors", "repo": H3,
         "path": "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors", "size_gb": 27.14},
        {"file": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors", "repo": H3,
         "path": "text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors", "size_gb": 15.69}]},
    "video_vae": {"folder": "vae", "groups": ["quality", "fast"], "candidates": [
        {"file": "minimax_h3_video_vae_int8_convrot.safetensors", "repo": H3,
         "path": "vae/minimax_h3_video_vae_int8_convrot.safetensors", "size_gb": 2.81},
        {"file": "minimax_h3_video_vae_fp16.safetensors", "repo": H3,
         "path": "vae/minimax_h3_video_vae_fp16.safetensors", "size_gb": 5.21}]},
    "audio_vae": {"folder": "vae", "groups": ["quality", "fast"], "candidates": [
        {"file": "minimax_h3_audio_vae_fp32.safetensors", "repo": H3,
         "path": "vae/minimax_h3_audio_vae_fp32.safetensors", "size_gb": 0.61}]},
    # ---- fast profile (Toybox stack, WF_fast.json)
    "unet_fast": {"folder": "diffusion_models", "groups": ["fast"], "candidates": [
        {"file": "Minimax-h3_Singularity_x_10Eros-Max_PRISM_int8.safetensors", "repo": PRISM,
         "path": "Minimax-h3_Singularity_x_10Eros-Max_PRISM_int8.safetensors", "size_gb": 20.29}]},
    "fast_text_encoder": {"folder": "text_encoders", "groups": ["fast"], "candidates": [
        {"file": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors", "repo": H3,
         "path": "text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors", "size_gb": 15.69},
        {"file": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors", "repo": H3,
         "path": "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors", "size_gb": 27.14}]},
    "fast_pika": {"folder": "loras", "groups": ["fast"], "candidates": [
        {"file": "pika_h3_flex_ref2va_v1_bf16.safetensors", "repo": H3,
         "path": "loras/pika_h3_flex_ref2va_v1_bf16.safetensors", "size_gb": 1.96}]},
    "fast_turbo": {"folder": "loras", "groups": ["fast"], "candidates": [
        {"file": "minimax_h3_turbo_v4_step600_ema_DasiwaREF2VAHybridV1_0_curveproj1025_compat_v001.safetensors",
         "repo": ASSETS, "size_gb": 0.79,
         "path": "loras/minimax_h3_turbo_v4_step600_ema_DasiwaREF2VAHybridV1_0_curveproj1025_compat_v001.safetensors"}]},
    "fast_style": {"folder": "loras", "groups": ["fast"], "candidates": [
        {"file": "MysticXXX_MMH3-V2.safetensors", "repo": ASSETS, "path": "loras/MysticXXX_MMH3-V2.safetensors",
         "size_gb": 0.17}]},
    "fast_combat": {"folder": "loras", "groups": ["fast"], "candidates": [
        {"file": "H3_Combat_V2.safetensors", "repo": ASSETS, "path": "loras/H3_Combat_V2.safetensors", "size_gb": 0.16}]},
    "fast_repair": {"folder": "loras", "groups": ["fast"], "candidates": [
        {"file": "Motion_Repair.safetensors", "repo": ASSETS, "path": "loras/Motion_Repair.safetensors", "size_gb": 0.16}]},
    "fast_speed": {"folder": "loras", "groups": ["fast"], "candidates": [
        {"file": "H3_SPEED_slider.safetensors", "repo": ASSETS, "path": "loras/H3_SPEED_slider.safetensors",
         "size_gb": 0.15}]},
    "semantic_bridge": {"folder": "semantic_bridge", "groups": ["fast"], "candidates": [
        {"file": "t8_compat/BUNNY_H3_ActionLogic_Bridge_V1_T8_Compat.safetensors", "repo": ASSETS,
         "path": "semantic_bridge/t8_compat/BUNNY_H3_ActionLogic_Bridge_V1_T8_Compat.safetensors", "size_gb": 0.02}]},
    "latent_upscaler": {"folder": "latent_upscale_models", "groups": ["fast"], "candidates": [
        {"file": "minimax_h3_latent_upscaler_3d_fp16_V2.safetensors", "repo": ASSETS,
         "path": "latent_upscale_models/minimax_h3_latent_upscaler_3d_fp16_V2.safetensors", "size_gb": 0.69}]},
    # ---- H3-Image
    "h3image_unet": {"folder": "diffusion_models", "groups": ["h3image"], "candidates": [
        {"file": "minimax_h3_image_pruned_w4a8.safetensors", "repo": H3I,
         "path": "diffusion_models/minimax_h3_image_pruned_w4a8.safetensors", "size_gb": 12.55},
        {"file": "minimax_h3_image_pruned_int8_convrot.safetensors", "repo": H3I,
         "path": "diffusion_models/minimax_h3_image_pruned_int8_convrot.safetensors", "size_gb": 20.98}]},
    "h3image_vae": {"folder": "vae", "groups": ["h3image"], "candidates": [
        {"file": "minimax_h3_image_vae_fp16.safetensors", "repo": H3I,
         "path": "vae/minimax_h3_image_vae_fp16.safetensors", "size_gb": 1.17}]},
    "fidelity_lora": {"folder": "loras", "groups": ["h3image"], "optional": True, "candidates": [
        {"file": "H3_Image_Fidelity_E10.safetensors", "repo": "banyenbkk/H3_Image_Reference_Fidelity",
         "path": "H3_Image_Fidelity_E10.safetensors", "size_gb": 0.15}]},
    # ---- P-H3 (PrunaAI P-Image-OSS fused set; the p-h3-image_* names are the same weights under the old name)
    "ph3_unet": {"folder": "diffusion_models", "groups": ["ph3"], "candidates": [
        {"file": "p-image-oss_w4a8.safetensors", "repo": PRUNA, "path": "diffusion_models/p-image-oss_w4a8.safetensors",
         "size_gb": 13.36},
        {"file": "p-h3-image_w4a8.safetensors", "repo": PRUNA, "path": "diffusion_models/p-h3-image_w4a8.safetensors",
         "size_gb": 13.36},
        {"file": "p-image-oss_int8_convrot.safetensors", "repo": PRUNA,
         "path": "diffusion_models/p-image-oss_int8_convrot.safetensors", "size_gb": 21.21}]},
    "ph3_text_encoder": {"folder": "text_encoders", "groups": ["ph3"], "candidates": [
        {"file": "p-image-oss_text_encoder_w4a8.safetensors", "repo": PRUNA,
         "path": "text_encoders/p-image-oss_text_encoder_w4a8.safetensors", "size_gb": 3.58},
        {"file": "p-image-oss_text_encoder_int8_convrot.safetensors", "repo": PRUNA,
         "path": "text_encoders/p-image-oss_text_encoder_int8_convrot.safetensors", "size_gb": 5.12},
        {"file": "p-h3-image_text_encoder_int8_convrot.safetensors", "repo": PRUNA,
         "path": "text_encoders/p-h3-image_text_encoder_int8_convrot.safetensors", "size_gb": 5.12}]},
    "ph3_vae": {"folder": "vae", "groups": ["ph3"], "candidates": [
        {"file": "p-image-oss_vae_int8_convrot.safetensors", "repo": PRUNA,
         "path": "vae/p-image-oss_vae_int8_convrot.safetensors", "size_gb": 3.15},
        {"file": "p-h3-image_vae_int8_convrot.safetensors", "repo": PRUNA,
         "path": "vae/p-h3-image_vae_int8_convrot.safetensors", "size_gb": 3.15}]},
    # LoRA-on-H3 variant (Toybox / the official template): used only when the fused unet is missing
    "ph3_lora": {"folder": "loras", "groups": [], "optional": True, "candidates": [
        {"file": "p-image-oss_lora_bf16.safetensors", "repo": PRUNA, "path": "loras/p-image-oss_lora_bf16.safetensors",
         "size_gb": 1.96},
        {"file": "p-h3-image_lora_bf16.safetensors", "repo": PRUNA, "path": "loras/p-h3-image_lora_bf16.safetensors",
         "size_gb": 1.96}]},
    # ---- local prompt rewriter (official H3 9B rewriter, W4A8)
    "rewriter": {"folder": "text_encoders", "groups": ["rewriter"], "candidates": [
        {"file": "minimax_h3_rewriter_ref2va_qwen3.5_9b_w4a8.safetensors", "repo": ASSETS,
         "path": "text_encoders/minimax_h3_rewriter_ref2va_qwen3.5_9b_w4a8.safetensors", "size_gb": 7.34}]},
    # ---- FASHN VTON v1.5: the node downloads these itself on first run; pre-downloading saves that wait
    "fashn_model": {"folder": "fashn-vton", "groups": ["fashn"], "optional": True, "auto_download": True, "candidates": [
        {"file": "model.safetensors", "repo": "fashn-ai/fashn-vton-1.5", "path": "model.safetensors", "size_gb": 1.94}]},
    "fashn_dwpose_det": {"folder": "fashn-vton/dwpose", "groups": ["fashn"], "optional": True, "auto_download": True,
                         "candidates": [{"file": "yolox_l.onnx", "repo": "fashn-ai/DWPose", "path": "yolox_l.onnx",
                                         "size_gb": 0.22}]},
    "fashn_dwpose_pose": {"folder": "fashn-vton/dwpose", "groups": ["fashn"], "optional": True, "auto_download": True,
                          "candidates": [{"file": "dw-ll_ucoco_384.onnx", "repo": "fashn-ai/DWPose",
                                          "path": "dw-ll_ucoco_384.onnx", "size_gb": 0.13}]},
    # ---- audio post (FlashSR weights; the Egregora node also downloads them itself; HF *dataset* repo)
    "flashsr_ldm": {"folder": "audio/flashsr", "groups": ["audio_post"], "optional": True, "auto_download": True,
                    "candidates": [{"file": "student_ldm.pth", "repo": "jakeoneijk/FlashSR_weights", "repo_type": "dataset",
                                    "path": "student_ldm.pth", "size_gb": 1.03}]},
    "flashsr_vocoder": {"folder": "audio/flashsr", "groups": ["audio_post"], "optional": True, "auto_download": True,
                        "candidates": [{"file": "sr_vocoder.pth", "repo": "jakeoneijk/FlashSR_weights",
                                        "repo_type": "dataset", "path": "sr_vocoder.pth", "size_gb": 0.63}]},
    "flashsr_vae": {"folder": "audio/flashsr", "groups": ["audio_post"], "optional": True, "auto_download": True,
                    "candidates": [{"file": "vae.pth", "repo": "jakeoneijk/FlashSR_weights", "repo_type": "dataset",
                                    "path": "vae.pth", "size_gb": 0.2}]},  # UNVERIFIED: size of vae.pth
}

# Custom node packs our graphs use (Colab clones these). Everything else is core ComfyUI (>= 0.45 for H3-Image).
CUSTOM_NODES = {
    "ComfyUI-H3-Motion-Context": {"url": "https://github.com/NikoDemon80/ComfyUI-H3-Motion-Context", "group": "video"},
    "comfyui-SelfLift": {"url": "https://github.com/facok/comfyui-SelfLift", "group": "fast"},
    "minimax-h3-audio-t8": {"url": "https://github.com/T8mars/comfyui-minimax-h3-audio-T8", "group": "fast"},
    "ComfyUI-FASHN-VTON": {"url": "https://github.com/drphero/ComfyUI-FASHN-VTON", "group": "fashn"},
    "ComfyUI-Egregora-Audio-Super-Resolution": {
        "url": "https://github.com/lucasgattas/ComfyUI-Egregora-Audio-Super-Resolution", "group": "audio_post"},
    }

# ---------------------------------------------------------------------------------------------- constants
# docs.comfy.org "Pika H3 Flex": 6 trained steps, lcm, BasicGuider (CFG 1), no SigmaShift node, no turbo LoRA.
PIKA_SIGMAS = "1.0, 0.972973, 0.923077, 0.8, 0.571429, 0.333333, 0.0"
# docs.comfy.org "P-H3-Image" (image_p_h3_image_edit template): 8 steps, er_sde, BasicGuider, SigmaShift 1/1.
PH3_SIGMAS = "1.0, 0.984753, 0.967905, 0.951688, 0.925372, 0.881923, 0.810083, 0.528718, 0.0"

PROFILES = {
    # steps = sampler steps for the standard audio quality; "high" = +50 % (see video_steps)
    "quality": {"name": "Kalite", "steps": 6},
    "max": {"name": "Maksimum (yavaş)", "steps": 20},
    "fast": {"name": "Hızlı (Toybox)", "steps": 8, "steps_normal": 12},
}
EXTEND_DEFAULTS = {"context_length": "22", "audio_context_length": 18, "tail_seconds": 3.0}
CONTEXT_LENGTHS = ("22", "5", "39", "56")  # MiniMaxH3MotionContext combo (strings)

# Toybox WF_fast.json node ids the fast builder rewires
N_COND, N_SAMPLER, N_SCHED, N_BRIDGE = "265", "397", "261", "402"
N_VAE, N_AVAE, N_CLIP, N_SECONDS, N_UNET = "36", "37", "38", "259", "192"
N_DECODE, N_ADECODE, N_UPSCALER_SAMPLER = "253", "254", "397"
FAST_PREVIEW_ONLY = ("401", "329", "364", "51", "252")
FAST_LORA_ROLES = {"53": "fast_pika", "404": "fast_turbo", "400": "fast_style", "342": "fast_combat",
                   "344": "fast_repair", "343": "fast_speed"}
FAST_LORAS = {"drama": ["53", "400", "404"], "action": ["342", "344", "343"]}

IMAGE_SAVE, IMAGE_ENC, IMAGE_SAMPLER = "isave", "ienc", "isamp"
VIDEO_SAVE, AUDIO_SAVE, VIDEO_SAMPLER, AUDIO_REFINE = "sv", "sa", "samp", "arf"
TEXTGEN_OUT = "tgo"


class Env:
    """Which installed file fills a model role, and whether a node class exists."""

    def __init__(self, installed=None, nodes=None):
        self.installed = installed  # {folder: set(files)} or None = unknown (assume the first candidate)
        self.nodes = nodes          # set of class names or None = unknown (assume present)

    def available(self, role):
        spec = MODELS[role]
        if self.installed is None:
            return [c["file"] for c in spec["candidates"]]
        files = self.installed.get(spec["folder"], set())
        return [c["file"] for c in spec["candidates"] if c["file"] in files]

    def has_model(self, role):
        return bool(self.available(role))

    def pick(self, role):
        found = self.available(role)
        return found[0] if found else MODELS[role]["candidates"][0]["file"]

    def has(self, cls):
        return self.nodes is None or cls in self.nodes


DEFAULT_ENV = Env()


def frame_count(seconds):
    """H3's frame grid: 17k + 5 frames at 24 fps (same formula as the official templates)."""
    n = max(5, round(float(seconds) * FPS))
    return n + (5 - n % 17) % 17


def new_seed(seed=None):
    return int(seed) if seed not in (None, "", -1, "-1") else random.randint(0, 2**48)


# ---------------------------------------------------------------------------------------------- shared pieces

def _bypass(wf, node_id, port="model"):
    """Remove a pass-through node and wire its consumers to its input."""
    upstream = wf[node_id]["inputs"][port]
    for other in wf.values():
        for k, v in other["inputs"].items():
            if v == [node_id, 0]:
                other["inputs"][k] = upstream
    del wf[node_id]


def _add_refs(g, cond_inputs, refs):
    """Ref2VA references: images / videos (with their sound) / audios, autogrow keys from index 0."""
    refs = refs or {}
    for i, name in enumerate(refs.get("images", [])):
        g[f"ri{i}"] = {"class_type": "LoadImage", "inputs": {"image": name}}
        cond_inputs[f"ref_images.ref_image_{i}"] = [f"ri{i}", 0]
    for i, item in enumerate(refs.get("videos", [])):
        g[f"rv{i}"] = {"class_type": "LoadVideo", "inputs": {"file": item["name"]}}
        g[f"rc{i}"] = {"class_type": "GetVideoComponents", "inputs": {"video": [f"rv{i}", 0]}}
        cond_inputs[f"ref_videos.ref_video_{i}"] = [f"rc{i}", 0]
        if item.get("audio"):
            cond_inputs[f"ref_video_audios.ref_video_audio_{i}"] = [f"rc{i}", 1]
    for i, name in enumerate(refs.get("audios", [])):
        g[f"ra{i}"] = {"class_type": "LoadAudio", "inputs": {"audio": name}}
        cond_inputs[f"ref_audios.ref_audio_{i}"] = [f"ra{i}", 0]


def _keyframes(g, cond_inputs, task, frames, width, height):
    slots = {"I2VA": ["first_frame"], "FL2VA": ["first_frame", "last_frame"], "L2VA": ["last_frame"]}.get(task, [])
    for i, (slot, name) in enumerate(zip(slots, [f for f in (frames or []) if f])):
        g[f"kf{i}"] = {"class_type": "LoadImage", "inputs": {"image": name}}
        g[f"ks{i}"] = {"class_type": "ImageScale", "inputs": {"image": [f"kf{i}", 0], "upscale_method": "lanczos",
                                                               "width": width, "height": height, "crop": "center"}}
        cond_inputs[slot] = [f"ks{i}", 0]


def _extend_nodes(g, conditioning, latent, vae, audio_vae, extend):
    """H3 Motion Context, pinned hold: the source tail (frames + lossless audio) is pinned into the head of the
    new clip. Returns the conditioning for the main sampler; the Trim node is added by _outputs."""
    g["ev"] = {"class_type": "LoadVideo", "inputs": {"file": extend["video"]}}
    g["ec"] = {"class_type": "GetVideoComponents", "inputs": {"video": ["ev", 0]}}
    mc = {"conditioning": conditioning, "vae": vae, "latent": latent,
          "context_length": str(extend.get("context_length", EXTEND_DEFAULTS["context_length"])),
          "audio_context_length": int(extend.get("audio_context_length", EXTEND_DEFAULTS["audio_context_length"])),
          "hold": "pinned", "geiru_drop": False, "sound_release": 12,
          "context_frames": ["ec", 0], "audio_vae": audio_vae}
    if extend.get("audio"):  # lossless tail (FLAC/WAV) instead of the AAC track of the tail video
        g["ea"] = {"class_type": "LoadAudio", "inputs": {"audio": extend["audio"]}}
        mc["context_audio"] = ["ea", 0]
    else:
        mc["context_audio"] = ["ec", 1]
    g["mc"] = {"class_type": "MiniMaxH3MotionContext", "inputs": mc}
    return ["mc", 0]


def audio_post_nodes(env, g, audio, prefix="ap"):
    """Optional 'Ses iyileştirme': FlashSR 32 -> 48 kHz, then DeepFilterNet speech denoise (gentle mix)."""
    if env.has("EgregoraAudioUpscaler"):
        g[f"{prefix}_sr"] = {"class_type": "EgregoraAudioUpscaler",
                             "inputs": {"audio": audio, "lowpass_input": False, "output_sr": "48000"}}
        audio = [f"{prefix}_sr", 0]
    if env.has("Egregora_DeepFilterNet_Denoise"):
        g[f"{prefix}_dn"] = {"class_type": "Egregora_DeepFilterNet_Denoise", "inputs": {
            "audio": audio, "dfn_model": "DeepFilterNet3", "device": "auto", "use_postfilter": False,
            "limit_ceiling": True, "stereo_mode": "per_channel", "frame_ms": 20, "strength": 0.65,
            "mix_curve": "equal_power", "adaptive_vad_source": "rms", "adaptive_mode": "more_on_noise",
            "adaptive_amount": 0.45, "vad_threshold": 0.9, "vad_smooth_ms": 60, "post_gain_db": 0.0,
            "ceiling": 0.98}}
        audio = [f"{prefix}_dn", 0]
    return audio


def save_audio_node(env, audio, prefix):
    """Lossless FLAC. SaveAudioAdvanced is the current node; SaveAudio (deprecated) also writes FLAC."""
    if env.has("SaveAudioAdvanced"):
        return {"class_type": "SaveAudioAdvanced", "inputs": {"audio": audio, "filename_prefix": prefix,
                                                              "format": "flac"}}
    return {"class_type": "SaveAudio", "inputs": {"audio": audio, "filename_prefix": prefix}}


def _outputs(env, g, images, audio, extend, audio_post, prefix):
    """Trim the pinned head (extension), optional audio post, lossless audio save + preview video save.
    The server muxes the final mp4 itself (video stream copy + FLAC -> AAC 256k), once."""
    if extend:
        g["mt"] = {"class_type": "MiniMaxH3MotionContextTrim", "inputs": {
            "images": images, "trim_frames": ["mc", 1], "audio": audio, "fps": float(FPS),
            "level_first_frame": True, "match_tail": True, "geiru_drop": ["mc", 3]}}
        images, audio = ["mt", 0], ["mt", 1]
    if audio_post:
        audio = audio_post_nodes(env, g, audio)
    g[AUDIO_SAVE] = save_audio_node(env, audio, prefix + "_audio")
    g["cv"] = {"class_type": "CreateVideo", "inputs": {"images": images, "audio": audio, "fps": float(FPS)}}
    g[VIDEO_SAVE] = {"class_type": "SaveVideo", "inputs": {"video": ["cv", 0], "filename_prefix": prefix,
                                                           "format": "mp4", "format.codec": "h264"}}


def video_steps(profile, audio_quality="standard", fast=True):
    """Sampler steps per profile. 'Yüksek ses kalitesi' = +50 % steps, except Pika Flex whose 6-step sigma list
    is trained and must not change (docs.comfy.org): there the extra budget goes to an audio-refine pass."""
    high = audio_quality == "high"
    if profile == "fast":
        total = PROFILES["fast"]["steps"] if fast else PROFILES["fast"]["steps_normal"]
        total = int(round(total * 1.5)) if high else total
        return total, total // 2
    if profile == "max":
        return (30 if high else 20), None
    return 6, None


# ---------------------------------------------------------------------------------------------- video

def build_video(env=DEFAULT_ENV, *, profile="quality", task="T2VA", prompt="", width=1344, height=768, seconds=5,
                seed=None, refs=None, frames=None, extend=None, audio_quality="standard", audio_post=False,
                intensity="off", fast=True, lora_strengths=None, intensity_multipliers=None,
                prefix=PREFIX + "/vid"):
    """One H3 video job. task: T2VA | I2VA | FL2VA | L2VA | Ref2VA. Returns (graph, meta)."""
    if profile == "fast":
        return build_video_fast(env, task=task, prompt=prompt, width=width, height=height, seconds=seconds,
                                seed=seed, refs=refs, frames=frames, extend=extend, audio_quality=audio_quality,
                                audio_post=audio_post, intensity=intensity, fast=fast, lora_strengths=lora_strengths,
                                intensity_multipliers=intensity_multipliers, prefix=prefix)
    if profile not in ("quality", "max"):
        raise ValueError(f"Bilinmeyen video profili: {profile}")
    seed = new_seed(seed)
    length = frame_count(seconds)
    ref_task = task == "Ref2VA"
    # T2VA / I2VA / FL2VA / L2VA: the fl2va checkpoint (+ its Pika LoRA) when installed, as in the templates
    use_fl = not ref_task and env.has_model("unet_fl2va") and (profile == "max" or env.has_model("pika_fl2va"))
    unet = env.pick("unet_fl2va") if use_fl else env.pick("unet_ref2va")
    g = {
        "unet": {"class_type": "UNETLoader", "inputs": {"unet_name": unet, "weight_dtype": "default"}},
        "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": env.pick("h3_text_encoder"), "type": "minimax",
                                                        "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": env.pick("video_vae")}},
        "avae": {"class_type": "VAELoader", "inputs": {"vae_name": env.pick("audio_vae")}},
    }
    model = ["unet", 0]
    if profile == "quality":
        lora = env.pick("pika_fl2va") if use_fl else env.pick("pika_ref2va")
        g["lora"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": model, "lora_name": lora,
                                                                     "strength_model": 1.0}}
        model = ["lora", 0]
    if env.has("ModelAttentionBackend"):
        # Faster attention kernels (the backend Toybox's graph uses); dense attention, no token dropping.
        g["attn"] = {"class_type": "ModelAttentionBackend", "inputs": {"model": model,
                                                                       "attention": "comfy kitchen attention"}}
        model = ["attn", 0]
    cond = {"clip": ["clip", 0], "vae": ["vae", 0], "prompt": prompt, "width": int(width), "height": int(height),
            "length": length}
    if ref_task:
        cond.update(audio_vae=["avae", 0], ref_image_size="match")
        _add_refs(g, cond, refs)
        g["cond"] = {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": cond}
    else:
        _keyframes(g, cond, task, frames, width, height)
        g["cond"] = {"class_type": "MiniMaxH3ImageToVideo", "inputs": cond}
    positive, latent = ["cond", 0], ["cond", 1]
    if extend:
        positive = _extend_nodes(g, positive, latent, ["vae", 0], ["avae", 0], extend)
        latent = ["mc", 2]  # pinned hold: the latent input, unchanged
    steps, _ = video_steps(profile, audio_quality)
    g["guider"] = {"class_type": "BasicGuider", "inputs": {"model": model, "conditioning": positive}}
    g["noise"] = {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}}
    if profile == "quality":
        g["ksel"] = {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "lcm"}}
        g["sig"] = {"class_type": "ManualSigmas", "inputs": {"sigmas": PIKA_SIGMAS}}
    else:  # official base template: res_multistep / simple, 20 steps, CFG 1 (distilled)
        g["ksel"] = {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "res_multistep"}}
        g["sig"] = {"class_type": "BasicScheduler", "inputs": {"model": model, "scheduler": "simple",
                                                                "steps": steps, "denoise": 1.0}}
    g[VIDEO_SAMPLER] = {"class_type": "SamplerCustomAdvanced", "inputs": {
        "noise": ["noise", 0], "guider": ["guider", 0], "sampler": ["ksel", 0], "sigmas": ["sig", 0],
        "latent_image": latent}}
    av_latent = [VIDEO_SAMPLER, 0]
    samplers = [VIDEO_SAMPLER]
    refine_steps = 0
    # Measured on Colab L4 (design/RESEARCH.md): H3AudioRefineSampler made audio worse (hum share 3% -> 13%, dynamics
    # 23 -> 17 dB) and took 37 min instead of 10, so it is never added. "high" only raises steps where that is allowed.
    if False and audio_quality == "high" and env.has("H3AudioRefineSampler"):
        # Audio-only second pass on the finished AV latent (video frozen). Runs on the base model without the Pika
        # LoRA, because the LoRA is distilled for its own 6 sigmas. UNVERIFIED: listening quality vs. plain pass.
        refine_steps = 12 if profile == "quality" else 20
        g["neg"] = {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["cond", 0]}}
        g[AUDIO_REFINE] = {"class_type": "H3AudioRefineSampler", "inputs": {
            "model": ["unet", 0], "positive": ["cond", 0], "negative": ["neg", 0], "latent": av_latent,
            "seed": seed % (2**32), "steps": refine_steps, "cfg": 1.0, "sampler_name": "euler",
            "scheduler": "simple", "audio_denoise": 0.5, "video_denoise": 0.0}}
        samplers.append(AUDIO_REFINE)
    g["dec"] = {"class_type": "VAEDecode", "inputs": {"samples": av_latent, "vae": ["vae", 0]}}
    audio_latent = [AUDIO_REFINE, 0] if refine_steps else av_latent
    g["adec"] = {"class_type": "VAEDecodeAudio", "inputs": {"samples": audio_latent, "vae": ["avae", 0]}}
    _outputs(env, g, ["dec", 0], ["adec", 0], extend, audio_post, prefix)
    meta = {"seed": seed, "steps": steps, "transition_step": None, "samplers": samplers, "refine_steps": refine_steps,
            "unet": unet, "length": length, "profile": profile}
    return g, meta


def fast_lora_nodes(template=None):
    wf = template or json.loads(FAST_TEMPLATE.read_text(encoding="utf-8"))
    return [{"id": k, "name": v["inputs"]["lora_name"], "strength": v["inputs"]["strength_model"],
             "group": "action" if k in FAST_LORAS["action"] else "drama"}
            for k, v in wf.items() if v["class_type"] == "LoraLoaderModelOnly"]


def build_video_fast(env=DEFAULT_ENV, *, task="T2VA", prompt="", width=1344, height=768, seconds=5, seed=None,
                     refs=None, frames=None, extend=None, audio_quality="standard", audio_post=False, intensity="off",
                     fast=True, lora_strengths=None, intensity_multipliers=None, prefix=PREFIX + "/vid"):
    """Toybox's graph (WF_fast.json) unchanged in sampling: merge + Pika + turbo + style LoRAs, SelfLift 2-stage,
    sparse attention, semantic bridge. Only the I/O is H3 Studio's (lossless audio, optional post, extension)."""
    wf = json.loads(FAST_TEMPLATE.read_text(encoding="utf-8"))
    for node_id in ("329", "401"):  # preview-only pass-through nodes
        if node_id in wf:
            _bypass(wf, node_id)
    for node_id in FAST_PREVIEW_ONLY:
        wf.pop(node_id, None)
    seed = new_seed(seed)
    wf[N_UNET]["inputs"]["unet_name"] = env.pick("unet_fast")
    wf[N_CLIP]["inputs"]["clip_name"] = env.pick("fast_text_encoder")
    wf[N_VAE]["inputs"]["vae_name"] = env.pick("video_vae")
    wf[N_AVAE]["inputs"]["vae_name"] = env.pick("audio_vae")
    wf["403"]["inputs"]["model_name"] = env.pick("semantic_bridge")
    wf[N_SAMPLER]["inputs"]["upscaler_model"] = env.pick("latent_upscaler")
    for node_id, role in FAST_LORA_ROLES.items():
        if node_id in wf:
            wf[node_id]["inputs"]["lora_name"] = env.pick(role)
            if lora_strengths and str(node_id) in lora_strengths:
                wf[node_id]["inputs"]["strength_model"] = float(lora_strengths[str(node_id)])
    if task == "Ref2VA":
        ref = wf[N_COND]["inputs"]
        for k in [k for k in ref if k.startswith("ref_") and "." in k]:
            del ref[k]
        _add_refs(wf, ref, refs)
        ref.update(prompt=prompt, width=int(width), height=int(height))
    else:
        old = wf[N_COND]["inputs"]
        node = {"clip": [N_CLIP, 0], "vae": [N_VAE, 0], "prompt": prompt, "width": int(width), "height": int(height),
                "length": old["length"]}
        _keyframes(wf, node, task, frames, width, height)
        wf[N_COND] = {"class_type": "MiniMaxH3ImageToVideo", "inputs": node}
    wf[N_SECONDS]["inputs"]["value"] = float(seconds)
    total, low = video_steps("fast", audio_quality, fast)
    wf[N_SCHED]["inputs"]["steps"], wf[N_SAMPLER]["inputs"]["transition_step"] = total, low
    wf[N_SAMPLER]["inputs"]["seed"] = seed
    images, audio = [N_DECODE, 0], [N_ADECODE, 0]
    if extend:
        wf[N_SAMPLER]["inputs"]["positive"] = _extend_nodes(wf, [N_BRIDGE, 0], [N_COND, 1], [N_VAE, 0], [N_AVAE, 0],
                                                            extend)
        wf[N_SAMPLER]["inputs"]["latent_image"] = ["mc", 2]
    _outputs(env, wf, images, audio, extend, audio_post, prefix)
    mult = (intensity_multipliers or {"low": 0.6, "mid": 1.0, "high": 1.3}).get(intensity)
    for node_id in FAST_LORAS["action"]:
        node = wf.get(node_id)
        if node is None:
            continue
        if mult is None:  # intensity off: bypass by rewiring consumers to this LoRA's input model
            _bypass(wf, node_id)
        else:
            node["inputs"]["strength_model"] = round(node["inputs"]["strength_model"] * mult, 4)
    meta = {"seed": seed, "steps": total, "transition_step": low, "samplers": [N_SAMPLER], "refine_steps": 0,
            "unet": env.pick("unet_fast"), "length": frame_count(seconds), "profile": "fast"}
    return wf, meta


# ---------------------------------------------------------------------------------------------- images

def build_image_h3(env=DEFAULT_ENV, *, prompt="", width=1024, height=1024, refs=(), seed=None, fidelity=False,
                   steps=6, i2i=None, prefix=PREFIX + "/img"):
    """MiniMax-H3-Image (official template): MiniMaxH3ImageConditioning + KSampler 6 steps euler/simple CFG 1.
    refs: input file names; the first is <Picture 1>, the picture edited. fidelity: Reference Fidelity LoRA 1.0.
    i2i: {"image": name, "denoise": 0.3-0.9}: latent img2img (VAEEncode of the source at the output size)."""
    seed = new_seed(seed)
    g = {"iu": {"class_type": "UNETLoader", "inputs": {"unet_name": env.pick("h3image_unet"), "weight_dtype": "default"}},
         "il": {"class_type": "CLIPLoader", "inputs": {"clip_name": env.pick("h3_text_encoder"), "type": "minimax",
                                                       "device": "default"}},
         "iv": {"class_type": "VAELoader", "inputs": {"vae_name": env.pick("h3image_vae")}}}
    model = ["iu", 0]
    if fidelity:
        g["ilo"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": model, "lora_name": env.pick("fidelity_lora"),
                                                                    "strength_model": 1.0}}
        model = ["ilo", 0]
    enc = {"clip": ["il", 0], "vae": ["iv", 0], "prompt": prompt, "width": int(width), "height": int(height)}
    for i, name in enumerate(refs, 1):  # template wiring: images.image_1 = the edited picture, then references
        g[f"ir{i}"] = {"class_type": "LoadImage", "inputs": {"image": name}}
        enc[f"images.image_{i}"] = [f"ir{i}", 0]
    g[IMAGE_ENC] = {"class_type": "MiniMaxH3ImageConditioning", "inputs": enc}
    g["ineg"] = {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": [IMAGE_ENC, 0]}}
    latent, denoise = [IMAGE_ENC, 1], 1.0
    if i2i:
        # UNVERIFIED: that VAEEncode of the H3-Image VAE yields the same latent layout the conditioning node emits.
        g["i2l"] = {"class_type": "LoadImage", "inputs": {"image": i2i["image"]}}
        g["i2s"] = {"class_type": "ImageScale", "inputs": {"image": ["i2l", 0], "upscale_method": "lanczos",
                                                            "width": int(width), "height": int(height), "crop": "center"}}
        g["i2e"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["i2s", 0], "vae": ["iv", 0]}}
        latent, denoise = ["i2e", 0], max(0.05, min(1.0, float(i2i.get("denoise", 0.6))))
    g[IMAGE_SAMPLER] = {"class_type": "KSampler", "inputs": {
        "model": model, "positive": [IMAGE_ENC, 0], "negative": ["ineg", 0], "latent_image": latent, "seed": seed,
        "steps": int(steps), "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple", "denoise": denoise}}
    g["idec"] = {"class_type": "VAEDecode", "inputs": {"samples": [IMAGE_SAMPLER, 0], "vae": ["iv", 0]}}
    g[IMAGE_SAVE] = {"class_type": "SaveImage", "inputs": {"images": ["idec", 0], "filename_prefix": prefix}}
    return g, {"seed": seed, "steps": int(steps), "samplers": [IMAGE_SAMPLER], "engine": "h3image"}


def build_image_ph3(env=DEFAULT_ENV, *, prompt="", width=2048, height=2048, refs=(), seed=None, prefix=PREFIX + "/img"):
    """P-H3-Image: fused P-Image-OSS unet (or LoRA on an installed H3 unet), SigmaShift 1/1, ManualSigmas 8 steps,
    er_sde, BasicGuider. refs: <Picture 1> is the edited picture, up to 9 (we allow 8 like Toybox)."""
    seed = new_seed(seed)
    if env.has_model("ph3_unet") or not env.has_model("ph3_lora"):
        g = {"iu": {"class_type": "UNETLoader", "inputs": {"unet_name": env.pick("ph3_unet"), "weight_dtype": "default"}}}
        model = ["iu", 0]
    else:  # LoRA-on-H3 like the official template (fl2va base) or Toybox (merge)
        base = next((env.pick(r) for r in ("unet_fl2va", "unet_ref2va", "unet_fast") if env.has_model(r)),
                    env.pick("unet_fl2va"))
        g = {"iu": {"class_type": "UNETLoader", "inputs": {"unet_name": base, "weight_dtype": "default"}},
             "ilo": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["iu", 0], "lora_name": env.pick("ph3_lora"),
                                                                     "strength_model": 1.0}}}
        model = ["ilo", 0]
    g.update({
        "ish": {"class_type": "MiniMaxH3SigmaShift", "inputs": {"model": model, "shift_video": 1.0, "shift_audio": 1.0}},
        "il": {"class_type": "CLIPLoader", "inputs": {"clip_name": env.pick("ph3_text_encoder"), "type": "minimax",
                                                      "device": "default"}},
        "iv": {"class_type": "VAELoader", "inputs": {"vae_name": env.pick("ph3_vae")}},
        IMAGE_ENC: {"class_type": "PH3ImageConditioning", "inputs": {"clip": ["il", 0], "vae": ["iv", 0], "prompt": prompt,
                                                                     "width": int(width), "height": int(height)}},
        "ig": {"class_type": "BasicGuider", "inputs": {"model": ["ish", 0], "conditioning": [IMAGE_ENC, 0]}},
        "in": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
        "is": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "er_sde"}},
        "im": {"class_type": "ManualSigmas", "inputs": {"sigmas": PH3_SIGMAS}},
        IMAGE_SAMPLER: {"class_type": "SamplerCustomAdvanced", "inputs": {
            "noise": ["in", 0], "guider": ["ig", 0], "sampler": ["is", 0], "sigmas": ["im", 0],
            "latent_image": [IMAGE_ENC, 1]}},
        "idec": {"class_type": "VAEDecode", "inputs": {"samples": [IMAGE_SAMPLER, 0], "vae": ["iv", 0]}},
        IMAGE_SAVE: {"class_type": "SaveImage", "inputs": {"images": ["idec", 0], "filename_prefix": prefix}}})
    for i, name in enumerate(refs, 1):  # PH3ImageConditioning: images.image_1 .. image_9
        g[f"ir{i}"] = {"class_type": "LoadImage", "inputs": {"image": name}}
        g[IMAGE_ENC]["inputs"][f"images.image_{i}"] = [f"ir{i}", 0]
    return g, {"seed": seed, "steps": 8, "samplers": [IMAGE_SAMPLER], "engine": "ph3"}


def build_image(env=DEFAULT_ENV, engine="h3image", **kw):
    if engine == "ph3":
        kw.pop("fidelity", None)
        kw.pop("i2i", None)
        kw.pop("steps", None)
        return build_image_ph3(env, **kw)
    return build_image_h3(env, **kw)


FASHN_CATEGORY = {"top": "tops", "outerwear": "tops", "bottom": "bottoms", "dress": "one-pieces"}


def build_fashn(env=DEFAULT_ENV, *, person, garments, seed=None, steps=30, prefix=PREFIX + "/tryon"):
    """FASHN VTON v1.5. garments: [{"image": name, "slot": top|bottom|dress|outerwear, "worn": bool}], applied in
    order (each result is the person of the next)."""
    seed = new_seed(seed) % (2**32)
    g = {"fl": {"class_type": "FashnVtonLoader", "inputs": {"model": "fashn-ai/fashn-vton-1.5"}},
         "fp": {"class_type": "LoadImage", "inputs": {"image": person}}}
    current = ["fp", 0]
    for i, item in enumerate(garments):
        g[f"fg{i}"] = {"class_type": "LoadImage", "inputs": {"image": item["image"]}}
        g[f"fv{i}"] = {"class_type": "FashnVtonInference", "inputs": {
            "pipeline": ["fl", 0], "person_image": current, "garment_image": [f"fg{i}", 0],
            "garment_photo_type": "model" if item.get("worn") else "flat-lay",
            "category": FASHN_CATEGORY.get(item.get("slot"), "tops"), "skip_cfg_last_n_steps": 1,
            "segmentation_free": True, "steps": int(steps), "cfg": 1.5, "seed": seed, "keep_model_loaded": True,
            "pose_source": "auto", "parser_backend": "fashn_human_parser"}}
        current = [f"fv{i}", 0]
    g[IMAGE_SAVE] = {"class_type": "SaveImage", "inputs": {"images": current, "filename_prefix": prefix}}
    return g, {"seed": seed, "steps": int(steps) * max(1, len(garments)), "samplers": [f"fv{i}" for i in range(len(garments))],
               "engine": "fashn"}


def build_audio_refine(env=DEFAULT_ENV, *, audio, prefix=PREFIX + "/audio"):
    """Stand-alone 'Ses iyileştirme' for an audio file: FlashSR -> DeepFilterNet -> FLAC."""
    g = {"la": {"class_type": "LoadAudio", "inputs": {"audio": audio}}}
    out = audio_post_nodes(env, g, ["la", 0])
    g[AUDIO_SAVE] = save_audio_node(env, out, prefix)
    return g, {"samplers": [], "steps": 0}


# ---------------------------------------------------------------------------------------------- rewriter

VISION = "<|vision_start|><|image_pad|><|vision_end|>"
# A required node is also satisfied by its newer / older twin (the builders pick whichever exists).
NODE_ALTERNATIVES = {"SaveAudio": ["SaveAudioAdvanced"], "SaveAudioAdvanced": ["SaveAudio"],
                     "TextGenerate": ["TextGenerateV2"], "TextGenerateV2": ["TextGenerate"]}


def build_textgen(env=DEFAULT_ENV, *, system, parts_text, image_names=(), rw=None, seed=None, model=None):
    """The local 9B rewriter in ComfyUI. parts_text: the user text with VISION placeholders where images go.
    TextGenerate (deprecated but present) takes a raw Qwen chat string, like Toybox; when only TextGenerateV2
    exists we pass system/user separately and let it apply the chat template (UNVERIFIED on a live install)."""
    rw = rw or {}
    seed = random.randint(0, 2**31 - 1) if seed is None else int(seed)
    g = {"tgc": {"class_type": "CLIPLoader", "inputs": {"clip_name": model or env.pick("rewriter"),
                                                        "type": "stable_diffusion", "device": "default"}}}
    sampling = {"sampling_mode": "on", "sampling_mode.temperature": float(rw.get("temperature", 0.7)),
                "sampling_mode.top_k": int(rw.get("top_k", 20)), "sampling_mode.top_p": float(rw.get("top_p", 0.8)),
                "sampling_mode.min_p": 0.0, "sampling_mode.repetition_penalty": 1.0, "sampling_mode.seed": seed,
                "sampling_mode.presence_penalty": 0.0}
    thinking = bool(rw.get("thinking", False))
    for n, name in enumerate(image_names):
        g[f"tgi{n}"] = {"class_type": "LoadImage", "inputs": {"image": name}}
    if env.has("TextGenerate") or not env.has("TextGenerateV2"):
        raw = (f"<|im_start|>system\n{system}<|im_end|>\n<|im_start|>user\n{parts_text.strip()}<|im_end|>\n"
               "<|im_start|>assistant\n") + ("<think>\n" if thinking else "<think>\n\n</think>\n\n")
        batch = None
        for n in range(len(image_names)):
            if batch is None:
                batch = [f"tgi{n}", 0]
            else:
                g[f"tgb{n}"] = {"class_type": "ImageBatch", "inputs": {"image1": batch, "image2": [f"tgi{n}", 0]}}
                batch = [f"tgb{n}", 0]
        gen = {"clip": ["tgc", 0], "prompt": raw, "max_length": int(rw.get("max_length", 8192)), **sampling,
               "thinking": thinking, "use_default_template": True, "mtp": str(rw.get("mtp", "auto"))}
        if batch:
            gen["image"] = batch
        g["tg"] = {"class_type": "TextGenerate", "inputs": gen}
    else:
        gen = {"clip": ["tgc", 0], "prompt": parts_text.replace(VISION, "").strip(), "system_prompt": system,
               "max_length": int(rw.get("max_length", 8192)), **sampling, "thinking": thinking,
               "use_default_template": True, "mtp": str(rw.get("mtp", "auto"))}
        for n in range(len(image_names)):
            gen[f"images.image{n + 1}"] = [f"tgi{n}", 0]
        g["tg"] = {"class_type": "TextGenerateV2", "inputs": gen}
    g[TEXTGEN_OUT] = {"class_type": "PreviewAny", "inputs": {"source": ["tg", 0]}}
    return g, {"samplers": ["tg"], "steps": 0}


# ---------------------------------------------------------------------------------------------- features (doctor)

# Each feature: model roles it needs (all non-optional must be installed) and a sample graph whose node classes
# must all exist. Turkish hints are shown by the UI when a feature is missing.
FEATURES = {
    "video_quality": {"roles": ["unet_ref2va", "pika_ref2va", "h3_text_encoder", "video_vae", "audio_vae"],
                      "hint": "Colab ② hücresinde VIDEO_KALITE işaretle"},
    "video_max": {"roles": ["unet_ref2va", "h3_text_encoder", "video_vae", "audio_vae"],
                  "hint": "Colab ② hücresinde VIDEO_KALITE işaretle"},
    "video_fast": {"roles": ["unet_fast", "fast_text_encoder", "video_vae", "audio_vae", "fast_pika", "fast_turbo",
                             "fast_style", "fast_combat", "fast_repair", "fast_speed", "semantic_bridge",
                             "latent_upscaler"],
                   "hint": "Colab ② hücresinde VIDEO_HIZLI ve ① hücresinde anlam köprüsü eklentisini işaretle"},
    "video_extend": {"roles": [], "hint": "Colab ① hücresi H3 Motion Context eklentisini kurar; ffmpeg gerekli"},
    "h3image": {"roles": ["h3image_unet", "h3image_vae", "h3_text_encoder"],
                "hint": "Colab ② hücresinde H3_IMAGE işaretle"},
    "h3image_fidelity": {"roles": ["fidelity_lora"], "hint": "Colab ② hücresinde H3_IMAGE işaretle (Reference Fidelity LoRA)"},
    "ph3": {"roles": ["ph3_text_encoder", "ph3_vae"], "any_of": [["ph3_unet"], ["ph3_lora"]],
            "hint": "Colab ② hücresinde P_H3 işaretle"},
    "fashn": {"roles": [], "hint": "Colab ① hücresinde FASHN_VTON işaretle"},
    "audio_post": {"roles": [], "hint": "Colab ① hücresinde SES_IYILESTIRME işaretle"},
    "audio_refine": {"roles": [], "hint": "Colab ① hücresini yeniden çalıştır (H3 AudioRefine eklentisi her zaman kurulur)"},
    "rewriter_local": {"roles": ["rewriter"], "hint": "Colab ② hücresinde YEREL_PROMPT_IYILESTIRICI işaretle"},
}


def feature_graphs():
    """Sample graphs per feature (all optional nodes on) for the doctor and the validity tests."""
    refs = {"images": ["a.png", "b.png"], "videos": [{"name": "v.mp4", "audio": True}], "audios": ["a.wav"]}
    ext = {"video": "tail.mp4", "audio": "tail.flac"}
    plain = Env(nodes=set())  # "no optional nodes": the minimum a feature needs
    out = {
        "video_quality": [build_video(plain, profile="quality", task="Ref2VA", refs=refs)[0],
                          build_video(plain, profile="quality", task="FL2VA", frames=["f.png", "l.png"])[0]],
        "video_max": [build_video(plain, profile="max", task="Ref2VA", refs=refs)[0]],
        "video_fast": [build_video(plain, profile="fast", task="Ref2VA", refs=refs, intensity="mid")[0]],
        "h3image": [build_image_h3(plain, refs=["a.png"])[0]],
        "h3image_fidelity": [build_image_h3(plain, refs=["a.png"], fidelity=True)[0]],
        "ph3": [build_image_ph3(plain, refs=["a.png"])[0]],
        "fashn": [build_fashn(plain, person="p.png", garments=[{"image": "g.png", "slot": "top"}])[0]],
        "rewriter_local": [build_textgen(Env(nodes={"TextGenerate"}), system="s", parts_text="u")[0]],
    }
    full = Env(nodes={"EgregoraAudioUpscaler", "Egregora_DeepFilterNet_Denoise", "H3AudioRefineSampler"})
    ext_graph = build_video(plain, profile="quality", task="Ref2VA", refs=refs, extend=ext)[0]
    out["video_extend"] = [{k: v for k, v in ext_graph.items() if k in ("ev", "ec", "ea", "mc", "mt")}]
    g = build_audio_refine(full, audio="a.flac")[0]
    out["audio_post"] = [{k: v for k, v in g.items() if k.startswith("ap_")}]
    # audio_refine: the H3AudioRefineSampler pass is no longer used (see build_video); nothing to check
    out["audio_refine"] = []
    return out


def node_classes(graph):
    return sorted({n["class_type"] for n in graph.values()})


def all_builders_sample():
    """Every distinct graph shape we emit, for tests and scripts (name -> graph)."""
    full = Env(nodes=None)
    refs = {"images": ["a.png", "b.png"], "videos": [{"name": "v.mp4", "audio": True}], "audios": ["a.wav"]}
    ext = {"video": "tail.mp4", "audio": "tail.flac"}
    out = {}
    for profile in ("quality", "max", "fast"):
        for task, kw in (("T2VA", {}), ("I2VA", {"frames": ["f.png"]}), ("FL2VA", {"frames": ["f.png", "l.png"]}),
                         ("L2VA", {"frames": [None, "l.png"]}), ("Ref2VA", {"refs": refs})):
            out[f"{profile}_{task}"] = build_video(full, profile=profile, task=task, **kw)[0]
        out[f"{profile}_extend_high_post"] = build_video(full, profile=profile, task="Ref2VA", refs=refs, extend=ext,
                                                         audio_quality="high", audio_post=True, intensity="high")[0]
    out["h3image_t2i"] = build_image_h3(full)[0]
    out["h3image_edit_fidelity"] = build_image_h3(full, refs=["a.png", "b.png"], fidelity=True)[0]
    out["h3image_i2i"] = build_image_h3(full, refs=["a.png"], i2i={"image": "a.png", "denoise": 0.5})[0]
    out["ph3_t2i"] = build_image_ph3(full)[0]
    out["ph3_edit"] = build_image_ph3(full, refs=["a.png", "b.png"])[0]
    out["ph3_lora"] = build_image_ph3(Env(installed={"loras": {"p-image-oss_lora_bf16.safetensors"}}), refs=["a.png"])[0]
    out["fashn"] = build_fashn(full, person="p.png", garments=[{"image": "g.png", "slot": "top"},
                                                               {"image": "h.png", "slot": "bottom", "worn": True}])[0]
    out["audio_refine"] = build_audio_refine(full, audio="a.flac")[0]
    out["textgen_v1"] = build_textgen(Env(nodes={"TextGenerate"}), system="s", parts_text="u " + VISION,
                                      image_names=["a.png", "b.png"])[0]
    out["textgen_v2"] = build_textgen(Env(nodes={"TextGenerateV2"}), system="s", parts_text="u " + VISION,
                                      image_names=["a.png"])[0]
    return out


# ---------------------------------------------------------------------------------------------- manifest

def manifest():
    """studio/models_manifest.json for the Colab downloader: one row per file (first candidate of each role)."""
    rows, seen = [], {}
    for role, spec in MODELS.items():
        c = spec["candidates"][0]
        key = (spec["folder"], c["file"])
        if key in seen:  # same file in two roles: merge groups
            seen[key]["groups"] = sorted(set(seen[key]["groups"]) | set(spec["groups"]))
            seen[key]["roles"].append(role)
            continue
        if not spec["groups"]:
            continue
        # files inside a subfolder of the models folder (semantic_bridge/t8_compat/...) keep that subfolder
        sub = c["file"].rsplit("/", 1)[0] if "/" in c["file"] else ""
        row = {"repo": c["repo"], "file": c["path"], "path": c["path"],
               "folder": spec["folder"] + ("/" + sub if sub else ""),
               "groups": list(spec["groups"]), "size_gb": c["size_gb"], "optional": bool(spec.get("optional")),
               "roles": [role]}
        if c.get("repo_type"):
            row["repo_type"] = c["repo_type"]
        if spec.get("auto_download"):
            row["auto_download"] = True
        seen[key] = row
        rows.append(row)
    features = {}
    for name, spec in FEATURES.items():
        feats = []
        for role in spec["roles"] + [r for alt in spec.get("any_of", []) for r in alt]:
            c = MODELS[role]["candidates"][0]
            feats.append({"repo": c["repo"], "path": c["path"], "folder": MODELS[role]["folder"],
                          "size_gb": c["size_gb"], "optional": bool(MODELS[role].get("optional"))})
        features[name] = feats
    return {"version": 1, "models": rows, "features": features, "custom_nodes": copy.deepcopy(CUSTOM_NODES)}


if __name__ == "__main__":
    out = ROOT / "models_manifest.json"
    out.write_text(json.dumps(manifest(), ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote", out)
