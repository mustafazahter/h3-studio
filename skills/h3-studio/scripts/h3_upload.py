#!/usr/bin/env python3
"""Upload local files to the H3 Studio library through its MCP gateway and print their asset ids.

Usage: h3_upload.py FILE [FILE ...]

The gateway address and token come from, in order:
  1. H3_MCP_URL and H3_MCP_TOKEN environment variables,
  2. the "h3-studio" entry Claude Code stores for `claude mcp add` (~/.claude.json, user or local scope,
     or ./.mcp.json for project scope).
The token is sent only to that address and never printed.

Pictures longer than 3000 px are shrunk and iPhone HEIC/HEIF photos are converted to JPEG first (Pillow or macOS
`sips`). Limit: 32 MB per file.
Standard library only.
"""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

NAME = "h3-studio"
MAX_BYTES = 32 * 1024 * 1024
MAX_SIDE = 3000
PICTURE = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}  # the studio's IMAGE_EXT / VIDEO_EXT / AUDIO_EXT
VIDEO = {".mp4", ".mov", ".webm", ".mkv", ".avi"}
AUDIO = {".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac"}
ACCEPTED = PICTURE | VIDEO | AUDIO
HEIC = {".heic", ".heif"}  # iPhone photos: converted to JPEG first


def find_server():
    url, token = os.environ.get("H3_MCP_URL"), os.environ.get("H3_MCP_TOKEN")
    if url and token:
        return url, "Bearer " + token.removeprefix("Bearer ").strip()
    entries = []
    cfg = Path.home() / ".claude.json"
    if cfg.is_file():
        data = json.loads(cfg.read_text(encoding="utf-8"))
        projects = data.get("projects") or {}
        here = str(Path.cwd().resolve())
        # local scope for this folder (or a parent), then user scope
        for path in sorted(projects, key=len, reverse=True):
            if here == path or here.startswith(path.rstrip("/") + "/"):
                entries.append((projects[path].get("mcpServers") or {}).get(NAME))
        entries.append((data.get("mcpServers") or {}).get(NAME))
    project_file = Path.cwd() / ".mcp.json"
    if project_file.is_file():
        entries.append((json.loads(project_file.read_text(encoding="utf-8")).get("mcpServers") or {}).get(NAME))
    for e in entries:
        if not e or not e.get("url"):
            continue
        auth = next((v for k, v in (e.get("headers") or {}).items() if k.lower() == "authorization"), None)
        if auth:
            return e["url"], auth
    sys.exit("h3-studio MCP server not found. Run Colab cell ③-c and the `claude mcp add` command it prints, "
             "or set H3_MCP_URL and H3_MCP_TOKEN.")


def rpc(url, auth, method, params, rid):
    body = json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
        "Authorization": auth, "MCP-Protocol-Version": "2025-06-18", "User-Agent": "h3-upload/1"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            text = r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        hint = {401: "token rejected (it changed? re-add the server)", 404: "wrong address"}.get(e.code, "")
        sys.exit(f"HTTP {e.code} from the gateway {hint}".rstrip())
    except urllib.error.URLError as e:
        sys.exit(f"Cannot reach the gateway ({e.reason}). The Colab runtime may have stopped: run ③-c again.")
    if text.lstrip().startswith("event:") or text.lstrip().startswith("data:"):  # SSE framing
        text = "\n".join(l[5:].strip() for l in text.splitlines() if l.startswith("data:"))
    msg = json.loads(text)
    if "error" in msg:
        sys.exit(f"{method}: {msg['error'].get('message')}")
    return msg["result"]


def _tmp(name):
    return Path(tempfile.mkdtemp(prefix="h3up-")) / name


def prepare(path):
    """The file to send: HEIC/HEIF converted to JPEG, pictures over MAX_SIDE shrunk (temporary copies), else the
    original. Returns (path, error)."""
    ext = path.suffix.lower()
    if ext in HEIC:
        out = _tmp(path.stem + ".jpg")
        try:
            from PIL import Image, ImageOps
            from pillow_heif import register_heif_opener  # optional
            register_heif_opener()
            with Image.open(path) as im:
                ImageOps.exif_transpose(im).convert("RGB").save(out, quality=92)
        except ImportError:
            if not shutil.which("sips"):
                return None, "HEIC needs macOS sips or pillow-heif; convert it to JPEG first"
            subprocess.run(["sips", "-s", "format", "jpeg", str(path), "--out", str(out)], capture_output=True)
        if not out.is_file():
            return None, "could not convert HEIC to JPEG"
        path, ext = out, ".jpg"
    if ext not in ACCEPTED:
        return None, f"{ext or 'no extension'} is not accepted (pictures {', '.join(sorted(PICTURE))}; " \
                     f"videos {', '.join(sorted(VIDEO))}; audio {', '.join(sorted(AUDIO))})"
    if ext not in PICTURE:
        return path, None
    try:
        from PIL import Image, ImageOps
        with Image.open(path) as im:
            if max(im.size) <= MAX_SIDE:
                return path, None
            out = _tmp(path.name)
            im = ImageOps.exif_transpose(im)
            im.thumbnail((MAX_SIDE, MAX_SIDE))
            im.save(out, quality=92) if ext in {".jpg", ".jpeg", ".webp"} else im.save(out)
            return out, None
    except ImportError:
        pass
    if shutil.which("sips"):
        info = subprocess.run(["sips", "-g", "pixelWidth", "-g", "pixelHeight", str(path)],
                              capture_output=True, text=True).stdout
        sizes = [int(l.split(":")[1]) for l in info.splitlines() if "pixel" in l]
        if sizes and max(sizes) > MAX_SIDE:
            out = _tmp(path.name)
            subprocess.run(["sips", "-Z", str(MAX_SIDE), str(path), "--out", str(out)], capture_output=True)
            if out.is_file():
                return out, None
    return path, None


def main(files):
    if not files:
        sys.exit(__doc__.strip().splitlines()[2])
    url, auth = find_server()
    rpc(url, auth, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                  "clientInfo": {"name": "h3-upload", "version": "1"}}, 1)
    failed = 0
    for i, name in enumerate(files, 2):
        path = Path(name).expanduser()
        if not path.is_file():
            print(f"{name}: not a file", file=sys.stderr)
            failed += 1
            continue
        send, err = prepare(path)
        if err:
            print(f"{name}: {err}", file=sys.stderr)
            failed += 1
            continue
        size = send.stat().st_size
        if size > MAX_BYTES:
            print(f"{name}: {size / 2**20:.1f} MB is over the 32 MB limit; give a public https URL to upload_asset",
                  file=sys.stderr)
            failed += 1
            continue
        res = rpc(url, auth, "tools/call", {"name": "upload_asset", "arguments": {
            "data_base64": base64.b64encode(send.read_bytes()).decode("ascii"), "filename": send.name}}, i)
        text = "".join(c.get("text", "") for c in res.get("content", []) if c.get("type") == "text")
        if res.get("isError"):
            print(f"{name}: {text}", file=sys.stderr)
            failed += 1
            continue
        a = json.loads(text)["asset"]
        dims = f" {a['width']}x{a['height']}" if a.get("width") else ""
        print(f"{a['id']}\t{a.get('kind', '')}{dims}\t{path.name}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
