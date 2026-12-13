"""Upload para o YouTube (Data API v3, upload resumável) com agendamento.

IMPORTANTE (regras do YouTube, conforme trechos da documentação oficial do Google vistos em busca em
13/12/2026 — não li as páginas completas; confirme na documentação antes de depender delas):
- Projetos de API NÃO verificados (criados após 28/07/2020) têm os vídeos enviados forçados para PRIVADO
  até passar na auditoria de conformidade. Para poucos vídeos/semana dá para publicar manualmente no
  YouTube Studio; para automação completa é preciso solicitar a auditoria.
- A cota diária padrão é de 10.000 unidades; o custo de `videos.insert` aparece com valores diferentes
  nas páginas oficiais (100, 1.600 ou "1 unidade em balde próprio"). Confira no seu Console antes de
  planejar volume.
"""
from __future__ import annotations

import random
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import resolve
from .metadata import VideoMetadata

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
RETRIABLE = {500, 502, 503, 504}


def build_body(meta: VideoMetadata, cfg: dict, publish_at: datetime | None) -> dict:
    u = cfg["upload"]
    status = {
        "privacyStatus": u["privacy"],
        "selfDeclaredMadeForKids": bool(u["made_for_kids"]),
        "containsSyntheticMedia": bool(u["contains_synthetic_media"]),
    }
    if publish_at is not None:
        # publishAt exige privacyStatus=private; o YouTube publica sozinho na data.
        status["privacyStatus"] = "private"
        status["publishAt"] = publish_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return {
        "snippet": {
            "title": meta.title,
            "description": meta.description,
            "tags": meta.tags,
            "categoryId": str(u["category_id"]),
        },
        "status": status,
    }


def next_slots(cfg: dict, taken: list[datetime], n: int, now: datetime | None = None) -> list[datetime]:
    """Próximos `n` horários livres (`per_day` por dia, a partir de `hour`), depois do último já agendado."""
    s = cfg["upload"]["schedule"]
    tz = ZoneInfo(s["timezone"])
    now = (now or datetime.now(tz)).astimezone(tz)
    per_day, hour = int(s["per_day"]), int(s["hour"])
    taken_local = sorted(t.astimezone(tz) for t in taken)
    start_day = now.date()
    if taken_local:
        start_day = max(start_day, taken_local[-1].date())
    slots: list[datetime] = []
    day = start_day
    taken_set = {t.replace(second=0, microsecond=0) for t in taken_local}
    while len(slots) < n:
        for k in range(per_day):
            # espaça os vídeos do mesmo dia em 3 h
            cand = datetime(day.year, day.month, day.day, hour, 0, tzinfo=tz) + timedelta(hours=3 * k)
            if cand > now + timedelta(minutes=15) and cand not in taken_set:
                slots.append(cand)
                if len(slots) == n:
                    break
        day += timedelta(days=1)
    return slots


def get_service(cfg: dict):
    """Autoriza (navegador, 1ª vez) e devolve o cliente da API. Importa as libs do Google sob demanda."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    secret = resolve(cfg, cfg["upload"]["client_secret"])
    token = resolve(cfg, cfg["upload"]["token"])
    creds = None
    if token.exists():
        creds = Credentials.from_authorized_user_file(str(token), SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not secret.exists():
                raise FileNotFoundError(
                    f"{secret} não existe. Crie uma credencial OAuth 'App para computador' no Google Cloud "
                    "Console (API YouTube Data v3 ativada) e salve o JSON nesse caminho.")
            creds = InstalledAppFlow.from_client_secrets_file(str(secret), SCOPES).run_local_server(port=0)
        token.parent.mkdir(parents=True, exist_ok=True)
        token.write_text(creds.to_json(), encoding="utf-8")
        try:
            token.chmod(0o600)
        except OSError:
            pass
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def upload_video(service, path: Path, body: dict, thumbnail: Path | None = None,
                 log=print, sleep=time.sleep) -> str:
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    media = MediaFileUpload(str(path), chunksize=8 * 1024 * 1024, resumable=True, mimetype="video/mp4")
    req = service.videos().insert(part="snippet,status", body=body, media_body=media)
    resp, attempt = None, 0
    while resp is None:
        try:
            status, resp = req.next_chunk()
            if status:
                log(f"    enviando… {int(status.progress() * 100)}%")
        except HttpError as e:
            if e.resp.status in RETRIABLE and attempt < 8:
                attempt += 1
                wait = min(60, 2 ** attempt) + random.random()
                log(f"    erro {e.resp.status}, nova tentativa em {wait:.0f}s")
                sleep(wait)
            else:
                raise
    vid = resp["id"]
    if thumbnail and thumbnail.exists():
        try:
            service.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(thumbnail))).execute()
        except HttpError as e:      # miniatura personalizada exige canal verificado
            log(f"    (miniatura não aplicada: HTTP {e.resp.status})")
    return vid
