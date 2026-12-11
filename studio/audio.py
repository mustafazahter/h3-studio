"""Audio post-processing with ffmpeg.

Rules (ARCHITECTURE.md "Model profiles"): audio comes out of ComfyUI lossless (FLAC), stays lossless through every
extension hop and every join, and is encoded exactly once, at the final mux (AAC 256 kbps, 48 kHz). Video frames
are re-encoded only where geometry or concatenation requires it.
"""
import subprocess
from pathlib import Path

import core
from core import FPS

AAC_RATE = 48000


class FFmpegError(RuntimeError):
    pass


def _run(cmd):
    exe = core.ffmpeg_exe()
    if not exe:
        raise FFmpegError("ffmpeg bulunamadı: ses birleştirme ve video uzatma için ffmpeg gerekli")
    try:
        subprocess.run([exe, "-y", "-loglevel", "error", *cmd], check=True, capture_output=True)
    except subprocess.CalledProcessError as e:
        raise FFmpegError("ffmpeg hatası: " + (e.stderr or b"").decode("utf-8", "replace")[-800:])


def measure_loudness(src):
    """(integrated LUFS, true peak dBTP) of a file's audio, via ffmpeg's loudnorm analysis pass."""
    import json, re
    exe = core.ffmpeg_exe()
    if not exe:
        raise FFmpegError("ffmpeg bulunamadı")
    r = subprocess.run([exe, "-hide_banner", "-nostats", "-i", str(src), "-af", "loudnorm=print_format=json",
                        "-f", "null", "-"], capture_output=True, text=True)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr)
    if not m:
        raise FFmpegError("ses seviyesi ölçülemedi")
    d = json.loads(m.group(0))
    return float(d["input_i"]), float(d["input_tp"])


def gain_to(src, lufs, true_peak=-1.5):
    """Plain gain (dB) that brings `src` to `lufs` without pushing its true peak over `true_peak`.
    A constant gain never changes the spectrum: ffmpeg's one-pass dynamic loudnorm was measured on H3 output to
    lift low-frequency hum from ~3% to ~38% of the energy and to overshoot 0 dBFS, so it is not used."""
    try:
        i, tp = measure_loudness(src)
    except (FFmpegError, ValueError, KeyError):
        return 0.0
    if i == float("-inf") or i < -70:
        return 0.0
    return round(min(lufs - i, true_peak - tp), 2)


def mux(video, audio, dest, bitrate="256k", lufs=None):
    """Final file: the video stream copied as is + the lossless audio encoded once to AAC.
    lufs: bring the loudness up/down with one constant gain (see gain_to), in the same encode. The FLAC beside it
    stays untouched."""
    gain = gain_to(audio, lufs) if lufs is not None else 0.0
    norm = ["-af", f"volume={gain}dB"] if gain else []
    _run(["-i", str(video), "-i", str(audio), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", *norm,
          "-c:a", "aac", "-b:a", bitrate, "-ar", str(AAC_RATE), "-ac", "2", "-movflags", "+faststart", str(dest)])
    return Path(dest)


def extract_audio(src, dest, tail=None):
    """Decode a file's audio to FLAC (stereo, original rate). tail = only the last N seconds."""
    cmd = []
    if tail:
        cmd += ["-sseof", f"-{tail}"]
    _run(cmd + ["-i", str(src), "-vn", "-map", "0:a:0", "-ac", "2", "-c:a", "flac", str(dest)])
    return Path(dest)


def silence(dest, seconds, rate=AAC_RATE):
    _run(["-f", "lavfi", "-i", f"anullsrc=channel_layout=stereo:sample_rate={rate}", "-t", f"{float(seconds):.3f}",
          "-c:a", "flac", str(dest)])
    return Path(dest)


def lossless_source(item, workdir, tag):
    """The lossless audio of a library video: its FLAC sidecar if it came from H3 Studio, else decoded once
    from the file (silence when it has no sound)."""
    if item.get("audio_lossless") and (core.LIBRARY / item["audio_lossless"]).is_file():
        return core.LIBRARY / item["audio_lossless"]
    dest = Path(workdir) / f"{tag}_src.flac"
    if item.get("has_audio", True):
        try:
            return extract_audio(core.media_path(item), dest)
        except FFmpegError:
            pass
    return silence(dest, item.get("duration") or 5)


def audio_tail(src_audio, seconds, dest):
    """Last N seconds of a lossless track, still lossless."""
    _run(["-sseof", f"-{seconds}", "-i", str(src_audio), "-c:a", "flac", str(dest)])
    return Path(dest)


def conform_video(src, dest, width, height, tail=None):
    """Video only (no audio track) at 24 fps and the generation size; tail = last N seconds."""
    cmd = ["-sseof", f"-{tail}"] if tail else []
    _run(cmd + ["-i", str(src), "-an", "-vf",
                f"fps={FPS},scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1",
                "-c:v", "libx264", "-crf", "12", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(dest)])
    return Path(dest)


def concat_audio(parts, dest):
    """Lossless join of audio files (resampled to 48 kHz stereo)."""
    cmd = []
    for p in parts:
        cmd += ["-i", str(p)]
    chains = "".join(f"[{i}:a]aresample={AAC_RATE},aformat=channel_layouts=stereo[a{i}];" for i in range(len(parts)))
    chains += "".join(f"[a{i}]" for i in range(len(parts))) + f"concat=n={len(parts)}:v=0:a=1[a]"
    _run(cmd + ["-filter_complex", chains, "-map", "[a]", "-c:a", "flac", str(dest)])
    return Path(dest)


def concat_video(parts, dest, width=None, height=None):
    """Join video streams only (re-encoded once, CRF 16); audio is handled losslessly on its own."""
    cmd = []
    for p in parts:
        cmd += ["-i", str(p)]
    scale = f",scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}" if width else ""
    chains = "".join(f"[{i}:v]fps={FPS}{scale},setsar=1[v{i}];" for i in range(len(parts)))
    chains += "".join(f"[v{i}]" for i in range(len(parts))) + f"concat=n={len(parts)}:v=1:a=0[v]"
    _run(cmd + ["-filter_complex", chains, "-map", "[v]", "-c:v", "libx264", "-crf", "16", "-preset", "veryfast",
                "-pix_fmt", "yuv420p", str(dest)])
    return Path(dest)


def loudnorm(src, dest, lufs=-14.0):
    """Normalise to `lufs` with one constant gain (true peak kept under -1.5 dBTP), still lossless."""
    gain = gain_to(src, float(lufs))
    _run(["-i", str(src), "-af", f"volume={gain}dB", "-ar", str(AAC_RATE), "-c:a", "flac", str(dest)])
    return Path(dest)


def join_av(clips, dest_mp4, dest_flac, width=None, height=None, lufs=None, bitrate="256k", workdir=None):
    """clips: [(video_file, lossless_audio_file)]. Video concatenated, audio concatenated losslessly
    (+ optional loudness normalisation), then muxed once. Returns (mp4, flac)."""
    workdir = Path(workdir or Path(dest_mp4).parent)
    stem = Path(dest_mp4).stem
    video_only = workdir / f"{stem}_v.mp4"
    concat_video([c[0] for c in clips], video_only, width, height)
    if lufs is not None:
        raw = workdir / f"{stem}_raw.flac"
        concat_audio([c[1] for c in clips], raw)
        loudnorm(raw, dest_flac, lufs)
        raw.unlink(missing_ok=True)
    else:
        concat_audio([c[1] for c in clips], dest_flac)
    mux(video_only, dest_flac, dest_mp4, bitrate)
    video_only.unlink(missing_ok=True)
    return Path(dest_mp4), Path(dest_flac)
