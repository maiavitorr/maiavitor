"""Pesquisa de mercado no YouTube (Data API v3): o que performa acima do tamanho do canal.

Roda na SUA máquina (ou onde youtube/googleapis estiverem liberados) com uma chave de API
gratuita em YOUTUBE_API_KEY. Custos de cota: search.list = 100 un.; videos.list/channels.list = 1 un.
(cota padrão: 10.000 un./dia -> ~90 buscas).

"dark_score" é uma HEURÍSTICA por palavras no título/descrição — indica, não prova. Abra os vídeos
do topo e confirme à mão se o criador realmente não aparece/fala.
"""
from __future__ import annotations

import csv
import json
import re
import urllib.parse
import urllib.request
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

API = "https://www.googleapis.com/youtube/v3"
COST = {"search": 100, "videos": 1, "channels": 1}

POS = ["timelapse", "time-lapse", "time lapse", "asmr", "satisfying", "satisfatório", "satisfatorio",
       "no talking", "no commentary", "sem fala", "sem voz", "relaxing", "relaxante", "speed print"]
NEG = ["vlog", "review", "unboxing", "tutorial", "tips", "dicas", "how to", "como fazer", "reaction",
       "i tried", "eu testei", "my first", "meu primeiro", "q&a", "podcast", "live"]


def parse_duration(iso: str) -> int:
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not m:
        return 0
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


def dark_score(text: str, duration_s: int) -> int:
    t = text.lower()
    score = 40 + 15 * sum(k in t for k in POS) - 15 * sum(k in t for k in NEG)
    if duration_s and duration_s <= 60:
        score += 5
    return max(0, min(100, score))


class QuotaExceeded(RuntimeError):
    pass


class YouTubeAPI:
    def __init__(self, api_key: str, http_get=None, quota_budget: int = 9000):
        self.key = api_key
        self._get = http_get or self._default_get
        self.used = 0
        self.budget = quota_budget

    @staticmethod
    def _default_get(url: str, headers: dict) -> dict:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as r:     # noqa: S310 (URL fixa https)
            return json.loads(r.read().decode("utf-8"))

    def call(self, resource: str, **params) -> dict:
        cost = COST[resource]
        if self.used + cost > self.budget:
            raise QuotaExceeded(f"orçamento de cota ({self.budget}) atingido; usado {self.used}")
        url = f"{API}/{resource}?{urllib.parse.urlencode(params)}"
        data = self._get(url, {"x-goog-api-key": self.key})    # chave no header: não vaza em logs de URL
        self.used += cost
        return data


def _chunks(seq, n):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


@dataclass
class Row:
    video_id: str
    title: str
    channel_id: str
    channel: str
    subs: int | None
    views: int
    likes: int
    age_days: float
    views_per_day: float
    outlier: float | None       # views / inscritos
    duration_s: int
    is_short: bool
    dark_score: int
    query: str
    url: str


def collect(api: YouTubeAPI, cfg: dict, now: datetime | None = None, log=print) -> list[Row]:
    r = cfg["research"]
    now = now or datetime.now(timezone.utc)
    after = (now - timedelta(days=int(r["published_within_days"]))).strftime("%Y-%m-%dT%H:%M:%SZ")

    found: dict[str, str] = {}      # video_id -> query
    for q in r["queries"]:
        try:
            res = api.call("search", part="snippet", type="video", q=q, order="viewCount",
                           maxResults=min(50, int(r["max_results_per_query"])), publishedAfter=after,
                           regionCode=r["region"], relevanceLanguage=r["language"], safeSearch="strict")
        except QuotaExceeded as e:
            log(f"  ! {e}")
            break
        for it in res.get("items", []):
            found.setdefault(it["id"]["videoId"], q)
        log(f"  busca “{q}”: {len(res.get('items', []))} resultados (cota usada: {api.used})")

    vids: dict[str, dict] = {}
    for chunk in _chunks(list(found), 50):
        res = api.call("videos", part="snippet,contentDetails,statistics", id=",".join(chunk))
        for v in res.get("items", []):
            vids[v["id"]] = v
    chans: dict[str, dict] = {}
    for chunk in _chunks(sorted({v["snippet"]["channelId"] for v in vids.values()}), 50):
        res = api.call("channels", part="snippet,statistics", id=",".join(chunk))
        for c in res.get("items", []):
            chans[c["id"]] = c

    rows: list[Row] = []
    for vid, v in vids.items():
        sn, st = v["snippet"], v.get("statistics", {})
        ch = chans.get(sn["channelId"], {})
        cst = ch.get("statistics", {})
        subs = None if cst.get("hiddenSubscriberCount") else int(cst.get("subscriberCount", 0) or 0) or None
        views = int(st.get("viewCount", 0) or 0)
        pub = datetime.fromisoformat(sn["publishedAt"].replace("Z", "+00:00"))
        age = max((now - pub).total_seconds() / 86400, 0.5)
        dur = parse_duration(v["contentDetails"].get("duration", ""))
        blob = " ".join([sn.get("title", ""), sn.get("description", "")[:600],
                         ch.get("snippet", {}).get("description", "")[:600]])
        rows.append(Row(
            video_id=vid, title=sn["title"], channel_id=sn["channelId"], channel=sn.get("channelTitle", ""),
            subs=subs, views=views, likes=int(st.get("likeCount", 0) or 0), age_days=round(age, 1),
            views_per_day=round(views / age, 1), outlier=round(views / subs, 2) if subs else None,
            duration_s=dur, is_short=0 < dur <= 60, dark_score=dark_score(blob, dur),
            query=found[vid], url=f"https://www.youtube.com/watch?v={vid}",
        ))
    return rows


def write_reports(rows: list[Row], out_dir: Path, top_n: int, quota_used: int) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "videos.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(asdict(rows[0]).keys()) if rows else ["empty"])
        w.writeheader()
        for r in rows:
            w.writerow(asdict(r))

    cand = [r for r in rows if r.dark_score >= 50 and r.outlier is not None]
    top = sorted(cand, key=lambda r: r.outlier, reverse=True)[:top_n]
    by_ch: dict[str, list[Row]] = defaultdict(list)
    for r in cand:
        by_ch[r.channel].append(r)
    ch_rows = sorted(by_ch.items(), key=lambda kv: sum(r.views for r in kv[1]), reverse=True)[:15]

    md = [f"# Pesquisa YouTube — canais dark de impressão 3D",
          f"_Gerado em {datetime.now().strftime('%d/%m/%Y %H:%M')} · cota usada: {quota_used} un. · "
          f"{len(rows)} vídeos analisados · `dark_score` é heurística: confirme manualmente._", "",
          "## Vídeos que mais superam o tamanho do canal (views ÷ inscritos)", "",
          "| # | Vídeo | Canal | Inscritos | Views | Views/dia | Outlier | Dur. | Dark |",
          "|--:|---|---|--:|--:|--:|--:|--:|--:|"]
    for i, r in enumerate(top, 1):
        md.append(f"| {i} | [{r.title[:60]}]({r.url}) | {r.channel[:28]} | {r.subs:,} | {r.views:,} | "
                  f"{r.views_per_day:,.0f} | {r.outlier:g}× | {r.duration_s}s | {r.dark_score} |")
    md += ["", "## Canais com mais views entre os candidatos", "",
           "| Canal | Vídeos no recorte | Views somadas | Inscritos |", "|---|--:|--:|--:|"]
    for name, rs in ch_rows:
        md.append(f"| {name[:35]} | {len(rs)} | {sum(r.views for r in rs):,} | {rs[0].subs:,} |")
    md_path = out_dir / "report.md"
    md_path.write_text("\n".join(md) + "\n", encoding="utf-8")
    return {"csv": csv_path, "report": md_path}
