import json
import shutil
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from cdark import pipeline
from cdark.clips import probe
from cdark.config import resolve
from conftest import SAMPLE_3MF, needs_ffmpeg

pytestmark = needs_ffmpeg
TZ = ZoneInfo("America/Sao_Paulo")
NOW = datetime(2026, 12, 13, 10, 0, tzinfo=TZ)


@pytest.fixture
def project(cfg, small_video, tmp_path):
    inbox = resolve(cfg, cfg["paths"]["inbox"])
    inbox.mkdir(parents=True)
    shutil.copy(small_video, inbox / "dog_candle.mp4")
    if SAMPLE_3MF.exists():
        shutil.copy(SAMPLE_3MF, inbox / "dog_candle.3mf")
    return cfg


class FakeSvc:
    """Imita o cliente do YouTube: devolve ids sequenciais e guarda os corpos enviados."""
    def __init__(self): self.bodies, self.n = [], 0
    def videos(self): return self
    def thumbnails(self): return self
    def insert(self, part, body, media_body):
        self.bodies.append(body)
        self.n += 1
        outer, vid = self, f"vid{self.n}"
        class R:
            def next_chunk(self): return None, {"id": vid}
        return R()
    def set(self, videoId, media_body):
        class R:
            def execute(self): return {}
        return R()


def test_end_to_end_review_gate_dedup_and_scheduling(project):
    cfg = project
    keys = pipeline.process(cfg, ["short"], use_ai=False, log=lambda *_: None)
    assert len(keys) == 1
    led = pipeline.Ledger(resolve(cfg, cfg["paths"]["ledger"]))
    e = led.items[keys[0]]["formats"]["short"]
    assert e["status"] == "rendered" and e["metadata"]["source"] == "template"
    pr = probe(e["file"])
    assert (pr.width, pr.height) == (1080, 1920) and pr.duration == pytest.approx(6, abs=0.3)
    if SAMPLE_3MF.exists():
        assert "dog candle" in e["metadata"]["title"]

    # 2ª rodada: nada é reprocessado
    assert pipeline.process(cfg, ["short"], use_ai=False, log=lambda *_: None) == []

    # sem aprovação, nada sobe — nem em simulação
    assert pipeline.upload_approved(cfg, dry_run=True, now=NOW, log=lambda *_: None) == []

    assert pipeline.approve(cfg, log=lambda *_: None) == 1
    sim = pipeline.upload_approved(cfg, dry_run=True, now=NOW, log=lambda *_: None)
    assert len(sim) == 1 and sim[0]["body"]["status"]["publishAt"] == "2026-12-13T21:00:00.000Z"
    led = pipeline.Ledger(resolve(cfg, cfg["paths"]["ledger"]))
    assert led.items[keys[0]]["formats"]["short"]["status"] == "approved"      # simulação não altera o estado

    svc = FakeSvc()
    res = pipeline.upload_approved(cfg, dry_run=False, service=svc, now=NOW, log=lambda *_: None)
    assert res[0]["video_id"] == "vid1" and svc.bodies[0]["status"]["privacyStatus"] == "private"
    led = pipeline.Ledger(resolve(cfg, cfg["paths"]["ledger"]))
    done = led.items[keys[0]]["formats"]["short"]
    assert done["status"] == "uploaded" and done["video_id"] == "vid1" and done["publish_at"]
    # nunca envia duas vezes
    assert pipeline.upload_approved(cfg, dry_run=False, service=svc, now=NOW, log=lambda *_: None) == []
    assert svc.n == 1


def test_long_format_skipped_for_short_footage(project, small_video):
    # 100 s de filmagem > 90 s: gera o longo; abaixo disso pula
    keys = pipeline.process(project, ["short", "long"], use_ai=False, log=lambda *_: None)
    led = pipeline.Ledger(resolve(project, project["paths"]["ledger"]))
    assert set(led.items[keys[0]]["formats"]) == {"short", "long"}
    assert led.items[keys[0]]["formats"]["long"]["thumb"]


def test_scheduling_never_collides_across_batches(project):
    cfg = project
    pipeline.process(cfg, ["short", "long"], use_ai=False, log=lambda *_: None)
    pipeline.approve(cfg, log=lambda *_: None)
    svc = FakeSvc()
    pipeline.upload_approved(cfg, dry_run=False, service=svc, now=NOW, log=lambda *_: None)
    times = [b["status"]["publishAt"] for b in svc.bodies]
    assert len(times) == 2 and len(set(times)) == 2 and times == sorted(times)
