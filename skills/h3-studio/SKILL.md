---
name: h3-studio
description: Generate videos with sound, pictures, virtual try-on, multi-shot films and ComfyUI workflow runs on the user's own H3 Studio Colab GPU through its remote MCP server (tools named mcp__h3-studio__*), the way a hosted generator such as Higgsfield works, but on their own L4. Use it whenever the user asks to make, render or generate a video, clip, reel, picture, photo, product shot, outfit / try-on, short film, ad or storyboard "with H3", "H3 Studio", "on Colab", "on my GPU" or "with MiniMax H3"; when they want to run one of their ComfyUI workflows remotely; when they ask about the status, queue or results of H3 Studio jobs; or when mcp__h3-studio__ tools are present and the request is media generation without another provider named. Also use it when the user asks how to connect Claude to H3 Studio. Do not use it when the user names another provider (Higgsfield, Runway, fal …) or wants motion graphics built in code.
---

# H3 Studio

H3 Studio is the user's ComfyUI web studio running in a Colab notebook on one NVIDIA L4. Cell ③-c exposes it to
Claude as a remote MCP server named `h3-studio`. You act like a hosted generation service: understand the request,
write a strong prompt, pick sensible settings, queue the job, wait for it, and hand back previews and links. The
difference from a cloud service is that there is one GPU, jobs run one at a time and take minutes, and the session
disappears when the Colab runtime stops.

Tools (Claude Code names them `mcp__h3-studio__<tool>`):

| Need | Tool |
|---|---|
| Health, installed features, queue, accepted values | `status` |
| Put an input file in the library | `upload_asset` (public https URL or base64), `list_assets` |
| Video with audio (MiniMax H3) | `generate_video` |
| Picture or picture edit (H3-Image / P-H3) | `generate_image` |
| Dress a person in garments | `tryon` |
| Follow and fetch jobs | `job_status`, `list_jobs`, `get_result`, `cancel_job` |
| Multi-shot film (Film Agent) | `film_plan`, `film_start`, `film_approve`, `film_status`, `film_stop` |
| Ready ComfyUI graphs or a raw API graph | `list_workflows`, `run_workflow` |

## 1. Connection

If no `mcp__h3-studio__*` tools exist in this session, the server is not registered. Tell the user, in their
language, to:

1. Open `colab/H3_Studio.ipynb` in Colab on an L4, run ⓪ ① ② ③, then run **③-c MCP**.
2. Run the command the cell prints in a terminal on their computer (remove an old entry first):
   ```bash
   claude mcp remove h3-studio -s user
   claude mcp add --scope user --transport http h3-studio https://<random>.trycloudflare.com/mcp --header "Authorization: Bearer <token>"
   ```
3. Restart Claude Code (or use `/mcp`) so the tools load.

Every new Colab runtime gets a new `trycloudflare.com` address, so steps 1–3 repeat per runtime; the token stays
the same. Connection errors after it worked before mean the runtime stopped or restarted. A 401 means the token
changed (YENI_ANAHTAR). Never ask the user to paste the token into the chat and never print it yourself.

## 2. The flow for every request

1. **Check once per conversation**: call `status`. It tells you which features are installed (video profiles,
   H3-Image, P-H3, FASHN, extension, audio post), whether ComfyUI is up, the GPU and the queue. Do not offer what is
   not installed; say what is missing and which Colab cell installs it.
2. **Decide the settings yourself** from the request and the defaults in section 3. Ask only when the answer
   changes the result a lot and cannot be guessed, and then ask everything in one message. Words like Reels,
   TikTok, Shorts or story already mean `9:16`.
3. **Say the cost in time before long jobs.** The GPU is the user's budget. For anything expected to take over
   about 15 minutes (profile `max`, 1080P, several clips, a film), state the plan and the estimate in one or two
   lines and wait for a go-ahead. Shorter jobs: start them and mention the estimate. When a step already pauses
   for the user (a film plan review), put the estimate in that same message instead of asking twice.
4. **Get inputs into the library** (section 4) and keep their asset ids.
5. **Write the prompt** following [references/prompting.md](references/prompting.md). Read it before the first
   video, picture or film prompt of the conversation. Writing it yourself usually beats `use_rewriter`; turn the
   rewriter on only when the user asks for it or gives a one-line idea and wants the studio to expand it.
6. **Queue** the job. The tool answers at once with a job id (or a `task_…` id while the rewriter or planner
   runs; `job_status` and `film_status` accept it). Tell the user the id and the estimate.
7. **Wait** with `job_status` (films: `film_status`) and `wait_seconds: 50`, calling again while it runs. Give the
   user a one-line progress note (stage, percent, ETA) about every three calls, not after every call. For jobs over
   about 20 minutes, offer to stop waiting so the user can keep working; check later with `list_jobs` /
   `job_status`.
8. **Deliver**: `get_result` returns signed download links (valid 60 minutes, no header needed) and small JPEG
   previews. Show the previews, give the links, and say the file is also saved in the studio's outputs (Google
   Drive `MyDrive/H3Studio/outputs/` when Drive saving is on). Download it to this computer when the user asked for
   a file, will publish or edit it, or will not be back within the hour:
   ```bash
   mkdir -p h3-outputs && curl -fsSL -o "h3-outputs/<short-name>-<job_id>.mp4" "<link>"
   ```
   When the result is for publishing (Reels, ads, a client), remind the user in one line that it has to be marked
   as AI-generated (MiniMax H3 Community License).
9. **Offer the next step** a creative service would: a variation with another seed, a vertical or longer cut,
   extending the clip, a different profile. One line, not a menu.

Jobs run one at a time. Before queueing several, say they will run back to back and give the total estimate.
Jobs started here also appear in the studio UI and vice versa.

Use only pictures of real people that the user provides as their own or has the right to use, and do not make
content that passes a real person or brand off as saying or doing something they did not.

## 3. Defaults and estimates (L4)

| Output | Settings | Typical time |
|---|---|---|
| Video, the default | `seconds: 10`, `resolution: "720P"`, `aspect: "16:9"`, `profile: "quality"` | ~11 min |
| Video 15 s 720P quality | | ~16 min |
| Video 10 s 720P, `profile: "max"` (richest ambience, cleanest audio) | only when asked for best quality | ~31 min |
| Video 10 s 720P, `profile: "fast"` (audio has a low hum) | only when asked for speed or a draft | ~8 min |
| Video draft 5 s 480P | testing a prompt | ~2 min |
| Picture 2K, H3-Image | `size: "2K"`, `engine: "auto"` | ~1 min; the first one ~2.5 min (model load) |
| Try-on picture | `output: "image"`, `size: "2K"` | ~3 min |
| Try-on video | still + 8 s Ref2VA clip | ~11 min for 9:16 720P |
| Film | the sum of its shots, plus ~1 min per key frame or character sheet | 30 s at 480P: ~25 min; at 720P: ~45 min |

480P takes about 45% of the 720P time; 1080P about 3×. `job_status` gives the server's live ETA once a job runs.
Use 720P for finals and 480P for drafts and first film passes; 1080P only when asked.

Aspect: `9:16` for Reels / TikTok / Shorts / stories, `1:1` for feeds, `16:9` otherwise. With a reference picture
or first frame, `auto` follows that picture. `tryon` defaults to `auto` (the person picture's shape), so pass
`aspect` when the user wants a specific format.

## 4. Inputs (assets)

Every picture, video or audio input is a library asset id.

- **Public https URL**: `upload_asset` with `url`.
- **Already in the library**: `list_assets` (`kind`, `search`) and reuse the id. Do this before re-uploading.
- **A local file on this computer**: do not paste base64 into a tool call yourself (a 2 MB photo is ~2.7 M
  characters). Run the bundled uploader. Its folder is the base directory Claude Code shows when it loads this
  skill (normally `~/.claude/skills/h3-studio`):
  ```bash
  python3 ~/.claude/skills/h3-studio/scripts/h3_upload.py ~/Desktop/photo.jpg [more files…]
  ```
  It prints one line per file, `<asset_id>	<kind> <width>x<height>	<filename>` (tab-separated), and exits
  non-zero with a plain message when the server is not registered, unreachable, rejects the token, or a file is
  missing or over 32 MB. It reads the address and token from the Claude Code config (or `H3_MCP_URL` /
  `H3_MCP_TOKEN`), shrinks pictures larger than 3000 px and converts iPhone HEIC photos to JPEG.

To describe an input you have not seen (a garment's colour and cut, a product's look), look at it: read the local
file with the Read tool, or download a URL into a temporary folder first. If you still cannot tell, ask.

## 5. Recipes

**Text to video**: `generate_video` with `prompt` only (mode text).

**Reference video** (a character, product, place or voice must appear): upload the pictures / clips / audio, pass
their ids in `references` (≤ 9 pictures, 3 videos, 3 audio) and mention them in the prompt as `@Image1`,
`@Image2`, `@Video1`, `@Audio1`, numbered per kind in the order given.

**Animate a picture / connect two pictures**: `generate_video` with `first_frame` (and optionally `last_frame`);
mode becomes frames and `aspect: "auto"` follows the picture.

**Continue a clip**: `generate_video` with `extend_video: <video asset id>` and a prompt that describes only what
happens next. Mode becomes ref; no `@` mention is needed for the clip itself.

**Picture**: `generate_image`. Engine `auto` picks H3-Image when installed (best, ≤ 16 references) and P-H3
otherwise (fast, ≤ 8). To edit a picture, pass it first in `references` and say what changes and what stays;
`image_to_image_strength` (H3-Image) redraws the first reference with that denoise (0.3 subtle … 0.8 heavy).

**Try-on**: upload the person and one picture per item, then `tryon` with
`items: [{slot, asset, kind, label}]`.
- `kind`: `product` when the photo shows the item alone (packshot, flat lay, hanger); `worn` when it is shown on
  someone, plus `extract_worn: true` so it is isolated first. Look at the picture to decide.
- `label`: a short, specific English noun phrase ("black satin slip dress").
- Several items can share a slot (a necklace and earrings both as `jewelry`); up to 15 items in all, 7 with P-H3.
- `keep: ["face", "hair", "pose"]` unless the user wants a new pose (drop `pose` for runway or turn videos).
- `size: "2K"`; smaller sizes soften the face. Engine `auto` is right almost always; `fashn` is a fast
  garment-only engine (top, bottom, dress, outerwear) when `status` shows it installed.
- Video: `output: "video"`, `motion` (runway, turn, pose, fabric, free), `camera` (static, push, orbit),
  `seconds` (default 8) and `aspect`.
- The tool returns one parent job id. Poll that id: its stage shows the still, then the video; `get_result` on it
  returns the still and, for video output, the clip.

**Film**: write the idea as the "Film" section of the prompting reference says. Then:
1. `film_plan` with `idea`, `seconds`, `references` with roles (character / location / product) and `options`:
   `aspect`, `resolution` (`480P` for a first pass, `720P` for the final), `music` (`none` unless the user wants
   music, then `whole_film` or `per_scene`), `dialogue: false` for no speech, and `character_sheet: true` plus
   `keyframes: true` when a character or product must stay consistent across shots. Leave `planner` out to use the
   studio's setting; if planning fails for a missing API key, retry with `planner: "local"`.
2. Show the planned shots to the user (one line each) with the estimate, and wait for approval or changes. This
   is the go-ahead for the long run.
3. `film_start`, then `film_status` with `wait_seconds: 50`. With `options.storyboard: true` the run pauses at the
   key frames: show them and call `film_approve` (all, or per `shot`).
4. The finished `film_status` carries the final video link.
`template: "shotlist"` takes up to 180 s and a `style_prefix`.

**ComfyUI workflow**: `list_workflows` (then `list_workflows` with `name` for one graph's notes and overridable
nodes), then `run_workflow` with `name` and overrides: `prompt`, `seed`, `images` / `videos` / `audios` (asset
ids into the Load nodes, in graph order) and `inputs` (`{node_id: {input: value}}`). A raw API-format `graph` from
the user (ComfyUI "Export (API)") runs the same way.

## 6. Problems

- Error messages come back in Turkish (the studio's language). Explain them to the user in their language and fix
  what you can (a missing asset, a value out of range, a feature not installed).
- A tool timing out or disconnecting mid-wait does not stop the job; check `list_jobs`.
- Wrong job or the user changed their mind: `cancel_job` (films: `film_stop`, resumable with `film_start`).
- Results look wrong: try another `seed` before rewriting the prompt; for muddy audio, `quality` or `max` beats
  `fast`.
