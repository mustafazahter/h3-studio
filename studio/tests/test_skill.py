"""The Claude Code skill in skills/h3-studio: its uploader script against the real gateway (studio + fake ComfyUI),
and the tool names and option values SKILL.md promises against the gateway's schemas."""
import io
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

import fake_comfy
from test_mcp import Gw, gw  # noqa: F401  (fixture)

SKILL = Path(__file__).resolve().parents[2] / "skills" / "h3-studio"
UPLOAD = SKILL / "scripts" / "h3_upload.py"


def run_upload(files, env_extra, home=None, cwd=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("H3_MCP_")}
    env.update(env_extra)
    if home:
        env["HOME"] = str(home)
    return subprocess.run([sys.executable, str(UPLOAD), *map(str, files)], capture_output=True, text=True,
                          env=env, cwd=cwd or SKILL, timeout=120)


def picture(path, size):
    Image.new("RGB", size, (120, 140, 160)).save(path, quality=90)
    return path


def test_upload_with_env_prints_asset_id(gw, tmp_path):
    f = tmp_path / "kisi.png"
    f.write_bytes(fake_comfy.png_bytes())
    r = run_upload([f], {"H3_MCP_URL": gw.url + "/mcp", "H3_MCP_TOKEN": gw.token})
    assert r.returncode == 0, r.stderr
    asset_id, kind, name = r.stdout.strip().split("\t")
    assert kind.startswith("image") and name == "kisi.png"
    listed = gw.call("list_assets", {"search": "kisi"})
    assert asset_id in [a["id"] for a in listed["assets"]]
    assert gw.token not in r.stdout + r.stderr


def test_upload_shrinks_large_pictures(gw, tmp_path):
    f = picture(tmp_path / "buyuk.jpg", (4200, 2100))
    r = run_upload([f], {"H3_MCP_URL": gw.url + "/mcp", "H3_MCP_TOKEN": gw.token})
    assert r.returncode == 0, r.stderr
    assert "3000x1500" in r.stdout


def test_upload_reads_claude_code_config(gw, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    entry = {"type": "http", "url": gw.url + "/mcp", "headers": {"Authorization": f"Bearer {gw.token}"}}
    (home / ".claude.json").write_text(json.dumps({"mcpServers": {"h3-studio": entry}}))
    f = tmp_path / "urun.png"
    f.write_bytes(fake_comfy.png_bytes())
    r = run_upload([f], {}, home=home, cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip().endswith("urun.png")


def test_upload_errors_are_clear(gw, tmp_path):
    f = tmp_path / "a.png"
    f.write_bytes(fake_comfy.png_bytes())
    r = run_upload([f], {"H3_MCP_URL": gw.url + "/mcp", "H3_MCP_TOKEN": "wrong-token"})
    assert r.returncode != 0 and "401" in r.stderr
    home = tmp_path / "empty-home"
    home.mkdir()
    r = run_upload([f], {}, home=home, cwd=tmp_path)
    assert r.returncode != 0 and "③-c" in r.stderr
    r = run_upload([tmp_path / "missing.png"], {"H3_MCP_URL": gw.url + "/mcp", "H3_MCP_TOKEN": gw.token})
    assert r.returncode == 1 and "not a file" in r.stderr



def test_upload_rejects_unknown_types_before_sending(gw, tmp_path):
    f = tmp_path / "anim.gif"
    f.write_bytes(b"GIF89a")
    r = run_upload([f], {"H3_MCP_URL": gw.url + "/mcp", "H3_MCP_TOKEN": gw.token})
    assert r.returncode == 1 and ".gif is not accepted" in r.stderr


@pytest.mark.skipif(not shutil.which("sips"), reason="macOS sips makes the HEIC test file")
def test_upload_converts_heic(gw, tmp_path):
    src = picture(tmp_path / "src.jpg", (640, 480))
    heic = tmp_path / "IMG_0001.HEIC"
    subprocess.run(["sips", "-s", "format", "heic", str(src), "--out", str(heic)], capture_output=True)
    if not heic.is_file():
        pytest.skip("this sips cannot write HEIC")
    r = run_upload([heic], {"H3_MCP_URL": gw.url + "/mcp", "H3_MCP_TOKEN": gw.token})
    assert r.returncode == 0, r.stderr
    assert "640x480" in r.stdout and r.stdout.strip().endswith("IMG_0001.HEIC")


def test_skill_matches_gateway_tools():
    import mcp_gateway
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    table = text.split("| Need | Tool |")[1].split("\n\n")[0]
    named = set(re.findall(r"`([a-z_]+)`", table))
    assert named == set(mcp_gateway.TOOLS), named ^ set(mcp_gateway.TOOLS)
    head = text.split("---")[1]
    assert re.search(r"^name: h3-studio$", head, re.M) and "description:" in head
    props = {n: t["inputSchema"]["properties"] for n, t in mcp_gateway.TOOLS.items()}
    tryon = props["tryon"]
    assert set(re.findall(r"\b(runway|turn|pose|fabric|free)\b", text)) <= set(tryon["motion"]["enum"])
    assert {"static", "push", "orbit"} == set(tryon["camera"]["enum"])
    assert {"quality", "max", "fast"} == set(props["generate_video"]["profile"]["enum"])
    music = props["film_plan"]["options"]["properties"]["music"]["enum"]
    assert {"whole_film", "per_scene"} <= set(music)
    for name, params in {"generate_video": ["references", "first_frame", "last_frame", "extend_video", "seconds",
                                            "resolution", "aspect", "profile", "audio_quality", "use_rewriter"],
                         "generate_image": ["references", "size", "engine", "image_to_image_strength"],
                         "tryon": ["items", "keep", "extract_worn", "output", "size", "note", "fit"],
                         "film_plan": ["idea", "seconds", "references", "options", "template", "style_prefix"],
                         "run_workflow": ["name", "graph", "prompt", "seed", "images", "videos", "audios", "inputs"],
                         "job_status": ["wait_seconds"], "film_approve": ["shot"]}.items():
        assert set(params) <= set(props[name]), (name, set(params) - set(props[name]))
