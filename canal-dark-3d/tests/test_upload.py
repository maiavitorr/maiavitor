from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from googleapiclient.errors import HttpError
import httplib2

from cdark.metadata import VideoMetadata
from cdark.upload import build_body, next_slots, upload_video

TZ = ZoneInfo("America/Sao_Paulo")
META = VideoMetadata("Título", "gancho", "desc #Shorts", ["a", "b"], "claude")


def test_body_scheduled_is_private_with_utc_publish_at(cfg):
    cfg["upload"]["privacy"] = "public"
    slot = datetime(2026, 12, 20, 18, 0, tzinfo=TZ)
    b = build_body(META, cfg, slot)
    assert b["status"]["privacyStatus"] == "private"           # exigência da API para publishAt
    assert b["status"]["publishAt"] == "2026-12-20T21:00:00.000Z"
    assert b["status"]["containsSyntheticMedia"] is False and b["status"]["selfDeclaredMadeForKids"] is False
    assert b["snippet"]["categoryId"] == "28" and b["snippet"]["tags"] == ["a", "b"]


def test_body_without_schedule_keeps_configured_privacy(cfg):
    b = build_body(META, cfg, None)
    assert b["status"]["privacyStatus"] == "private" and "publishAt" not in b["status"]


def test_slots_skip_past_and_respect_per_day(cfg):
    cfg["upload"]["schedule"].update(per_day=2, hour=18)
    now = datetime(2026, 12, 13, 19, 0, tzinfo=TZ)              # 18:00 de hoje já passou
    s = next_slots(cfg, [], 3, now)
    assert [x.strftime("%d %H:%M") for x in s] == ["13 21:00", "14 18:00", "14 21:00"]


def test_slots_continue_after_last_taken(cfg):
    now = datetime(2026, 12, 13, 10, 0, tzinfo=TZ)
    taken = [datetime(2026, 12, 15, 18, 0, tzinfo=TZ)]
    s = next_slots(cfg, taken, 2, now)
    assert [x.strftime("%d %H") for x in s] == ["16 18", "17 18"]


class FakeReq:
    def __init__(self, script): self.script = list(script)
    def next_chunk(self):
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


class FakeService:
    def __init__(self, script): self.req, self.body = FakeReq(script), None
    def videos(self): return self
    def insert(self, part, body, media_body):
        self.body = body
        return self.req
    def thumbnails(self): return self


def test_upload_retries_on_503_then_succeeds(tmp_path):
    f = tmp_path / "v.mp4"; f.write_bytes(b"x" * 10)
    err = HttpError(httplib2.Response({"status": 503}), b"")
    svc = FakeService([err, err, (None, {"id": "abc123"})])
    sleeps = []
    vid = upload_video(svc, f, {"snippet": {}}, log=lambda *_: None, sleep=sleeps.append)
    assert vid == "abc123" and len(sleeps) == 2


def test_upload_does_not_retry_on_403(tmp_path):
    f = tmp_path / "v.mp4"; f.write_bytes(b"x")
    err = HttpError(httplib2.Response({"status": 403}), b"quotaExceeded")
    with pytest.raises(HttpError):
        upload_video(FakeService([err]), f, {}, log=lambda *_: None, sleep=lambda s: None)
