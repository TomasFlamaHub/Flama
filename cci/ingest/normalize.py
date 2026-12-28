"""Normalización común: números, fechas, día comercial, sucursales y productos."""
from __future__ import annotations

import csv
import re
import unicodedata
from datetime import date, datetime, timedelta

import pandas as pd
from sqlalchemy import select

from .. import config, db


def norm_text(value) -> str:
    s = "" if value is None or (isinstance(value, float) and pd.isna(value)) else str(value)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip().lower()


def to_number(series: pd.Series, decimal: str = ".", thousands: str | None = None) -> pd.Series:
    """Convierte '$ 12.345,50' / '12345.5' / 12345 a float. Vacíos -> NaN."""
    if pd.api.types.is_numeric_dtype(series):
        return series.astype(float)
    s = series.astype(str).str.strip()
    s = s.str.replace(r"[^\d,\.\-]", "", regex=True)
    if thousands:
        s = s.str.replace(thousands, "", regex=False)
    if decimal != ".":
        s = s.str.replace(decimal, ".", regex=False)
    return pd.to_numeric(s.replace({"": None, "-": None}), errors="coerce")


def to_local_datetime(series: pd.Series, fmt: str | None = None, source_tz: str | None = None,
                      dayfirst: bool = True) -> pd.Series:
    """Parsea fechas y las lleva a la hora local del negocio (sin tz)."""
    tz = config.settings()["business"]["timezone"]
    if fmt:
        dt = pd.to_datetime(series, format=fmt, errors="coerce")
    else:
        dt = pd.to_datetime(series, dayfirst=dayfirst, errors="coerce", format="mixed")
    if getattr(dt.dt, "tz", None) is not None:
        dt = dt.dt.tz_convert(tz).dt.tz_localize(None)
    elif source_tz:
        dt = dt.dt.tz_localize(source_tz, ambiguous="NaT", nonexistent="shift_forward") \
               .dt.tz_convert(tz).dt.tz_localize(None)
    return dt


def business_date(ts: pd.Series) -> pd.Series:
    """Día comercial: los pedidos antes de la hora de corte cuentan para el día anterior."""
    cutoff = int(config.settings()["business"].get("business_day_cutoff_hour", 0))
    return (ts - pd.Timedelta(hours=cutoff)).dt.date


class BranchResolver:
    """Traduce el identificador de tienda que trae cada plataforma a la sucursal interna.

    Si la tienda no está configurada pero su nombre contiene una marca conocida (ver `match` en
    settings.yaml), se crea sola: queda en config/branches_auto.yaml y en la base.
    """

    def __init__(self) -> None:
        self._load()

    def _load(self) -> None:
        self.by_name: dict[str, str] = {}
        for b in config.all_branches():
            for key in [b["id"], b["name"], *b.get("aliases", [])]:
                self.by_name[norm_text(key)] = b["id"]
        with db.engine().connect() as conn:
            rows = conn.execute(select(db.store_map)).all()
        self.by_store = {(r.platform_id, norm_text(r.external_store_id)): r.branch_id for r in rows}

    def resolve(self, platform_id: str, value, name=None) -> str | None:
        ck = (platform_id, str(value), str(name))
        if ck in getattr(self, "_cache", {}):
            return self._cache[ck]
        out = self._resolve(platform_id, value, name)
        self.__dict__.setdefault("_cache", {})[ck] = out
        return out

    def _resolve(self, platform_id: str, value, name=None) -> str | None:
        key = norm_text(value)
        found = (self.by_store.get((platform_id, key)) or self.by_name.get(key)) if key else None
        if not found and name is not None and norm_text(name):
            found = self.by_name.get(norm_text(name))
            if found and key and key != norm_text(name):
                self._remember_store(platform_id, str(value).strip(), found)
        if not found and (name is not None or value is not None):
            found = auto_register(platform_id, str(value).strip() if key else None, str(name or value))
            if found:
                self._load()
        return found

    def _remember_store(self, platform_id: str, external_id: str, branch_id: str) -> None:
        _save_auto(store_map={"platform": platform_id, "external_store_id": external_id, "branch_id": branch_id})
        self.by_store[(platform_id, norm_text(external_id))] = branch_id


def _accent_insensitive(kw: str) -> str:
    groups = {"a": "[aáàä]", "e": "[eéèë]", "i": "[iíìï]", "o": "[oóòö]", "u": "[uúùü]", "n": "[nñ]"}
    return "".join(groups.get(ch, re.escape(ch)) for ch in norm_text(kw))


def match_brand(name: str) -> tuple[str, str] | None:
    """('rocoto', 'Ñuñoa') si el nombre contiene una marca conocida; None si no."""
    n = norm_text(name)
    best = None
    for bid, b in config.brands().items():
        for kw in b.get("match") or [b["name"]]:
            k = norm_text(kw)
            if k and re.search(rf"(^|[^a-z0-9]){re.escape(k)}([^a-z0-9]|$)", n):
                if best is None or len(k) > len(best[2]):
                    best = (bid, kw, k)
    if not best:
        return None
    raw = str(name)
    # quitar la marca y conectores del nombre para quedarse con la ubicación
    loc = re.sub(_accent_insensitive(best[1]), "", raw, flags=re.I)
    loc = unicodedata.normalize("NFKC", loc)
    for w in ["comida thai", "comida india", "comida peruana", "comida", "sushi", "pizza", "pizzeria", "poke",
              "restaurant", "restaurante", "delivery"]:
        loc = re.sub(rf"(?i)\b{w}\b", "", loc)
    loc = re.sub(r"[()\[\]]", " ", loc)
    loc = re.sub(r"\s+", " ", loc)
    loc = re.sub(r"\s*-\s*-+\s*", " - ", loc)
    loc = re.sub(r"^[\s\-–·|:,!]+|[\s\-–·|:,!]+$", "", loc).strip()
    loc = re.sub(r"^[\s\-–]+|[\s\-–]+$", "", loc.replace(" - ", " ").strip()).strip()
    return best[0], (loc or "Principal")


LOC_SYNONYMS = {"santiago centro": "santiago", "stgo centro": "santiago", "stgo": "santiago"}


def _canon_loc(loc: str) -> str:
    n = re.sub(r"[^a-z0-9 ]", " ", norm_text(loc))
    n = re.sub(r"\s+", " ", n).strip()
    return LOC_SYNONYMS.get(n, n)


def auto_register(platform_id: str, external_id: str | None, name: str) -> str | None:
    m = match_brand(name)
    if not m:
        return None
    brand_id, loc = m
    brand = config.brands()[brand_id]
    # misma marca y misma ubicación en otra plataforma = misma tienda
    for b in config.all_branches():
        if b.get("brand") == brand_id and _canon_loc(b.get("location", b["name"])) in (
                _canon_loc(loc), _canon_loc(f"{brand['name']} {loc}")):
            _save_auto(alias=(b["id"], name),
                       store_map={"platform": platform_id, "external_store_id": external_id, "branch_id": b["id"]}
                       if external_id else None)
            return b["id"]
    code = (brand.get("code") or brand_id[:3]).upper()
    slug = re.sub(r"[^A-Z0-9]", "", norm_text(loc).upper())[: 15 - len(code)] or "X"
    bid, i = f"{code}-{slug}", 2
    existing = {b["id"] for b in config.all_branches()}
    while bid in existing:
        bid = f"{code}-{slug[: 13 - len(code)]}{i}"
        i += 1
    entry = {"id": bid, "brand": brand_id, "name": f"{brand['name']} {loc}" if loc != "Principal" else brand["name"],
             "location": loc, "aliases": [name]}
    _save_auto(branch=entry, store_map={"platform": platform_id, "external_store_id": external_id, "branch_id": bid}
               if external_id else None)
    return bid


def _persist_db(branch: dict | None, alias: tuple | None) -> None:
    import json
    rows = []
    if branch:
        rows.append({"branch_id": branch["id"], "name": branch["name"], "brand_id": branch["brand"], "active": True,
                     "location": branch.get("location"),
                     "aliases": json.dumps(branch.get("aliases") or [], ensure_ascii=False)})
    if alias:
        b = next((x for x in config.all_branches() if x["id"] == alias[0]), None)
        if b:
            al = list(dict.fromkeys([*(b.get("aliases") or []), alias[1]]))
            rows.append({"branch_id": b["id"], "name": b["name"], "brand_id": b.get("brand") or config.brand_of(b["id"]),
                         "active": True, "location": b.get("location"), "aliases": json.dumps(al, ensure_ascii=False)})
    if rows:
        db.upsert(db.branch, rows)


def _save_auto(branch: dict | None = None, store_map: dict | None = None, alias: tuple | None = None) -> None:
    import yaml
    data = config._auto()
    data.setdefault("branches", [])
    data.setdefault("store_mapping", [])
    if branch:
        data["branches"].append(branch)
    if alias:
        for b in data["branches"]:
            if b["id"] == alias[0] and alias[1] not in b.setdefault("aliases", []):
                b["aliases"].append(alias[1])
        if alias[0] not in {b["id"] for b in data["branches"]}:
            src = next((x for x in config.all_branches() if x["id"] == alias[0]), None)
            if src and src["id"] not in {b["id"] for b in (config.settings().get("branches") or [])}:
                data["branches"].append({**src, "aliases": list(dict.fromkeys([*(src.get("aliases") or []),
                                                                               alias[1]]))})
    if store_map and store_map.get("external_store_id"):
        key = (store_map["platform"], str(store_map["external_store_id"]))
        if key not in {(m["platform"], str(m["external_store_id"])) for m in data["store_mapping"]}:
            data["store_mapping"].append(store_map)
            db.upsert(db.store_map, [{"platform_id": store_map["platform"],
                                      "external_store_id": str(store_map["external_store_id"]),
                                      "branch_id": store_map["branch_id"]}])
    _persist_db(branch, alias)
    with open(config.AUTO_FILE, "w", encoding="utf-8") as fh:
        fh.write("# Tiendas reconocidas automáticamente desde los reportes (por la marca en su nombre).\n"
                 "# Se puede editar: cambiar 'name' o mover un alias. No cambiar 'id'.\n")
        yaml.safe_dump(data, fh, allow_unicode=True, sort_keys=False)
    config.reload()


class ProductResolver:
    """Unifica nombres de producto entre plataformas (alias -> producto canónico).

    config/product_aliases.csv (platform,raw_name,canonical_name,category) permite
    declarar equivalencias, p.ej. 'Combo Clásico' en Rappi = 'Clásico + papas' en Justo.
    Los nombres nuevos se crean automáticamente como producto propio.
    """

    def __init__(self) -> None:
        self._load_alias_file()
        with db.engine().connect() as conn:
            self.alias = {(r.platform_id, r.raw_name): r.product_id
                          for r in conn.execute(select(db.product_alias)).all()}
            self.products = {r.name: r.product_id for r in conn.execute(select(db.product)).all()}

    def _load_alias_file(self) -> None:
        path = config.CONFIG_DIR / "product_aliases.csv"
        if not path.exists():
            return
        with open(path, encoding="utf-8") as fh:
            rows = [r for r in csv.DictReader(fh) if r.get("raw_name") and r.get("canonical_name")]
        for r in rows:
            pid = self._ensure_product(r["canonical_name"].strip(), r.get("category") or None)
            db.upsert(db.product_alias, [{"platform_id": r["platform"].strip(),
                                          "raw_name": norm_text(r["raw_name"]), "product_id": pid}])

    def _ensure_product(self, name: str, category: str | None = None) -> int:
        with db.engine().begin() as conn:
            row = conn.execute(select(db.product.c.product_id).where(db.product.c.name == name)).first()
            if row:
                return row[0]
            res = conn.execute(db.product.insert().values(name=name, category=category))
            return res.inserted_primary_key[0]

    def resolve(self, platform_id: str, raw_name: str) -> int:
        key = norm_text(raw_name)
        pid = self.alias.get((platform_id, key))
        if pid is None:
            clean = re.sub(r"\s+", " ", str(raw_name)).strip()
            pid = self.products.get(clean) or self._ensure_product(clean)
            self.products[clean] = pid
            db.upsert(db.product_alias, [{"platform_id": platform_id, "raw_name": key, "product_id": pid}])
            self.alias[(platform_id, key)] = pid
        return pid


def yesterday_business_date() -> date:
    import zoneinfo
    tz = zoneinfo.ZoneInfo(config.settings()["business"]["timezone"])
    cutoff = int(config.settings()["business"].get("business_day_cutoff_hour", 0))
    now_local = datetime.now(tz) - timedelta(hours=cutoff)
    return now_local.date() - timedelta(days=1)
