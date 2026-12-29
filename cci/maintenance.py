"""Mantenimiento de tiendas: diagnóstico y unión de tiendas duplicadas.

Una tienda puede quedar duplicada cuando un reporte la nombra distinto (p. ej. "Kobo Sushi - El Golf" y
"Tobalaba") y se registró sola como tienda nueva. Unirla mueve todos sus datos a la tienda correcta, guarda
el nombre como alias (para que las próximas cargas caigan en la correcta) y elimina la duplicada.
"""
from __future__ import annotations

import json

import pandas as pd
from sqlalchemy import and_, delete, exists, select, update
from sqlalchemy.sql import alias as sql_alias

from . import config, db


def store_inventory(brand_id: str) -> pd.DataFrame:
    """Tiendas de la marca con su origen, nombres conocidos y cuántos datos tiene cada una por tabla."""
    configured = {b["id"] for b in (config.settings().get("branches") or [])}
    rows = []
    for b in config.all_branches():
        if (b.get("brand") or config.brand_of(b["id"])) != brand_id:
            continue
        o = db.read_df(f"SELECT platform_id, COUNT(*) n, MIN(business_date) a, MAX(business_date) z FROM orders "
                       f"WHERE branch_id = '{_q(b['id'])}' GROUP BY platform_id")
        other = {}
        for t in ("store_day", "funnel_period", "campaigns", "ad_spend", "costs"):
            other[t] = int(db.read_df(f"SELECT COUNT(*) n FROM {t} WHERE branch_id = '{_q(b['id'])}'")["n"].iloc[0])
        rows.append({
            "ID": b["id"], "Tienda": b["name"], "Origen": "configurada" if b["id"] in configured else "automática",
            "Nombres conocidos": ", ".join(b.get("aliases") or []),
            "Pedidos": ", ".join(f"{r.platform_id}: {int(r.n)} ({str(r.a)[:10]} a {str(r.z)[:10]})"
                                 for r in o.itertuples()) or "—",
            "Días operación": other["store_day"], "Embudos": other["funnel_period"],
            "Filas Ads": other["campaigns"] + other["ad_spend"], "Costos": other["costs"]})
    return pd.DataFrame(rows)


def _q(s: str) -> str:
    return str(s).replace("'", "''")


def merge_branch(dup: str, target: str) -> dict:
    """Mueve todos los datos de `dup` a `target`, agrega sus nombres como alias de `target` y elimina `dup`.
    Si una fila de `dup` choca con una de `target` (mismo dato cargado dos veces) se conserva la de `target`."""
    if dup == target:
        raise ValueError("Elige dos tiendas distintas")
    configured = {b["id"] for b in (config.settings().get("branches") or [])}
    if dup in configured:
        raise ValueError("La tienda a eliminar está en la configuración principal; solo se unen tiendas automáticas")
    allb = {b["id"]: b for b in config.all_branches()}
    if dup not in allb or target not in allb:
        raise ValueError("Tienda no encontrada")
    if (allb[dup].get("brand") or config.brand_of(dup)) != (allb[target].get("brand") or config.brand_of(target)):
        raise ValueError("Solo se pueden unir tiendas de la misma marca")
    moved, dropped = {}, {}
    eng = db.engine()
    with eng.begin() as conn:
        for t in db.metadata.sorted_tables:
            if "branch_id" not in t.c or t.name == "branch":
                continue
            pk = [c for c in t.primary_key.columns]
            if t.c.branch_id in pk and len(pk) > 1:
                other = sql_alias(t)
                cond = and_(other.c.branch_id == target,
                            *[other.c[c.name] == t.c[c.name] for c in pk if c.name != "branch_id"])
                r = conn.execute(delete(t).where(and_(t.c.branch_id == dup, exists(select(1).where(cond)))))
                dropped[t.name] = r.rowcount or 0
            r = conn.execute(update(t).where(t.c.branch_id == dup).values(branch_id=target))
            moved[t.name] = r.rowcount or 0
        # nombres de la duplicada pasan a ser alias de la correcta
        tb, dp = allb[target], allb[dup]
        al = list(dict.fromkeys([*(tb.get("aliases") or []), dp["name"], *(dp.get("aliases") or [])]))
        conn.execute(delete(db.branch).where(db.branch.c.branch_id == dup))
    db.upsert(db.branch, [{"branch_id": target, "name": tb["name"],
                           "brand_id": tb.get("brand") or config.brand_of(target), "active": True,
                           "location": tb.get("location"), "aliases": json.dumps(al, ensure_ascii=False)}])
    _fix_auto_file(dup, target, al)
    config.reload()
    return {"movidas": {k: v for k, v in moved.items() if v}, "descartadas_por_duplicado": {k: v for k, v in dropped.items() if v}}


def _fix_auto_file(dup: str, target: str, aliases: list) -> None:
    import yaml
    data = config._auto()
    if not data:
        return
    data["branches"] = [b for b in data.get("branches") or [] if b["id"] != dup]
    for b in data["branches"]:
        if b["id"] == target:
            b["aliases"] = aliases
    for m in data.get("store_mapping") or []:
        if m.get("branch_id") == dup:
            m["branch_id"] = target
    try:
        with open(config.AUTO_FILE, "w", encoding="utf-8") as fh:
            yaml.safe_dump(data, fh, allow_unicode=True, sort_keys=False)
    except OSError:
        pass
