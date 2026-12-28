"""Exportación de pedidos de Justo (Ecommerce > Pedidos > Exportar, con "Incluir productos").

Verificado con archivos reales (dic-2026). Una fila por producto/modificador; los montos del pedido se
repiten en cada fila. PRIVACIDAD: el archivo trae nombre, email, teléfono, documento y dirección del
cliente; esas columnas NUNCA se leen (solo se cargan las columnas listadas en COLS).

Montos (verificado: Monto en productos + Precio despacho = Total sin propina):
  * "Monto en productos" ya viene con descuentos aplicados -> venta bruta = productos + descuento total
  * descuento del local = descuento total - "Descuentos financiados por Justo"
  * comisión = platformFee; otros cargos = paymentFee + deliveryFee + devolution
  * liquidación ESTIMADA = productos + despacho - comisión - otros cargos (Justo no la informa por pedido)
El archivo no trae precio por producto: los productos quedan con unidades, sin monto.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from . import loader
from .normalize import to_local_datetime

P = "justo"
COLS = ["ID", "Local", "Canal", "Origen", "Tipo", "Estado", "Fecha del pedido", "Monto descontado total",
        "Descuentos financiados por Justo", "Monto en productos", "Precio despacho", "Total sin propina",
        "paymentFee", "platformFee", "deliveryFee", "devolution", "Nombre Producto", "Modificador",
        "Cantidad Producto"]
STATUS = {"completado": "completed", "cancelado": "cancelled", "rechazado": "rejected", "fallido": "failed"}


def is_export(path: Path) -> bool:
    if path.suffix.lower() not in (".xlsx", ".xls"):
        return False
    try:
        head = pd.read_excel(path, nrows=0)
    except Exception:
        return False
    need = {"ID", "Local", "Fecha del pedido", "Monto en productos", "Total sin propina", "platformFee"}
    return need.issubset(set(head.columns))


def _n(s) -> pd.Series:
    return pd.to_numeric(s, errors="coerce").fillna(0.0)


def load_export(path: Path, run_id: str) -> list[loader.LoadResult]:
    df = pd.read_excel(path, usecols=lambda c: c in COLS, dtype={"ID": str})
    df["ID"] = df["ID"].astype(str).str.strip().str.lstrip("#")
    o = df.drop_duplicates("ID", keep="first").copy()
    disc = _n(o["Monto descontado total"])
    disc_justo = _n(o["Descuentos financiados por Justo"]).clip(upper=disc)
    prod = _n(o["Monto en productos"])
    fees = _n(o["paymentFee"]) + _n(o["deliveryFee"]) + _n(o["devolution"])
    comm = _n(o["platformFee"])
    status = o["Estado"].astype(str).str.strip().str.lower().map(STATUS).fillna(o["Estado"])
    orders = pd.DataFrame({
        "order_id": o["ID"], "store": o["Local"].astype(str).str.strip(),
        "created_at": to_local_datetime(pd.to_datetime(o["Fecha del pedido"], utc=True)),
        "status": status, "gross_amount": prod + disc,
        "discount_merchant": disc - disc_justo, "discount_platform": disc_justo,
        "commission": comm, "other_fees": fees,
        "payout_amount": (prod + _n(o["Precio despacho"]) - comm - fees).where(status == "completed"),
    })
    results = [loader.load_orders(orders, P, run_id, path.name)]
    # marcar liquidación como estimada (Justo no la informa por pedido)
    from .. import db
    db.execute("UPDATE orders SET payout_is_estimated = :t WHERE platform_id = 'justo' AND source = :s",
               {"t": True, "s": path.name})

    # productos: una línea por producto; las filas de modificadores repiten el nombre del producto
    items = df[["ID", "Nombre Producto", "Modificador", "Cantidad Producto"]].copy()
    items = items[items["Nombre Producto"].notna() & (items["Nombre Producto"].astype(str).str.strip() != "-")]
    new_line = (items["ID"] != items["ID"].shift()) | (items["Nombre Producto"] != items["Nombre Producto"].shift())
    # el mismo modificador repetido dentro de un bloque = otra unidad del mismo producto en otra línea
    seen = items.assign(blk=new_line.cumsum()).groupby(["blk", "Modificador"]).cumcount()
    new_line |= (seen > 0) & (items["Modificador"].astype(str) != "-")
    items["line"] = new_line.cumsum()
    lines = items.groupby("line", as_index=False).agg(order_id=("ID", "first"), product=("Nombre Producto", "first"),
                                                      quantity=("Cantidad Producto", "max"))
    lines["quantity"] = pd.to_numeric(lines["quantity"], errors="coerce").fillna(1.0)
    lines["product"] = lines["product"].astype(str).str.strip()
    lines["line_no"] = lines.groupby("order_id").cumcount() + 1
    results.append(loader.load_order_items(lines[["order_id", "line_no", "product", "quantity"]], P, run_id,
                                           path.name))
    return results


PARSERS = [("justo_exportacion_pedidos", is_export, load_export)]
