"""Carga de configuración (settings.yaml + variables de entorno)."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = Path(os.environ.get("CCI_CONFIG_DIR", ROOT / "config"))
DATA_DIR = Path(os.environ.get("CCI_DATA_DIR", ROOT / "data"))

PLATFORMS = ("justo", "rappi", "ubereats", "pedidosya")


@lru_cache(maxsize=1)
def settings() -> dict:
    with open(CONFIG_DIR / "settings.yaml", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _db_has_orders(db_file: Path) -> bool:
    import sqlite3
    try:
        with sqlite3.connect(db_file) as c:
            return c.execute("SELECT COUNT(*) FROM orders").fetchone()[0] > 0
    except Exception:
        return False


def _restore_from_gz(gz: Path, db_file: Path) -> None:
    """Descomprime la base si no existe, si está vacía o si el .gz del repositorio cambió."""
    import gzip
    import hashlib
    import shutil
    marker = db_file.with_suffix(".gz.sha256")
    digest = hashlib.sha256(gz.read_bytes()).hexdigest()
    previous = marker.read_text().strip() if marker.exists() else None
    if previous == digest and db_file.exists():
        return
    if previous is None and db_file.exists() and _db_has_orders(db_file):
        marker.write_text(digest)   # base local con datos: no se pisa
        return
    tmp = db_file.with_suffix(".tmp")
    with gzip.open(gz, "rb") as src, open(tmp, "wb") as dst:
        shutil.copyfileobj(src, dst)
    tmp.replace(db_file)
    marker.write_text(digest)


def database_url() -> str:
    """Postgres en producción (Supabase/Neon). SQLite local por defecto."""
    url = os.environ.get("DATABASE_URL")
    if url:
        # Supabase/Heroku entregan postgres://; SQLAlchemy requiere postgresql+psycopg://
        if url.startswith("postgres://"):
            url = "postgresql+psycopg://" + url[len("postgres://"):]
        elif url.startswith("postgresql://"):
            url = "postgresql+psycopg://" + url[len("postgresql://"):]
        return url
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    db_file = DATA_DIR / "cci.db"
    # En el panel publicado la base viaja comprimida (cci.db.gz, en data/ o en la raíz del repo).
    gz = next((g for g in (DATA_DIR / "cci.db.gz", ROOT / "cci.db.gz") if g.exists()), None)
    if gz:
        _restore_from_gz(gz, db_file)
    return f"sqlite:///{db_file}"


AUTO_FILE = Path(os.environ.get("CCI_AUTO_FILE", CONFIG_DIR / "branches_auto.yaml"))


def _auto() -> dict:
    if AUTO_FILE.exists():
        with open(AUTO_FILE, encoding="utf-8") as fh:
            return yaml.safe_load(fh) or {}
    return {}


def all_branches(include_db: bool = True) -> list[dict]:
    """Tiendas de settings.yaml + las reconocidas automáticamente (archivo y base de datos).

    En la nube el archivo config/branches_auto.yaml se pierde al reiniciar el panel; la base no.
    """
    return list(_branches_cached(include_db))


@lru_cache(maxsize=2)
def _branches_cached(include_db: bool) -> tuple:
    out = list(settings().get("branches") or []) + list(_auto().get("branches") or [])
    if include_db:
        out += _db_branches({b["id"] for b in out})
    return tuple(out)


def _db_branches(known: set) -> list[dict]:
    import json
    try:
        from . import db
        df = db.read_df("SELECT branch_id, name, brand_id, location, aliases FROM branch")
    except Exception:
        return []
    extra = []
    for r in df.itertuples():
        if r.branch_id in known or not r.brand_id:
            continue
        try:
            al = json.loads(r.aliases) if isinstance(r.aliases, str) and r.aliases else []
        except ValueError:
            al = []
        extra.append({"id": r.branch_id, "brand": r.brand_id, "name": r.name,
                      "location": r.location or r.name, "aliases": al})
    return extra


def auto_store_mapping() -> list[dict]:
    return list(_auto().get("store_mapping") or [])


def reload() -> None:
    settings.cache_clear()
    _branches_cached.cache_clear()


def branch_names() -> dict[str, str]:
    return {b["id"]: b["name"] for b in all_branches()}


def platform_names() -> dict[str, str]:
    return {k: v["name"] for k, v in settings()["platforms"].items()}


def brands() -> dict[str, dict]:
    """{brand_id: {name, platforms, code, match}}. Sin marcas configuradas = una marca única."""
    bs = settings().get("brands") or [{"id": "default", "name": settings()["business"]["name"],
                                        "platforms": list(PLATFORMS)}]
    return {b["id"]: b for b in bs}


def groups() -> dict[str, dict]:
    return {g["id"]: g for g in (settings().get("groups") or [])}


def brand_of(branch_id: str | None) -> str | None:
    if branch_id is None:
        return None
    for b in all_branches():
        if b["id"] == branch_id:
            return b.get("brand", next(iter(brands())))
    return None


def branches_of(brand_id: str | list | None) -> list[str]:
    """Tiendas de una marca, de una lista de marcas, o todas (None)."""
    want = None if brand_id is None else ({brand_id} if isinstance(brand_id, str) else set(brand_id))
    return [b["id"] for b in all_branches()
            if want is None or b.get("brand", next(iter(brands()))) in want]
