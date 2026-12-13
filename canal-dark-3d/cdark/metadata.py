"""Título, descrição, tags e texto de abertura — gerados pela API da Claude a partir de FATOS do 3MF.

Se a API não estiver disponível (sem chave, sem rede, recusa), cai para um texto de modelo (template)
e marca `source = "template"`, para você saber que não passou pela IA.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field

from .threemf import PrintInfo

# Modelos para os quais o parâmetro server-side `fallbacks` está documentado.
FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2"}

SYSTEM = """Você escreve textos de YouTube para um canal de impressão 3D (Bambu Lab) em que o criador não aparece \
(só o timelapse da impressão, sem fala). O criador gravou o vídeo; você só escreve título, descrição e tags.

Regras:
- Use SOMENTE os fatos fornecidos. Não invente tempo de impressão, peso, resultados, preços, links, \
dados de venda, nem afirmações como "sem suportes" ou "sem falhas" se não estiverem nos fatos.
- Título: no máximo 70 caracteres, sem CAIXA ALTA total, sem os caracteres < >, sem promessas que o vídeo não cumpre.
- hook: texto curto que aparece na tela nos 3 primeiros segundos (no máximo 8 palavras).
- Descrição: 2 a 4 linhas curtas descrevendo o vídeo, depois uma lista simples com os fatos fornecidos, \
depois as hashtags. Inclua uma linha dizendo que a impressão foi feita e filmada pelo canal.
- Tags: até 12, em minúsculas, sem repetir.
- Escreva no idioma pedido.
Responda APENAS com um objeto JSON, sem markdown, com as chaves: title, hook, description, tags (lista)."""


@dataclass
class VideoMetadata:
    title: str
    hook: str
    description: str
    tags: list[str] = field(default_factory=list)
    source: str = "template"      # "claude" | "template"

    def to_dict(self) -> dict:
        return asdict(self)


def _clamp(text: str, n: int) -> str:
    text = re.sub(r"[<>]", "", text or "").strip()
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _clean_tags(tags, defaults) -> list[str]:
    seen, out = set(), []
    for t in list(tags or []) + list(defaults or []):
        t = re.sub(r"[<>#]", "", str(t)).strip().lower()
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    total, res = 0, []
    for t in out[:15]:                 # limite do YouTube: ~500 caracteres somados
        if total + len(t) + 1 > 450:
            break
        total += len(t) + 1
        res.append(t)
    return res


def _fmt_time(s: float | None) -> str:
    if not s:
        return ""
    h, m = int(s // 3600), int(s % 3600 // 60)
    return f"{h}h{m:02d}min" if h else f"{m}min"


def template_metadata(info: PrintInfo, fmt: str, cfg: dict) -> VideoMetadata:
    name = info.name or "Impressão 3D"
    printer = info.printer_model or "Bambu Lab"
    title = _clamp(f"{name} — timelapse de impressão 3D ({printer})", 100)
    lines = [f"Timelapse da impressão de “{name}” na {printer}. Impresso e filmado por mim."]
    facts = []
    if info.layer_height_mm:
        facts.append(f"• Altura de camada: {info.layer_height_mm:g} mm")
    if info.nozzle_mm:
        facts.append(f"• Bico: {info.nozzle_mm:g} mm")
    if info.filaments:
        facts.append("• Filamentos do projeto: " + ", ".join(dict.fromkeys(info.filaments)))
    if info.est_time_s:
        facts.append(f"• Tempo estimado: {_fmt_time(info.est_time_s)}")
    tags_line = "#impressao3d #bambulab" + (" #Shorts" if fmt == "short" else "")
    desc = "\n".join(lines + [""] + facts + ["", tags_line]).strip()
    return VideoMetadata(title=title, hook=_clamp(name, 40), description=desc,
                         tags=_clean_tags([], cfg["metadata"]["default_tags"]), source="template")


def _parse_json(text: str) -> dict:
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b <= a:
        raise ValueError("resposta sem objeto JSON")
    return json.loads(text[a : b + 1])


def _from_dict(d: dict, fmt: str, cfg: dict, source: str) -> VideoMetadata:
    for k in ("title", "hook", "description"):
        if not isinstance(d.get(k), str) or not d[k].strip():
            raise ValueError(f"campo ausente/ inválido: {k}")
    desc = d["description"].strip()
    if fmt == "short" and "#shorts" not in desc.lower():
        desc += "\n#Shorts"
    return VideoMetadata(
        title=_clamp(d["title"], 100),
        hook=_clamp(d["hook"], 60),
        description=_clamp(desc, 4900),
        tags=_clean_tags(d.get("tags"), cfg["metadata"]["default_tags"]),
        source=source,
    )


def generate(info: PrintInfo, fmt: str, cfg: dict, client=None, log=print) -> VideoMetadata:
    """Gera os metadados com a Claude; em qualquer falha devolve o template (e avisa)."""
    import anthropic

    m = cfg["metadata"]
    user = {
        "idioma": m["language"],
        "formato": "Short vertical (até 60 s)" if fmt == "short" else "vídeo horizontal",
        "canal": m.get("channel_name") or "(sem nome definido)",
        "fatos_da_impressao": info.facts(),
        "aviso": "filamentos e cores são os configurados no projeto e podem incluir slots do AMS que "
                 "não foram usados nesta peça; não afirme que todos foram usados.",
        "observacoes_do_criador": m.get("extra_notes") or "",
    }
    try:
        client = client or anthropic.Anthropic()
        kwargs = dict(
            model=m["model"],
            max_tokens=16000,
            system=SYSTEM,
            output_config={"effort": m.get("effort", "low")},
            messages=[{"role": "user", "content": json.dumps(user, ensure_ascii=False)}],
        )
        if m["model"] in FALLBACK_MODELS:
            resp = client.beta.messages.create(
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
        else:
            resp = client.messages.create(**kwargs)
        if resp.stop_reason == "refusal":
            raise RuntimeError("a API recusou a solicitação (stop_reason=refusal)")
        text = "".join(b.text for b in resp.content if b.type == "text")
        return _from_dict(_parse_json(text), fmt, cfg, "claude")
    except anthropic.AuthenticationError:
        log("  ! Claude: credencial inválida/ausente — usando template. (ANTHROPIC_API_KEY ou `ant auth login`)")
    except anthropic.RateLimitError:
        log("  ! Claude: limite de requisições — usando template.")
    except anthropic.APIConnectionError:
        log("  ! Claude: sem conexão — usando template.")
    except anthropic.APIStatusError as e:
        log(f"  ! Claude: erro {e.status_code} — usando template.")
    except TypeError as e:
        if "authentication" in str(e).lower():        # o SDK levanta TypeError quando não acha credencial
            log("  ! Claude: sem credencial — usando template. (defina ANTHROPIC_API_KEY ou rode `ant auth login`)")
        else:
            raise
    except (ValueError, RuntimeError, json.JSONDecodeError) as e:
        log(f"  ! Claude: resposta inutilizável ({e}) — usando template.")
    return template_metadata(info, fmt, cfg)
