"""Reportes de Uber Ads Manager (advertiser.uber.com). Verificados con archivos reales (dic-2026).

  * location_billing_*.csv: gasto por campaña, tienda y día (real, facturado, créditos Uber) -> ad_spend
  * campaigns_granular_metrics_*.csv: resultados por campaña y día (gasto, vistas, clics, pedidos,
    ventas atribuidas, usuarios nuevos) -> campaigns (una fila por campaña y día)
  * campaign_location_*.csv: resultados por tienda para el período del archivo -> campaigns, como
    "Total anuncios de la tienda" (tipo ads_tienda)
  * campaigns_summary_metrics_*.csv: mismo contenido que el granular sumado; no se carga (evita duplicar).

Privacidad: la columna "Creado por" (correo de quien creó la campaña) no se guarda.
Una campaña con varias tiendas queda como ALL_<marca>; su gasto por tienda está en ad_spend.
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from .. import config, db
from . import loader
from .normalize import BranchResolver, match_brand

P = "ubereats"


def _head(path: Path) -> str:
    if path.suffix.lower() != ".csv":
        return ""
    return path.read_bytes()[:400].decode("utf-8-sig", "ignore").lstrip("\ufeff")


def _n(s) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.replace(",", "", regex=False).str.replace("%", "", regex=False)
                         .replace({"--": None, "nan": None}), errors="coerce")


def _read(path: Path) -> pd.DataFrame:
    import unicodedata
    df = pd.read_csv(path, dtype=str, encoding="utf-8-sig")
    df.columns = [unicodedata.normalize("NFC", str(c)).replace("\xa0", " ").strip() for c in df.columns]
    return df


# ---------- gasto por campaña / tienda / día ----------
def is_billing(path: Path) -> bool:
    return _head(path).startswith("Fecha,UUID de la campaña,Nombre de campaña,UUID de la ubicación")


def load_billing(path: Path, run_id: str) -> list[loader.LoadResult]:
    df = _read(path)
    res = loader.LoadResult("ad_spend", rows_read=len(df))
    br = BranchResolver()
    df["branch_id"] = [br.resolve(P, str(u).strip()) for u in df["UUID de la ubicación"]]
    unknown = df["branch_id"].isna()
    if unknown.any():
        res.rejected += int(unknown.sum())
        res.issue("warning", "tienda_sin_identificar",
                  f"{df.loc[unknown, 'UUID de la ubicación'].nunique()} tiendas del reporte de facturación de Ads no "
                  "identificadas. Cargar primero un reporte de Uber que traiga el nombre de la tienda.", P)
    df = df[~unknown]
    col = lambda c: _n(df[c]) if c in df.columns else pd.Series(0.0, index=df.index)  # noqa: E731
    out = pd.DataFrame({"platform_id": P, "campaign_id": df["UUID de la campaña"].str.strip(),
                        "branch_id": df["branch_id"], "business_date": pd.to_datetime(df["Fecha"]).dt.date,
                        "campaign": df["Nombre de campaña"].str.strip().str[:200],
                        "spend_real": col("Gasto real en anuncios"), "spend_billed": col("Gasto en anuncios facturado"),
                        "uber_credits": col("Créditos Uber").fillna(0) + col("Cofinanciación de Uber").fillna(0)})
    out = out.groupby(["platform_id", "campaign_id", "branch_id", "business_date"], as_index=False).agg(
        campaign=("campaign", "first"), spend_real=("spend_real", "sum"), spend_billed=("spend_billed", "sum"),
        uber_credits=("uber_credits", "sum"))
    out["source"], out["run_id"] = path.name, run_id
    res.inserted, res.updated = db.upsert(db.ad_spend, out.to_dict("records"))
    return [res]


# ---------- resultados por campaña y día ----------
def is_granular(path: Path) -> bool:
    h = _head(path)
    return h.startswith("UUID de la campaña,Nombre de campaña,Estado,Ubicaciones") and ",Fecha," in h


def _campaign_scope(campaign_id: str, name: str, loc_uuid: str, br: BranchResolver) -> str | None:
    if loc_uuid and loc_uuid != "--":
        b = br.resolve(P, loc_uuid)
        if b:
            return b
    sp = db.read_df("SELECT DISTINCT branch_id FROM ad_spend WHERE platform_id = :p AND campaign_id = :c",
                    {"p": P, "c": campaign_id})
    brands = {config.brand_of(b) for b in sp["branch_id"]} - {None}
    if len(sp) == 1:
        return sp["branch_id"].iloc[0]
    if len(brands) == 1:
        return f"ALL_{brands.pop()}"
    m = match_brand(name or "")
    return f"ALL_{m[0]}" if m else None


def load_granular(path: Path, run_id: str) -> list[loader.LoadResult]:
    df = _read(path)
    res = loader.LoadResult("campaigns", rows_read=len(df))
    br = BranchResolver()
    scope: dict[str, str | None] = {}
    out, sin = [], set()
    for i, r in df.iterrows():
        cid = str(r["UUID de la campaña"]).strip()
        if cid not in scope:
            scope[cid] = _campaign_scope(cid, r["Nombre de campaña"], str(r["UUID de la ubicación"]).strip(), br)
        b = scope[cid]
        if not b:
            sin.add(r["Nombre de campaña"])
            res.rejected += 1
            continue
        d = pd.to_datetime(r["Fecha"]).date()
        out.append({"platform_id": P, "campaign": str(r["Nombre de campaña"]).strip()[:200], "branch_id": b,
                    "start_date": d, "end_date": d, "kind": "ads"})
    if out:
        ok = df[[scope.get(str(c).strip()) is not None for c in df["UUID de la campaña"]]]
        vals = {"spend": _n(ok["Gasto por anuncio"]), "impressions": _n(ok["Visualizaciones"]),
                "clicks": _n(ok["Clics"]), "orders": _n(ok["Pedidos"]), "sales": _n(ok["Ventas"]),
                "new_customers": _n(ok["Nuevos usuarios en la marca"]),
                "roas_reported": _n(ok["Rentabilidad del gasto por anuncios"]) / 100}
        for k, v in vals.items():
            for row, x in zip(out, v):
                row[k] = float(x) if pd.notna(x) else None
        for row in out:
            row.update(source=path.name, run_id=run_id)
    if sin:
        res.issue("warning", "campana_sin_tienda",
                  f"No se pudo saber a qué tiendas pertenecen {len(sin)} campañas ({sorted(sin)[:3]}). Cargar también "
                  "el reporte location_billing del mismo período.", P)
    res.inserted, res.updated = db.upsert(db.campaigns, out)
    return [res]


# ---------- resultados por tienda (período del archivo) ----------
def is_location(path: Path) -> bool:
    return _head(path).startswith("Fecha de inicio,Fecha de finalización,UUID de la ubicación,Nombre de la ubicación")


def load_location(path: Path, run_id: str) -> list[loader.LoadResult]:
    df = _read(path)
    res = loader.LoadResult("campaigns", rows_read=len(df))
    br = BranchResolver()
    out = []
    for i, r in df.iterrows():
        b = br.resolve(P, str(r["UUID de la ubicación"]).strip(), r["Nombre de la ubicación"])
        if not b:
            res.rejected += 1
            continue
        g = lambda c: (float(_n(pd.Series([r[c]])).iloc[0]) if c in df.columns and  # noqa: E731
                       pd.notna(_n(pd.Series([r[c]])).iloc[0]) else None)
        roas = g("Rentabilidad del gasto por anuncios")
        out.append({"platform_id": P, "campaign": "Total anuncios de la tienda", "branch_id": b,
                    "start_date": pd.to_datetime(r["Fecha de inicio"]).date(),
                    "end_date": pd.to_datetime(r["Fecha de finalización"]).date(), "kind": "ads_tienda",
                    "spend": g("Gasto por anuncio"), "impressions": g("Visualizaciones"), "clicks": g("Clics"),
                    "orders": g("Pedidos"), "sales": g("Ventas"), "new_customers": None,
                    "roas_reported": roas, "source": path.name, "run_id": run_id})
    res.inserted, res.updated = db.upsert(db.campaigns, out)
    return [res]


def is_summary(path: Path) -> bool:
    h = _head(path)
    return h.startswith("UUID de la campaña,Nombre de campaña,Estado,Ubicaciones") and "Ritmo del presupuesto" in h


def skip_summary(path: Path, run_id: str) -> list[loader.LoadResult]:
    r = loader.LoadResult("campaigns", rows_read=0)
    r.issue("info", "resumen_no_cargado", "Resumen de campañas: no se carga porque el reporte diario (granular) trae "
            "lo mismo por día.", P)
    return [r]


# facturación primero: dice a qué tiendas pertenece cada campaña
PARSERS = [("uber_ads_facturacion", is_billing, load_billing),
           ("uber_ads_campanas_diario", is_granular, load_granular),
           ("uber_ads_por_tienda", is_location, load_location),
           ("uber_ads_resumen", is_summary, skip_summary)]
