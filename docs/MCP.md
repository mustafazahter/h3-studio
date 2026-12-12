# MCP: use H3 Studio from Claude

Language: English · [Türkçe](tr/MCP.md)

Cell **③-c** turns the Colab session into a remote [MCP](https://modelcontextprotocol.io) server. Add it to Claude
Code or Claude Desktop and Claude can generate videos and pictures, run virtual try-on and the Film Agent, and run
ComfyUI workflows directly on the Colab GPU, then hand you download links.

It is off until you run ③-c. The cell starts a small gateway (`studio/mcp_gateway.py`, port 8192) and a Cloudflare
quick tunnel that points **only** at that gateway. The studio UI (port 8190) is never reachable through it.

## Setup

1. Run ⓪, ①, ②, ③ as usual (see [SETUP.md](SETUP.md)).
2. Run **③-c MCP**. It prints:
   - the address, `https://<random>.trycloudflare.com/mcp`
   - a ready command for Claude Code
   - a JSON snippet for Claude Desktop
3. **Claude Code**: paste the printed command into a terminal on your computer:

   ```
   claude mcp add --scope user --transport http h3-studio https://<random>.trycloudflare.com/mcp --header "Authorization: Bearer <token>"
   ```

   Check it with `claude mcp list`, or `/mcp` inside Claude Code. If an older entry exists, first run
   `claude mcp remove h3-studio -s user`.
4. **Claude Desktop**: its config file only starts local programs, so the snippet uses the `mcp-remote` bridge
   (needs Node.js). Add it under `"mcpServers"` in `claude_desktop_config.json`, then restart Claude Desktop:

   ```json
   {
     "mcpServers": {
       "h3-studio": {
         "command": "npx",
         "args": ["-y", "mcp-remote", "https://<random>.trycloudflare.com/mcp", "--header", "Authorization:${H3_AUTH}"],
         "env": {"H3_AUTH": "Bearer <token>"}
       }
     }
   }
   ```

   Custom connectors on claude.ai (web) need OAuth, which this gateway does not offer.

Every new Colab runtime gets a **new address**: run ③-c again and update the entry. The token is stored in the data
folder (`MyDrive/H3Studio/mcp_token` when "Çıktıları Drive'a kaydet" is on) and stays the same across runtimes.
Tick **YENI_ANAHTAR** and re-run ③-c to make a new one (then untick it).

Then ask Claude things like: "Check H3 Studio's status", "Make a 10-second 720p video of a fishing boat at dawn
with gulls and engine sound", "Upload this photo and put her in the dress from this link, as a runway video",
"Plan a 30-second shotlist film about …".

## The Claude Code skill

`skills/h3-studio` is a Claude Code skill that makes Claude use these tools like a hosted generation service: it
checks `status`, picks settings and estimates, writes H3-style prompts (sound, dialogue, cuts, references), queues
the job, waits for it and returns previews and links. It also has `scripts/h3_upload.py`, which uploads files from
your computer (Claude Code cannot send a local file through a tool call efficiently). Install it once:

```
mkdir -p ~/.claude/skills && ln -s "$PWD/skills/h3-studio" ~/.claude/skills/h3-studio
```

Run it from the repository folder. Then just ask in plain words ("make a 10-second vertical video of …"); Claude
loads the skill by itself.

## Tools

| Tool | What it does |
|---|---|
| `status` | ComfyUI connection, installed features (video profiles, H3-Image, P-H3, FASHN, extension, audio post), GPU, queue, accepted option values. |
| `upload_asset` | Adds a picture, video or audio file to the library from a public `https://` URL (≤ 300 MB) or base64 (≤ 32 MB); returns an asset id. |
| `list_assets` | Library assets, newest first (`kind`, `search`, `limit`). |
| `generate_video` | MiniMax H3 video with audio. `mode` text / ref / frames, `prompt`, `seconds` (3–15), `resolution` (480P/720P/1080P), `aspect`, `profile` (quality / max / fast), `seed`, `references` (asset ids, mentioned in the prompt as `@Image1`, `@Video1`, `@Audio1`), `first_frame`, `last_frame`, `extend_video`, `audio_quality`, `use_rewriter`. |
| `generate_image` | H3-Image or P-H3: `prompt`, `engine`, `references`, `size` (1K … 2.7K), `aspect`, `image_to_image_strength`, `seed`, `use_rewriter`. |
| `tryon` | Virtual try-on: `person` + `items` (`slot`, `asset`, `kind` product / worn, `label`), `output` image / video, engine, keep, fit, video motion / camera / seconds. |
| `job_status` | Status, stage, percent and ETA; `wait_seconds` (≤ 50) waits for the end. Also takes `task_…` ids. |
| `list_jobs` | Recent jobs (`status` all / active / done / error). |
| `get_result` | Download links (valid 1 hour, no header needed) and small JPEG previews of a finished job. |
| `cancel_job` | Removes a job from ComfyUI's queue or interrupts it; a try-on's children too. |
| `film_plan` | Film Agent plan from an idea (`template` default / shotlist, `seconds`, `references` with roles, `planner`, `options`). |
| `film_start` / `film_stop` | Start or resume / stop a film run. |
| `film_approve` | Approve storyboard frames (one `shot` or all). |
| `film_status` | Stages, shots, frames and final links; `wait_seconds` waits while it plans or runs. |
| `list_workflows` | The ready ComfyUI workflows in `workflows/api` with notes and what can be overridden. |
| `run_workflow` | Runs a listed workflow by `name`, or a raw ComfyUI API-format `graph`, with overrides: `prompt`, `seed`, `images` / `videos` / `audios` (asset ids into the LoadImage / LoadVideo / LoadAudio nodes, in graph order) and `inputs` (`{node_id: {input: value}}`). Every file the graph saves becomes a result. |

### How a request flows

Inputs are library assets: `upload_asset` first, or `list_assets`. Generation tools return a job id at once (a 10 s
720p video takes several minutes on the L4, and jobs run one at a time). Claude then calls `job_status` with
`wait_seconds` until the job is done and `get_result` for the links. The prompt rewriter (`use_rewriter`) and film
planning can take longer than one request may last; those return a `task_…` id that `job_status` / `film_status`
accept until the real job or run exists. Error messages are in Turkish, as in the UI.

Jobs started through MCP appear in the studio UI too, and work done in the UI can be read through MCP.

## Security model

- **Separate listener.** The gateway listens on `127.0.0.1:8192` and serves only `POST /mcp`, `GET /dl` (downloads)
  and `GET /healthz` (`{"ok": true}`). Every other path, including all studio pages and `/api/*`, is 404. The tunnel
  from ③-c points only at this port.
- **Bearer token.** Every `/mcp` request needs `Authorization: Bearer <token>`; missing or wrong tokens get 401. The
  token is 32 random bytes (`secrets.token_urlsafe(32)`) made on first start, kept in `DATA/mcp_token` (mode 600),
  never in the repository, never in `config.json` or anything the UI reads, and compared in constant time
  (`hmac.compare_digest`). The gateway never logs it; only the ③-c cell output shows it.
- **Downloads.** Result links are `/dl?p=<file>&e=<expiry>&s=<signature>`: an HMAC-SHA256 over the path and expiry,
  keyed from the token, valid for 1 hour (`H3STUDIO_MCP_LINK_TTL`). A link for one file cannot be changed into
  another or extended; a new token voids all links. Without a signature `/dl` needs the bearer token. Only library and
  output files can be fetched.
- **Raw ComfyUI graphs** go through the studio endpoint `POST /api/workflows/run`, which also requires the MCP token,
  so the password-less UI tunnel of ③-b cannot run them.
- **URL uploads** accept only `https://` addresses that resolve to public IPs (no localhost, private, link-local or
  metadata addresses, checked again on every redirect and pinned for the connection), with a size cap.
- **Origin check.** A request with a browser `Origin` header from another site gets 403 (DNS-rebinding guard from
  the MCP spec).
- **What the token allows**: everything the tools do, which includes running any ComfyUI graph on your GPU and reading
  your library and outputs. Treat it like a password. If it leaks: tick YENI_ANAHTAR in ③-c and re-run, or shut the
  runtime down.

## Limits

- Cloudflare quick tunnels drop a request after about 100 s without an answer, so no tool waits longer than 50 s.
- One L4 GPU: jobs queue one after another.
- Cancelling a job in `joining` (final audio mux) is not possible; it finishes in seconds.
- Output must be disclosed as AI-generated (MiniMax H3 Community License); the license's regional limits apply.

## Running it elsewhere

Outside Colab, start the studio, then:

```
H3STUDIO_DATA=/path/to/data python3 studio/mcp_gateway.py --port 8192
```

Options: `--studio http://127.0.0.1:8190`, `--host`, `--rotate` (new token). Environment: `H3STUDIO_MCP_PORT`,
`H3STUDIO_MCP_HOST`, `H3STUDIO_URL`, `H3STUDIO_MCP_TOKEN_FILE`, `H3STUDIO_MCP_LINK_TTL`, `H3STUDIO_MCP_PUBLIC_URL`
(the base URL for links when the proxy does not pass `Host` / `X-Forwarded-Proto`). Put any HTTPS tunnel or reverse
proxy in front of port 8192 only.

## Troubleshooting

- **401** in Claude: the header is missing or the token changed (YENI_ANAHTAR). Re-add the entry with the printed command.
- **Cannot connect**: the runtime restarted, so the address changed; run ③-c again. A fresh tunnel can take 10–30 s.
- **Tool errors about ComfyUI or missing features**: run `status`, or the 🔍 Tanılama cell (it shows the gateway log).
