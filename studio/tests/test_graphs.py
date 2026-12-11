"""Every graph H3 Studio emits is valid against the node fixture (classes, inputs, links)."""
import json

import pytest

import fake_comfy
import graphs


@pytest.mark.parametrize("name", sorted(graphs.all_builders_sample()))
def test_sample_graph_valid(name):
    g = graphs.all_builders_sample()[name]
    assert fake_comfy.validate(g) == [], name


def test_feature_graphs_valid():
    for name, gs in graphs.feature_graphs().items():
        for g in gs:
            for nid, node in g.items():
                assert node["class_type"] in fake_comfy.NODES, (name, node["class_type"])


def test_minimal_env_uses_deprecated_save_audio():
    g, _ = graphs.build_video(graphs.Env(nodes=set()), profile="quality", task="T2VA")
    assert g[graphs.AUDIO_SAVE]["class_type"] == "SaveAudio"
    g, _ = graphs.build_video(graphs.Env(nodes={"SaveAudioAdvanced"}), profile="quality", task="T2VA")
    assert g[graphs.AUDIO_SAVE]["class_type"] == "SaveAudioAdvanced"
    assert g[graphs.AUDIO_SAVE]["inputs"]["format"] == "flac"


def test_quality_profile_is_pika_flex_exactly():
    g, meta = graphs.build_video(profile="quality", task="Ref2VA", refs={"images": ["a.png"]}, seconds=10)
    assert g["sig"] == {"class_type": "ManualSigmas", "inputs": {"sigmas": "1.0, 0.972973, 0.923077, 0.8, 0.571429, 0.333333, 0.0"}}
    assert g["ksel"]["inputs"]["sampler_name"] == "lcm"
    assert g["guider"]["class_type"] == "BasicGuider"
    assert g["lora"]["inputs"] == {"model": ["unet", 0], "lora_name": "pika_h3_flex_ref2va_v1_bf16.safetensors",
                                   "strength_model": 1.0}
    assert g["unet"]["inputs"]["unet_name"] == "minimax_h3_ref2va_pruned_int8_convrot.safetensors"
    classes = graphs.node_classes(g)
    for banned in ("SelfLiftH3Sampler", "BlockSparseAttention", "MiniMaxH3SigmaShift"):
        assert banned not in classes
    assert not any("turbo" in str(n["inputs"].get("lora_name", "")) for n in g.values())
    assert meta["steps"] == 6 and meta["length"] == 243  # 10 s -> 17k+5 frames


def test_max_profile_base_sampler():
    g, meta = graphs.build_video(profile="max", task="T2VA")
    assert g["ksel"]["inputs"]["sampler_name"] == "res_multistep"
    assert g["sig"]["inputs"]["steps"] == 20 and g["sig"]["inputs"]["scheduler"] == "simple"
    assert "lora" not in g
    g, meta = graphs.build_video(profile="max", task="T2VA", audio_quality="high")
    assert meta["steps"] == 30


def test_fast_profile_keeps_toybox_sampling():
    g, meta = graphs.build_video(profile="fast", task="Ref2VA", refs={"images": ["a.png"]}, fast=True)
    assert g[graphs.N_SAMPLER]["class_type"] == "SelfLiftH3Sampler"
    assert (meta["steps"], meta["transition_step"]) == (8, 4)
    assert "342" not in g  # action LoRAs bypassed when intensity is off
    g, meta = graphs.build_video(profile="fast", task="Ref2VA", audio_quality="high", fast=False, intensity="mid")
    assert (meta["steps"], meta["transition_step"]) == (18, 9)
    assert "342" in g


def test_lossless_audio_and_single_save_path():
    g, _ = graphs.build_video(graphs.Env(), profile="quality", task="T2VA", audio_post=True)
    save = g[graphs.AUDIO_SAVE]
    assert save["inputs"]["audio"] == ["ap_dn", 0]  # SR -> denoise -> FLAC
    assert g["ap_sr"]["inputs"]["audio"] == ["adec", 0]
    assert g["cv"]["inputs"]["audio"] == ["ap_dn", 0]


def test_extend_uses_lossless_tail_and_context_18():
    g, _ = graphs.build_video(profile="quality", task="Ref2VA", refs={"images": ["a.png"]},
                              extend={"video": "t.mp4", "audio": "t.flac"})
    mc = g["mc"]["inputs"]
    assert mc["audio_context_length"] == 18 and mc["context_length"] == "22" and mc["hold"] == "pinned"
    assert mc["context_audio"] == ["ea", 0] and g["ea"]["inputs"]["audio"] == "t.flac"
    assert g["guider"]["inputs"]["conditioning"] == ["mc", 0]
    assert g["mt"]["inputs"]["trim_frames"] == ["mc", 1]


def test_audio_refine_only_when_installed():
    _, meta = graphs.build_video(graphs.Env(nodes=set()), profile="quality", task="T2VA", audio_quality="high")
    assert meta["refine_steps"] == 0
    g, meta = graphs.build_video(graphs.Env(nodes={"H3AudioRefineSampler"}), profile="quality", task="T2VA",
                                 audio_quality="high")
    assert meta["refine_steps"] == 12
    assert g["adec"]["inputs"]["samples"] == [graphs.AUDIO_REFINE, 0]
    assert g["dec"]["inputs"]["samples"] == [graphs.VIDEO_SAMPLER, 0]
    assert g[graphs.AUDIO_REFINE]["inputs"]["model"] == ["unet", 0]  # base model, not the Pika LoRA


def test_frames_tasks_prefer_fl2va_checkpoint():
    g, _ = graphs.build_video(profile="quality", task="FL2VA", frames=["f.png", "l.png"])
    assert g["unet"]["inputs"]["unet_name"].startswith("minimax_h3_fl2va")
    assert g["lora"]["inputs"]["lora_name"] == "pika_h3_flex_fl2va_v1_bf16.safetensors"
    env = graphs.Env(installed={"diffusion_models": {"minimax_h3_ref2va_pruned_int8_convrot.safetensors"},
                                "loras": {"pika_h3_flex_ref2va_v1_bf16.safetensors"}})
    g, _ = graphs.build_video(env, profile="quality", task="I2VA", frames=["f.png"])
    assert g["unet"]["inputs"]["unet_name"].startswith("minimax_h3_ref2va")
    assert g["cond"]["inputs"]["first_frame"] == ["ks0", 0]


def test_image_graphs():
    g, meta = graphs.build_image_h3(refs=["p.png", "d.png"], fidelity=True)
    assert g["isamp"]["inputs"]["steps"] == 6 and g["isamp"]["inputs"]["cfg"] == 1.0
    assert g["ilo"]["inputs"]["lora_name"] == "H3_Image_Fidelity_E10.safetensors"
    assert g["ienc"]["inputs"]["images.image_1"] == ["ir1", 0]
    g, _ = graphs.build_image_ph3(refs=["p.png"])
    assert g["im"]["inputs"]["sigmas"] == graphs.PH3_SIGMAS
    assert g["ish"]["inputs"]["shift_video"] == 1.0
    assert g["iu"]["inputs"]["unet_name"] == "p-image-oss_w4a8.safetensors"


def test_textgen_variants():
    g, _ = graphs.build_textgen(graphs.Env(nodes={"TextGenerate"}), system="SYS", parts_text="hi " + graphs.VISION,
                                image_names=["a.jpg"])
    assert g["tg"]["class_type"] == "TextGenerate" and "SYS" in g["tg"]["inputs"]["prompt"]
    assert g["tg"]["inputs"]["image"] == ["tgi0", 0]
    g, _ = graphs.build_textgen(graphs.Env(nodes={"TextGenerateV2"}), system="SYS", parts_text="hi", image_names=["a.jpg"])
    assert g["tg"]["class_type"] == "TextGenerateV2" and g["tg"]["inputs"]["system_prompt"] == "SYS"


def test_manifest_shape():
    m = graphs.manifest()
    groups = {g for row in m["models"] for g in row["groups"]}
    assert {"quality", "fast", "h3image", "ph3", "rewriter", "audio_post", "fashn"} <= groups
    for row in m["models"]:
        assert row["repo"] and row["file"] and row["folder"] and row["size_gb"] > 0
    assert "ComfyUI-FASHN-VTON" in m["custom_nodes"]
    on_disk = json.loads((graphs.ROOT / "models_manifest.json").read_text(encoding="utf-8"))
    assert on_disk == json.loads(json.dumps(m)), "run python3 studio/graphs.py to refresh models_manifest.json"


def test_frame_count_grid():
    for s in (3, 5, 10, 15):
        n = graphs.frame_count(s)
        assert (n - 5) % 17 == 0 and n >= s * 24
