"""Orquestração: inbox -> análise -> render -> metadados -> (revisão humana) -> upload agendado.

Estados de cada formato no ledger:  rendered  ->  approved  ->  uploaded
O upload só envia o que VOCÊ aprovou (`cdark approve`). Isso é proposital: é o controle de qualidade
que separa um canal com conteúdo próprio de uma linha de produção de "conteúdo em massa".
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from . import clips, metadata, render, upload
from .config import resolve
from .threemf import PrintInfo, extract_thumbnail, read_3mf

VIDEO_EXT = {".mp4", ".mov", ".avi", ".mkv", ".m4v"}


class Ledger:
    def __init__(self, path: Path):
        self.path = path
        self.data = {"items": {}, "downloaded": []}
        if path.exists():
            self.data = json.loads(path.read_text(encoding="utf-8"))
            self.data.setdefault("downloaded", [])

    @property
    def items(self) -> dict:
        return self.data["items"]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)           # gravação atômica: nunca deixa o ledger pela metade


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "video"


def file_key(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        h.update(fh.read(1024 * 1024))
    h.update(str(path.stat().st_size).encode())
    return f"{slug(path.stem)[:40]}-{h.hexdigest()[:8]}"


def discover(inbox: Path) -> list[Path]:
    if not inbox.is_dir():
        return []
    return sorted(p for p in inbox.iterdir()
                  if p.suffix.lower() in VIDEO_EXT and not p.name.startswith("."))


def _info_for(src: Path) -> PrintInfo:
    side = src.with_suffix(".3mf")
    if side.exists():
        info = read_3mf(side)
        if not info.name:
            info.name = re.sub(r"[_\-]+", " ", src.stem).strip()
        return info
    return PrintInfo(name=re.sub(r"[_\-]+", " ", src.stem).strip())


def process(cfg: dict, formats: list[str], use_ai: bool = True, client=None, log=print) -> list[str]:
    ledger = Ledger(resolve(cfg, cfg["paths"]["ledger"]))
    out_root = resolve(cfg, cfg["paths"]["output"])
    window_s = float(cfg["render"]["window_seconds"])
    done: list[str] = []

    for src in discover(resolve(cfg, cfg["paths"]["inbox"])):
        key = file_key(src)
        if key in ledger.items:
            continue
        log(f"▶ {src.name}")
        info = _info_for(src)
        pr = clips.probe(src)
        windows = clips.analyze(src, window_s)
        item = {"source": str(src), "created": datetime.now(timezone.utc).isoformat(),
                "facts": info.facts(), "formats": {}}
        folder = out_root / key

        for fmt in formats:
            spec = cfg["render"][fmt]
            if fmt == "long" and pr.duration < 90:
                log(f"  · {fmt}: pulado (filmagem de {pr.duration:.0f}s é curta para vídeo longo)")
                continue
            plan = clips.make_plan(pr.duration, windows, window_s,
                                   float(spec["max_seconds"]), float(spec["max_speedup"]))
            meta = (metadata.generate(info, fmt, cfg, client=client, log=log) if use_ai
                    else metadata.template_metadata(info, fmt, cfg))
            music = render.pick_music(cfg, key)
            dest = folder / f"{fmt}.mp4"
            log(f"  · {fmt}: {pr.duration:.0f}s de origem -> {plan.out_seconds:.0f}s "
                f"({plan.speed:.1f}x, {len(plan.segments)} trecho(s)), texto: {meta.source}")
            render.render(src, dest, plan, fmt, cfg, hook_text=meta.hook, music=music)
            thumb = None
            if fmt == "long":
                thumb = render.extract_frame(src, plan.best_t, folder / "long.jpg")
            (folder / f"{fmt}.json").write_text(
                json.dumps({"metadata": meta.to_dict(), "plan": {"segments": plan.segments, "speed": plan.speed}},
                           ensure_ascii=False, indent=2), encoding="utf-8")
            item["formats"][fmt] = {
                "file": str(dest), "thumb": str(thumb) if thumb else None, "metadata": meta.to_dict(),
                "status": "rendered", "video_id": None, "publish_at": None,
            }
        if item["formats"]:
            side = src.with_suffix(".3mf")
            if side.exists():
                extract_thumbnail(side, folder / "plate.png")
            ledger.items[key] = item
            ledger.save()
            done.append(key)
            log(f"  ✓ pronto para revisão em {folder}")
    return done


def approve(cfg: dict, keys: list[str] | None = None, log=print) -> int:
    ledger = Ledger(resolve(cfg, cfg["paths"]["ledger"]))
    n = 0
    for key, item in ledger.items.items():
        if keys and key not in keys:
            continue
        for fmt, e in item["formats"].items():
            if e["status"] == "rendered":
                e["status"] = "approved"
                n += 1
                log(f"  aprovado: {key} / {fmt}")
    ledger.save()
    return n


def upload_approved(cfg: dict, dry_run: bool = True, service=None, now: datetime | None = None,
                    log=print) -> list[dict]:
    ledger = Ledger(resolve(cfg, cfg["paths"]["ledger"]))
    pending = [(k, fmt, e) for k, it in ledger.items.items()
               for fmt, e in it["formats"].items() if e["status"] == "approved"]
    if not pending:
        log("Nada aprovado para enviar. Use `cdark list` e `cdark approve`.")
        return []

    scheduling = cfg["upload"]["schedule"].get("enabled", True)
    taken = [datetime.fromisoformat(e["publish_at"]) for it in ledger.items.values()
             for e in it["formats"].values() if e.get("publish_at")]
    slots = upload.next_slots(cfg, taken, len(pending), now) if scheduling else [None] * len(pending)
    if not dry_run and service is None:
        service = upload.get_service(cfg)

    results = []
    for (key, fmt, e), slot in zip(pending, slots):
        meta = metadata.VideoMetadata(**e["metadata"])
        body = upload.build_body(meta, cfg, slot)
        when = slot.strftime("%d/%m/%Y %H:%M") if slot else "imediato"
        log(f"▶ {key} / {fmt} -> {when}  “{meta.title}”")
        if dry_run:
            results.append({"key": key, "format": fmt, "body": body})
            continue
        vid = upload.upload_video(service, Path(e["file"]), body,
                                  Path(e["thumb"]) if e.get("thumb") else None, log=log)
        e.update(status="uploaded", video_id=vid, publish_at=slot.isoformat() if slot else None)
        ledger.save()
        log(f"  ✓ https://youtu.be/{vid}")
        results.append({"key": key, "format": fmt, "video_id": vid})
    return results
