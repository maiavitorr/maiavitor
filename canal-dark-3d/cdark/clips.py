"""Análise de footage e escolha dos trechos que entram no vídeo (somente ffmpeg/ffprobe)."""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path


class MediaError(RuntimeError):
    pass


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, check=False)
    except FileNotFoundError as e:
        raise MediaError(f"{cmd[0]} não encontrado — instale o ffmpeg (https://ffmpeg.org).") from e


@dataclass
class Probe:
    duration: float
    width: int
    height: int
    fps: float
    has_audio: bool


def probe(path: str | Path) -> Probe:
    r = _run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)])
    if r.returncode != 0:
        raise MediaError(f"ffprobe falhou em {path}: {r.stderr.strip()[:300]}")
    data = json.loads(r.stdout)
    v = next((s for s in data["streams"] if s["codec_type"] == "video"), None)
    if v is None:
        raise MediaError(f"{path} não tem trilha de vídeo")
    num, _, den = (v.get("avg_frame_rate") or "0/1").partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 0.0
    duration = float(data["format"].get("duration") or v.get("duration") or 0)
    return Probe(
        duration=duration,
        width=int(v["width"]),
        height=int(v["height"]),
        fps=fps,
        has_audio=any(s["codec_type"] == "audio" for s in data["streams"]),
    )


@dataclass
class Window:
    start: float
    end: float
    motion: float      # média do scene score (0..1): quanto a imagem muda
    brightness: float  # média de luma (0..255)


def analyze(path: str | Path, window_s: float = 4.0, sample_fps: float = 2.0) -> list[Window]:
    """Pontua janelas de `window_s` segundos por movimento e brilho.

    Amostra a `sample_fps` em baixa resolução, então é rápido mesmo em horas de gravação.
    """
    vf = (
        f"fps={sample_fps},scale=320:-2,select='gte(scene,0)',signalstats,"
        "metadata=mode=print:file=-"
    )
    r = _run(["ffmpeg", "-hide_banner", "-nostats", "-loglevel", "error", "-i", str(path),
              "-vf", vf, "-an", "-f", "null", "-"])
    if r.returncode != 0:
        raise MediaError(f"ffmpeg falhou ao analisar {path}: {r.stderr.strip()[:300]}")

    frames: list[dict] = []
    cur: dict | None = None
    for line in r.stdout.splitlines():
        line = line.strip()
        if line.startswith("frame:"):
            cur = {}
            frames.append(cur)
            for tok in line.split():
                if tok.startswith("pts_time:"):
                    cur["t"] = float(tok.split(":", 1)[1])
        elif cur is not None and "=" in line:
            k, _, v = line.partition("=")
            if k == "lavfi.scene_score":
                cur["scene"] = float(v)
            elif k == "lavfi.signalstats.YAVG":
                cur["yavg"] = float(v)

    buckets: dict[int, list[dict]] = {}
    for f in frames:
        if "t" in f:
            buckets.setdefault(int(f["t"] // window_s), []).append(f)
    out = []
    for i in sorted(buckets):
        fs = buckets[i]
        out.append(Window(
            start=i * window_s,
            end=(i + 1) * window_s,
            motion=sum(f.get("scene", 0.0) for f in fs) / len(fs),
            brightness=sum(f.get("yavg", 128.0) for f in fs) / len(fs),
        ))
    return out


@dataclass
class Plan:
    segments: list[tuple[float, float]] = field(default_factory=list)
    speed: float = 1.0
    best_t: float = 0.0       # instante mais "interessante" (para miniatura)

    @property
    def source_seconds(self) -> float:
        return sum(e - s for s, e in self.segments)

    @property
    def out_seconds(self) -> float:
        return self.source_seconds / self.speed if self.speed else 0.0


def make_plan(duration: float, windows: list[Window], window_s: float,
              target_s: float, max_speedup: float,
              min_luma: float = 20.0, max_luma: float = 240.0) -> Plan:
    """Decide o que entra no vídeo e a que velocidade.

    - cabe no alvo               -> inteiro, velocidade 1x
    - cabe no orçamento (alvo*max_speedup) -> inteiro, acelerado para caber
    - maior que o orçamento      -> só as janelas com mais movimento, na velocidade máxima
    """
    scored = [w for w in windows if min_luma <= w.brightness <= max_luma] or windows
    best = max(scored, key=lambda w: w.motion) if scored else None
    best_t = (best.start + best.end) / 2 if best else duration / 2

    budget = target_s * max_speedup
    if duration <= target_s:
        return Plan([(0.0, duration)], 1.0, min(best_t, duration))
    if duration <= budget:
        return Plan([(0.0, duration)], duration / target_s, best_t)

    if not scored:
        return Plan([(0.0, budget)], max_speedup, best_t)

    chosen: list[Window] = []
    total = 0.0
    for w in sorted(scored, key=lambda w: w.motion, reverse=True):
        if total >= budget:
            break
        chosen.append(w)
        total += min(w.end, duration) - w.start
    merged: list[list[float]] = []
    for w in sorted(chosen, key=lambda w: w.start):
        end = min(w.end, duration)
        if merged and abs(w.start - merged[-1][1]) < 1e-6:
            merged[-1][1] = end
        else:
            merged.append([w.start, end])
    segs = [(a, b) for a, b in merged]
    src = sum(b - a for a, b in segs)
    return Plan(segs, max(1.0, src / target_s), best_t)
