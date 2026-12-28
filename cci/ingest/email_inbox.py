"""Descarga de reportes adjuntos desde un buzón de correo dedicado (IMAP, solo lectura).

Uso típico: un correo exclusivo (p.ej. reportes@tunegocio.cl) que recibe los
reportes programados de las plataformas, o al que el equipo reenvía los archivos.
El proceso diario descarga los adjuntos CSV/Excel a data/inbox y los marca como leídos.

Variables de entorno: IMAP_HOST, IMAP_USER, IMAP_PASSWORD, IMAP_FOLDER (INBOX),
IMAP_ALLOWED_SENDERS (lista separada por comas; vacío = cualquiera).
"""
from __future__ import annotations

import email
import email.utils
import imaplib
import os
import re
from email.header import decode_header
from pathlib import Path

from .. import config

ALLOWED_EXT = {".csv", ".xlsx", ".xls", ".zip"}
# Algunos portales (p.ej. Uber) mandan el reporte programado como LINK de descarga en vez de adjunto.
LINK_RX = re.compile(r"https://[^\s\"'<>]+", re.I)
LINK_HINTS = ("report", "download", "descarga", "export", ".csv", ".zip", "amazonaws", "storage.googleapis")


def _unique(dest: Path, name: str) -> Path:
    safe = re.sub(r"[^\w.\-áéíóúñÁÉÍÓÚÑ ]", "_", Path(name).name) or "reporte"
    target, i = dest / safe, 1
    while target.exists():
        target = dest / f"{Path(safe).stem}_{i}{Path(safe).suffix}"
        i += 1
    return target


def _download_links(msg, dest: Path) -> list[str]:
    """Baja los links de reportes del cuerpo del correo (solo si responden un CSV, Excel o ZIP sin login)."""
    import requests
    bodies = []
    for part in msg.walk():
        if part.get_content_type() in ("text/plain", "text/html") and not part.get_filename():
            try:
                bodies.append(part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace"))
            except Exception:
                pass
    links = {u.rstrip(").,;").replace("&amp;", "&") for b in bodies for u in LINK_RX.findall(b)}
    saved = []
    for url in sorted(links):
        if not any(h in url.lower() for h in LINK_HINTS):
            continue
        try:
            r = requests.get(url, timeout=60, allow_redirects=True)
        except requests.RequestException:
            continue
        if r.status_code != 200 or not r.content:
            continue
        head, ctype = r.content[:4], r.headers.get("content-type", "").lower()
        name = ""
        cd = r.headers.get("content-disposition", "")
        m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', cd)
        if m:
            name = requests.utils.unquote(m.group(1))
        if not name:
            name = Path(requests.utils.urlparse(r.url).path).name
        ext = Path(name).suffix.lower()
        if head.startswith(b"PK") and ext not in (".xlsx", ".zip"):
            ext = ".zip"
        elif "csv" in ctype or (ext == "" and b"," in r.content[:500] and b"<html" not in r.content[:500].lower()):
            ext = ".csv"
        if ext not in ALLOWED_EXT or "text/html" in ctype:
            continue   # página de login u otra cosa que no es un reporte
        target = _unique(dest, (Path(name).stem or "reporte_link") + ext)
        target.write_bytes(r.content)
        saved.append(target.name)
    return saved


def _decode(value: str | None) -> str:
    if not value:
        return ""
    parts = []
    for text, enc in decode_header(value):
        parts.append(text.decode(enc or "utf-8", "replace") if isinstance(text, bytes) else text)
    return "".join(parts)


def fetch_attachments(dest: Path | None = None) -> list[str]:
    host, user, pwd = (os.environ.get(k) for k in ("IMAP_HOST", "IMAP_USER", "IMAP_PASSWORD"))
    if not (host and user and pwd):
        return []
    dest = dest or config.DATA_DIR / "inbox"
    dest.mkdir(parents=True, exist_ok=True)
    allowed = {s.strip().lower() for s in os.environ.get("IMAP_ALLOWED_SENDERS", "").split(",") if s.strip()}
    saved = []
    with imaplib.IMAP4_SSL(host) as M:
        M.login(user, pwd)
        M.select(os.environ.get("IMAP_FOLDER", "INBOX"))
        _, data = M.search(None, "UNSEEN")
        for num in data[0].split():
            _, msg_data = M.fetch(num, "(RFC822)")
            msg = email.message_from_bytes(msg_data[0][1])
            sender = email.utils.parseaddr(msg.get("From"))[1].lower()
            if allowed and sender not in allowed:
                continue
            got = []
            for part in msg.walk():
                fname = _decode(part.get_filename())
                if not fname or Path(fname).suffix.lower() not in ALLOWED_EXT:
                    continue
                target = _unique(dest, fname)
                target.write_bytes(part.get_payload(decode=True))
                got.append(target.name)
            if not got:
                got = _download_links(msg, dest)
            saved += got
            M.store(num, "+FLAGS", "\\Seen")
    return saved
