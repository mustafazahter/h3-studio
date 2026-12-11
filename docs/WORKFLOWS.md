# ComfyUI workflows

Language: English · [Türkçe](tr/WORKFLOWS.md)

H3 Studio drives ComfyUI with graphs defined in `studio/graphs.py`. The same graphs are exported to
`workflows/api/*.json` (API format, source of truth, built by `scripts/build_workflows.py`). Cell **③ Başlat** converts
them to ComfyUI UI format with `scripts/api_to_ui.py` (it needs the running server's `/object_info`) and installs them in
the ComfyUI menu: **Workflows → H3 Studio**. A short Turkish usage note is attached to each workflow when a
`<name>.note.md` sidecar exists.

Files you edited are never overwritten: the installer stores a hash of what it wrote and only replaces a file that still
matches. To reset one, delete it in the menu and re-run ③. Hand-made UI workflows in `workflows/ui/` take precedence.

The exact file names are whatever is in `workflows/api/`; the groups below describe what to expect.

| Group | Use it when |
|---|---|
| Video, Kalite (Ref2VA + Pika Flex) | default video with clean audio; references, first/last frame or text only |
| Video, Maksimum (20 steps) | you want the best possible audio and can wait |
| Video, Hızlı (Toybox merge) | quick drafts; audio is weaker |
| Video extension | continue an existing clip (H3 Motion Context, audio context 18) |
| Image, H3-Image (text / edit) | best image quality, multi-reference editing (up to 16 refs) |
| Image, P-H3 (fast) | quick images and edits (up to 8 images) |
| Try-on, H3-Image + Fidelity LoRA | person + items to one image; the main method |
| Try-on, FASHN VTON | tops, bottoms and dresses only, no prompt needed |
| Try-off (isolate worn item) | turn a worn garment into a product shot first |
| Audio post | super-resolution + denoise of a finished video's audio (needs the audio node pack) |

## Using them in ComfyUI

- Open **Workflows (w)** and pick the file under *H3 Studio*. Missing models or nodes show up red; fix them with
  cells ① and ②, or read the doctor report printed by ③.
- Upload inputs with the nodes' upload buttons (they go to `MyDrive/ComfyUI/input`).
- Outputs are written to the same output folder as the studio (`MyDrive/H3Studio/output` when Drive saving is on).
- The studio and ComfyUI share one GPU: do not run both at the same time on large jobs.

## Regenerating

```
python3 scripts/build_workflows.py            # studio/graphs.py -> workflows/api/
python3 scripts/api_to_ui.py --object-info http://127.0.0.1:8188/object_info --in workflows/api --out some/dir
```

`api_to_ui.py` reports node types missing from `/object_info` (exit code 2) and warns about combo values the server does
not offer (usually a model that is not installed).
