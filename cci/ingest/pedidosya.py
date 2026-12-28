"""Lectores de reportes de PedidosYa (Portal de Socios). Verificados con archivos reales (26-12-2026).

  * Desempeño diario por local (CSV): una fila por local y día con pedidos, ventas brutas, cancelaciones,
    tiempo no disponible, horario programado, preparación, quejas, clientes nuevos/recurrentes y el embudo
    (Impresiones -> Vieron tu menú -> Agregados al carrito -> Realizado un pedido).
        -> store_day (totales del día y disponibilidad), funnel_period (diario), store_day_metrics (resto)
  * Desempeño del menú (CSV): una fila por local, día y artículo con pedidos, cantidad e ingresos.
        -> product_period (diario por tienda)

PedidosYa no entrega detalle por pedido en estos reportes: el panel usa los totales diarios.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .. import db
from . import loader
from .normalize import BranchResolver

P = "pedidosya"


def _head(path: Path) -> str:
    if path.suffix.lower() != ".csv":
        return ""
    return path.read_bytes()[:600].decode("utf-8-sig", "ignore").replace("\xa0", " ").lstrip("\ufeff")


def _n(s) -> pd.Series:
    return pd.to_numeric(s, errors="coerce")


def is_daily(path: Path) -> bool:
    return _head(path).startswith("Fecha,ID del local,Nombre del local,Pedidos exitosos")


EXTRA = {  # columna del reporte -> métrica en store_day_metrics
    "Tiempo promedio de preparación (minutos)": "prep_min",
    "Total de quejas de clientes recibidas": "complaints",
    "Pedidos (clientes nuevos)": "orders_new_customers",
    "Pedidos de clientes recurrentes": "orders_returning_customers",
    "Pedidos Pro": "orders_pro",
    "Ingresos Pro": "sales_pro",
    "Cantidad de artículos": "items",
    "Pedidos con cancelaciones evitables": "avoidable_cancellations",
    "Duración total de AWT (minutos)": "courier_wait_total_min",
    "Pedidos con AWT": "orders_with_courier_wait",
    "Ventas de retiro en el local": "sales_pickup",
    "Pedidos de retiro en el local": "orders_pickup",
}


def load_daily(path: Path, run_id: str) -> list[loader.LoadResult]:
    df = pd.read_csv(path, dtype=str, encoding="utf-8-sig")
    df.columns = [c.replace("\xa0", " ").strip() for c in df.columns]
    gross = _n(df["Ventas brutas"]).fillna(0)
    orders = _n(df["Pedidos exitosos"]).fillna(0)
    results = []
    sin_venta = (orders > 0) & (gross <= 0)
    sched = _n(df["Horario de apertura programado (minutos)"])
    off = _n(df["Tiempo no disponible (minutos)"]).fillna(0)
    sd = pd.DataFrame({
        "store": df["ID del local"].str.strip(), "store_name": df["Nombre del local"],
        "date": pd.to_datetime(df["Fecha"]).dt.date,
        "scheduled_minutes": sched, "offline_minutes": off.where(sched.notna()),
        "open_minutes": (sched - off).where(sched.notna()),
        "sessions": _n(df["Vieron tu menú"]),
        # pedidos sin venta (locales "--" con venta $0) no se cuentan: distorsionarían ticket y conversión
        "orders_reported": orders.where(~sin_venta, 0), "gross_reported": gross,
        "cancelled_reported": _n(df["Pedidos cancelados"]),
        "cancel_loss_reported": _n(df["Pérdida de ingresos por cancelaciones"]),
    })
    r = loader.load_store_day(sd, P, run_id, path.name)
    if sin_venta.any():
        r.issue("info", "pedidos_sin_venta",
                f"{int(orders[sin_venta].sum())} pedidos en locales con venta $0 "
                f"({', '.join(sorted(df.loc[sin_venta, 'Nombre del local'].unique())[:5])}) no se cuentan.", P)
    results.append(r)

    fun = pd.DataFrame({"store": df["Nombre del local"], "start": df["Fecha"], "end": df["Fecha"],
                        "store_views": _n(df["Impresiones"]), "menu_views": _n(df["Vieron tu menú"]),
                        "add_to_cart": _n(df["Artículos agregados al carrito"]),
                        "orders": _n(df["Realizado un pedido"])})
    results.append(loader.load_funnel(fun, P, run_id, path.name))

    res = loader.LoadResult("store_day_metrics", rows_read=len(df))
    br = BranchResolver()
    rows = []
    for _, row in df.iterrows():
        b = br.resolve(P, str(row["ID del local"]).strip(), row["Nombre del local"])
        if not b:
            continue
        d = pd.to_datetime(row["Fecha"]).date()
        for col, metric in EXTRA.items():
            if col in df.columns:
                v = pd.to_numeric(row[col], errors="coerce")
                if pd.notna(v):
                    rows.append({"platform_id": P, "branch_id": b, "business_date": d, "metric": metric,
                                 "value": float(v), "source": path.name, "run_id": run_id})
    rows += _reason_rows(df, br, path.name, run_id)
    # una misma métrica puede repetirse (dos locales unidos en una tienda): sumar
    if rows:
        rows = (pd.DataFrame(rows).groupby(["platform_id", "branch_id", "business_date", "metric"], as_index=False)
                .agg(value=("value", "sum"), source=("source", "first"), run_id=("run_id", "first"))
                .to_dict("records"))
    res.inserted, res.updated = db.upsert(db.store_day_metrics, rows)
    results.append(res)
    return results


def _split(v) -> list[str]:
    return [x.strip() for x in str(v).split(";") if x.strip()] if pd.notna(v) and str(v).strip() else []


def _reason_rows(df: pd.DataFrame, br: BranchResolver, source: str, run_id: str) -> list[dict]:
    """Motivos (en formato largo): minutos sin disponibilidad por motivo, cancelaciones evitables por motivo y
    quejas por motivo. El motivo de indisponibilidad viene con su duración en SEGUNDOS en la columna siguiente."""
    cols = list(df.columns)
    i_mot = cols.index("Motivo de tiempo no disponible") if "Motivo de tiempo no disponible" in cols else None
    out = []
    for _, r in df.iterrows():
        b = br.resolve(P, str(r["ID del local"]).strip(), r["Nombre del local"])
        if not b:
            continue
        d = pd.to_datetime(r["Fecha"]).date()

        def add(metric, value):
            out.append({"platform_id": P, "branch_id": b, "business_date": d, "metric": metric[:60],
                        "value": float(value), "source": source, "run_id": run_id})

        if i_mot is not None:
            mot = _split(r.iloc[i_mot])
            secs = [pd.to_numeric(x, errors="coerce") for x in _split(r.iloc[i_mot + 1])] if i_mot + 1 < len(cols) else []
            total = pd.to_numeric(r.get("Tiempo no disponible (minutos)"), errors="coerce")
            if mot:
                if len(secs) == len(mot) and all(pd.notna(x) for x in secs):
                    for m_, s_ in zip(mot, secs):
                        add(f"offline_min:{m_}", s_ / 60)
                elif pd.notna(total):           # sin detalle por motivo: el total al primero
                    add(f"offline_min:{mot[0]}", total)
        for m_ in _split(r.get("Motivo de cancelación evitable")):
            n = pd.to_numeric(r.get("Recuento de cancelaciones evitables"), errors="coerce")
            add(f"cancel_evitable:{m_}", n / max(len(_split(r.get('Motivo de cancelación evitable'))), 1)
                if pd.notna(n) else 1)
        for m_ in _split(r.get("Motivo de la queja del cliente")):
            add(f"queja:{m_}", 1)
    return out


def is_menu(path: Path) -> bool:
    return _head(path).startswith("Fecha,ID de proveedor,ID de elemento de menú,Nombre del elemento de menú")


def load_menu(path: Path, run_id: str) -> list[loader.LoadResult]:
    df = pd.read_csv(path, dtype=str, encoding="utf-8-sig")
    res = loader.LoadResult("product_period", rows_read=len(df))
    br = BranchResolver()
    g = df.assign(units=_n(df["Cantidad"]).fillna(0), sales=_n(df["Ingresos"]).fillna(0)) \
        .groupby(["Fecha", "ID de proveedor", "Nombre del elemento de menú"], as_index=False)[["units", "sales"]].sum()
    out, unknown = [], set()
    for r in g.itertuples(index=False):
        b = br.resolve(P, str(r[1]).strip())
        if not b:
            unknown.add(str(r[1]))
            res.rejected += 1
            continue
        d = pd.to_datetime(r[0]).date()
        out.append({"platform_id": P, "branch_id": b, "start_date": d, "end_date": d, "product": str(r[2]).strip(),
                    "sales": float(r.sales), "units": float(r.units), "sales_delta_pct": None, "units_delta_pct": None,
                    "source": path.name, "run_id": run_id})
    if out:   # dos locales unidos en una misma tienda: sumar
        o = pd.DataFrame(out)
        keys = ["platform_id", "branch_id", "start_date", "end_date", "product"]
        o = o.groupby(keys, as_index=False).agg(sales=("sales", "sum"), units=("units", "sum"),
                                                source=("source", "first"), run_id=("run_id", "first"))
        o["sales_delta_pct"] = None
        o["units_delta_pct"] = None
        out = o.to_dict("records")
    if unknown:
        res.issue("warning", "local_sin_identificar",
                  f"{len(unknown)} locales del reporte de menú no identificados ({sorted(unknown)[:5]}). Cargar primero "
                  "el reporte diario por local, que trae el nombre de cada local.", P)
    res.inserted, res.updated = db.upsert(db.product_period, out)
    return [res]


# el reporte diario va primero: crea las tiendas y su ID, que usa el reporte de menú
PARSERS = [("pedidosya_desempeno_diario", is_daily, load_daily),
           ("pedidosya_menu", is_menu, load_menu)]
