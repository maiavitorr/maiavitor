import json
from datetime import datetime, timezone

import pytest

from cdark.research import QuotaExceeded, YouTubeAPI, collect, dark_score, parse_duration, write_reports

NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)


def fake_http(url, headers):
    assert headers == {"x-goog-api-key": "KEY"} and "KEY" not in url      # chave só no header
    if "/search?" in url:
        return {"items": [{"id": {"videoId": "v1"}}, {"id": {"videoId": "v2"}}]}
    if "/videos?" in url:
        return {"items": [
            {"id": "v1", "snippet": {"title": "Satisfying 3D print timelapse", "description": "no talking",
                                     "channelId": "c1", "channelTitle": "Dark1", "publishedAt": "2026-12-03T00:00:00Z"},
             "contentDetails": {"duration": "PT45S"}, "statistics": {"viewCount": "100000", "likeCount": "900"}},
            {"id": "v2", "snippet": {"title": "My vlog: unboxing the printer", "description": "",
                                     "channelId": "c2", "channelTitle": "Vlogger", "publishedAt": "2026-11-13T00:00:00Z"},
             "contentDetails": {"duration": "PT12M5S"}, "statistics": {"viewCount": "5000"}}]}
    if "/channels?" in url:
        return {"items": [{"id": "c1", "snippet": {"description": "timelapse only"}, "statistics": {"subscriberCount": "2000"}},
                          {"id": "c2", "snippet": {"description": ""}, "statistics": {"hiddenSubscriberCount": True}}]}
    raise AssertionError(url)


def test_parse_duration():
    assert parse_duration("PT45S") == 45 and parse_duration("PT12M5S") == 725
    assert parse_duration("PT1H2M3S") == 3723 and parse_duration("") == 0


def test_dark_score_orders_sensibly():
    assert dark_score("Satisfying timelapse no talking", 40) > 70
    assert dark_score("my vlog review unboxing", 600) < 20


def test_collect_and_quota(cfg):
    cfg["research"]["queries"] = ["q1"]
    api = YouTubeAPI("KEY", http_get=fake_http)
    rows = {r.video_id: r for r in collect(api, cfg, now=NOW, log=lambda *_: None)}
    assert api.used == 100 + 1 + 1                                   # 1 search + 1 videos + 1 channels
    r1, r2 = rows["v1"], rows["v2"]
    assert r1.subs == 2000 and r1.outlier == 50.0 and r1.is_short and r1.age_days == 10.0
    assert r1.views_per_day == 10000.0 and r1.dark_score >= 50
    assert r2.subs is None and r2.outlier is None and r2.dark_score < 50   # inscritos ocultos -> sem outlier


def test_quota_budget_is_enforced():
    api = YouTubeAPI("KEY", http_get=fake_http, quota_budget=150)
    api.call("search", q="a")
    with pytest.raises(QuotaExceeded):
        api.call("search", q="b")


def test_reports_written(cfg, tmp_path):
    cfg["research"]["queries"] = ["q1"]
    api = YouTubeAPI("KEY", http_get=fake_http)
    rows = collect(api, cfg, now=NOW, log=lambda *_: None)
    files = write_reports(rows, tmp_path / "out", 10, api.used)
    md = files["report"].read_text(encoding="utf-8")
    assert "Satisfying 3D print timelapse" in md and "50×" in md and "vlog" not in md.lower().split("## canais")[0]
    assert files["csv"].read_text(encoding="utf-8").count("\n") == 3
