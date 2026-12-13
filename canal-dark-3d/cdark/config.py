"""Carregamento de configuração (YAML) com valores padrão seguros."""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

DEFAULTS: dict[str, Any] = {
    "paths": {
        "inbox": "./inbox",      # suas filmagens (mp4/mov/avi/mkv) + .3mf opcional com o mesmo nome
        "work": "./work",
        "output": "./output",
        "ledger": "./work/ledger.json",
    },
    "printer": {
        "host": "",                      # IP da A1 na rede local (modo LAN)
        "port": 990,                     # FTPS implícito
        "user": "bblp",
        "access_code_env": "BAMBU_ACCESS_CODE",
        "remote_dirs": ["/timelapse"],
    },
    "render": {
        "short": {"width": 1080, "height": 1920, "max_seconds": 55, "max_speedup": 20},
        "long": {"width": 1920, "height": 1080, "max_seconds": 600, "max_speedup": 60},
        "fit": "blur",                   # blur = vídeo inteiro sobre fundo desfocado | crop = preenche cortando
        "font": "",                      # vazio = autodetecta
        "audio": "music",                # music | none  (áudio da impressora acelerado vira ruído)
        "music_dir": "./assets/music",   # SOMENTE músicas livres/licenciadas por você
        "music_volume": 0.15,
        "window_seconds": 4,
        "crf": 20,
    },
    "metadata": {
        "language": "pt-BR",
        "model": "claude-opus-5-5",
        "effort": "low",
        "channel_name": "",
        "default_tags": ["impressão 3d", "bambu lab", "timelapse", "3d printing"],
        "extra_notes": "",
    },
    "upload": {
        "privacy": "private",            # private | unlisted | public (projeto sem auditoria só aceita private)
        "category_id": "28",             # 28 = Ciência e tecnologia
        "contains_synthetic_media": False,
        "made_for_kids": False,
        "client_secret": "./secrets/client_secret.json",
        "token": "./secrets/token.json",
        "schedule": {"enabled": True, "timezone": "America/Sao_Paulo", "hour": 18, "per_day": 1},
    },
    "research": {
        "api_key_env": "YOUTUBE_API_KEY",
        "region": "BR",
        "language": "pt",
        "queries": [
            "impressão 3d timelapse",
            "bambu lab a1 timelapse",
            "3d printing timelapse satisfying",
            "3d print no talking",
            "bambu lab a1 print",
        ],
        "max_results_per_query": 50,
        "published_within_days": 180,
        "top_n": 30,
    },
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(path: str | Path | None) -> dict[str, Any]:
    """Lê o YAML e mescla sobre DEFAULTS. Caminhos relativos ficam relativos ao arquivo."""
    cfg = copy.deepcopy(DEFAULTS)
    base = Path.cwd()
    if path and Path(path).exists():
        p = Path(path).resolve()
        cfg = _merge(cfg, yaml.safe_load(p.read_text(encoding="utf-8")) or {})
        base = p.parent
    cfg["_base"] = str(base)
    return cfg


def resolve(cfg: dict, rel: str) -> Path:
    """Resolve um caminho relativo ao diretório do arquivo de configuração."""
    p = Path(rel).expanduser()
    return p if p.is_absolute() else Path(cfg["_base"]) / p
