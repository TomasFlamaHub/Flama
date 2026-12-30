"""Rappi Ads: lista de campañas con presupuesto y consumo (rappi_campanas_lista.csv).

Columnas: id_inversion, id_campana_ads, nombre, tiendas ("A / B / C"), periodo_desde, periodo_hasta,
presupuesto, consumido, consumido_pct. Una campaña con varias tiendas se guarda como "todas las tiendas
de la marca" (ALL_<marca>). Los resultados diarios por tienda vienen en la plantilla de campañas.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .. import config, db
from . import loader
from .normalize import BranchResolver

P = "rappi"
HEAD = "id_inversion,id_campana_ads,nombre,tiendas,periodo_desde,periodo_hasta,presupuesto,consumido"


def is_campaign_list(path: Path) -> bool:
    if path.suffix.lower() != ".csv":
        return False
    with open(path, encoding="utf-8-sig", errors="ignore") as fh:
        return fh.readline().strip().startswith(HEAD)


def load_campaign_list(path: Path, run_id: str) -> list[loader.LoadResult]:
    df = pd.read_csv(path, dtype=str, encoding="utf-8-sig")
    res = loader.LoadResult("campaigns", rows_read=len(df))
    br = BranchResolver()
    num = lambda v: float(pd.to_numeric(str(v).replace(",", ""), errors="coerce")) if pd.notna(v) else None  # noqa: E731
    out = []
    for _, r in df.iterrows():
        names = [s.strip() for s in str(r["tiendas"]).split(" / ") if s.strip()]
        bs = {br.resolve(P, n, n) for n in names} - {None}
        if not bs:
            res.rejected += 1
            res.issue("warning", "tienda_desconocida", f"Campaña {r['nombre']}: tiendas no reconocidas ({r['tiendas']})", P)
            continue
        if len(bs) == 1:
            b = bs.pop()
        else:
            brands = {config.brand_of(x) for x in bs}
            b = f"ALL_{brands.pop()}" if len(brands) == 1 else None
            if not b:
                res.rejected += 1
                continue
        out.append({"platform_id": P, "campaign": f"{r['nombre']} ({r['id_campana_ads']})", "branch_id": b,
                    "start_date": pd.to_datetime(r["periodo_desde"]).date(),
                    "end_date": pd.to_datetime(r["periodo_hasta"]).date(), "kind": "ads_campana",
                    "spend": num(r["consumido"]), "budget": num(r["presupuesto"]),
                    "impressions": None, "clicks": None, "orders": None, "sales": None, "new_customers": None,
                    "roas_reported": None, "source": path.name, "run_id": run_id})
    res.inserted, res.updated = db.upsert(db.campaigns, out)
    return [res]


PARSERS = [("rappi_ads_lista_campanas", is_campaign_list, load_campaign_list)]
