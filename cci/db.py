"""Modelo de datos y acceso a la base (SQLAlchemy Core: SQLite local / Postgres en producción).

Principios:
  * Una fila por orden y plataforma: PK (platform_id, order_id) -> imposible duplicar ventas.
  * Cargas idempotentes: se hace UPSERT; reprocesar un archivo no duplica nada.
  * Trazabilidad: cada fila guarda source (archivo/API), run_id y updated_at.
  * Datos de demostración siempre marcados con is_demo = true.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
from sqlalchemy import (
    Boolean, Column, Date, DateTime, Float, Integer, MetaData, String, Table, Text,
    create_engine, select, text,
)
from sqlalchemy.engine import Engine

from . import config

metadata = MetaData()

branch = Table(
    "branch", metadata,
    Column("branch_id", String(16), primary_key=True),
    Column("name", String(120), nullable=False),
    Column("brand_id", String(30)),
    Column("active", Boolean, default=True),
    Column("location", String(120)),   # tiendas reconocidas automáticamente (persisten en la base)
    Column("aliases", Text),           # JSON con los nombres con que aparece en cada plataforma
)

platform = Table(
    "platform", metadata,
    Column("platform_id", String(16), primary_key=True),
    Column("name", String(60), nullable=False),
)

store_map = Table(
    "store_map", metadata,
    Column("platform_id", String(16), primary_key=True),
    Column("external_store_id", String(120), primary_key=True),
    Column("branch_id", String(16), nullable=False),
)

product = Table(
    "product", metadata,
    Column("product_id", Integer, primary_key=True, autoincrement=True),
    Column("name", String(200), nullable=False, unique=True),
    Column("category", String(120)),
)

product_alias = Table(  # el mismo producto se llama distinto en cada plataforma
    "product_alias", metadata,
    Column("platform_id", String(16), primary_key=True),
    Column("raw_name", String(300), primary_key=True),
    Column("product_id", Integer, nullable=False),
)

orders = Table(
    "orders", metadata,
    Column("platform_id", String(16), primary_key=True),
    Column("order_id", String(120), primary_key=True),
    Column("branch_id", String(16), nullable=False, index=True),
    Column("created_at", DateTime, nullable=False),        # hora local del negocio
    Column("business_date", Date, nullable=False, index=True),
    Column("status", String(20), nullable=False),          # completed | cancelled | rejected
    Column("gross_amount", Float, nullable=False),         # venta bruta (precio de menú)
    Column("discount_merchant", Float, default=0.0),       # descuentos que paga el local
    Column("discount_platform", Float, default=0.0),       # descuentos que paga la plataforma
    Column("commission", Float),                           # comisión cobrada (si viene en el reporte)
    Column("other_fees", Float),                           # otros cargos (marketing, servicio, etc.)
    Column("payout_amount", Float),                        # liquidación al local
    Column("payout_is_estimated", Boolean, default=False), # True = calculada con % contractual
    Column("cancel_reason", String(300)),
    Column("is_demo", Boolean, default=False),
    Column("source", String(300)),
    Column("run_id", String(40)),
    Column("updated_at", DateTime),
)

order_items = Table(
    "order_items", metadata,
    Column("platform_id", String(16), primary_key=True),
    Column("order_id", String(120), primary_key=True),
    Column("line_no", Integer, primary_key=True),
    Column("product_raw", String(300), nullable=False),
    Column("product_id", Integer),
    Column("quantity", Float, nullable=False),
    Column("gross_amount", Float, nullable=False),
    Column("is_demo", Boolean, default=False),
    Column("source", String(300)),
    Column("run_id", String(40)),
)

adjustments = Table(  # resarcimientos / reembolsos / contracargos (monto positivo = dinero perdido)
    "adjustments", metadata,
    Column("platform_id", String(16), primary_key=True),
    Column("adjustment_id", String(160), primary_key=True),
    Column("order_id", String(120)),
    Column("branch_id", String(16), nullable=False, index=True),
    Column("business_date", Date, nullable=False, index=True),
    Column("amount", Float, nullable=False),
    Column("kind", String(40)),
    Column("reason", String(300)),
    Column("is_demo", Boolean, default=False),
    Column("source", String(300)),
    Column("run_id", String(40)),
)

store_day = Table(  # métricas operativas diarias por sucursal x plataforma
    "store_day", metadata,
    Column("platform_id", String(16), primary_key=True),
    Column("branch_id", String(16), primary_key=True),
    Column("business_date", Date, primary_key=True),
    Column("scheduled_minutes", Float),   # horario en que DEBERÍA estar abierto
    Column("open_minutes", Float),        # Open Time real
    Column("offline_minutes", Float),     # minutos sin disponibilidad informados por la plataforma
    Column("sessions", Float),            # visitas/sesiones según definición de la plataforma
    # Totales diarios informados por plataformas que no entregan detalle por pedido (PedidosYa):
    Column("orders_reported", Float),
    Column("gross_reported", Float),
    Column("cancelled_reported", Float),
    Column("cancel_loss_reported", Float),
    Column("is_demo", Boolean, default=False),
    Column("source", String(300)),
    Column("run_id", String(40)),
)

store_day_metrics = Table(  # otras métricas diarias por tienda (formato largo: una fila por métrica)
    "store_day_metrics", metadata,
    Column("platform_id", String(16), primary_key=True),
    Column("branch_id", String(16), primary_key=True),
    Column("business_date", Date, primary_key=True),
    Column("metric", String(60), primary_key=True),
    Column("value", Float),
    Column("source", String(300)), Column("run_id", String(40)),
)

funnel_period = Table(  # embudo de conversión por período (las plataformas no lo dan diario)
    "funnel_period", metadata,
    Column("platform_id", String(16), primary_key=True),
    Column("branch_id", String(16), primary_key=True),   # ALL_<marca> = todas las tiendas juntas
    Column("start_date", Date, primary_key=True),
    Column("end_date", Date, primary_key=True),
    Column("store_views", Float),      # tienda visualizada / impresiones
    Column("menu_views", Float),       # vieron el menú
    Column("add_to_cart", Float),
    Column("orders", Float),
    Column("conversion_reported", Float),  # tasa que muestra el portal, si solo existe el %
    Column("is_demo", Boolean, default=False),
    Column("source", String(300)),
    Column("run_id", String(40)),
)

period_summary = Table(  # totales por tienda y período (ranking de tiendas del portal)
    "period_summary", metadata,
    Column("platform_id", String(16), primary_key=True),
    Column("branch_id", String(16), primary_key=True),
    Column("start_date", Date, primary_key=True),
    Column("end_date", Date, primary_key=True),
    Column("sales", Float), Column("orders", Float), Column("items", Float),
    Column("sales_delta_pct", Float),
    Column("source", String(300)), Column("run_id", String(40)),
)

weekly_summary = Table(  # venta semanal por tienda (resumen del portal, sin detalle por pedido)
    "weekly_summary", metadata,
    Column("platform_id", String(16), primary_key=True),
    Column("branch_id", String(16), primary_key=True),
    Column("week_start", Date, primary_key=True),
    Column("sales", Float), Column("orders", Float),
    Column("sales_delivery", Float), Column("sales_pickup", Float),
    Column("source", String(300)), Column("run_id", String(40)),
)

product_period = Table(  # ranking de productos por período (resumen del portal)
    "product_period", metadata,
    Column("platform_id", String(16), primary_key=True),
    Column("branch_id", String(16), primary_key=True),
    Column("start_date", Date, primary_key=True),
    Column("end_date", Date, primary_key=True),
    Column("product", String(300), primary_key=True),
    Column("sales", Float), Column("units", Float),
    Column("sales_delta_pct", Float), Column("units_delta_pct", Float),
    Column("source", String(300)), Column("run_id", String(40)),
)

hourly_period = Table(  # ventas por día de semana x hora acumuladas en un período
    "hourly_period", metadata,
    Column("platform_id", String(16), primary_key=True),
    Column("branch_id", String(16), primary_key=True),
    Column("start_date", Date, primary_key=True),
    Column("end_date", Date, primary_key=True),
    Column("dow", Integer, primary_key=True),     # 0 = lunes
    Column("hour", Integer, primary_key=True),
    Column("sales", Float), Column("orders", Float),
    Column("source", String(300)), Column("run_id", String(40)),
)

quality_events = Table(  # reclamos, errores de pedido, cancelaciones con motivo
    "quality_events", metadata,
    Column("platform_id", String(16), primary_key=True),
    Column("event_id", String(160), primary_key=True),
    Column("kind", String(30)),        # reclamo | reclamo_producto | cancelacion | error_pedido
    Column("order_id", String(120)),
    Column("branch_id", String(16), index=True),
    Column("business_date", Date, index=True),
    Column("reason", String(200)),
    Column("detail", Text),
    Column("product", String(300)),
    Column("amount", Float),
    Column("is_demo", Boolean, default=False),
    Column("source", String(300)),
    Column("run_id", String(40)),
)

reviews = Table(
    "reviews", metadata,
    Column("platform_id", String(16), primary_key=True),
    Column("review_id", String(160), primary_key=True),
    Column("order_id", String(120)),
    Column("branch_id", String(16), index=True),
    Column("business_date", Date, index=True),
    Column("rating", Float),
    Column("reason", String(300)),
    Column("comment", Text),
    Column("is_demo", Boolean, default=False),
    Column("source", String(300)),
    Column("run_id", String(40)),
)

order_ops = Table(  # tiempos operativos por pedido
    "order_ops", metadata,
    Column("platform_id", String(16), primary_key=True),
    Column("order_id", String(120), primary_key=True),
    Column("branch_id", String(16), index=True),
    Column("business_date", Date, index=True),
    Column("prep_expected_min", Float),
    Column("courier_wait_min", Float),
    Column("prep_real_min", Float),
    Column("total_min", Float),
    Column("accept_min", Float),          # minutos hasta aceptar el pedido
    Column("avoidable_wait_min", Float),  # espera evitable del repartidor (Uber)
    Column("delivery_min", Float),        # tiempo total de entrega
    Column("source", String(300)),
    Column("run_id", String(40)),
)

costs = Table(  # costos que no son por pedido: publicidad, ajustes, cargos
    "costs", metadata,
    Column("platform_id", String(16), primary_key=True),
    Column("cost_id", String(160), primary_key=True),
    Column("branch_id", String(16), index=True),
    Column("business_date", Date, index=True),
    Column("kind", String(40)),        # ads | ajuste | otro   (monto positivo = costo)
    Column("amount", Float),
    Column("description", Text),
    Column("is_demo", Boolean, default=False),
    Column("source", String(300)),
    Column("run_id", String(40)),
)

campaigns = Table(  # resultado por campaña / oferta (Ads y promociones), según lo que muestra cada portal
    "campaigns", metadata,
    Column("platform_id", String(16), primary_key=True),
    Column("campaign", String(200), primary_key=True),     # nombre o ID de la campaña / oferta
    Column("branch_id", String(16), primary_key=True),     # tienda o ALL_<marca>
    Column("start_date", Date, primary_key=True),
    Column("end_date", Date, primary_key=True),
    Column("kind", String(20)),          # ads | promocion
    Column("spend", Float),              # inversión del local (Ads) o costo del descuento (promoción)
    Column("impressions", Float), Column("clicks", Float),
    Column("orders", Float), Column("sales", Float), Column("new_customers", Float),
    Column("roas_reported", Float),      # ROAS que informa el portal, si lo muestra
    Column("budget", Float),             # presupuesto de la campaña (si el portal lo muestra)
    Column("source", String(300)), Column("run_id", String(40)),
)

ad_spend = Table(  # gasto de Ads por campaña, tienda y día, según el portal de anuncios (Uber Ads Manager)
    "ad_spend", metadata,
    Column("platform_id", String(16), primary_key=True),
    Column("campaign_id", String(64), primary_key=True),
    Column("branch_id", String(16), primary_key=True),
    Column("business_date", Date, primary_key=True),
    Column("campaign", String(200)),
    Column("spend_real", Float),        # gasto real en anuncios
    Column("spend_billed", Float),      # gasto facturado (descontado de la liquidación)
    Column("uber_credits", Float),      # créditos / cofinanciamiento de la plataforma
    Column("source", String(300)), Column("run_id", String(40)),
)

ingestion_run = Table(
    "ingestion_run", metadata,
    Column("run_id", String(40), primary_key=True),
    Column("started_at", DateTime, nullable=False),
    Column("finished_at", DateTime),
    Column("platform_id", String(16)),
    Column("source_type", String(30)),      # api | file | email | demo
    Column("source_name", String(300)),
    Column("file_hash", String(64), index=True),
    Column("dataset", Text),
    Column("rows_read", Integer, default=0),
    Column("rows_inserted", Integer, default=0),
    Column("rows_updated", Integer, default=0),
    Column("rows_rejected", Integer, default=0),
    Column("status", String(20)),           # ok | warning | error | skipped
    Column("message", Text),
)

dq_issue = Table(
    "dq_issue", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("detected_at", DateTime, nullable=False),
    Column("run_id", String(40)),
    Column("severity", String(10)),         # error | warning | info
    Column("platform_id", String(16)),
    Column("branch_id", String(16)),
    Column("business_date", Date),
    Column("check_name", String(80)),
    Column("detail", Text),
)

alert = Table(
    "alert", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("generated_at", DateTime, nullable=False),
    Column("business_date", Date, nullable=False, index=True),
    Column("level", String(10), nullable=False),   # ROJO | AMARILLO | VERDE
    Column("code", String(40), nullable=False),
    Column("brand_id", String(30)),
    Column("branch_id", String(16)),
    Column("platform_id", String(16)),
    Column("title", String(300)),
    Column("what", Text),
    Column("magnitude", String(200)),
    Column("comparison", String(300)),
    Column("recommendation", Text),
    Column("is_demo", Boolean, default=False),
)

ai_report = Table(
    "ai_report", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("business_date", Date, nullable=False, index=True),
    Column("brand_id", String(30)),
    Column("generated_at", DateTime, nullable=False),
    Column("model", String(60)),
    Column("content_md", Text),
    Column("is_demo", Boolean, default=False),
)

_engine: Engine | None = None


def engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = create_engine(config.database_url(), future=True, pool_pre_ping=True)
    return _engine


def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def init_db() -> None:
    """Crea tablas y sincroniza sucursales/plataformas/mapeo de tiendas desde settings.yaml."""
    eng = engine()
    metadata.create_all(eng)
    migrate_add_columns(eng)
    s = config.settings()
    import json as _json
    upsert(branch, [{"branch_id": b["id"], "name": b["name"], "brand_id": b.get("brand") or config.brand_of(b["id"]),
                     "active": True, "location": b.get("location"),
                     "aliases": _json.dumps(b.get("aliases") or [], ensure_ascii=False)}
                    for b in config.all_branches(include_db=False)])
    upsert(platform, [{"platform_id": k, "name": v["name"]} for k, v in s["platforms"].items()])
    dedupe_costs()
    maps = [m for m in (s.get("store_mapping") or []) + config.auto_store_mapping()
            if m.get("external_store_id") not in (None, "", "COMPLETAR")]
    if maps:
        upsert(store_map, [{"platform_id": m["platform"], "external_store_id": str(m["external_store_id"]),
                            "branch_id": m["branch_id"]} for m in maps])


def migrate_add_columns(eng: Engine) -> None:
    """Migración mínima: agrega columnas nuevas a tablas existentes (nunca borra ni cambia tipos)."""
    from sqlalchemy import inspect
    insp = inspect(eng)
    with eng.begin() as conn:
        for table in metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name not in have:
                    ctype = col.type.compile(dialect=eng.dialect)
                    conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN {col.name} {ctype}'))


def _pk_cols(table: Table) -> list[str]:
    return [c.name for c in table.primary_key.columns]


def _fit(table: Table, rows: list[dict]) -> list[dict]:
    """Recorta textos al largo máximo de cada columna y pasa números de numpy a Python
    (Postgres, a diferencia de SQLite, rechaza textos más largos que la columna)."""
    lens = {c.name: c.type.length for c in table.columns
            if isinstance(c.type, String) and getattr(c.type, "length", None)}
    out = []
    for r in rows:
        r2 = {}
        for k, v in r.items():
            if hasattr(v, "item") and not isinstance(v, (str, bytes)):
                try:
                    v = v.item()
                except (ValueError, AttributeError):
                    pass
            if k in lens and isinstance(v, str) and len(v) > lens[k]:
                v = v[: lens[k]]
            r2[k] = v
        out.append(r2)
    return out


def upsert(table: Table, rows: list[dict], chunk: int = 500) -> tuple[int, int]:
    """INSERT ... ON CONFLICT DO UPDATE. Devuelve (insertadas, actualizadas)."""
    if not rows:
        return 0, 0
    rows = _fit(table, rows)
    eng = engine()
    pk = _pk_cols(table)
    # una misma clave repetida dentro de la carga (p. ej. un pedido en dos filas del archivo): queda la última.
    # Postgres rechaza toda la instrucción si una clave aparece dos veces en el mismo INSERT ... ON CONFLICT.
    if len(pk) and all(k in rows[0] for k in pk):
        rows = list({tuple(r[k] for k in pk): r for r in rows}.values())
    dialect = eng.dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as dialect_insert
    else:
        from sqlalchemy.dialects.sqlite import insert as dialect_insert

    # Cuántas ya existían (para el registro de la carga)
    existing = 0
    with eng.begin() as conn:
        if len(pk) and all(k in rows[0] for k in pk):
            keys = {tuple(r[k] for k in pk) for r in rows}
            if len(pk) == 1:
                col = table.c[pk[0]]
                vals = [k[0] for k in keys]
                for i in range(0, len(vals), chunk):
                    existing += len(conn.execute(select(col).where(col.in_(vals[i:i + chunk]))).all())
            else:
                # Filtrar por la columna más selectiva de la PK y comparar en memoria
                idx = max(range(len(pk)), key=lambda j: len({k[j] for k in keys}))
                first = table.c[pk[idx]]
                firsts = list({k[idx] for k in keys})
                found = set()
                for i in range(0, len(firsts), chunk):
                    res = conn.execute(select(*[table.c[k] for k in pk]).where(first.in_(firsts[i:i + chunk])))
                    found.update(tuple(r) for r in res)
                existing = len(keys & found)
        for i in range(0, len(rows), chunk):
            part = rows[i:i + chunk]
            stmt = dialect_insert(table).values(part)
            update_cols = {c: stmt.excluded[c] for c in part[0].keys() if c not in pk}
            stmt = stmt.on_conflict_do_update(index_elements=pk, set_=update_cols) if update_cols \
                else stmt.on_conflict_do_nothing(index_elements=pk)
            conn.execute(stmt)
    unique = len({tuple(r.get(k) for k in pk) for r in rows})
    return unique - existing, existing


def read_df(sql: str, params: dict | None = None) -> pd.DataFrame:
    with engine().connect() as conn:
        return pd.read_sql(text(sql), conn, params=params or {})


def insert_rows(table: Table, rows: list[dict]) -> None:
    rows = _fit(table, rows) if rows else rows
    if rows:
        with engine().begin() as conn:
            conn.execute(table.insert(), rows)


def dedupe_costs() -> int:
    """Quita cargos repetidos que entraron desde dos descargas distintas del mismo período (mismo cargo:
    plataforma, tienda, día, descripción y monto). Dentro de un mismo archivo no se toca nada."""
    with engine().begin() as conn:
        r = conn.execute(text("""
            DELETE FROM costs WHERE platform_id IN ('ubereats', 'pedidosya') AND source <> (
                SELECT MIN(c2.source) FROM costs c2
                WHERE c2.platform_id = costs.platform_id AND c2.branch_id = costs.branch_id
                  AND c2.business_date = costs.business_date AND c2.kind = costs.kind
                  AND COALESCE(c2.description, '') = COALESCE(costs.description, '')
                  AND ROUND(CAST(c2.amount AS NUMERIC), 2) = ROUND(CAST(costs.amount AS NUMERIC), 2))"""))
        return r.rowcount or 0


def execute(sql: str, params: dict | None = None) -> None:
    with engine().begin() as conn:
        conn.execute(text(sql), params or {})


def copy_from_sqlite(path: str) -> dict:
    """Copia todas las tablas de una base SQLite (p.ej. la historia en cci.db.gz) a la base actual
    (DATABASE_URL). Idempotente: usa las claves de cada tabla, no duplica."""
    from sqlalchemy import Boolean as _B, Date as _D, DateTime as _DT, Integer as _I
    init_db()
    src = create_engine(f"sqlite:///{path}")
    out = {}
    from sqlalchemy import inspect as _insp
    have = set(_insp(src).get_table_names())
    for table in metadata.sorted_tables:
        if table.name not in have:
            continue
        with src.connect() as c:
            df = pd.read_sql(text(f"SELECT * FROM {table.name}"), c)
        cols = [col.name for col in table.columns if col.name in df.columns]
        df = df[cols]
        for col in table.columns:
            if col.name not in df.columns:
                continue
            if isinstance(col.type, _B):
                df[col.name] = df[col.name].map(lambda v: None if pd.isna(v) else bool(v))
            elif isinstance(col.type, _DT):
                df[col.name] = pd.to_datetime(df[col.name], errors="coerce")
            elif isinstance(col.type, _D):
                df[col.name] = pd.to_datetime(df[col.name], errors="coerce").dt.date
        df = df.astype(object).where(pd.notna(df), None)
        rows = df.to_dict("records")
        ins, upd = upsert(table, rows, chunk=1000) if rows else (0, 0)
        out[table.name] = len(rows)
        # tablas con id autoincremental: dejar la secuencia de Postgres después del máximo copiado
        pk = list(table.primary_key.columns)
        if engine().dialect.name == "postgresql" and len(pk) == 1 and isinstance(pk[0].type, _I) and rows:
            execute(f"SELECT setval(pg_get_serial_sequence('{table.name}', '{pk[0].name}'), "
                    f"COALESCE((SELECT MAX({pk[0].name}) FROM {table.name}), 1))")
    return out
