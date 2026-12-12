# Setup (Google Colab)

Language: English · [Türkçe](tr/SETUP.md)

## Requirements

- A Google account with Colab and enough Drive space (models are on the Colab disk by default; Drive holds nodes,
  workflows and your outputs, a few GB; the optional model backup needs 60+ GB).
- A Colab runtime with an **L4 GPU** (A100 works, T4 does not: it cannot run the int8 models). Driver 580+.
- Recommended: a Hugging Face account (no GitHub account needed; the repository is public).

## 1. Create the Hugging Face token (recommended)

Hugging Face, **Settings → Access Tokens → Create new token → Read**. Without it downloads are anonymous and can be
rate-limited at busy hours. If a model page asks you to accept a license, accept it with the same account.

## 2. Add it as a Colab secret

In Colab, left sidebar, key icon (**Secrets**): name `HF_TOKEN`, value the token, **Notebook access on**.

`GH_TOKEN` is optional and only needed for a fork or private mirror of this repository (fine-grained token, Contents:
Read-only). The notebook never prints tokens and never stores them in files.

## 3. Open the notebook

**Option A: the badge.** Click "Open in Colab" in the README.

**Option B: bootstrap one-liner.** In any Colab notebook, run:

```python
import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/mustafazahter/h3-studio/main/colab/bootstrap.py').read().decode())
```

It saves `MyDrive/Colab Notebooks/H3 Studio.ipynb` and prints a link (found through the Drive API; if that fails it tells
you to open the file from Drive). Re-run it any time to refresh the notebook from `main`.

Set **Runtime → Change runtime type → L4 GPU**.

## 4. Run the cells

| Cell | Notes |
|---|---|
| ⓪ Altyapı | GPU/driver check, Drive mount, ComfyUI, clones the studio code. Field `STUDIO_DALI` picks a branch. |
| ① Eklentiler | H3 Studio's node packs are cloned to the local disk on every start (git inside Drive hangs). Your own packs in `MyDrive/ComfyUI/custom_nodes` are linked in. Untick what you do not need. |
| ② Modeller | Tick profiles. A disk check runs first, then 3 parallel downloads, then a table with sizes and minutes. `MODELLERI_DRIVE_YEDEKLE` (off by default) copies to/from `MyDrive/H3_models`. The list comes from `studio/models_manifest.json`. |
| ③ Başlat | Starts ComfyUI and the studio, installs ComfyUI workflows, prints a feature report, shows two links. `CIKTILARI_DRIVE_KAYDET` (on) keeps outputs in `MyDrive/H3Studio`; `API_ANAHTARLARINI_DRIVE_KAYDET` (off) also stores API keys there. |
| ③-b | Cloudflare tunnel when the browser's Google account differs from Colab's. No password, treat the URL as secret. |
| ③-c | Optional **MCP** gateway + its own tunnel, so Claude Code / Claude Desktop can drive this session. Token-protected; prints the `claude mcp add` command. See [MCP.md](MCP.md). |
| 🔍 Tanılama | GPU, memory, log tails, missing models and nodes. |

After a disconnect: run ⓪, ①, ③ again (② is only needed on a fresh machine because models live on the runtime disk,
unless you enabled the Drive backup).

## Troubleshooting

- **git error**: check the internet connection and the branch name in the `STUDIO_DALI` field of cell ⓪.
- **Workflow list 404 in ComfyUI**: the Colab proxy decodes `%2F`; cell ⓪ installs a small fix node, restart ③.
- **Feature greyed out in the studio**: the doctor report lists the missing node pack or model; tick it in ①/② and re-run.
- **Out of disk**: untick groups in ② or recreate the runtime. Fast profile + H3-Image + rewriter together need ~110 GB.
