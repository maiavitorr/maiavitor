"""Linha de comando:  python -m cdark <comando>"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

from . import bambu, pipeline, render, research
from .config import load_config, resolve


def cmd_check(cfg, args) -> int:
    ok = True

    def line(good, label, hint=""):
        nonlocal ok
        ok &= bool(good) or hint == ""
        print(f"  [{'ok' if good else '--'}] {label}" + (f"  → {hint}" if not good and hint else ""))

    print("Ambiente:")
    line(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg/ffprobe", "instale: https://ffmpeg.org")
    line(render.find_font(cfg), "fonte para o texto de abertura", "defina render.font no config.yaml")
    music = resolve(cfg, cfg["render"]["music_dir"])
    n_music = len([p for p in music.glob("*") if p.suffix.lower() in render.AUDIO_EXT]) if music.is_dir() else 0
    line(n_music, f"músicas em {music} ({n_music})", "opcional — só use faixas livres/licenciadas por você")
    line(os.environ.get("ANTHROPIC_API_KEY"), "ANTHROPIC_API_KEY (textos via Claude)", "sem ela usa template")
    line(os.environ.get(cfg["research"]["api_key_env"]), f"{cfg['research']['api_key_env']} (pesquisa)",
         "necessária só para `research`")
    line(os.environ.get(cfg["printer"]["access_code_env"]), f"{cfg['printer']['access_code_env']} (impressora)",
         "necessária só para `pull`")
    line(resolve(cfg, cfg["upload"]["client_secret"]).exists(), "client_secret.json do YouTube",
         "necessário só para `upload`")
    return 0


def cmd_research(cfg, args) -> int:
    key = os.environ.get(cfg["research"]["api_key_env"])
    if not key:
        print(f"Defina {cfg['research']['api_key_env']} (chave da YouTube Data API v3).")
        return 2
    api = research.YouTubeAPI(key)
    rows = research.collect(api, cfg)
    if not rows:
        print("Nenhum vídeo retornado.")
        return 1
    out = resolve(cfg, args.out or f"./research/{datetime.now():%Y-%m-%d}")
    files = research.write_reports(rows, out, int(cfg["research"]["top_n"]), api.used)
    print(f"{len(rows)} vídeos · cota usada {api.used} un.\n  {files['report']}\n  {files['csv']}")
    return 0


def cmd_pull(cfg, args) -> int:
    ledger = pipeline.Ledger(resolve(cfg, cfg["paths"]["ledger"]))
    seen = set(ledger.data["downloaded"])
    ftp = bambu.connect(cfg)
    try:
        got = bambu.download_new(ftp, cfg, resolve(cfg, cfg["paths"]["inbox"]), seen)
    finally:
        ftp.quit()
    ledger.data["downloaded"] = sorted(seen)
    ledger.save()
    print(f"{len(got)} arquivo(s) novo(s) em {cfg['paths']['inbox']}")
    return 0


def cmd_run(cfg, args) -> int:
    done = pipeline.process(cfg, args.formats, use_ai=not args.no_ai)
    if done:
        print(f"\n{len(done)} vídeo(s) novo(s). Revise os arquivos e depois: python -m cdark approve")
    else:
        print("\nNenhum vídeo novo em inbox/.")
    return 0


def cmd_list(cfg, args) -> int:
    ledger = pipeline.Ledger(resolve(cfg, cfg["paths"]["ledger"]))
    if not ledger.items:
        print("Ledger vazio.")
    for key, it in ledger.items.items():
        for fmt, e in it["formats"].items():
            print(f"{e['status']:9s} {key} / {fmt:5s} “{e['metadata']['title']}” [{e['metadata']['source']}]"
                  + (f"  https://youtu.be/{e['video_id']}" if e.get("video_id") else ""))
    return 0


def cmd_approve(cfg, args) -> int:
    n = pipeline.approve(cfg, args.keys or None)
    print(f"{n} formato(s) aprovado(s).")
    return 0


def cmd_upload(cfg, args) -> int:
    res = pipeline.upload_approved(cfg, dry_run=not args.yes)
    if not args.yes and res:
        print("\n(simulação — nada foi enviado. Repita com --yes para enviar de fato.)")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="cdark", description="Pipeline de canal dark de impressão 3D")
    ap.add_argument("-c", "--config", default="config.yaml")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="verifica ambiente e credenciais").set_defaults(fn=cmd_check)
    p = sub.add_parser("research", help="pesquisa no YouTube (YOUTUBE_API_KEY)")
    p.add_argument("--out")
    p.set_defaults(fn=cmd_research)
    sub.add_parser("pull", help="baixa timelapses novos da impressora (modo LAN)").set_defaults(fn=cmd_pull)
    p = sub.add_parser("run", help="processa a pasta inbox: analisa, renderiza, gera textos")
    p.add_argument("--formats", nargs="+", default=["short"], choices=["short", "long"])
    p.add_argument("--no-ai", action="store_true", help="usa template em vez da Claude")
    p.set_defaults(fn=cmd_run)
    sub.add_parser("list", help="mostra o estado de cada vídeo").set_defaults(fn=cmd_list)
    p = sub.add_parser("approve", help="aprova vídeos revisados (todos, se não indicar chave)")
    p.add_argument("keys", nargs="*")
    p.set_defaults(fn=cmd_approve)
    p = sub.add_parser("upload", help="envia os aprovados (simulação, a menos que use --yes)")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(fn=cmd_upload)

    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    try:
        return args.fn(cfg, args)
    except KeyboardInterrupt:
        return 130
    except (RuntimeError, FileNotFoundError, OSError) as e:
        print(f"Erro: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
