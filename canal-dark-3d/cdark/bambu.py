"""Baixa timelapses direto da Bambu Lab (A1/P1) pela rede local, via FTPS implícito (porta 990).

Requisitos na impressora: modo LAN ligado (ou Developer Mode) e o "código de acesso" (LAN access code).
O código NUNCA fica no arquivo de configuração: vai na variável de ambiente indicada em
`printer.access_code_env`.

ATENÇÃO: o certificado da impressora é autoassinado, então a verificação TLS é desligada. Isso é aceitável
somente dentro da sua rede local — não aponte este módulo para um IP de internet.

Status: lógica de listagem/baixa coberta por teste com FTP simulado; a conexão real com a impressora
ainda NÃO foi testada (este ambiente não alcança a sua rede).
"""
from __future__ import annotations

import ftplib
import os
import ssl
from pathlib import Path

VIDEO_EXT = {".mp4", ".avi", ".mov"}


class _ImplicitFTPS(ftplib.FTP_TLS):
    """FTPS implícito com reaproveitamento da sessão TLS no canal de dados (a Bambu exige)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._raw = None

    @property
    def sock(self):
        return self._raw

    @sock.setter
    def sock(self, value):
        if value is not None and not isinstance(value, ssl.SSLSocket):
            value = self.context.wrap_socket(value)
        self._raw = value

    def ntransfercmd(self, cmd, rest=None):
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            conn = self.context.wrap_socket(conn, server_hostname=self.host, session=self.sock.session)
        return conn, size


def connect(cfg: dict) -> ftplib.FTP:
    p = cfg["printer"]
    code = os.environ.get(p["access_code_env"], "")
    if not p.get("host"):
        raise RuntimeError("printer.host vazio no config.yaml (IP da impressora na rede local).")
    if not code:
        raise RuntimeError(f"Defina a variável de ambiente {p['access_code_env']} com o código de acesso LAN.")
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    ftp = _ImplicitFTPS(context=ctx)
    ftp.connect(p["host"], int(p["port"]), timeout=30)
    ftp.login(p["user"], code)
    ftp.prot_p()
    return ftp


def list_remote(ftp, remote_dir: str) -> list[tuple[str, int]]:
    """Retorna [(nome, tamanho_bytes)] dos vídeos em remote_dir."""
    out: list[tuple[str, int]] = []
    try:
        for name, facts in ftp.mlsd(remote_dir):
            if facts.get("type", "file") == "file" and Path(name).suffix.lower() in VIDEO_EXT:
                out.append((name, int(facts.get("size", 0))))
        return out
    except (ftplib.error_perm, AttributeError):
        pass
    for name in ftp.nlst(remote_dir):
        base = Path(name).name
        if Path(base).suffix.lower() in VIDEO_EXT:
            try:
                size = ftp.size(f"{remote_dir.rstrip('/')}/{base}") or 0
            except ftplib.error_perm:
                size = 0
            out.append((base, int(size)))
    return out


def download_new(ftp, cfg: dict, dest_dir: Path, seen: set[str]) -> list[Path]:
    """Baixa vídeos ainda não vistos. `seen` guarda chaves 'nome:tamanho'. Nunca apaga nada na impressora."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    got: list[Path] = []
    for rdir in cfg["printer"]["remote_dirs"]:
        for name, size in list_remote(ftp, rdir):
            key = f"{name}:{size}"
            if key in seen:
                continue
            target = dest_dir / name
            tmp = target.with_suffix(target.suffix + ".part")
            with open(tmp, "wb") as fh:
                ftp.retrbinary(f"RETR {rdir.rstrip('/')}/{name}", fh.write)
            tmp.replace(target)
            seen.add(key)
            got.append(target)
    return got
