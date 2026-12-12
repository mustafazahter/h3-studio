"""workflows/api/*.json are generated, valid and have a Turkish note each."""
import json
import subprocess
import sys
from pathlib import Path

import fake_comfy

ROOT = Path(__file__).resolve().parents[2]
NAMES = ["image_t2i_h3image", "image_edit_h3image", "image_i2i_h3image", "image_t2i_ph3", "image_edit_ph3",
         "tryon_image_h3image", "tryon_image_ph3", "tryon_image_fashn", "video_t2v", "video_i2v", "video_first_last",
         "video_ref2va", "video_extend", "tryon_video", "audio_refine"] + [
            f"video_{k}_{p}" for k in ("t2v", "i2v", "first_last", "ref2va") for p in ("max", "fast")]


def test_build_workflows(tmp_path):
    subprocess.run([sys.executable, str(ROOT / "scripts" / "build_workflows.py"), "--out", str(tmp_path)], check=True,
                   capture_output=True)
    for name in NAMES:
        g = json.loads((tmp_path / f"{name}.json").read_text(encoding="utf-8"))
        assert fake_comfy.validate(g) == [], name
        note = (tmp_path / f"{name}.note.md").read_text(encoding="utf-8")
        assert note.startswith("## ") and "MiniMax H3" in note
        committed = ROOT / "workflows" / "api" / f"{name}.json"
        assert committed.is_file(), f"run scripts/build_workflows.py ({name} missing)"
        assert json.loads(committed.read_text(encoding="utf-8")) == g, f"workflows/api/{name}.json is stale"
    inputs = [n["inputs"].get("image") or n["inputs"].get("file") or n["inputs"].get("audio")
              for name in NAMES for n in json.loads((tmp_path / f"{name}.json").read_text()).values()
              if n["class_type"] in ("LoadImage", "LoadVideo", "LoadAudio")]
    assert inputs and all(str(i).startswith("h3s_example_") for i in inputs)
