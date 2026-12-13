"""Renderização com ffmpeg: Short vertical (9:16) e vídeo horizontal (16:9)."""
from __future__ import annotations

import hashlib
import os
import textwrap
from pathlib import Path

from .clips import MediaError, Plan, _run
from .config import resolve

AUDIO_EXT = {".mp3", ".m4a", ".wav", ".ogg", ".flac", ".aac"}
FONT_CANDIDATES = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",      # macOS
    "/Library/Fonts/Arial Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",                           # Windows
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",   # Linux
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]


def find_font(cfg: dict) -> str | None:
    f = cfg["render"].get("font")
    if f:
        return f if Path(f).exists() else None
    return next((c for c in FONT_CANDIDATES if Path(c).exists()), None)


def pick_music(cfg: dict, seed: str) -> Path | None:
    d = resolve(cfg, cfg["render"]["music_dir"])
    if cfg["render"].get("audio") != "music" or not d.is_dir():
        return None
    files = sorted(p for p in d.iterdir() if p.suffix.lower() in AUDIO_EXT)
    if not files:
        return None
    idx = int(hashlib.sha1(seed.encode()).hexdigest(), 16) % len(files)  # determinístico por vídeo
    return files[idx]


def _esc(path: str | Path) -> str:
    """Escapa caminho para dentro de um filtro do ffmpeg (Windows: 'C:' vira 'C\\:')."""
    return str(path).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")


def build_command(src: Path, dest: Path, plan: Plan, fmt: str, cfg: dict,
                  hook_text: str | None, music: Path | None, work_dir: Path) -> list[str]:
    spec = cfg["render"][fmt]
    W, H = int(spec["width"]), int(spec["height"])
    crf = int(cfg["render"]["crf"])
    out_s = plan.out_seconds
    parts: list[str] = []

    # Uma entrada com seek (-ss/-t) POR segmento, em vez de N `trim` sobre a mesma entrada:
    # (1) não decodifica o arquivo inteiro em filmagens longas; (2) o `trim` múltiplo sobre
    # uma única entrada perdeu segmentos em silêncio em arquivo grande (testado, ver tests/).
    n = len(plan.segments)
    for i in range(n):
        parts.append(f"[{i}:v]setpts=PTS-STARTPTS[v{i}]")
    if n > 1:
        parts.append("".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[vc]")
    else:
        parts.append("[v0]null[vc]")
    parts.append(f"[vc]setpts=PTS/{plan.speed:.5f},fps=30[vs]")

    if cfg["render"]["fit"] == "blur":
        parts.append("[vs]split[a][b]")
        # fundo borrado: desfoca em 1/8 da resolução e amplia (idêntico a olho nu, ~10x mais barato)
        sw, sh = W // 8, H // 8
        parts.append(f"[a]scale={sw}:{sh}:force_original_aspect_ratio=increase,crop={sw}:{sh},"
                     f"boxblur=4:2,scale={W}:{H},eq=brightness=-0.08[bg]")
        parts.append(f"[b]scale={W}:{H}:force_original_aspect_ratio=decrease[fg]")
        parts.append("[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[vf]")
    else:
        parts.append(f"[vs]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1[vf]")

    last = "vf"
    font = find_font(cfg)
    if hook_text and font:
        width_chars = 20 if H > W else 38
        wrapped = "\n".join(textwrap.wrap(hook_text.strip(), width_chars)[:3])
        tf = work_dir / f"{dest.stem}.hook.txt"
        tf.write_text(wrapped, encoding="utf-8")
        size = int(W * (0.065 if H > W else 0.045))
        parts.append(
            f"[vf]drawtext=fontfile='{_esc(font)}':textfile='{_esc(tf)}':fontsize={size}:"
            f"fontcolor=white:box=1:boxcolor=black@0.55:boxborderw={int(size*0.4)}:"
            f"line_spacing={int(size*0.2)}:x=(w-text_w)/2:y=h*{0.09 if H > W else 0.06}:"
            f"enable='between(t,0,3.5)'[vt]"
        )
        last = "vt"

    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    for a, b in plan.segments:
        cmd += ["-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", str(src)]
    if music:
        cmd += ["-stream_loop", "-1", "-i", str(music)]
        vol = float(cfg["render"]["music_volume"])
        fo = max(0.0, out_s - 1.5)
        parts.append(f"[{n}:a]atrim=0:{out_s:.3f},asetpts=PTS-STARTPTS,volume={vol},"
                     f"afade=t=in:st=0:d=1,afade=t=out:st={fo:.3f}:d=1.5[aout]")
    cmd += ["-filter_complex", ";".join(parts), "-map", f"[{last}]"]
    if music:
        cmd += ["-map", "[aout]", "-c:a", "aac", "-b:a", "160k"]
    else:
        cmd += ["-an"]
    cmd += ["-t", f"{out_s:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(dest)]
    return cmd


def render(src: Path, dest: Path, plan: Plan, fmt: str, cfg: dict,
           hook_text: str | None = None, music: Path | None = None) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    work = resolve(cfg, cfg["paths"]["work"])
    work.mkdir(parents=True, exist_ok=True)
    cmd = build_command(src, dest, plan, fmt, cfg, hook_text, music, work)
    r = _run(cmd)
    if r.returncode != 0 or not dest.exists():
        raise MediaError(f"ffmpeg falhou ao renderizar {dest.name}: {r.stderr.strip()[-600:]}")
    return dest


def extract_frame(src: Path, t: float, dest: Path, width: int = 1280) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    r = _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t:.2f}", "-i", str(src),
              "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "2", str(dest)])
    if r.returncode != 0 or not dest.exists():
        raise MediaError(f"ffmpeg falhou ao extrair frame: {r.stderr.strip()[-300:]}")
    return dest
