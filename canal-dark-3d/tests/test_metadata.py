import json
from types import SimpleNamespace

import anthropic
import httpx2 as httpx
import pytest

from cdark.metadata import _from_dict, generate, template_metadata
from cdark.threemf import PrintInfo

INFO = PrintInfo(name="dog candle", printer_model="Bambu Lab A1", nozzle_mm=0.4, layer_height_mm=0.2,
                 filaments=["PLA Matte", "PLA Basic"])
GOOD = {"title": "Dachshund em 4 cores <AMS>", "hook": "4 cores, 1 peça",
        "description": "Timelapse.\n\n#impressao3d", "tags": ["PLA", "AMS", "pla"]}
REQ = httpx.Request("POST", "https://api.anthropic.com/v1/messages")


class FakeClient:
    """Imita o mínimo do SDK. `outcome` é uma resposta ou uma exceção a levantar."""
    def __init__(self, outcome):
        self.outcome, self.calls = outcome, []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create("beta")))
        self.messages = SimpleNamespace(create=self._create("plain"))

    def _create(self, kind):
        def f(**kw):
            self.calls.append((kind, kw))
            if isinstance(self.outcome, Exception):
                raise self.outcome
            return self.outcome
        return f


def resp(text, stop="end_turn"):
    return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="thinking", thinking=""),
                                                       SimpleNamespace(type="text", text=text)])


def test_template_uses_only_known_facts(cfg):
    m = template_metadata(INFO, "short", cfg)
    assert m.source == "template" and "dog candle" in m.title and "#Shorts" in m.description
    assert "Tempo estimado" not in m.description          # desconhecido -> não aparece
    assert "Filamentos do projeto: PLA Matte, PLA Basic" in m.description


def test_from_dict_sanitizes(cfg):
    m = _from_dict({**GOOD, "title": "x" * 200}, "short", cfg, "claude")
    assert len(m.title) <= 100 and "<" not in m.title
    assert m.description.rstrip().endswith("#Shorts")
    m2 = _from_dict(GOOD, "long", cfg, "claude")
    assert "<" not in m2.title and "#Shorts" not in m2.description
    assert m2.tags.count("pla") == 1 and "impressão 3d" in m2.tags     # dedup + tags padrão


def test_from_dict_rejects_missing_fields(cfg):
    with pytest.raises(ValueError):
        _from_dict({"title": "só título"}, "short", cfg, "claude")


def test_generate_success_uses_beta_fallbacks_for_opus(cfg):
    c = FakeClient(resp("claro!\n" + json.dumps(GOOD)))
    m = generate(INFO, "short", cfg, client=c, log=lambda *_: None)
    assert m.source == "claude" and "<" not in m.title
    kind, kw = c.calls[0]
    assert kind == "beta" and kw["model"] == "claude-opus-5-5" and kw["fallbacks"] == "default"
    assert kw["betas"] == ["server-side-fallback-2026-07-01"]
    assert kw["output_config"] == {"effort": "low"} and "thinking" not in kw
    payload = json.loads(kw["messages"][0]["content"])
    assert payload["fatos_da_impressao"]["impressora"] == "Bambu Lab A1"
    assert "tempo_estimado_s" not in payload["fatos_da_impressao"]


def test_generate_other_model_uses_plain_endpoint(cfg):
    cfg["metadata"]["model"] = "claude-haiku-5-5"
    c = FakeClient(resp(json.dumps(GOOD)))
    generate(INFO, "short", cfg, client=c, log=lambda *_: None)
    assert c.calls[0][0] == "plain" and "fallbacks" not in c.calls[0][1]


@pytest.mark.parametrize("outcome", [
    anthropic.AuthenticationError("x", response=httpx.Response(401, request=REQ), body=None),
    anthropic.RateLimitError("x", response=httpx.Response(429, request=REQ), body=None),
    anthropic.InternalServerError("x", response=httpx.Response(500, request=REQ), body=None),
    anthropic.APIConnectionError(request=REQ),
    resp("isto não é JSON"),
    resp(json.dumps({"title": "incompleto"})),
    resp("{}", stop="refusal"),
])
def test_generate_falls_back_to_template_on_any_failure(cfg, outcome):
    logs = []
    m = generate(INFO, "short", cfg, client=FakeClient(outcome), log=logs.append)
    assert m.source == "template" and logs, "deve avisar o usuário que caiu no template"
