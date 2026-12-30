"""Centro de Control Comercial · Dashboard (Streamlit).

Ejecutar:  streamlit run dashboard/app.py
"""
from __future__ import annotations

import os
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import importlib  # noqa: E402

from cci import config, db, kpis  # noqa: E402

# Streamlit solo recarga el script principal: se recargan a mano los módulos de cci/ para que un cambio
# en GitHub (código o base comprimida) se aplique sin reiniciar el servidor.
for _m in (config, db, kpis):
    importlib.reload(_m)

st.set_page_config(page_title="Centro de Control", page_icon="📊", layout="wide",
                   initial_sidebar_state="expanded")

# ------------------------------------------------------------------ estilo y colores
PLAT_COLOR = {"justo": "#2a78d6", "rappi": "#eb6834", "ubereats": "#1baf7a", "pedidosya": "#e87ba4"}  # slots 1,2,3,5
BRANCH_COLOR = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300"]
CUR, BASE, PROJ = "#2a78d6", "#898781", "#2a78d6"
POS, NEG = "#2a78d6", "#e34948"   # par divergente azul / rojo
LEVEL_ICON = {"ROJO": "🔴", "AMARILLO": "🟡", "VERDE": "🟢"}

st.markdown("""
<style>
.block-container {padding-top: 3.2rem; padding-bottom: 2rem;}
div[data-testid="stMetric"] {border: 1px solid rgba(128,128,128,.25); border-radius: 10px; padding: 10px 14px;}
div[data-testid="stMetricLabel"] p {font-size: .82rem;}
.demo-banner {background:#fab219; color:#0b0b0b; padding:8px 14px; border-radius:8px; font-weight:600; margin-bottom:10px;}
.tag {display:inline-block; font-size:.72rem; padding:1px 7px; border-radius:10px; margin-left:6px;
      border:1px solid rgba(128,128,128,.4);}
.alert-card {border-left: 5px solid; padding: 8px 12px; margin-bottom: 8px; border-radius: 6px;
             background: rgba(128,128,128,.06);}
</style>""", unsafe_allow_html=True)


def _password_gate() -> None:
    pwd = os.environ.get("APP_PASSWORD")
    try:
        pwd = pwd or st.secrets.get("APP_PASSWORD")
    except Exception:
        pass
    if not pwd or st.session_state.get("auth_ok"):
        return
    st.title("Centro de Control")
    entered = st.text_input("Contraseña", type="password")
    if entered and entered == pwd:
        st.session_state["auth_ok"] = True
        st.rerun()
    elif entered:
        st.error("Contraseña incorrecta")
    st.stop()


_password_gate()


# ------------------------------------------------------------------ formato
def money(v) -> str:
    if v is None or pd.isna(v):
        return "–"
    sign = "-" if v < 0 else ""
    v = abs(v)
    if v >= 1_000_000:
        return f"{sign}${v / 1_000_000:,.1f} M".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sign}${v:,.0f}".replace(",", ".")


def num(v, d=0) -> str:
    return "–" if v is None or pd.isna(v) else f"{v:,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def pctf(v, signed=True, d=1) -> str:
    if v is None or pd.isna(v):
        return "–"
    s = f"{v * 100:+.{d}f}%" if signed else f"{v * 100:.{d}f}%"
    return s.replace(".", ",")


def ppf(v) -> str:
    return "–" if v is None or pd.isna(v) else f"{v * 100:+.2f} pp".replace(".", ",")


def chart_layout(fig: go.Figure, height=320, legend=True) -> go.Figure:
    fig.update_layout(height=height, margin=dict(l=8, r=8, t=40, b=8), hovermode="x unified",
                      legend=dict(orientation="h", yanchor="top", y=-0.12, x=0) if legend else None,
                      showlegend=legend, font=dict(family="system-ui, -apple-system, Segoe UI, sans-serif"))
    fig.update_traces(cliponaxis=False, selector=dict(type="bar"))
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(gridcolor="rgba(128,128,128,.18)", zeroline=False, tickformat=",.0f")
    return fig


# ------------------------------------------------------------------ datos
@st.cache_data(ttl=600, show_spinner=False)
def bounds():
    db.init_db()
    return kpis.data_bounds(), kpis.is_demo_data()


@st.cache_data(ttl=600, show_spinner=False)
def panel_for(D: date, branches: tuple, platforms: tuple) -> pd.DataFrame:
    s, e = kpis.Periods(D).load_range
    p = kpis.load_panel(s, e, list(branches) or None, list(platforms) or None)
    p["sales"] = p[kpis.sales_col()]
    return p


@st.cache_data(ttl=600, show_spinner=False)
def mix_for(s: date, e: date, branches: tuple, platforms: tuple) -> pd.DataFrame:
    return kpis.product_mix(s, e, list(branches) or None, list(platforms) or None)


@st.cache_data(ttl=300, show_spinner=False)
def sql(q: str, **params) -> pd.DataFrame:
    return db.read_df(q, params)


(dmin, dmax), DEMO = bounds()
BN_ALL, PN_ALL, BRANDS = config.branch_names(), config.platform_names(), config.brands()
SALES_LABEL = "Venta bruta" if kpis.sales_col() == "gross" else "Venta real"

if dmax is None:
    st.cache_data.clear()   # no dejar en memoria el estado "sin datos"
    st.title("Centro de Control Comercial")
    st.warning("Todavía no hay datos cargados. Ver README: cargar plantillas, conectar fuentes o "
               "ejecutar `python -m cci.cli demo` para ver una demostración.")
    with st.expander("Diagnóstico"):
        gz = [str(g) for g in (config.DATA_DIR / "cci.db.gz", config.ROOT / "cci.db.gz") if g.exists()]
        dbf = config.DATA_DIR / "cci.db"
        st.write({"base comprimida encontrada": gz or "no",
                  "base local": str(dbf), "existe": dbf.exists(),
                  "tamaño (bytes)": dbf.stat().st_size if dbf.exists() else 0,
                  "DATABASE_URL configurada": bool(os.environ.get("DATABASE_URL"))})
    st.stop()

# ------------------------------------------------------------------ filtros (barra lateral)
# (si la marca elegida aún no tiene tiendas, se avisa y no se muestra nada de otras marcas)
with st.sidebar:
    GROUPS = config.groups()
    in_group = {b: g["name"] for g in GROUPS.values() for b in g["brands"]}
    brand_opts = ["__all__"] + [f"grp:{g}" for g in GROUPS] + list(BRANDS)

    def _brand_label(o):
        if o == "__all__":
            return "Todas las marcas"
        if o.startswith("grp:"):
            g = GROUPS[o[4:]]
            return f"{g['name']} (las {len(g['brands'])} marcas)"
        n = BRANDS[o]["name"] + (f" · {in_group[o]}" if o in in_group else "")
        return n if config.branches_of(o) else n + " (sin datos aún)"

    brand_sel = st.selectbox("Marca", brand_opts, index=brand_opts.index("kobo") if "kobo" in brand_opts else 0,
                             format_func=_brand_label)
    if brand_sel == "__all__":
        SEL_BRANDS, BRAND, BRAND_NAME = list(BRANDS), None, "Todas las marcas"
    elif brand_sel.startswith("grp:"):
        g = GROUPS[brand_sel[4:]]
        SEL_BRANDS, BRAND, BRAND_NAME = list(g["brands"]), None, g["name"]
    else:
        SEL_BRANDS, BRAND, BRAND_NAME = [brand_sel], brand_sel, BRANDS[brand_sel]["name"]
    BN = {b: BN_ALL[b] for b in config.branches_of(SEL_BRANDS)}
    PN = {p: n for p, n in PN_ALL.items() if any(p in BRANDS[x]["platforms"] for x in SEL_BRANDS)}
    D = st.date_input("Día analizado (cierre)", value=dmax, min_value=dmin, max_value=dmax, format="DD/MM/YYYY")
    sel_b = st.multiselect("Sucursales", list(BN), format_func=BN.get, placeholder="Todas")
    sel_p = st.multiselect("Plataformas", list(PN), format_func=PN.get, placeholder="Todas") if len(PN) > 1 else []
    if len(PN) == 1:
        st.caption(f"Plataforma: {next(iter(PN.values()))}")
    st.caption(f"Datos disponibles: {dmin:%d/%m/%Y} – {dmax:%d/%m/%Y}")
    last_run = sql("SELECT MAX(finished_at) AS t FROM ingestion_run WHERE status IN ('ok','warning')")
    if not last_run.empty and pd.notna(last_run.loc[0, "t"]):
        st.caption(f"Última actualización: {pd.to_datetime(last_run.loc[0, 't']):%d/%m/%Y %H:%M} UTC")
    if st.button("↻ Recargar datos"):
        st.cache_data.clear()
        st.rerun()

P = kpis.Periods(D)
SB = sel_b or list(BN)   # sucursales en alcance (las de la marca si no se eligió ninguna)
if not BN:
    st.title(BRAND_NAME)
    st.info(f"**{BRAND_NAME}** todavía no tiene datos cargados. Sus tiendas aparecen solas al subir sus reportes "
            "(Uber Eats, Rappi o Justo) en la pantalla *Cargar reportes* o en el chat.")
    st.stop()
panel = panel_for(D, tuple(SB), tuple(sel_p))
F = lambda a, b: kpis.summarize(kpis.filt(panel, a, b))  # noqa: E731
scope = " · ".join(filter(None, [BRAND_NAME,
                                 ", ".join(BN[b] for b in sel_b) if sel_b else f"{len(BN)} sucursales",
                                 ", ".join(PN[p] for p in sel_p) if sel_p else
                                 (f"{len(PN)} plataformas" if len(PN) > 1 else next(iter(PN.values())))]))


DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]


@st.cache_data(ttl=600, show_spinner=False)
def _ever(branches: tuple) -> set:
    if not branches:
        return set()
    q = ",".join(f"'{b}'" for b in branches)
    return set(sql(f"SELECT DISTINCT platform_id FROM orders WHERE branch_id IN ({q})")["platform_id"])


def _platforms_ever() -> set:
    """Plataformas donde la selección ha tenido pedidos alguna vez (para no avisar por las que no usa)."""
    return _ever(tuple(SB))


def header(title: str, subtitle: str = ""):
    if DEMO:
        st.markdown('<div class="demo-banner">⚠ DATOS DE DEMOSTRACIÓN · sintéticos, no corresponden al negocio real</div>',
                    unsafe_allow_html=True)
    recent = panel[(panel["business_date"] > D - timedelta(days=7)) & (panel["orders"] > 0)]
    present = set(recent["platform_id"].unique())
    ever = set(panel[panel["orders"] > 0]["platform_id"].unique()) | _platforms_ever()
    missing = [PN[p] for p in (sel_p or list(PN)) if p not in present and p in ever]
    if missing:
        st.warning(f"**Datos parciales:** no hay órdenes cargadas de {', '.join(missing)} en los últimos 7 días. "
                   f"Las cifras de esta pantalla incluyen solo: {', '.join(PN[p] for p in present) or 'ninguna plataforma'}.",
                   icon="⚠️")
    st.markdown(f"## {title}")
    nota = ""
    if kpis.sales_col() == "net":
        nota = " · Venta real = precio de lista − descuentos que paga el local"
        if "pedidosya" in present:
            nota += " (PedidosYa: a precio de lista, su reporte diario no trae descuentos)"
    st.caption(f"{scope} · día analizado: {DIAS[D.weekday()]} {D:%d/%m/%Y}" + (f" · {subtitle}" if subtitle else "") + nota)


def metric(col, label, value, delta=None, help=None, inverse=False, neutral=False):
    """neutral=True: el texto bajo el valor es informativo (no una variación), sin flecha ni color."""
    if neutral:
        col.metric(label, value, delta, delta_color="off", delta_arrow="off", help=help)
    else:
        col.metric(label, value, delta, delta_color="inverse" if inverse else "normal", help=help)


def alert_cards(df: pd.DataFrame, limit: int | None = None):
    colors = {"ROJO": "#d03b3b", "AMARILLO": "#fab219", "VERDE": "#0ca30c"}
    for r in df.head(limit or len(df)).itertuples():
        where = " · ".join(filter(None, [BN.get(r.branch_id) if r.branch_id else None,
                                          PN.get(r.platform_id) if r.platform_id else None])) or "Consolidado"
        st.markdown(
            f'<div class="alert-card" style="border-color:{colors[r.level]}">'
            f'<b>{LEVEL_ICON[r.level]} {r.level} · {r.title}</b><br>'
            f'<span style="opacity:.85">{r.what}</span><br>'
            f'<small><b>Dónde:</b> {where} · <b>Magnitud:</b> {r.magnitude} · <b>Comparado con:</b> {r.comparison}</small><br>'
            f'<small><b>Acción recomendada:</b> {r.recommendation}</small></div>', unsafe_allow_html=True)


def ai_rep() -> pd.DataFrame:
    r = sql("SELECT content_md, model, generated_at, brand_id FROM ai_report WHERE business_date = :d", d=D.isoformat())
    return r[r["brand_id"].isna() if BRAND is None else (r["brand_id"] == BRAND)].reset_index(drop=True)


def load_alerts() -> pd.DataFrame:
    a = sql("SELECT * FROM alert WHERE business_date = :d", d=D.isoformat())
    a = a[a["brand_id"].isna() | a["brand_id"].isin(SEL_BRANDS)]
    if sel_b:
        a = a[a["branch_id"].isna() | a["branch_id"].isin(sel_b)]
    if sel_p:
        a = a[a["platform_id"].isna() | a["platform_id"].isin(sel_p)]
    a["o"] = a["level"].map({"ROJO": 0, "AMARILLO": 1, "VERDE": 2})
    return a.sort_values("o")


def pace_chart(kind: str):
    """Curva acumulada: período actual vs anterior + proyección (línea punteada)."""
    if kind == "week":
        start, end = P.week_full
        bstart = P.prev_week_full[0]
        labels = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
        n = 7
        prev_name = "Semana anterior"
    else:
        start, end = P.month_start, P.month_end
        bstart, bend = P.prev_month_full
        n = (end - start).days + 1
        labels = [str(i + 1) for i in range(max(n, (bend - bstart).days + 1))]
        prev_name = "Mes anterior"
    cur = panel[(panel.business_date >= start) & (panel.business_date <= D)].groupby("business_date")["sales"].sum()
    cur_c = [cur.get(start + timedelta(days=i), 0) for i in range((D - start).days + 1)]
    bend_ = bstart + timedelta(days=len(labels) - 1) if kind == "month" else bstart + timedelta(days=6)
    if kind == "month":
        bend_ = P.prev_month_full[1]
    base = panel[(panel.business_date >= bstart) & (panel.business_date <= bend_)].groupby("business_date")["sales"].sum()
    base_c = [base.get(bstart + timedelta(days=i), 0) for i in range((bend_ - bstart).days + 1)]
    cum = pd.Series(cur_c).cumsum()
    bcum = pd.Series(base_c).cumsum()
    rr = kpis.run_rate(panel, D, kind).iloc[0]
    fig = go.Figure()
    fig.add_scatter(x=labels[:len(bcum)], y=bcum, name=prev_name, line=dict(color=BASE, width=2))
    fig.add_scatter(x=labels[:len(cum)], y=cum, name="Actual (real)", line=dict(color=CUR, width=2.5),
                    mode="lines+markers", marker=dict(size=8))
    # proyección: reparte lo que falta según el patrón por día de semana
    if len(cum) < n and pd.notna(rr["sales_proj"]):
        remaining = [start + timedelta(days=i) for i in range(len(cum), n)]
        w, _ = kpis.dow_weights(kpis.filt(panel, *P.history), "sales", dmin, P.history[1])
        ws = [w.get(d.weekday(), 1) if w else 1 for d in remaining]
        left = rr["sales_proj"] - cum.iloc[-1]
        proj = [cum.iloc[-1]] + list(cum.iloc[-1] + pd.Series(ws).cumsum() / sum(ws) * left)
        fig.add_scatter(x=labels[len(cum) - 1:n], y=proj, name=f"Proyección ({rr['method']})",
                        line=dict(color=PROJ, width=2, dash="dash"))
    fig.update_layout(title=dict(text=f"{SALES_LABEL} acumulada", font=dict(size=14)))
    return chart_layout(fig, 300), rr


# ====================================================================== PANTALLAS
def page_resumen():
    header("Resumen ejecutivo")
    y, d1, d7 = F(D, D), F(D - timedelta(days=1), D - timedelta(days=1)), F(D - timedelta(days=7), D - timedelta(days=7))
    wtd, wtdp = F(*P.wtd), F(*P.wtd_prev)
    mtd, mtdp = F(*P.mtd), F(*P.prev_mtd)
    rrw = kpis.run_rate(panel, D, "week").iloc[0]
    rrm = kpis.run_rate(panel, D, "month").iloc[0]

    st.markdown("##### Ventas")
    st.caption("Variaciones: ayer vs mismo día de la semana anterior · semana y mes vs misma altura del período "
               "anterior · proyecciones vs período anterior completo (real).")
    c = st.columns(5)
    metric(c[0], f"{SALES_LABEL} ayer", money(y["sales"]), pctf(kpis.pct(y["sales"], d7["sales"])),
           help=f"Mismo día sem. anterior: {money(d7['sales'])}. Día anterior: {money(d1['sales'])} "
                f"({pctf(kpis.pct(y['sales'], d1['sales']))})")
    metric(c[1], "Semana acumulada", money(wtd["sales"]), pctf(kpis.pct(wtd["sales"], wtdp["sales"])),
           help=f"{P.wtd[0]:%d/%m}–{P.wtd[1]:%d/%m}: {money(wtd['sales'])} vs "
                f"{P.wtd_prev[0]:%d/%m}–{P.wtd_prev[1]:%d/%m}: {money(wtdp['sales'])}")
    metric(c[2], "Proyección semana", money(rrw["sales_proj"]), pctf(rrw["vs_base_pct"]),
           help=f"PROYECCIÓN (run rate). Semana anterior real: {money(rrw['base_sales'])}. Método: {rrw['method']} "
                f"({rrw['weeks_history']} semanas de historia).")
    metric(c[3], "Mes acumulado", money(mtd["sales"]), pctf(kpis.pct(mtd["sales"], mtdp["sales"])),
           help=f"Mes anterior, mismos {D.day} días: {money(mtdp['sales'])}")
    metric(c[4], "Proyección mes", money(rrm["sales_proj"]), pctf(rrm["vs_base_pct"]),
           help=f"PROYECCIÓN (run rate). Mes anterior completo real: {money(rrm['base_sales'])}. "
                f"Método: {rrm['method']}.")

    st.markdown("##### Operación ayer")
    c = st.columns(5)
    metric(c[0], "Órdenes", num(y["orders"]), pctf(kpis.pct(y["orders"], d7["orders"])))
    metric(c[1], "Ticket promedio", money(y["ticket"]), pctf(kpis.pct(y["ticket"], d7["ticket"])))
    metric(c[2], "Conversión", pctf(y["conversion"], False, 2),
           ppf(y["conversion"] - d7["conversion"]) if y["conversion"] and d7["conversion"] else None,
           help="Órdenes / sesiones, solo donde la plataforma informa sesiones. Definiciones distintas por plataforma.")
    metric(c[3], f"Resarcimientos ({pctf(y['adj_rate'], False)} venta)", money(y["adj_amount"]),
           pctf(kpis.pct(y["adj_amount"], d7["adj_amount"])), inverse=True,
           help=f"{num(y['adj_count'])} casos. Mismo día sem. ant.: {money(d7['adj_amount'])}")
    metric(c[4], "Open Time", pctf(y["availability"], False),
           ppf(y["availability"] - d7["availability"]) if y["availability"] and d7["availability"] else None,
           help=f"Tiempo disponible / horario programado. {num(y['unavailable_minutes'])} min fuera de línea ayer.")

    platform_overview()

    left, right = st.columns([3, 2])
    with left:
        tab_w, tab_m = st.tabs(["Ritmo semanal", "Ritmo mensual"])
        with tab_w:
            fig, _ = pace_chart("week")
            st.plotly_chart(fig, use_container_width=True, theme="streamlit")
        with tab_m:
            fig, _ = pace_chart("month")
            st.plotly_chart(fig, use_container_width=True, theme="streamlit")
        st.markdown("##### ¿Quién explica la variación de la semana?")
        ct = kpis.contribution(panel, P.wtd, P.wtd_prev, "branch_id")
        if not ct.empty:
            ct["name"] = ct["branch_id"].map(BN)
            fig = go.Figure(go.Bar(x=ct["delta"], y=ct["name"], orientation="h",
                                   marker=dict(color=[POS if v >= 0 else NEG for v in ct["delta"]], cornerradius=4),
                                   text=[money(v) for v in ct["delta"]], textposition="outside",
                                   hovertemplate="%{y}: %{x:,.0f}<extra></extra>"))
            lim = float(ct["delta"].abs().max() or 1) * 1.45
            fig.update_xaxes(title=f"Δ {SALES_LABEL.lower()} vs misma altura semana anterior", range=[-lim, lim])
            st.plotly_chart(chart_layout(fig, 260, legend=False), use_container_width=True, theme="streamlit")
    with right:
        a = load_alerts()
        st.markdown(f"##### Alertas del día · {LEVEL_ICON['ROJO']} {int((a.level == 'ROJO').sum())} "
                    f"{LEVEL_ICON['AMARILLO']} {int((a.level == 'AMARILLO').sum())} "
                    f"{LEVEL_ICON['VERDE']} {int((a.level == 'VERDE').sum())}")
        alert_cards(a[a.level != "VERDE"], 6)
        rep = ai_rep()
        with st.expander("🧠 Informe del analista IA", expanded=False):
            if rep.empty:
                st.info("Aún no hay informe IA para este día (se genera en la corrida diaria).")
            else:
                st.markdown(rep.loc[0, "content_md"])


PERIOD_OPTS = {
    "Ayer vs mismo día semana anterior": lambda: ((D, D), (D - timedelta(days=7), D - timedelta(days=7))),
    "Semana acumulada vs misma altura sem. anterior": lambda: (P.wtd, P.wtd_prev),
    "Mes acumulado vs mismos días mes anterior": lambda: (P.mtd, P.prev_mtd),
}


def entity_view(by: str, names: dict, page_title: str):
    header(page_title)
    opt = st.radio("Período", list(PERIOD_OPTS), horizontal=True, index=1)
    cur_r, base_r = PERIOD_OPTS[opt]()
    t = kpis.entity_table(panel, cur_r, base_r, by)
    if t.empty:
        st.info("Sin datos para los filtros elegidos.")
        return t
    rr = kpis.run_rate(panel, D, "week", by).set_index("group")
    rrm = kpis.run_rate(panel, D, "month", by).set_index("group")
    t["proy_semana"] = t[by].map(rr["sales_proj"])
    t["proy_sem_vs_ant"] = t[by].map(rr["vs_base_pct"])
    t["proy_mes"] = t[by].map(rrm["sales_proj"])
    t.insert(0, "nombre", t[by].map(names))
    show = t.drop(columns=[by, "venta_base"]).copy()
    for c in show.columns:
        if c != "nombre":
            show[c] = pd.to_numeric(show[c], errors="coerce").astype(float)
    for c in ["ticket", "venta", "liquidacion", "resarcimientos", "proy_semana", "proy_mes"]:
        show[c] = show[c].round(0)
    for c in ["var_venta", "var_ordenes", "var_ticket", "var_sesiones", "conversion", "disponibilidad",
              "resarc_pct", "var_resarc", "cancel_pct", "take_rate", "proy_sem_vs_ant"]:
        show[c] = show[c] * 100
    show["var_conversion_pp"] = show["var_conversion_pp"] * 100
    pc = lambda label: st.column_config.NumberColumn(label, format="%+.1f%%")  # noqa: E731
    st.dataframe(
        show, hide_index=True, use_container_width=True,
        column_config={
            "nombre": st.column_config.TextColumn("", pinned=True),
            "venta": st.column_config.NumberColumn(SALES_LABEL, format="localized"),
            "var_venta": pc("Δ venta"), "ordenes": st.column_config.NumberColumn("Órdenes", format="localized"),
            "var_ordenes": pc("Δ órdenes"), "ticket": st.column_config.NumberColumn("Ticket", format="localized"),
            "var_ticket": pc("Δ ticket"), "sesiones": st.column_config.NumberColumn("Sesiones", format="localized"),
            "var_sesiones": pc("Δ sesiones"),
            "conversion": st.column_config.NumberColumn("Conversión", format="%.2f%%"),
            "var_conversion_pp": st.column_config.NumberColumn("Δ conv (pp)", format="%+.2f"),
            "disponibilidad": st.column_config.NumberColumn("Open Time %", format="%.1f%%"),
            "min_no_disponible": st.column_config.NumberColumn("Min. fuera de línea", format="localized"),
            "resarcimientos": st.column_config.NumberColumn("Resarcimientos $", format="localized"),
            "resarc_pct": st.column_config.NumberColumn("Resarc. % venta", format="%.2f%%"),
            "var_resarc": pc("Δ resarc."),
            "cancelaciones": st.column_config.NumberColumn("Cancel.", format="localized"),
            "cancel_pct": st.column_config.NumberColumn("Cancel. %", format="%.1f%%"),
            "liquidacion": st.column_config.NumberColumn("Liquidación", format="localized",
                                                         help="Lo que paga la plataforma. Ver columna 'Liq. estimada'."),
            "take_rate": st.column_config.NumberColumn("Costo plataforma %", format="%.1f%%",
                                                       help="(Venta bruta − liquidación) / venta bruta"),
            "liq_estimada": st.column_config.CheckboxColumn("Liq. estimada"),
            "proy_semana": st.column_config.NumberColumn("Proy. semana", format="localized"),
            "proy_sem_vs_ant": pc("Proy. vs sem. ant."),
            "proy_mes": st.column_config.NumberColumn("Proy. mes", format="localized"),
        })
    st.caption("Hacé clic en el encabezado de una columna para ordenar. Δ = variación vs el período base elegido. "
               "Proyecciones = run rate con patrón por día de semana.")
    return t



def uber_weekly_section():
    """Tendencia semanal de Uber por tienda (resumen del portal; no requiere detalle por pedido)."""
    w = sql("SELECT branch_id, week_start, sales, orders FROM weekly_summary WHERE platform_id='ubereats' ORDER BY week_start")
    if w.empty:
        return
    w["week_start"] = pd.to_datetime(w["week_start"])
    w = w[w["week_start"] <= pd.Timestamp(D)]
    allk = f"ALL_{BRAND}" if BRAND else None
    pv = w.pivot(index="week_start", columns="branch_id", values="sales")
    stores = [c for c in pv.columns if c in BN and c in SB]
    if allk in pv.columns:
        known = [c for c in pv.columns if not c.startswith("ALL_")]
        rest = [b for b in BN if b not in known and BRAND and "ubereats" in BRANDS[BRAND]["platforms"]]
        if rest and not sel_b:
            pv["_rest"] = pv[allk] - pv[known].sum(axis=1)
            stores.append("_rest")
    if not stores:
        return
    st.markdown("##### Uber Eats · venta semanal por tienda (resumen del portal)")
    fig = go.Figure()
    rest_names = " + ".join(BN[b] for b in BN if b not in pv.columns and b != "_rest")
    for i, c in enumerate(stores):
        name = BN.get(c, f"{rest_names} (por diferencia)")
        fig.add_scatter(x=pv.index, y=pv[c], name=name, mode="lines+markers",
                        line=dict(color=BRANCH_COLOR[i % len(BRANCH_COLOR)], width=2), marker=dict(size=7))
    st.plotly_chart(chart_layout(fig, 330), use_container_width=True, theme="streamlit")
    st.caption("Semanas de lunes a domingo. Fuente: Uber Eats Manager › Ventas (CSV por tienda). Las tiendas sin archivo "
               "propio se muestran juntas, calculadas como total − tiendas conocidas. La semana del 14/09 incluye "
               "el cierre por Fiestas Patrias.")

def page_sucursales():
    t = entity_view("branch_id", BN, "Sucursales")
    if t is None or t.empty:
        return
    c1, c2 = st.columns(2)
    with c1:
        s = t.sort_values("var_venta")
        fig = go.Figure(go.Bar(x=s["var_venta"] * 100, y=s["nombre"], orientation="h",
                               marker=dict(color=[POS if v >= 0 else NEG for v in s["var_venta"].fillna(0)], cornerradius=4),
                               text=[pctf(v) for v in s["var_venta"]], textposition="outside",
                               hovertemplate="%{y}: %{x:.1f}%<extra></extra>"))
        fig.update_layout(title=dict(text="Variación de venta por sucursal (%)", font=dict(size=14)))
        lim = float(s["var_venta"].abs().max() or 0.1) * 100 * 1.35
        fig.update_xaxes(ticksuffix="%", range=[-lim, lim])
        st.plotly_chart(chart_layout(fig, 280, False), use_container_width=True, theme="streamlit")
    with c2:
        sel = st.selectbox("Detalle diario de", list(BN), format_func=BN.get)
        sub = kpis.filt(panel[panel.branch_id == sel], D - timedelta(days=27), D)
        g = sub.groupby(["business_date", "platform_id"])["sales"].sum().reset_index()
        fig = go.Figure()
        for p in PN:
            gp = g[g.platform_id == p]
            if not gp.empty:
                fig.add_bar(x=gp.business_date, y=gp.sales, name=PN[p], marker=dict(color=PLAT_COLOR[p]))
        fig.update_layout(barmode="stack", bargap=0.25,
                          title=dict(text=f"{BN[sel]} · venta diaria por plataforma (28 días)", font=dict(size=14)))
        st.plotly_chart(chart_layout(fig, 280), use_container_width=True, theme="streamlit")


def _sucursales_extra():
    uber_weekly_section()


def page_plataformas():
    t = entity_view("platform_id", PN, "Plataformas")
    if t is None or t.empty:
        return
    st.info("Las **sesiones** se definen distinto en cada plataforma (ver Configuración). Compará la conversión "
            "de cada plataforma contra sí misma en el tiempo; entre plataformas, solo como referencia.", icon="ℹ️")
    # solo semanas COMPLETAS (una semana a medias parecería una caída)
    sub = kpis.filt(panel, P.week_start - timedelta(days=56), P.week_start - timedelta(days=1))
    sub = sub[sub.business_date >= (dmin + timedelta(days=(7 - dmin.weekday()) % 7))]
    weekly = sub.assign(week=pd.to_datetime(sub.business_date).dt.to_period("W-SUN").dt.start_time)
    c1, c2 = st.columns(2)
    for col, metric_name, title, fmt in ((c1, "sales", f"{SALES_LABEL} por semana completa", ",.0f"),
                                         (c2, "conv", "Conversión por semana completa (órdenes/sesiones)", ".1%")):
        fig = go.Figure()
        for p in PN:
            w = weekly[weekly.platform_id == p].groupby("week")[["sales", "orders_s", "sessions"]].sum()
            if w.empty:
                continue
            y = w["sales"] if metric_name == "sales" else w["orders_s"] / w["sessions"].replace(0, pd.NA)
            fig.add_scatter(x=w.index, y=y, name=PN[p], mode="lines+markers",
                            line=dict(color=PLAT_COLOR[p], width=2), marker=dict(size=8))
        fig.update_layout(title=dict(text=title, font=dict(size=14)))
        fig = chart_layout(fig, 300)
        fig.update_yaxes(tickformat=fmt)
        col.plotly_chart(fig, use_container_width=True, theme="streamlit")
    st.markdown("##### Descomposición de la variación semanal: Venta = Sesiones × Conversión × Ticket")
    rows = []
    for (b, p), s in panel.groupby(["branch_id", "platform_id"]):
        dec = kpis.decompose(kpis.summarize(kpis.filt(s, *P.wtd)), kpis.summarize(kpis.filt(s, *P.wtd_prev)))
        if dec:
            rows.append({"Sucursal": BN[b], "Plataforma": PN[p], "Δ venta": dec["delta"],
                         "por sesiones": dec["sesiones"], "por conversión": dec["conversion"], "por ticket": dec["ticket"],
                         "Δ sesiones %": (dec["pct"]["sesiones"] or 0) * 100,
                         "Δ conversión %": (dec["pct"]["conversion"] or 0) * 100,
                         "Δ ticket %": (dec["pct"]["ticket"] or 0) * 100})
    if rows:
        dd = pd.DataFrame(rows).sort_values("Δ venta").round(0)
        loc = st.column_config.NumberColumn(format="localized")
        pc = st.column_config.NumberColumn(format="%+.1f%%")
        st.dataframe(dd, hide_index=True, use_container_width=True,
                     column_config={"Δ venta": loc, "por sesiones": loc, "por conversión": loc, "por ticket": loc,
                                    "Δ sesiones %": pc, "Δ conversión %": pc, "Δ ticket %": pc})
        st.caption("Semana actual acumulada vs misma altura de la semana anterior. Las tres columnas 'por …' suman "
                   "exactamente el Δ venta (método LMDI): indican si el cambio vino de tráfico, conversión o ticket.")


def page_mix():
    header("Mix de productos")
    opt = st.radio("Período", list(PERIOD_OPTS), horizontal=True, index=1)
    cur_r, base_r = PERIOD_OPTS[opt]()
    cur = mix_for(*cur_r, tuple(SB), tuple(sel_p))
    base = mix_for(*base_r, tuple(SB), tuple(sel_p))
    if cur.empty:
        st.info("No hay detalle de productos para este período/filtros.")
        return
    prods = st.multiselect("Filtrar productos", sorted(cur["product"].dropna().unique()), placeholder="Todos")
    if prods:
        cur, base = cur[cur["product"].isin(prods)], base[base["product"].isin(prods)]
    m = kpis.mix_compare(cur, base)
    c1, c2 = st.columns([3, 2])
    with c1:
        top = m.head(15).iloc[::-1]
        fig = go.Figure(go.Bar(x=top["revenue"], y=top["product"], orientation="h",
                               marker=dict(color=CUR, cornerradius=4),
                               customdata=top[["units", "share"]],
                               hovertemplate="%{y}<br>Venta %{x:,.0f}<br>Unidades %{customdata[0]:,.0f}"
                                             "<br>Participación %{customdata[1]:.1%}<extra></extra>"))
        fig.update_layout(title=dict(text="Ranking por facturación", font=dict(size=14)))
        st.plotly_chart(chart_layout(fig, 420, False), use_container_width=True, theme="streamlit")
    with c2:
        st.markdown("##### Mayores cambios vs período base")
        mv = m[(m["revenue_base"] > 0) | (m["revenue"] > 0)].copy()
        mv = mv.reindex(mv["delta_revenue"].abs().sort_values(ascending=False).index).head(10)
        st.dataframe(pd.DataFrame({"Producto": mv["product"], "Δ venta": mv["delta_revenue"],
                                   "Δ unid. %": mv["var_units"] * 100, "Δ partic. (pp)": mv["share_pp"] * 100}),
                     hide_index=True, use_container_width=True,
                     column_config={"Δ venta": st.column_config.NumberColumn(format="localized"),
                                    "Δ unid. %": st.column_config.NumberColumn(format="%+.1f%%"),
                                    "Δ partic. (pp)": st.column_config.NumberColumn(format="%+.2f")})
    st.markdown("##### Ranking completo")
    st.dataframe(pd.DataFrame({"Producto": m["product"], "Categoría": m["category"], "Unidades": m["units"],
                               "Venta": m["revenue"], "Participación %": m["share"] * 100,
                               "Δ unidades %": m["var_units"] * 100, "Δ venta %": m["var_revenue"] * 100,
                               "Δ partic. (pp)": m["share_pp"] * 100}),
                 hide_index=True, use_container_width=True,
                 column_config={"Unidades": st.column_config.NumberColumn(format="localized"),
                                "Venta": st.column_config.NumberColumn(format="localized"),
                                "Participación %": st.column_config.ProgressColumn(format="%.1f%%", min_value=0,
                                                                                   max_value=float(max(m["share"].max() * 100, 1))),
                                "Δ unidades %": st.column_config.NumberColumn(format="%+.1f%%"),
                                "Δ venta %": st.column_config.NumberColumn(format="%+.1f%%"),
                                "Δ partic. (pp)": st.column_config.NumberColumn(format="%+.2f")})
    c1, c2 = st.columns([3, 2])
    with c1:
        st.markdown("##### Participación de cada producto por sucursal")
        hm = cur.groupby(["branch_id", "product"])["revenue"].sum().reset_index()
        hm["share"] = hm["revenue"] / hm.groupby("branch_id")["revenue"].transform("sum")
        top_names = m.head(12)["product"].tolist()
        pv = hm[hm["product"].isin(top_names)].pivot(index="product", columns="branch_id", values="share") \
            .reindex(top_names).rename(columns=BN)
        fig = go.Figure(go.Heatmap(z=pv.values, x=list(pv.columns), y=list(pv.index),
                                   colorscale=[[0, "#cde2fb"], [0.5, "#3987e5"], [1, "#104281"]],
                                   xgap=2, ygap=2, hovertemplate="%{y} · %{x}: %{z:.1%}<extra></extra>",
                                   colorbar=dict(tickformat=".0%")))
        fig.update_yaxes(autorange="reversed")
        st.plotly_chart(chart_layout(fig, 420, False), use_container_width=True, theme="streamlit")
    with c2:
        st.markdown("##### Sucursales con mix más distinto al resto")
        dv = kpis.branch_mix_divergence(cur)
        if not dv.empty:
            dv["branch_id"] = dv["branch_id"].map(BN)
            dv["divergencia"] = dv["divergencia"] * 100
            st.dataframe(dv.rename(columns={"branch_id": "Sucursal", "divergencia": "Divergencia %",
                                            "sobre_representado": "Vende más que el resto",
                                            "sub_representado": "Vende menos que el resto"}),
                         hide_index=True, use_container_width=True,
                         column_config={"Divergencia %": st.column_config.NumberColumn(format="%.1f")})
            st.caption("0% = mix idéntico al del resto de las sucursales; 100% = totalmente distinto.")
    by_p = cur.groupby(["platform_id", "product"])["revenue"].sum().reset_index()
    if by_p["platform_id"].nunique() > 1:
        st.markdown("##### Mix por plataforma (participación de los 8 productos principales)")
        by_p["share"] = by_p["revenue"] / by_p.groupby("platform_id")["revenue"].transform("sum")
        top8 = m.head(8)["product"].tolist()
        fig = go.Figure()
        for p in PN:
            s = by_p[(by_p.platform_id == p) & by_p["product"].isin(top8)].set_index("product").reindex(top8)
            fig.add_bar(x=top8, y=s["share"], name=PN[p], marker=dict(color=PLAT_COLOR[p], cornerradius=4))
        fig = chart_layout(fig, 320)
        fig.update_layout(barmode="group", bargap=0.25, bargroupgap=0.08)
        fig.update_yaxes(tickformat=".0%")
        st.plotly_chart(fig, use_container_width=True, theme="streamlit")


def comparison_table(rows: list[tuple[str, dict]], proj: pd.Series | None):
    metrics = [("Venta", "sales", money), ("Órdenes", "orders", num), ("Ticket medio", "ticket", money),
               ("Sesiones", "sessions", num), ("Conversión", "conversion", lambda v: pctf(v, False, 2)),
               ("Open Time (h)", "open_minutes", lambda v: num(v / 60 if v else v)),
               ("Disponibilidad", "availability", lambda v: pctf(v, False)),
               ("Resarcimientos $", "adj_amount", money), ("Resarcimientos % venta", "adj_rate", lambda v: pctf(v, False, 2)),
               ("Cancelaciones", "cancelled_orders", num), ("Cancelaciones %", "cancel_rate", lambda v: pctf(v, False))]
    proj_map = {"sales": "sales_proj", "orders": "orders_proj", "ticket": "ticket_proj", "sessions": "sessions_proj",
                "conversion": "conversion_proj", "adj_amount": "adj_amount_proj", "adj_rate": "adj_rate_proj",
                "cancelled_orders": "cancelled_orders_proj", "open_minutes": "open_minutes_proj"}
    out = []
    for label, key, f in metrics:
        r = {"Indicador": label}
        for name, s in rows:
            r[name] = f(s.get(key))
        a, b = rows[0][1].get(key), rows[1][1].get(key)
        r["Δ actual vs base"] = (ppf(a - b) if key in ("conversion", "availability", "adj_rate", "cancel_rate")
                                 and a is not None and b is not None else pctf(kpis.pct(a, b)))
        if proj is not None:
            pv = proj.get(proj_map.get(key, ""), None)
            r["PROYECCIÓN cierre"] = f(pv) if key in proj_map and pv is not None and not pd.isna(pv) else "–"
            full = rows[2][1].get(key)
            if key not in proj_map or pv is None or pd.isna(pv):
                r["Proy. vs período ant. completo"] = "–"
            elif key in ("conversion", "adj_rate"):
                r["Proy. vs período ant. completo"] = ppf(pv - full) if full is not None else "–"
            else:
                r["Proy. vs período ant. completo"] = pctf(kpis.pct(pv, full))
        out.append(r)
    st.dataframe(pd.DataFrame(out), hide_index=True, use_container_width=True)



def uber_product_section():
    pp = sql("SELECT product, sales, units, sales_delta_pct, units_delta_pct, start_date, end_date FROM product_period "
             "WHERE platform_id='ubereats' ORDER BY sales DESC")
    if pp.empty or BRAND != "kobo":
        return
    st.markdown("---\n##### Uber Eats · ranking de productos (resumen del portal, 6 tiendas)")
    st.caption(f"Período {pd.to_datetime(pp['start_date'].iloc[0]):%d/%m} – {pd.to_datetime(pp['end_date'].iloc[0]):%d/%m/%Y}; "
               "variación vs el período anterior de igual duración, según Uber.")
    pp["share"] = pp["sales"] / pp["sales"].sum() * 100
    c1, c2 = st.columns([3, 2])
    with c1:
        top = pp.head(15).iloc[::-1]
        fig = go.Figure(go.Bar(x=top["sales"], y=top["product"], orientation="h", marker=dict(color=PLAT_COLOR["ubereats"],
                               cornerradius=4), customdata=top[["share", "sales_delta_pct"]],
                               hovertemplate="%{y}<br>Venta %{x:,.0f}<br>Participación %{customdata[0]:.1f}%"
                                             "<br>Δ %{customdata[1]:+.1f}%<extra></extra>"))
        st.plotly_chart(chart_layout(fig, 430, False), use_container_width=True, theme="streamlit")
    with c2:
        mv = pp[pp["sales"] > pp["sales"].quantile(0.75)].dropna(subset=["sales_delta_pct"])
        st.markdown("Productos relevantes que más cambiaron")
        mv = mv.reindex(mv["sales_delta_pct"].abs().sort_values(ascending=False).index).head(10)
        st.dataframe(pd.DataFrame({"Producto": mv["product"], "Δ venta %": mv["sales_delta_pct"],
                                   "Partic. %": mv["share"]}), hide_index=True, use_container_width=True,
                     column_config={"Δ venta %": st.column_config.NumberColumn(format="%+.1f%%"),
                                    "Partic. %": st.column_config.NumberColumn(format="%.1f%%")})
    with st.expander("Ranking completo Uber"):
        st.dataframe(pd.DataFrame({"Producto": pp["product"], "Venta": pp["sales"], "Unidades": pp["units"],
                                   "Participación %": pp["share"], "Δ venta %": pp["sales_delta_pct"]}),
                     hide_index=True, use_container_width=True,
                     column_config={"Venta": st.column_config.NumberColumn(format="localized"),
                                    "Participación %": st.column_config.NumberColumn(format="%.1f%%"),
                                    "Δ venta %": st.column_config.NumberColumn(format="%+.1f%%")})


def hourly_section():
    h = sql("SELECT dow, hour, sales, orders, start_date, end_date FROM hourly_period WHERE platform_id='ubereats'")
    if h.empty or BRAND != "kobo":
        return
    st.markdown("##### Uber Eats · ¿cuándo se vende? (día × hora, 6 tiendas)")
    pv = h.pivot_table(index="dow", columns="hour", values="sales", aggfunc="sum").reindex(range(7))
    pv = pv.reindex(columns=range(int(h["hour"].min()), 24)).fillna(0)
    labels = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
    fig = go.Figure(go.Heatmap(z=pv.values / 1e6, x=[f"{c}h" for c in pv.columns], y=labels,
                               colorscale=[[0, "#f0efec"], [0.15, "#cde2fb"], [0.5, "#3987e5"], [1, "#104281"]],
                               xgap=2, ygap=2, colorbar=dict(title="$ M"),
                               hovertemplate="%{y} %{x}: $%{z:.1f} M<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    st.plotly_chart(chart_layout(fig, 300, False), use_container_width=True, theme="streamlit")
    tot = h["sales"].sum()
    din = h[h["hour"] >= 19]["sales"].sum() / tot
    lun = h[(h["hour"] >= 12) & (h["hour"] <= 16)]["sales"].sum() / tot
    st.caption(f"Cena (19–23 h): {din * 100:.0f}% de la venta · almuerzo (12–16 h): {lun * 100:.0f}% · "
               f"17–18 h casi sin venta · domingo prácticamente cerrado. Acumulado "
               f"{pd.to_datetime(h['start_date'].iloc[0]):%d/%m} – {pd.to_datetime(h['end_date'].iloc[0]):%d/%m}.")

def page_semanal():
    header("Análisis semanal", f"semana {P.week_start:%d/%m} – {P.week_full[1]:%d/%m}")
    rr = kpis.run_rate(panel, D, "week").iloc[0]
    comparison_table([(f"Semana actual ({P.wtd[0]:%d/%m}–{P.wtd[1]:%d/%m})", F(*P.wtd)),
                      (f"Sem. anterior misma altura ({P.wtd_prev[0]:%d/%m}–{P.wtd_prev[1]:%d/%m})", F(*P.wtd_prev)),
                      ("Semana anterior completa", F(*P.prev_week_full))], rr)
    st.caption(f"Comparación homogénea: mismos días de semana y mismo corte horario. PROYECCIÓN = run rate "
               f"({rr['method']}, {rr['weeks_history']} semanas de historia). Tasas en puntos porcentuales (pp).")
    c1, c2 = st.columns(2)
    with c1:
        fig, _ = pace_chart("week")
        st.plotly_chart(fig, use_container_width=True, theme="streamlit")
    with c2:
        labels = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
        cur = [F(P.week_start + timedelta(days=i), P.week_start + timedelta(days=i))["sales"] if P.week_start + timedelta(days=i) <= D else None for i in range(7)]
        prev = [F(P.prev_week_full[0] + timedelta(days=i), P.prev_week_full[0] + timedelta(days=i))["sales"] for i in range(7)]
        fig = go.Figure()
        fig.add_bar(x=labels, y=prev, name="Semana anterior", marker=dict(color=BASE, cornerradius=4))
        fig.add_bar(x=labels, y=cur, name="Semana actual", marker=dict(color=CUR, cornerradius=4))
        fig.update_layout(barmode="group", bargap=0.3, bargroupgap=0.08,
                          title=dict(text="Día contra día (lunes vs lunes…)", font=dict(size=14)))
        st.plotly_chart(chart_layout(fig, 300), use_container_width=True, theme="streamlit")
    st.markdown("##### Proyección de cierre semanal por sucursal y plataforma")
    c1, c2 = st.columns(2)
    for col, by, names in ((c1, "branch_id", BN), (c2, "platform_id", PN)):
        r = kpis.run_rate(panel, D, "week", by)
        col.dataframe(pd.DataFrame({"": r["group"].map(names), "Real a la fecha": r["sales_actual"],
                                    "PROYECCIÓN": r["sales_proj"], "Semana ant. real": r["base_sales"],
                                    "Δ %": r["vs_base_pct"] * 100}),
                      hide_index=True, use_container_width=True,
                      column_config={k: st.column_config.NumberColumn(format="localized")
                                     for k in ["Real a la fecha", "PROYECCIÓN", "Semana ant. real"]} |
                      {"Δ %": st.column_config.NumberColumn(format="%+.1f%%")})


def page_mensual():
    header("Análisis mensual", f"{MESES[D.month - 1]} {D.year}")
    rr = kpis.run_rate(panel, D, "month").iloc[0]
    comparison_table([(f"Mes actual real (1–{D.day})", F(*P.mtd)),
                      (f"Mes anterior mismos días (1–{P.prev_mtd[1].day})", F(*P.prev_mtd)),
                      ("Mes anterior completo", F(*P.prev_month_full))], rr)
    st.caption(f"Día {rr['days_elapsed']} de {rr['days_total']}. PROYECCIÓN mensual: real acumulado × "
               f"(peso de todos los días del mes / peso de los días transcurridos), pesos = venta promedio por "
               f"día de semana ({rr['method']}). No contempla feriados aún.")
    fig, _ = pace_chart("month")
    st.plotly_chart(fig, use_container_width=True, theme="streamlit")
    st.markdown("##### Proyección de cierre mensual por sucursal y plataforma")
    c1, c2 = st.columns(2)
    for col, by, names in ((c1, "branch_id", BN), (c2, "platform_id", PN)):
        r = kpis.run_rate(panel, D, "month", by)
        col.dataframe(pd.DataFrame({"": r["group"].map(names), "Real a la fecha": r["sales_actual"],
                                    "PROYECCIÓN": r["sales_proj"], "Órdenes proy.": r["orders_proj"],
                                    "Mes ant. real": r["base_sales"], "Δ %": r["vs_base_pct"] * 100}),
                      hide_index=True, use_container_width=True,
                      column_config={k: st.column_config.NumberColumn(format="localized")
                                     for k in ["Real a la fecha", "PROYECCIÓN", "Órdenes proy.", "Mes ant. real"]} |
                      {"Δ %": st.column_config.NumberColumn(format="%+.1f%%")})


def page_alertas():
    header("Alertas y anomalías")
    a = load_alerts()
    lv = st.segmented_control("Nivel", ["ROJO", "AMARILLO", "VERDE"], default=["ROJO", "AMARILLO", "VERDE"],
                              selection_mode="multi")
    st.caption("Línea base: mismo día de la semana en las últimas 4 semanas. Solo se alerta cuando el desvío "
               "supera el umbral **y** es estadísticamente distinguible del ruido normal.")
    if a.empty:
        st.success("Sin alertas para este día.")
    alert_cards(a[a["level"].isin(lv or [])])
    st.markdown("---\n##### Calidad de datos")
    dq = sql("SELECT severity, check_name, platform_id, branch_id, detail, detected_at FROM dq_issue "
             "WHERE business_date = :d OR (business_date IS NULL AND detected_at >= :t) ORDER BY severity",
             d=D.isoformat(), t=(D - timedelta(days=2)).isoformat())
    if dq.empty:
        st.success("Sin problemas de datos detectados para este día.")
    else:
        st.dataframe(dq, hide_index=True, use_container_width=True)
    with st.expander("Registro de cargas (últimas 50)"):
        st.dataframe(sql("SELECT started_at, platform_id, source_type, source_name, dataset, rows_read, "
                         "rows_inserted, rows_updated, rows_rejected, status, message FROM ingestion_run "
                         "ORDER BY started_at DESC LIMIT 50"), hide_index=True, use_container_width=True)


PERIOD_OPTS_LONG = {
    "Semana acumulada": lambda: P.wtd,
    "Mes acumulado": lambda: P.mtd,
    "Últimas 4 semanas": lambda: (D - timedelta(days=27), D),
    "Últimas 12 semanas": lambda: (D - timedelta(days=83), D),
}


def _in(df, col="branch_id"):
    df = df[df[col].isin(SB)] if col in df else df
    return df[df["platform_id"].isin(sel_p)] if sel_p and "platform_id" in df else df


def page_rentabilidad():
    header("Rentabilidad y calidad")
    opt = st.radio("Período", list(PERIOD_OPTS_LONG), horizontal=True, index=3)
    a, b = PERIOD_OPTS_LONG[opt]()
    pr = {"a": a.isoformat(), "b": b.isoformat()}
    o = _in(sql("""SELECT branch_id, platform_id, COUNT(*) AS ordenes, SUM(gross_amount) AS bruta,
                   SUM(discount_merchant) AS desc_local, SUM(discount_platform) AS desc_plat,
                   SUM(commission) AS comision, SUM(other_fees) AS otros, SUM(payout_amount) AS liquidacion
                   FROM orders WHERE status='completed' AND business_date BETWEEN :a AND :b
                   GROUP BY branch_id, platform_id""", **pr))
    if o.empty:
        st.info("Sin órdenes en el período.")
        return
    adj = _in(sql("""SELECT branch_id, platform_id, SUM(amount) AS compensaciones FROM adjustments
                     WHERE business_date BETWEEN :a AND :b GROUP BY branch_id, platform_id""", **pr))
    ads = _in(sql("""SELECT branch_id, platform_id, SUM(CASE WHEN kind='ads' THEN amount ELSE 0 END) AS ads,
                     SUM(CASE WHEN kind<>'ads' THEN amount ELSE 0 END) AS ajustes FROM costs
                     WHERE business_date BETWEEN :a AND :b GROUP BY branch_id, platform_id""", **pr))
    m = o.merge(adj, how="left", on=["branch_id", "platform_id"]).merge(ads, how="left", on=["branch_id", "platform_id"])
    m = m.fillna({"compensaciones": 0, "ads": 0, "ajustes": 0, "comision": 0, "otros": 0})
    m["neta"] = m["bruta"] - m["desc_local"]
    m["resultado"] = m["neta"] - m["comision"] - m["otros"] - m["compensaciones"] - m["ads"] - m["ajustes"]

    st.markdown("##### De la venta bruta a lo que queda para el local")
    st.caption("Venta bruta (precio de menú) − descuentos que paga el local − comisión e IVA − otros cargos − "
               "compensaciones − publicidad = **resultado después de plataforma** (antes de costo de comida y operación).")
    by = st.radio("Ver por", ["Sucursal", "Plataforma"], horizontal=True)
    key = "branch_id" if by == "Sucursal" else "platform_id"
    g = m.groupby(key)[["ordenes", "bruta", "desc_local", "neta", "comision", "otros", "compensaciones", "ads",
                        "ajustes", "resultado"]].sum()
    g.index = g.index.map(BN_ALL if key == "branch_id" else PN_ALL)
    t = pd.DataFrame({"Órdenes": g["ordenes"], "Venta bruta": g["bruta"], "Ticket bruto": g["bruta"] / g["ordenes"],
                      "Descuentos %": g["desc_local"] / g["bruta"] * 100, "Venta neta": g["neta"],
                      "Comisión %": g["comision"] / g["bruta"] * 100, "Compensaciones %": g["compensaciones"] / g["bruta"] * 100,
                      "Publicidad $": g["ads"], "Publicidad %": g["ads"] / g["bruta"] * 100,
                      "Resultado": g["resultado"], "Resultado %": g["resultado"] / g["bruta"] * 100})
    for c_ in ["Venta bruta", "Ticket bruto", "Venta neta", "Publicidad $", "Resultado"]:
        t[c_] = t[c_].round(0)
    t = t.round(1)
    t.index.name = by
    loc = st.column_config.NumberColumn(format="localized")
    pc = st.column_config.NumberColumn(format="%.1f%%")
    st.dataframe(t, use_container_width=True, column_config={
        "Órdenes": loc, "Venta bruta": loc, "Ticket bruto": loc, "Venta neta": loc, "Publicidad $": loc, "Resultado": loc,
        "Descuentos %": pc, "Comisión %": pc, "Compensaciones %": pc, "Publicidad %": pc, "Resultado %": pc})
    tot = g.sum()
    steps = [("Venta bruta", tot["bruta"]), ("Descuentos", -tot["desc_local"]), ("Comisión", -tot["comision"]),
             ("Otros cargos", -tot["otros"]), ("Compensaciones", -tot["compensaciones"]), ("Publicidad", -tot["ads"]),
             ("Ajustes/reintegros", -tot["ajustes"])]
    fig = go.Figure(go.Waterfall(x=[s_[0] for s_ in steps] + ["Resultado"], y=[s_[1] for s_ in steps] + [0],
                                 measure=["absolute"] + ["relative"] * (len(steps) - 1) + ["total"],
                                 increasing=dict(marker=dict(color=POS)), decreasing=dict(marker=dict(color=NEG)),
                                 totals=dict(marker=dict(color="#256abf")), connector=dict(line=dict(color=BASE, width=1)),
                                 text=[money(v) for v in [s_[1] for s_ in steps] + [tot["resultado"]]], textposition="outside"))
    fig.update_layout(title=dict(text="Cascada del período (todas las sucursales filtradas)", font=dict(size=14)))
    st.plotly_chart(chart_layout(fig, 340, False), use_container_width=True, theme="streamlit")
    st.caption("Uber Eats y Justo aparecerán aquí cuando se carguen sus reportes de ganancias / pedidos.")

    st.markdown("---\n##### Calidad: reclamos, cancelaciones y reseñas")
    q = _in(sql("""SELECT branch_id, platform_id, kind, reason, product, order_id FROM quality_events
                   WHERE business_date BETWEEN :a AND :b""", **pr))
    rv = _in(sql("""SELECT branch_id, platform_id, rating, reason FROM reviews WHERE business_date BETWEEN :a AND :b""", **pr))
    ops = _in(sql("""SELECT branch_id, platform_id, AVG(courier_wait_min) AS espera, AVG(prep_expected_min) AS prep,
                     COUNT(*) AS n FROM order_ops WHERE business_date BETWEEN :a AND :b
                     GROUP BY branch_id, platform_id""", **pr))
    qq = m.groupby("branch_id")["ordenes"].sum().to_frame()
    rec = q[q["kind"] == "reclamo"].groupby("branch_id")["order_id"].nunique()
    qq["Reclamos"] = rec
    qq["Reclamos %"] = qq["Reclamos"] / qq["ordenes"] * 100
    qq["Calificación"] = rv.groupby("branch_id")["rating"].mean()
    qq["Reseñas"] = rv.groupby("branch_id").size()
    qq["Reseñas malas %"] = rv[rv["rating"] <= 2].groupby("branch_id").size() / qq["Reseñas"] * 100
    qq["Espera repartidor (min)"] = ops.groupby("branch_id")["espera"].mean()
    qq.index = qq.index.map(BN_ALL)
    st.dataframe(qq.rename(columns={"ordenes": "Órdenes"}).round(2), use_container_width=True,
                 column_config={"Reclamos %": pc, "Reseñas malas %": pc})
    st.caption("Reclamos y espera del repartidor: Rappi (nivel de servicio). La espera solo incluye pedidos con demora "
               "informados por Rappi. Reseñas: calificación de 1 a 5.")
    c1, c2 = st.columns(2)
    with c1:
        r = q[q["kind"].isin(["reclamo"])].groupby("reason").size().sort_values()
        if not r.empty:
            fig = go.Figure(go.Bar(x=r.values, y=r.index, orientation="h", marker=dict(color=NEG, cornerradius=4),
                                   text=r.values, textposition="outside"))
            fig.update_layout(title=dict(text="Reclamos por motivo", font=dict(size=14)))
            st.plotly_chart(chart_layout(fig, 260, False), use_container_width=True, theme="streamlit")
    with c2:
        pr_ = q[q["kind"] == "reclamo_producto"].groupby("product").size().sort_values().tail(10)
        if not pr_.empty:
            fig = go.Figure(go.Bar(x=pr_.values, y=pr_.index, orientation="h", marker=dict(color=NEG, cornerradius=4),
                                   text=pr_.values, textposition="outside"))
            fig.update_layout(title=dict(text="Productos más reclamados", font=dict(size=14)))
            st.plotly_chart(chart_layout(fig, 300, False), use_container_width=True, theme="streamlit")

    st.markdown("---\n##### Embudo de conversión (por período)")
    f = sql("SELECT * FROM funnel_period WHERE start_date <= :b AND end_date >= :a ORDER BY start_date DESC", **pr)
    if f.empty:
        st.info("Aún no hay datos de embudo para el período. Uber entrega el embudo por período (no diario); "
                "Rappi solo muestra la tasa de conversión en pantalla, sin exportar visitas.")
    else:
        f["Tienda"] = f["branch_id"].map(lambda x: BN_ALL.get(x, "Todas (" + x.replace("ALL_", "") + ")"))
        f["Plataforma"] = f["platform_id"].map(PN_ALL)
        f["Menú/tienda %"] = f["menu_views"] / f["store_views"] * 100
        f["Carrito/menú %"] = f["add_to_cart"] / f["menu_views"] * 100
        f["Pedido/carrito %"] = f["orders"] / f["add_to_cart"] * 100
        f["CVR menú %"] = f["orders"] / f["menu_views"] * 100
        f["CVR total %"] = f["orders"] / f["store_views"] * 100
        st.dataframe(f[["Tienda", "Plataforma", "start_date", "end_date", "store_views", "menu_views", "add_to_cart",
                        "orders", "Menú/tienda %", "Carrito/menú %", "Pedido/carrito %", "CVR menú %", "CVR total %"]]
                     .rename(columns={"start_date": "Desde", "end_date": "Hasta", "store_views": "Vieron la tienda",
                                      "menu_views": "Vieron el menú", "add_to_cart": "Agregaron al carrito",
                                      "orders": "Pedidos"}).round(1),
                     hide_index=True, use_container_width=True,
                     column_config={k: pc for k in ["Menú/tienda %", "Carrito/menú %", "Pedido/carrito %", "CVR menú %",
                                                    "CVR total %"]})
        st.caption("Uber: 'Vieron la tienda' = usuarios que vieron la tienda en listados; CVR menú = pedidos / vistas "
                   "del menú (definición del portal).")


def page_ia():
    header("Analista IA")
    rep = ai_rep()
    has_key = bool(os.environ.get("ANTHROPIC_API_KEY"))
    t1, t2 = st.tabs(["Informe del día", "Preguntale al analista"])
    with t1:
        if not rep.empty:
            st.caption(f"Generado {pd.to_datetime(rep.loc[0, 'generated_at']):%d/%m %H:%M} UTC")
            st.markdown(rep.loc[0, "content_md"])
        else:
            st.info("No hay informe para este día.")
        if has_key and st.button("Generar / regenerar informe"):
            from cci import analyst
            with st.spinner("El analista está revisando los números…"):
                analyst.daily_report(D, BRAND)
            st.cache_data.clear()
            st.rerun()
    with t2:
        if not has_key:
            st.warning("Configurar ANTHROPIC_API_KEY para habilitar las preguntas en lenguaje natural.")
            return
        st.caption("Ejemplos: ¿Por qué cayó la venta esta semana? · ¿Qué sucursal tiene peor conversión? · "
                   "¿Cuánto vamos a vender este mes? · ¿Dónde aumentaron los resarcimientos?")
        hist = st.session_state.setdefault("chat", [])
        for role, text in st.session_state.setdefault("chat_view", []):
            st.chat_message(role).markdown(text)
        q = st.chat_input("Escribí tu pregunta…")
        if q:
            from cci import analyst
            st.chat_message("user").markdown(q)
            with st.chat_message("assistant"), st.spinner("Consultando datos…"):
                ans, msgs = analyst.ask(f"[Marca seleccionada en el panel: {BRAND_NAME}] {q}", hist)
                st.markdown(ans)
            st.session_state["chat"] = msgs
            st.session_state["chat_view"] += [("user", q), ("assistant", ans)]


def page_cargar():
    header("Cargar reportes")
    st.markdown("Subí los reportes descargados de **Rappi Partners**, **Uber Eats Manager** o **Justo** (CSV / Excel), "
                "o las plantillas canónicas. El sistema detecta el formato por el nombre del archivo, evita "
                "duplicados y recalcula alertas.")
    ups = st.file_uploader("Archivos (o un .zip con todos)", type=["csv", "xlsx", "xls", "zip"], accept_multiple_files=True)
    if ups and st.button("Procesar archivos", type="primary"):
        from cci import alerts as al_mod, quality
        from cci.ingest import files
        inbox = config.DATA_DIR / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        for u in ups:
            (inbox / Path(u.name).name).write_bytes(u.getvalue())
        with st.spinner("Procesando…"):
            res = files.ingest_inbox()
            _, last = kpis.data_bounds()
            if last:
                quality.run_checks(last)
                al_mod.generate(last)
        st.dataframe(pd.DataFrame(res), hide_index=True, use_container_width=True)
        st.cache_data.clear()
        st.success("Listo. Los archivos 'sin mapeo' necesitan que configuremos su formato (ver docs).")
    st.markdown("##### Últimas cargas")
    h = sql("SELECT started_at, source_name, dataset, status, rows_read, rows_inserted, rows_updated, rows_rejected "
            "FROM ingestion_run ORDER BY started_at DESC LIMIT 40")
    if h.empty:
        st.caption("Todavía no hay cargas registradas.")
    else:
        h["started_at"] = pd.to_datetime(h["started_at"]).dt.tz_localize("UTC").dt.tz_convert(
            "America/Santiago").dt.strftime("%d/%m %H:%M")
        st.dataframe(h.rename(columns={"started_at": "Hora (Chile)", "source_name": "Archivo", "dataset": "Formato",
                                       "status": "Estado", "rows_read": "Filas leídas", "rows_inserted": "Nuevas",
                                       "rows_updated": "Actualizadas", "rows_rejected": "Rechazadas"}),
                     hide_index=True, use_container_width=True, height=260)
    iss = sql("SELECT detected_at, severity, check_name, detail FROM dq_issue WHERE severity IN ('error','warning') "
              "ORDER BY detected_at DESC LIMIT 30")
    if not iss.empty:
        with st.expander(f"Avisos de las últimas cargas ({len(iss)})"):
            st.dataframe(iss, hide_index=True, use_container_width=True)

    st.markdown("##### Tiendas de la marca")
    from cci import maintenance
    for marca in SEL_BRANDS:
        inv = maintenance.store_inventory(marca)
        st.caption(f"**{BRANDS[marca]['name']}** · {len(inv)} tiendas. Una tienda *automática* sin pedidos, o que "
                   "repite el nombre de otra, suele ser un duplicado creado por un reporte que la nombra distinto.")
        st.dataframe(inv, hide_index=True, use_container_width=True)
        auto = inv[inv["Origen"] == "automática"]
        if not auto.empty:
            with st.expander(f"Unir una tienda duplicada de {BRANDS[marca]['name']}"):
                c1, c2 = st.columns(2)
                nm = dict(zip(inv["ID"], inv["Tienda"]))
                dup = c1.selectbox("Tienda duplicada (se elimina)", list(auto["ID"]),
                                   format_func=lambda x: f"{nm[x]} ({x})", key=f"dup_{marca}")
                tgt = c2.selectbox("Unir con (se conserva)", [x for x in inv["ID"] if x != dup],
                                   format_func=lambda x: f"{nm[x]} ({x})", key=f"tgt_{marca}")
                st.caption("Todos los datos de la duplicada pasan a la tienda que se conserva y su nombre queda como "
                           "alias, para que las próximas cargas caigan en la correcta. No se puede deshacer.")
                if st.button(f"Unir {nm[dup]} → {nm.get(tgt, '')}", key=f"merge_{marca}"):
                    try:
                        r = maintenance.merge_branch(dup, tgt)
                        st.cache_data.clear()
                        st.success(f"Listo: {r}. Presiona ↻ Recargar datos.")
                    except ValueError as e:
                        st.error(str(e))

    st.markdown("##### Formatos reconocidos")
    from cci.ingest import files
    ms = files.load_mappings(include_unverified=True)
    st.dataframe(pd.DataFrame([{"Formato": m.get("name"), "Plataforma": m.get("platform"), "Datos": m.get("dataset"),
                                "Nombre de archivo": ", ".join(m.get("file_glob") or []) if isinstance(m.get("file_glob"), list) else m.get("file_glob"),
                                "Estado": "✅ activo" if m.get("verified") else "⏳ pendiente de archivo real"}
                               for m in ms if m.get("file_glob")]), hide_index=True, use_container_width=True)


# ====================================================================== VISTAS POR PLATAFORMA Y TIENDA
def _rr_by(df: pd.DataFrame, kind: str, group: str | None) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame()
    r = kpis.run_rate(df, D, kind, group)
    return r.set_index("group")


def platform_overview():
    """Una fila por plataforma (+ total): ayer, semana, mes, proyecciones y comparación."""
    st.markdown("##### Por plataforma")
    rows = []
    plats = [p for p in PN if p in set(panel["platform_id"])]
    for key in plats + ["TOTAL"]:
        sub = panel if key == "TOTAL" else panel[panel["platform_id"] == key]
        f = lambda a, b: kpis.summarize(kpis.filt(sub, a, b))  # noqa: E731
        y, d7 = f(D, D), f(D - timedelta(days=7), D - timedelta(days=7))
        w, wp = f(*P.wtd), f(*P.wtd_prev)
        m, mp = f(*P.mtd), f(*P.prev_mtd)
        rw = kpis.run_rate(sub, D, "week").iloc[0]
        rm = kpis.run_rate(sub, D, "month").iloc[0]
        rows.append({"Plataforma": "Total" if key == "TOTAL" else PN[key],
                     "Ayer": y["sales"], "Δ ayer %": (kpis.pct(y["sales"], d7["sales"]) or 0) * 100,
                     "Semana acum.": w["sales"], "Δ sem %": (kpis.pct(w["sales"], wp["sales"]) or 0) * 100,
                     "Proy. semana": rw["sales_proj"], "vs sem. ant. %": (rw["vs_base_pct"] or 0) * 100,
                     "Mes acum.": m["sales"], "Δ mes %": (kpis.pct(m["sales"], mp["sales"]) or 0) * 100,
                     "Proy. mes": rm["sales_proj"], "Mes anterior": rm["base_sales"],
                     "vs mes ant. %": (rm["vs_base_pct"] or 0) * 100,
                     "Órdenes mes": m["orders"], "Ticket mes": m["ticket"]})
    t = pd.DataFrame(rows)
    money_cols = ["Ayer", "Semana acum.", "Proy. semana", "Mes acum.", "Proy. mes", "Mes anterior", "Ticket mes"]
    for c_ in money_cols:
        t[c_] = t[c_].round(0)
    pc = st.column_config.NumberColumn(format="%+.1f%%")
    loc = st.column_config.NumberColumn(format="localized")
    st.dataframe(t, hide_index=True, use_container_width=True,
                 column_config={**{c_: loc for c_ in money_cols + ["Órdenes mes"]},
                                **{c_: pc for c_ in ["Δ ayer %", "Δ sem %", "vs sem. ant. %", "Δ mes %", "vs mes ant. %"]}})
    st.caption("Δ ayer: vs mismo día de la semana anterior · Δ semana / mes: vs misma altura del período anterior · "
               "Proyección (run rate por día de semana) vs período anterior completo real.")
    tt = t[t["Plataforma"] != "Total"]
    if len(tt):
        fig = go.Figure()
        fig.add_bar(x=tt["Plataforma"], y=tt["Mes anterior"], name="Mes anterior (real)",
                    marker=dict(color=BASE, cornerradius=4), text=[money(v) for v in tt["Mes anterior"]],
                    textposition="outside")
        fig.add_bar(x=tt["Plataforma"], y=tt["Proy. mes"], name="Mes actual (proyección)",
                    marker=dict(color=[PLAT_COLOR.get(k, CUR) for k in plats], cornerradius=4),
                    text=[f"{money(v)} ({pctf(d / 100)})" for v, d in zip(tt["Proy. mes"], tt["vs mes ant. %"])],
                    textposition="outside")
        fig.update_layout(barmode="group", bargap=0.35, bargroupgap=0.1,
                          title=dict(text="Proyección del mes vs mes anterior, por plataforma", font=dict(size=14)))
        st.plotly_chart(chart_layout(fig, 300), use_container_width=True, theme="streamlit")


def _period_ranges(kind: str):
    return (P.wtd, P.wtd_prev) if kind == "Semana" else (P.mtd, P.prev_mtd)


def store_platform_section():
    st.markdown("---\n##### Tienda × plataforma")
    kind = st.radio("Comparar", ["Semana", "Mes"], horizontal=True, key="sp_kind",
                    help="Semana: lunes a ayer vs mismos días de la semana anterior. Mes: 1 a ayer vs mismos días "
                         "del mes anterior. Proyección vs período anterior completo.")
    cur_r, base_r = _period_ranges(kind)
    rr = {}
    plats = [p for p in PN if p in set(panel["platform_id"])]
    rows = []
    for b in [x for x in BN if x in SB]:
        row = {"Tienda": BN[b]}
        tot_c = tot_b = 0.0
        for p in plats:
            sub = panel[(panel["branch_id"] == b) & (panel["platform_id"] == p)]
            c = kpis.summarize(kpis.filt(sub, *cur_r))["sales"]
            bb = kpis.summarize(kpis.filt(sub, *base_r))["sales"]
            tot_c += c
            tot_b += bb
            pr = kpis.run_rate(sub, D, "week" if kind == "Semana" else "month").iloc[0] if not sub.empty else None
            row[f"{PN[p]}"] = round(c)
            row[f"{PN[p]} Δ%"] = (kpis.pct(c, bb) or 0) * 100 if bb else None
            row[f"{PN[p]} proy. vs ant.%"] = (pr["vs_base_pct"] or 0) * 100 if pr is not None and pr["base_sales"] else None
        row["Total"] = round(tot_c)
        row["Total Δ%"] = (kpis.pct(tot_c, tot_b) or 0) * 100 if tot_b else None
        rows.append(row)
    t = pd.DataFrame(rows)
    cfg = {c_: st.column_config.NumberColumn(format="%+.1f%%") for c_ in t.columns if "%" in c_}
    cfg.update({c_: st.column_config.NumberColumn(format="localized") for c_ in t.columns
                if c_ not in cfg and c_ != "Tienda"})
    st.dataframe(t, hide_index=True, use_container_width=True, column_config=cfg)

    # ¿qué plataforma explica el cambio de cada tienda?
    fig = go.Figure()
    for p in plats:
        deltas = []
        for b in [x for x in BN if x in SB]:
            sub = panel[(panel["branch_id"] == b) & (panel["platform_id"] == p)]
            deltas.append(kpis.summarize(kpis.filt(sub, *cur_r))["sales"] - kpis.summarize(kpis.filt(sub, *base_r))["sales"])
        fig.add_bar(y=[BN[x] for x in BN if x in SB], x=deltas, name=PN[p], orientation="h",
                    marker=dict(color=PLAT_COLOR[p], cornerradius=3),
                    hovertemplate="%{y} · " + PN[p] + ": %{x:,.0f}<extra></extra>")
    fig.update_layout(barmode="relative", title=dict(text=f"¿Qué plataforma explica el cambio de cada tienda? "
                                                          f"(Δ venta, {kind.lower()} vs anterior)", font=dict(size=14)))
    fig.add_vline(x=0, line_color=BASE, line_width=1)
    st.plotly_chart(chart_layout(fig, 320), use_container_width=True, theme="streamlit")
    store_drilldown(kind)


def _q(sql_, **kw):
    try:
        return sql(sql_, **kw)
    except Exception:
        return pd.DataFrame()


def store_drilldown(kind: str):
    st.markdown("##### Diagnóstico de una tienda")
    stores = [x for x in BN if x in SB]
    if not stores:
        return
    b = st.selectbox("Tienda", stores, format_func=BN.get, key="drill_store")
    cur_r, base_r = _period_ranges(kind)
    rows, lines = [], []
    tot_delta = 0.0
    pr = {"a": cur_r[0].isoformat(), "b": cur_r[1].isoformat(), "c": base_r[0].isoformat(), "d": base_r[1].isoformat(),
          "br": b}
    for p in [x for x in PN if x in set(panel["platform_id"])]:
        sub = panel[(panel["branch_id"] == b) & (panel["platform_id"] == p)]
        c, bb = kpis.summarize(kpis.filt(sub, *cur_r)), kpis.summarize(kpis.filt(sub, *base_r))
        if not c["orders"] and not bb["orders"]:
            continue
        d = c["sales"] - bb["sales"]
        tot_delta += d
        # efecto volumen (órdenes) vs efecto ticket (LMDI)
        eff_o = eff_t = None
        if c["orders"] and bb["orders"] and c["sales"] and bb["sales"] and c["sales"] != bb["sales"]:
            import math
            L = d / (math.log(c["sales"]) - math.log(bb["sales"]))
            eff_o, eff_t = L * math.log(c["orders"] / bb["orders"]), L * math.log(c["ticket"] / bb["ticket"])
        q = _q("""SELECT SUM(CASE WHEN business_date BETWEEN :a AND :b THEN 1 ELSE 0 END) cur,
                         SUM(CASE WHEN business_date BETWEEN :c AND :d THEN 1 ELSE 0 END) prev
                  FROM quality_events WHERE branch_id=:br AND platform_id=:p AND kind='reclamo'""", p=p, **pr)
        rows.append({"Plataforma": PN[p], "Venta": round(c["sales"]), "Venta anterior": round(bb["sales"]),
                     "Δ venta": round(d), "Δ %": (kpis.pct(c["sales"], bb["sales"]) or 0) * 100,
                     "Órdenes Δ %": (kpis.pct(c["orders"], bb["orders"]) or 0) * 100,
                     "Ticket Δ %": (kpis.pct(c["ticket"], bb["ticket"]) or 0) * 100,
                     "Por menos/más órdenes": round(eff_o) if eff_o is not None else None,
                     "Por ticket": round(eff_t) if eff_t is not None else None,
                     "Cancelaciones": int(c["cancelled_orders"]),
                     "Min. fuera de línea": c["unavailable_minutes"] if c["unavailable_minutes"] is not None else None,
                     "Reclamos": int(q["cur"].iloc[0] or 0) if not q.empty else None})
    if not rows:
        st.info("Sin datos para esta tienda en el período.")
        return
    t = pd.DataFrame(rows)
    pc = st.column_config.NumberColumn(format="%+.1f%%")
    loc = st.column_config.NumberColumn(format="localized")
    st.dataframe(t, hide_index=True, use_container_width=True,
                 column_config={"Venta": loc, "Venta anterior": loc, "Δ venta": loc, "Por menos/más órdenes": loc,
                                "Por ticket": loc, "Δ %": pc, "Órdenes Δ %": pc, "Ticket Δ %": pc})
    # explicación en palabras
    tot_prev = t["Venta anterior"].sum()
    word = "sube" if tot_delta >= 0 else "baja"
    lines.append(f"**{BN[b]} {word} {pctf(tot_delta / tot_prev if tot_prev else None)} ({money(tot_delta)})** "
                 f"en la {'semana' if kind == 'Semana' else 'parte del mes'} vs el mismo período anterior.")
    for r in t.sort_values("Δ venta", key=lambda s_: s_ * (1 if tot_delta < 0 else -1)).to_dict("records"):
        share = r["Δ venta"] / tot_delta * 100 if tot_delta else 0
        eo, et = r["Por menos/más órdenes"], r["Por ticket"]
        if eo is not None and et is not None and not (pd.isna(eo) or pd.isna(et)):
            why = ("menos pedidos" if eo < 0 else "más pedidos") if abs(eo) >= abs(et) else \
                  ("un ticket más bajo" if et < 0 else "un ticket más alto")
        else:
            why = "volumen"
        lines.append(f"- **{r['Plataforma']}**: {money(r['Δ venta'])} ({pctf(r['Δ %'] / 100)}), explica el "
                     f"{share:.0f}% del cambio; principalmente por {why} (pedidos {pctf(r['Órdenes Δ %'] / 100)}, "
                     f"ticket {pctf(r['Ticket Δ %'] / 100)}).")
    for p in [x for x in PN if x in set(panel["platform_id"])]:
        e = _ops_effect(panel[(panel["branch_id"] == b) & (panel["platform_id"] == p)], cur_r, base_r)
        if e and e["av1"] is not None and e["av0"] is not None and (abs(e["av1"] - e["av0"]) >= 0.02 or e["cerr1"] >= 3):
            lines.append(f"- Operación {PN[p]}: abierta {pctf(e['av1'], False, 1)} de su horario (antes "
                         f"{pctf(e['av0'], False, 1)}), {num(e['cerr1'], 1)} h cerrada; el cambio de disponibilidad "
                         f"explica {money(e['eff_d'])} del cambio de venta. "
                         f"Venta no realizada por cierres ≈ {money(e['perdida1'])} (estimado).")
    f = _q("SELECT * FROM funnel_period WHERE branch_id=:br ORDER BY end_date DESC", br=b)
    if not f.empty:
        r = f.iloc[0]
        if pd.notna(r["menu_views"]) and r["menu_views"]:
            lines.append(f"- Embudo {PN.get(r['platform_id'], r['platform_id'])} ({pd.to_datetime(r['start_date']):%d/%m}–"
                         f"{pd.to_datetime(r['end_date']):%d/%m}): {num(r['store_views'])} vieron la tienda → "
                         f"{num(r['menu_views'])} el menú ({pctf(r['menu_views'] / r['store_views'], False)}) → "
                         f"{num(r['orders'])} pedidos (CVR menú {pctf(r['orders'] / r['menu_views'], False)}).")
    st.markdown("\n".join(lines))
    st.caption("'Por menos/más órdenes' y 'Por ticket' reparten el Δ venta entre volumen y ticket (suman el total). "
               "Sesiones/conversión diarias no están disponibles en las plataformas; ver pantalla Embudo y conversión.")


def page_embudo():
    header("Embudo y conversión")
    st.markdown("Qué tan bien convertimos las visitas en pedidos, por plataforma y tienda.")
    f = sql("SELECT * FROM funnel_period ORDER BY end_date DESC, platform_id")
    if f.empty:
        st.info("Sin datos de embudo cargados.")
        return
    allb = f"ALL_{BRAND}" if BRAND else None
    f = f[f["branch_id"].isin(list(SB) + ([allb] if allb else []))]
    if sel_p:
        f = f[f["platform_id"].isin(sel_p)]
    f["Tienda"] = f["branch_id"].map(lambda x: BN_ALL.get(x, "Todas las tiendas"))
    f["Plataforma"] = f["platform_id"].map(PN_ALL)
    f["Período"] = pd.to_datetime(f["start_date"]).dt.strftime("%d/%m/%y") + " – " + \
        pd.to_datetime(f["end_date"]).dt.strftime("%d/%m/%y")
    f["% abre el menú"] = f["menu_views"] / f["store_views"] * 100
    f["% agrega al carrito"] = f["add_to_cart"] / f["menu_views"] * 100
    f["% compra (del carrito)"] = f["orders"] / f["add_to_cart"] * 100
    f["CVR menú %"] = (f["orders"] / f["menu_views"] * 100).fillna(f["conversion_reported"] * 100)
    f["CVR total %"] = f["orders"] / f["store_views"] * 100

    ub = f[(f["platform_id"] == "ubereats") & f["menu_views"].notna()]
    if not ub.empty:
        last_end = ub["end_date"].max()
        cur = ub[(ub["end_date"] == last_end) & ~ub["branch_id"].str.startswith("ALL_")].sort_values("CVR menú %")
        st.markdown(f"##### Uber Eats · embudo por tienda ({cur['Período'].iloc[0] if len(cur) else ''})")
        if len(cur):
            c1, c2 = st.columns(2)
            for col, m_, title in ((c1, "% abre el menú", "Visibilidad: % que abre el menú tras ver la tienda"),
                                   (c2, "CVR menú %", "Conversión: pedidos / vistas del menú")):
                d_ = cur.sort_values(m_)
                avg = ub[(ub["end_date"] == last_end) & ub["branch_id"].str.startswith("ALL_")]
                fig = go.Figure(go.Bar(x=d_[m_], y=d_["Tienda"], orientation="h",
                                       marker=dict(color=PLAT_COLOR["ubereats"], cornerradius=4),
                                       text=[f"{v:.1f}%" for v in d_[m_]], textposition="outside"))
                if not avg.empty:
                    fig.add_vline(x=float(avg[m_].iloc[0]), line_dash="dash", line_color=BASE,
                                  annotation_text=f"Kobo {float(avg[m_].iloc[0]):.1f}%", annotation_position="top")
                fig.update_layout(title=dict(text=title, font=dict(size=14)))
                fig.update_xaxes(ticksuffix="%", range=[0, float(d_[m_].max()) * 1.25])
                col.plotly_chart(chart_layout(fig, 300, False), use_container_width=True, theme="streamlit")
            st.caption("Valores de Las Condes, Manuel Montt y total: CSV exacto del portal. Resto: leídos en pantalla "
                       "(redondeados a miles).")
    show = f[["Plataforma", "Tienda", "Período", "store_views", "menu_views", "add_to_cart", "orders",
              "% abre el menú", "% agrega al carrito", "% compra (del carrito)", "CVR menú %", "CVR total %"]].rename(
        columns={"store_views": "Vieron la tienda (sesiones)", "menu_views": "Vieron el menú",
                 "add_to_cart": "Agregaron al carrito", "orders": "Pedidos"})
    pc = st.column_config.NumberColumn(format="%.1f%%")
    loc = st.column_config.NumberColumn(format="localized")
    st.markdown("##### Detalle")
    st.dataframe(show.round(1), hide_index=True, use_container_width=True,
                 column_config={**{c_: pc for c_ in show.columns if "%" in c_},
                                **{c_: loc for c_ in ["Vieron la tienda (sesiones)", "Vieron el menú",
                                                      "Agregaron al carrito", "Pedidos"]}})
    with st.expander("¿Por qué no hay sesiones diarias? ¿Cómo completar el embudo?"):
        st.markdown("""
- **Uber Eats** entrega el embudo (vieron la tienda → menú → carrito → pedido) solo por **período**, no por día.
  Para ver la evolución semanal se descarga el embudo de cada tienda semana a semana (ver `docs/08_embudo_semanal.md`).
- **Rappi** no exporta visitas: solo muestra en pantalla la *tasa de conversión* por tienda; se registra en la
  plantilla `plantilla_embudo.csv` (columna conversion_pct).
- **Justo** no tiene visitas en su panel: requiere Google Analytics en la tienda web.
""")


@st.cache_data(ttl=600, show_spinner=False)
def mkt_for(a: date, b: date, branches: tuple, platforms: tuple) -> pd.DataFrame:
    return kpis.marketing_daily(a, b, list(branches) or None, list(platforms) or None)


def page_ads():
    header("Ads y promociones")
    opt = st.radio("Período", list(PERIOD_OPTS_LONG), horizontal=True, index=3, key="ads_period")
    a, b = PERIOD_OPTS_LONG[opt]()
    m = mkt_for(a, b, tuple(SB), tuple(sel_p))
    if m.empty:
        st.info("Sin datos en el período.")
        return
    tot = m[["gross", "orders", "ads", "promo", "marketing"]].sum()
    c = st.columns(5)
    metric(c[0], "Inversión en Ads", money(tot["ads"]), f"{pctf(tot['ads'] / tot['gross'], False)} de la venta",
           help="Rappi Ads + anuncios de Uber Eats (lo que cobra cada plataforma).", neutral=True)
    metric(c[1], "Promociones (costo del local)", money(tot["promo"]), f"{pctf(tot['promo'] / tot['gross'], False)} de la venta",
           help="Descuentos financiados por Kobo + tarifa por canje de ofertas (Uber).", neutral=True)
    metric(c[2], "Marketing total", money(tot["marketing"]), f"{pctf(tot['marketing'] / tot['gross'], False)} de la venta", neutral=True)
    metric(c[3], "Costo de marketing por pedido", money(tot["marketing"] / tot["orders"] if tot["orders"] else None))
    metric(c[4], "Venta por $1 de marketing", f"${tot['gross'] / tot['marketing']:.1f}".replace(".", ",") if tot["marketing"] else "–",
           help="Venta a precio de lista / (Ads + promociones). No es ROAS de campaña: incluye toda la venta.")
    st.caption("En esta pantalla los % se calculan sobre la venta a precio de lista (antes de descuentos).")
    st.caption("Las cifras de las tarjetas no llevan comparación: son el total del período elegido.")

    st.markdown("##### Por tienda y plataforma")
    g = m.groupby(["branch_id", "platform_id"])[["gross", "orders", "ads", "promo", "marketing"]].sum().reset_index()
    g = g[g["gross"] > 0]
    t = pd.DataFrame({"Tienda": g["branch_id"].map(BN_ALL), "Plataforma": g["platform_id"].map(PN_ALL),
                      "Venta": g["gross"].round(0), "Pedidos": g["orders"], "Ads $": g["ads"].round(0),
                      "Ads %": g["ads"] / g["gross"] * 100, "Promos $": g["promo"].round(0),
                      "Promos %": g["promo"] / g["gross"] * 100, "Marketing %": g["marketing"] / g["gross"] * 100,
                      "Ads por pedido": (g["ads"] / g["orders"]).round(0),
                      "Marketing por pedido": (g["marketing"] / g["orders"]).round(0)})
    loc = st.column_config.NumberColumn(format="localized")
    pc = st.column_config.NumberColumn(format="%.1f%%")
    st.dataframe(t.sort_values(["Plataforma", "Marketing %"], ascending=[True, False]), hide_index=True,
                 use_container_width=True,
                 column_config={**{k: loc for k in ["Venta", "Pedidos", "Ads $", "Promos $", "Ads por pedido",
                                                    "Marketing por pedido"]},
                                **{k: pc for k in ["Ads %", "Promos %", "Marketing %"]}})

    m["week"] = pd.to_datetime(m["business_date"]).dt.to_period("W-SUN").dt.start_time
    w = m.groupby(["week", "platform_id"])[["gross", "orders", "ads", "promo"]].sum().reset_index()
    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        ww = w.groupby("week")[["ads", "promo", "gross"]].sum()
        fig.add_bar(x=ww.index, y=ww["promo"], name="Promociones", marker=dict(color="#86b6ef", cornerradius=3))
        fig.add_bar(x=ww.index, y=ww["ads"], name="Ads", marker=dict(color="#1c5cab", cornerradius=3))
        fig.update_layout(barmode="stack", bargap=0.3,
                          title=dict(text="Inversión semanal en marketing ($)", font=dict(size=14)))
        st.plotly_chart(chart_layout(fig, 300), use_container_width=True, theme="streamlit")
    with c2:
        fig = go.Figure()
        for p in [x for x in PN if x in set(w["platform_id"])]:
            wp = w[w["platform_id"] == p]
            fig.add_scatter(x=wp["week"], y=(wp["ads"] + wp["promo"]) / wp["gross"].where(wp["gross"] > 0) * 100,
                            name=PN[p], mode="lines+markers", line=dict(color=PLAT_COLOR[p], width=2), marker=dict(size=7))
        fig.update_layout(title=dict(text="Marketing como % de la venta, por semana", font=dict(size=14)))
        fig = chart_layout(fig, 300)
        fig.update_yaxes(ticksuffix="%", tickformat=".0f")
        st.plotly_chart(fig, use_container_width=True, theme="streamlit")
    st.caption("Semanas de lunes a domingo; la primera y la última pueden estar incompletas. Rappi factura Ads por "
               "campaña (7–10 días): el gasto se reparte en partes iguales entre los días de cada campaña. "
               "Uber de septiembre aún no está cargado (por eso esas semanas se ven bajas).")

    st.markdown("##### ¿Las semanas con más Ads venden más?")
    sw = m.groupby(["week", "branch_id", "platform_id"]).agg(gross=("gross", "sum"), ads=("ads", "sum"),
                                                              dias=("orders", lambda x: int((x > 0).sum()))).reset_index()
    # solo semanas completas (6 días con venta: Kobo no abre los domingos) para no mezclar huecos de datos
    sw = sw[(sw["ads"] > 0) & (sw["gross"] > 0) & (sw["dias"] >= 6)]
    fig = go.Figure()
    notes = []
    for p in [x for x in PN if x in set(sw["platform_id"])]:
        sp = sw[sw["platform_id"] == p]
        fig.add_scatter(x=sp["ads"], y=sp["gross"], mode="markers", name=PN[p],
                        marker=dict(color=PLAT_COLOR[p], size=9, line=dict(color="#fcfcfb", width=2)),
                        text=sp["branch_id"].map(BN_ALL) + " · semana " + sp["week"].dt.strftime("%d/%m"),
                        hovertemplate="%{text}<br>Ads %{x:,.0f}<br>Venta %{y:,.0f}<extra></extra>")
        # relación dentro de cada tienda (evita confundir tiendas grandes con más gasto)
        corr = []
        for bb, sb in sp.groupby("branch_id"):
            if len(sb) >= 5 and sb["ads"].std() > 0:
                corr.append(sb["ads"].corr(sb["gross"]))
        if corr:
            notes.append(f"{PN[p]}: correlación promedio dentro de cada tienda {sum(corr) / len(corr):+.2f}")
    fig.update_xaxes(title="Ads de la semana ($)", tickformat=",.0f")
    fig.update_yaxes(title="Venta de la semana ($)")
    st.plotly_chart(chart_layout(fig, 340), use_container_width=True, theme="streamlit")
    st.caption("Cada punto es una tienda en una semana. " + (" · ".join(notes) + ". " if notes else "") +
               "Correlación cercana a 0 = las semanas con más Ads no venden claramente más; cercana a +1 = sí. "
               "Es una señal, no una prueba de causa (también influyen clima, feriados y promociones).")

    st.markdown("---\n##### Resultado por campaña")
    cp = sql("SELECT * FROM campaigns WHERE end_date >= :a AND start_date <= :b", a=a.isoformat(), b=b.isoformat())
    if cp.empty:
        st.info("Aún no hay datos por campaña. Rappi (Marketing › RappiAds › Desempeño) y Uber (Marketing › "
                "Campañas / Anuncios) muestran ventas y pedidos atribuidos a cada campaña; ver docs/09_ads_campanas.md "
                "para descargarlos con Claude en Chrome. Con eso se calcula ROAS y costo por pedido de cada campaña.")
        return
    marcas_sel = set(SEL_BRANDS)
    cp = cp[cp["branch_id"].isin(SB) | cp["branch_id"].isin([f"ALL_{m}" for m in marcas_sel])]
    if sel_p:
        cp = cp[cp["platform_id"].isin(sel_p)]
    tiendas_tot = cp[cp["kind"] == "ads_tienda"].copy()
    lista_camp = cp[cp["kind"] == "ads_campana"].copy()
    cp = cp[~cp["kind"].isin(["ads_tienda", "ads_campana"])].copy()
    # campañas con datos por día: se suman solo los días dentro del período elegido
    diarias = cp["start_date"] == cp["end_date"]
    dia = cp[diarias].copy()
    dia = dia[(pd.to_datetime(dia["start_date"]).dt.date >= a) & (pd.to_datetime(dia["start_date"]).dt.date <= b)]
    num_cols = ["spend", "impressions", "clicks", "orders", "sales", "new_customers"]
    if not dia.empty:
        dia = dia.groupby(["platform_id", "kind", "campaign", "branch_id"], as_index=False).agg(
            start_date=("start_date", "min"), end_date=("end_date", "max"),
            **{c: (c, lambda x: x.sum(min_count=1)) for c in num_cols})
        dia["roas_reported"] = None
    cp = pd.concat([cp[~diarias], dia], ignore_index=True)
    if cp.empty:
        st.info("Sin datos por campaña para el período y los filtros elegidos.")
    else:
        cp["Tienda"] = cp["branch_id"].map(lambda x: BN_ALL.get(x) or (
            f"Todas ({BRANDS.get(str(x)[4:], {}).get('name', '')})" if str(x).startswith("ALL_") else x))
        cp["Plataforma"] = cp["platform_id"].map(PN_ALL)
        cp["ROAS"] = (cp["sales"] / cp["spend"]).where(cp["spend"] > 0).fillna(cp["roas_reported"])
        cp["Costo por pedido"] = (cp["spend"] / cp["orders"]).where(cp["orders"] > 0)
        cp["CTR %"] = (cp["clicks"] / cp["impressions"] * 100).where(cp["impressions"] > 0)
        cp["Conv. clic→pedido %"] = (cp["orders"] / cp["clicks"] * 100).where(cp["clicks"] > 0)
        show = cp[["Plataforma", "kind", "campaign", "Tienda", "start_date", "end_date", "spend", "orders", "sales",
                   "new_customers", "ROAS", "Costo por pedido", "CTR %", "Conv. clic→pedido %"]].rename(
            columns={"kind": "Tipo", "campaign": "Campaña", "start_date": "Desde", "end_date": "Hasta",
                     "spend": "Inversión", "orders": "Pedidos", "sales": "Ventas atribuidas",
                     "new_customers": "Clientes nuevos"})
        st.dataframe(show.sort_values("ROAS"), hide_index=True, use_container_width=True,
                     column_config={"Inversión": loc, "Ventas atribuidas": loc, "Costo por pedido": loc,
                                    "ROAS": st.column_config.NumberColumn(format="%.1fx"),
                                    "CTR %": pc, "Conv. clic→pedido %": pc})
        st.caption("Uber Ads Manager: campañas con detalle diario, sumadas solo en los días del período elegido. "
                   "Ventas y pedidos atribuidos según Uber (quien vio o hizo clic en el anuncio y luego pidió). "
                   "La inversión es neta de IVA; el reporte de ganancias de Uber la descuenta con IVA.")
        bad = show[(show["ROAS"].notna()) & (show["ROAS"] < 3)]
        if not bad.empty:
            st.warning(f"{len(bad)} campaña(s) con ROAS menor a 3x (por cada $1 invertido vuelven menos de $3 en "
                       "ventas): revisar segmentación, tienda y horario, o pausarlas.")

    if not lista_camp.empty:
        st.markdown("##### Campañas de Rappi Ads: presupuesto y consumo")
        lc = lista_camp.copy()
        lc["Tienda"] = lc["branch_id"].map(lambda x: BN_ALL.get(x) or (
            f"Todas ({BRANDS.get(str(x)[4:], {}).get('name', '')})" if str(x).startswith("ALL_") else x))
        lc["% consumido"] = (lc["spend"] / lc["budget"] * 100).where(lc["budget"] > 0)
        st.dataframe(lc[["campaign", "Tienda", "start_date", "end_date", "budget", "spend", "% consumido"]].rename(
            columns={"campaign": "Campaña", "start_date": "Desde", "end_date": "Hasta", "budget": "Presupuesto",
                     "spend": "Consumido"}).sort_values(["Desde", "Tienda"], ascending=[False, True]),
            hide_index=True, use_container_width=True,
            column_config={"Presupuesto": loc, "Consumido": loc, "% consumido": pc})
        st.caption("Según la lista de campañas de Rappi Ads. Una campaña que no consume su presupuesto suele tener "
                   "poca demanda en su segmento (o puja baja). Los resultados diarios por tienda están en "
                   "Orgánico vs Ads → Rappi.")

    # gasto real por tienda según el portal de anuncios + resultados por tienda
    spd = sql("SELECT platform_id, branch_id, business_date, spend_real, spend_billed, uber_credits FROM ad_spend "
              "WHERE business_date BETWEEN :a AND :b", a=a.isoformat(), b=b.isoformat())
    spd = spd[spd["branch_id"].isin(SB)] if not spd.empty else spd
    if not spd.empty or not tiendas_tot.empty:
        st.markdown("##### Anuncios por tienda")
        if not spd.empty:
            g = spd.groupby("branch_id", as_index=False)[["spend_real", "spend_billed", "uber_credits"]].sum().round(0)
            g.insert(0, "Tienda", g["branch_id"].map(BN_ALL))
            st.dataframe(g.drop(columns="branch_id").rename(columns={
                "spend_real": "Gasto real", "spend_billed": "Gasto facturado", "uber_credits": "Créditos Uber"}),
                hide_index=True, use_container_width=True,
                column_config={c: loc for c in ["Gasto real", "Gasto facturado", "Créditos Uber"]})
            st.caption(f"Gasto en anuncios por tienda del {a:%d/%m} al {b:%d/%m} según Uber Ads Manager (sin IVA).")
        if not tiendas_tot.empty:
            per = tiendas_tot.assign(p=tiendas_tot["start_date"].astype(str) + " → " + tiendas_tot["end_date"].astype(str))
            opciones = sorted(per["p"].unique(), reverse=True)
            elegido = st.selectbox("Resultados atribuidos por tienda · período del reporte", opciones, key="ads_tienda_p")
            t = per[per["p"] == elegido].copy()
            t["Tienda"] = t["branch_id"].map(BN_ALL)
            t["ROAS"] = (t["sales"] / t["spend"]).where(t["spend"] > 0)
            t["Costo por pedido"] = (t["spend"] / t["orders"]).where(t["orders"] > 0)
            t["CTR %"] = (t["clicks"] / t["impressions"] * 100).where(t["impressions"] > 0)
            t["Conv. clic→pedido %"] = (t["orders"] / t["clicks"] * 100).where(t["clicks"] > 0)
            st.dataframe(t[["Tienda", "spend", "impressions", "clicks", "orders", "sales", "ROAS", "Costo por pedido",
                            "CTR %", "Conv. clic→pedido %"]].rename(columns={
                "spend": "Inversión", "impressions": "Vistas", "clicks": "Clics", "orders": "Pedidos",
                "sales": "Ventas atribuidas"}).sort_values("ROAS"), hide_index=True, use_container_width=True,
                column_config={"Inversión": loc, "Ventas atribuidas": loc, "Costo por pedido": loc,
                               "Vistas": loc, "Clics": loc, "ROAS": st.column_config.NumberColumn(format="%.1fx"),
                               "CTR %": pc, "Conv. clic→pedido %": pc})


def _daily_sessions(a: date, b: date, plats: list, branches: list | None = None) -> pd.DataFrame:
    """Sesiones y pedidos del embudo POR DÍA (filas del embudo con desde = hasta).

    Uber: sesiones = vistas del menú (definición de Uber para su conversión).
    Rappi: no informa visitas; si hay % de conversión diaria se estima sesiones = pedidos / conversión.
    """
    f = sql("SELECT * FROM funnel_period WHERE start_date = end_date AND start_date BETWEEN :a AND :b",
            a=a.isoformat(), b=b.isoformat())
    if f.empty:
        return pd.DataFrame(columns=["business_date", "platform_id", "sessions", "orders_f", "estimated"])
    f = f[f["platform_id"].isin(plats)].copy()
    f["business_date"] = pd.to_datetime(f["start_date"]).dt.date
    f["brand"] = f["branch_id"].map(lambda x: x[4:] if str(x).startswith("ALL_") else config.brand_of(x))
    store_rows = f[f["branch_id"].isin(branches or SB)]
    # sin tienda elegida: se usan también las filas "todas las tiendas de la marca" donde no hay detalle por tienda
    brand_rows = f[f["branch_id"].isin([f"ALL_{x}" for x in SEL_BRANDS])] if not (sel_b or branches) \
        else f.iloc[0:0]
    have = set(zip(store_rows["business_date"], store_rows["platform_id"], store_rows["brand"]))
    brand_rows = brand_rows[[k not in have for k in zip(brand_rows["business_date"], brand_rows["platform_id"],
                                                        brand_rows["brand"])]]
    f = pd.concat([store_rows, brand_rows])
    rows = []
    for r in f.itertuples():
        if pd.notna(r.menu_views) and r.menu_views:
            rows.append((r.business_date, r.platform_id, r.branch_id, float(r.menu_views),
                         float(r.orders) if pd.notna(r.orders) else None, False))
        elif pd.notna(r.conversion_reported) and r.conversion_reported:
            scope_b = config.branches_of(r.brand) if str(r.branch_id).startswith("ALL_") else [r.branch_id]
            o = panel[(panel["business_date"] == r.business_date) & (panel["branch_id"].isin(scope_b))
                      & (panel["platform_id"] == r.platform_id)]["orders"].sum()
            if o:
                rows.append((r.business_date, r.platform_id, r.branch_id, o / r.conversion_reported, float(o), True))
    d = pd.DataFrame(rows, columns=["business_date", "platform_id", "branch_id", "sessions", "orders_f", "estimated"])
    if d.empty:
        return d
    return d.groupby(["business_date", "platform_id"], as_index=False).agg(
        sessions=("sessions", "sum"), orders_f=("orders_f", "sum"), estimated=("estimated", "max"))


def page_ultimos_dias():
    header("Últimos días")
    n = st.segmented_control("Días", [7, 15, 30], default=15, format_func=lambda x: f"Últimos {x} días",
                             key="ndays") or 15
    a, b = D - timedelta(days=n - 1), D
    pa, pb = a - timedelta(days=n), a - timedelta(days=1)
    plats = [p for p in (sel_p or list(PN)) if p in set(panel["platform_id"])] or list(PN)
    cur = kpis.filt(panel, a, b)
    prev = kpis.filt(panel, pa, pb)
    ses = _daily_sessions(pa, b, plats)
    ses_c = ses[(ses["business_date"] >= a)] if not ses.empty else ses
    ses_p = ses[(ses["business_date"] < a)] if not ses.empty else ses
    c_, p_ = kpis.summarize(cur), kpis.summarize(prev)
    sc, sp = (ses_c["sessions"].sum() if len(ses_c) else None), (ses_p["sessions"].sum() if len(ses_p) else None)
    cvr_c = ses_c["orders_f"].sum() / sc if sc else None
    cvr_p = ses_p["orders_f"].sum() / sp if sp else None
    k = st.columns(5)
    metric(k[0], "Órdenes", num(c_["orders"]), pctf(kpis.pct(c_["orders"], p_["orders"])))
    metric(k[1], SALES_LABEL, money(c_["sales"]), pctf(kpis.pct(c_["sales"], p_["sales"])))
    metric(k[2], "Ticket promedio", money(c_["ticket"]), pctf(kpis.pct(c_["ticket"], p_["ticket"])))
    metric(k[3], "Sesiones", num(sc) if sc else "–", pctf(kpis.pct(sc, sp)) if sc and sp else None,
           help="Uber: vistas del menú. Rappi: estimadas = pedidos / conversión informada. Justo: sin dato.")
    metric(k[4], "Conversión (CVR)", pctf(cvr_c, False, 1) if cvr_c else "–",
           ppf(cvr_c - cvr_p) if cvr_c and cvr_p else None)
    st.caption(f"{a:%d/%m} – {b:%d/%m/%Y} vs los {n} días anteriores ({pa:%d/%m} – {pb:%d/%m}).")

    dates = kpis.days(a, b)
    labels = [f"{DIAS[d.weekday()][:3].capitalize()} {d:%d/%m}" for d in dates]
    from plotly.subplots import make_subplots
    fig = make_subplots(rows=4, cols=1, shared_xaxes=True, vertical_spacing=0.06,
                        subplot_titles=("Órdenes (por día)", "Sesiones (por día)", "Conversión (CVR)",
                                        f"{SALES_LABEL} ($)"))
    g = cur.groupby(["business_date", "platform_id"])[["orders", "sales"]].sum()
    for p in plats:
        y_o = [g["orders"].get((d, p), 0) for d in dates]
        fig.add_bar(x=labels, y=y_o, name=PN[p], legendgroup=p, marker=dict(color=PLAT_COLOR[p], cornerradius=3),
                    row=1, col=1, hovertemplate="%{x} · " + PN[p] + ": %{y:,.0f} órdenes<extra></extra>")
    if len(ses_c):
        sg = ses_c.set_index(["business_date", "platform_id"])
        for p in plats:
            y_s = [sg["sessions"].get((d, p)) for d in dates]
            if any(v is not None for v in y_s):
                fig.add_bar(x=labels, y=y_s, name=PN[p], legendgroup=p, showlegend=False,
                            marker=dict(color=PLAT_COLOR[p], cornerradius=3), row=2, col=1,
                            hovertemplate="%{x} · " + PN[p] + ": %{y:,.0f} sesiones<extra></extra>")
                y_c = [(sg["orders_f"].get((d, p)) / sg["sessions"].get((d, p)) * 100)
                       if sg["sessions"].get((d, p)) else None for d in dates]
                fig.add_scatter(x=labels, y=y_c, name=PN[p], legendgroup=p, showlegend=False, mode="lines+markers",
                                line=dict(color=PLAT_COLOR[p], width=2), marker=dict(size=7), row=3, col=1,
                                hovertemplate="%{x} · " + PN[p] + ": %{y:.1f}%<extra></extra>")
    else:
        for r_ in (2, 3):
            fig.add_annotation(text="Sin sesiones diarias cargadas para esta selección (ver nota abajo)",
                               xref=f"x{r_} domain", yref=f"y{r_} domain", x=0.5, y=0.5, showarrow=False,
                               font=dict(color="#898781", size=13))
    for p in plats:
        fig.add_scatter(x=labels, y=[g["sales"].get((d, p), 0) for d in dates], name=PN[p], legendgroup=p,
                        showlegend=False, mode="lines+markers", line=dict(color=PLAT_COLOR[p], width=2),
                        marker=dict(size=7), row=4, col=1,
                        hovertemplate="%{x} · " + PN[p] + ": $%{y:,.0f}<extra></extra>")
    if len(plats) > 1:
        tot = cur.groupby("business_date")["sales"].sum()
        fig.add_scatter(x=labels, y=[tot.get(d, 0) for d in dates], name="Total", mode="lines+markers",
                        line=dict(color="#0b0b0b", width=2.5), marker=dict(size=7), row=4, col=1,
                        hovertemplate="%{x} · Total: $%{y:,.0f}<extra></extra>")
    fig.update_layout(barmode="stack", bargap=0.25, height=900, margin=dict(l=8, r=8, t=40, b=8),
                      legend=dict(orientation="h", yanchor="bottom", y=1.03, x=0), hovermode="x unified",
                      font=dict(family="system-ui, -apple-system, Segoe UI, sans-serif"))
    fig.update_yaxes(gridcolor="rgba(128,128,128,.18)", zeroline=False, tickformat=",.0f")
    fig.update_yaxes(ticksuffix="%", tickformat=".0f", row=3, col=1)
    fig.update_xaxes(showgrid=False)
    st.plotly_chart(fig, use_container_width=True, theme="streamlit")

    tab = pd.DataFrame({"Día": labels,
                        "Órdenes": [cur[cur["business_date"] == d]["orders"].sum() for d in dates],
                        SALES_LABEL: [round(cur[cur["business_date"] == d]["sales"].sum()) for d in dates]})
    tab["Ticket"] = (tab[SALES_LABEL].astype(float) / tab["Órdenes"].astype(float).where(tab["Órdenes"] > 0)).round(0)
    if len(ses_c):
        sd = ses_c.groupby("business_date")[["sessions", "orders_f"]].sum()
        tab["Sesiones"] = [sd["sessions"].get(d) for d in dates]
        tab["CVR %"] = [(sd["orders_f"].get(d) / sd["sessions"].get(d) * 100) if sd["sessions"].get(d) else None
                        for d in dates]
    with st.expander("Ver tabla por día"):
        st.dataframe(tab, hide_index=True, use_container_width=True,
                     column_config={SALES_LABEL: st.column_config.NumberColumn(format="localized"),
                                    "Ticket": st.column_config.NumberColumn(format="localized"),
                                    "CVR %": st.column_config.NumberColumn(format="%.1f%%")})
    est = bool(len(ses_c) and ses_c["estimated"].any())
    st.caption("Órdenes y venta: reales, por día. Sesiones y CVR: Uber Eats = vistas del menú y pedidos / vistas del "
               "menú (definición de Uber)" + ("; Rappi = sesiones ESTIMADAS a partir de su % de conversión" if est else "")
               + ". Las plataformas no exportan sesiones diarias de forma automática: se cargan descargando el embudo "
               "de cada tienda con rango de un día (ver instrucciones).")


OFF_REASON = {"OTHER": "Otro", "TOO_BUSY_KITCHEN": "Cocina saturada", "CLOSED": "Cerrado", "TECHNICAL_PROBLEM":
              "Problema técnico", "BAD_WEATHER": "Mal clima", "ORDER_FAILURE": "Falla de pedidos",
              "FOOD_QUALITY": "Calidad de la comida", "MISSING_ITEM": "Faltó un producto", "WRONG_ITEM":
              "Producto equivocado", "WRONG_ORDER": "Pedido equivocado", "LATE_DELIVERY": "Entrega tardía"}


def _ops_effect(sub: pd.DataFrame, cur_r, base_r) -> dict | None:
    """Reparte el cambio de venta entre horas abiertas y venta por hora abierta (venta = horas × venta/hora).
    Solo con horario programado informado por la plataforma."""
    c, b = kpis.filt(sub, *cur_r), kpis.filt(sub, *base_r)
    c, b = c[c["open_minutes"].notna()], b[b["open_minutes"].notna()]
    h1, h0 = c["open_minutes"].sum() / 60, b["open_minutes"].sum() / 60
    if h1 <= 0 or h0 <= 0:
        return None
    s1, s0 = c["sales"].sum(), b["sales"].sum()
    v1, v0 = s1 / h1, s0 / h0
    sch1, sch0 = c["scheduled_minutes"].sum() / 60, b["scheduled_minutes"].sum() / 60
    av1, av0 = (h1 / sch1 if sch1 else None), (h0 / sch0 if sch0 else None)
    # efecto de la disponibilidad: cambio en % del horario abierto, valorizado con el horario actual y la venta
    # por hora abierta del período anterior (no depende de cuántos días tiene cada período)
    eff_d = (av1 - av0) * sch1 * v0 if av1 is not None and av0 is not None else None
    return {"h1": h1, "h0": h0, "v1": v1, "v0": v0, "eff_d": eff_d, "av1": av1, "av0": av0,
            "cerr1": max(sch1 - h1, 0), "perdida1": max(sch1 - h1, 0) * v1}


def page_operacion():
    header("Operación")
    opt = st.radio("Período", list(PERIOD_OPTS_LONG), horizontal=True, index=1, key="op_periodo")
    a, b = PERIOD_OPTS_LONG[opt]()
    n = (b - a).days + 1
    pa, pb = a - timedelta(days=n), a - timedelta(days=1)
    pan = panel[panel["branch_id"].isin(SB)]
    con_horario = sorted(set(pan.loc[pan["scheduled_minutes"].fillna(0) > 0, "platform_id"]))
    if not con_horario:
        st.info("Sin datos de horario y disponibilidad para esta selección. Vienen del reporte diario de PedidosYa, del "
                "reporte 'Tiempo de inactividad' de Uber y del 'Nivel de servicio' de Rappi.")
        return
    cur, base = kpis.filt(pan, a, b), kpis.filt(pan, pa, pb)

    def resumen(df):
        h = df[df["open_minutes"].notna()]
        sch, opn = h["scheduled_minutes"].sum() / 60, h["open_minutes"].sum() / 60
        return {"sch": sch, "open": opn, "cerr": max(sch - opn, 0), "disp": opn / sch if sch else None,
                "orders": df["orders"].sum(), "canc": df["cancelled_orders"].sum(), "sales": df["sales"].sum(),
                "sales_h": h["sales"].sum()}

    rc, rb = resumen(cur), resumen(base)
    vh = rc["sales_h"] / rc["open"] if rc["open"] else None
    perdida = rc["cerr"] * vh if vh else None
    k = st.columns(5)
    metric(k[0], "Disponibilidad", pctf(rc["disp"], False, 1) if rc["disp"] else "–",
           ppf(rc["disp"] - rb["disp"]) if rc["disp"] and rb["disp"] else None,
           help="Horas abiertas / horas programadas, según cada plataforma.")
    metric(k[1], "Horas cerradas", num(rc["cerr"]), pctf(kpis.pct(rc["cerr"], rb["cerr"])) if rb["cerr"] else None,
           inverse=True, help="Horas dentro del horario programado en que la tienda no recibía pedidos.")
    metric(k[2], "Venta que se dejó de hacer (est.)", money(perdida) if perdida else "–",
           help="ESTIMADO: horas cerradas × venta por hora abierta de la misma tienda y plataforma en el período.")
    canc_rate = rc["canc"] / (rc["orders"] + rc["canc"]) if (rc["orders"] + rc["canc"]) else None
    canc_rate0 = rb["canc"] / (rb["orders"] + rb["canc"]) if (rb["orders"] + rb["canc"]) else None
    metric(k[3], "Cancelados / rechazados", num(rc["canc"]),
           ppf(canc_rate - canc_rate0) if canc_rate is not None and canc_rate0 is not None else None, inverse=True,
           help="Pedidos no completados (cancelados, rechazados o fallidos) según cada plataforma.")
    metric(k[4], "% cancelados", pctf(canc_rate, False, 1) if canc_rate is not None else "–")
    st.caption(f"{a:%d/%m} – {b:%d/%m/%Y} vs {pa:%d/%m} – {pb:%d/%m}. Plataformas con horario informado: "
               f"{', '.join(PN[p] for p in con_horario)}. Justo no informa disponibilidad.")

    # ---- tabla por marca / tienda / plataforma
    rows = []
    for (br_, p), sub in pan.groupby(["branch_id", "platform_id"]):
        e = _ops_effect(sub, (a, b), (pa, pb))
        c, bb = kpis.filt(sub, a, b), kpis.filt(sub, pa, pb)
        if c["orders"].sum() == 0 and bb["orders"].sum() == 0 and e is None:
            continue
        canc, ords = c["cancelled_orders"].sum(), c["orders"].sum()
        rows.append({"Marca": BRANDS.get(config.brand_of(br_), {}).get("name", ""), "Tienda": BN_ALL.get(br_, br_),
                     "Plataforma": PN[p],
                     "Horas programadas": round(e["h1"] + e["cerr1"]) if e else None,
                     "Horas cerradas": round(e["cerr1"], 1) if e else None,
                     "Disponibilidad %": e["av1"] * 100 if e and e["av1"] else None,
                     "Δ disp. pp": (e["av1"] - e["av0"]) * 100 if e and e["av1"] and e["av0"] else None,
                     "Venta": round(c["sales"].sum()), "Δ venta": round(c["sales"].sum() - bb["sales"].sum()),
                     "Por cambio de disponibilidad": round(e["eff_d"]) if e and e["eff_d"] is not None else None,
                     "Venta perdida est.": round(e["perdida1"]) if e else None,
                     "Pedidos": int(ords), "Cancel./rechaz.": int(canc),
                     "% cancel.": canc / (ords + canc) * 100 if (ords + canc) else None})
    t = pd.DataFrame(rows)
    loc = st.column_config.NumberColumn(format="localized")
    pc = st.column_config.NumberColumn(format="%.1f%%")
    pp = st.column_config.NumberColumn(format="%+.1f")
    cfg = {"Venta": loc, "Δ venta": loc, "Por cambio de disponibilidad": loc, "Venta perdida est.": loc,
           "Disponibilidad %": pc, "% cancel.": pc, "Δ disp. pp": pp}
    if len(SEL_BRANDS) > 1 and not t.empty:
        st.markdown("##### Por marca")
        g = t.groupby("Marca", as_index=False)[["Horas programadas", "Horas cerradas", "Venta", "Δ venta",
                                                "Por cambio de disponibilidad", "Venta perdida est.", "Pedidos",
                                                "Cancel./rechaz."]].sum(min_count=1)
        g["Disponibilidad %"] = (1 - g["Horas cerradas"] / g["Horas programadas"]) * 100
        st.dataframe(g.sort_values("Venta perdida est.", ascending=False), hide_index=True, use_container_width=True,
                     column_config=cfg)
    st.markdown("##### Por tienda y plataforma")
    st.dataframe(t.sort_values(["Horas cerradas"], ascending=False, na_position="last"), hide_index=True,
                 use_container_width=True, column_config=cfg)
    st.caption("'Por cambio de disponibilidad' = parte del Δ venta que se explica porque la tienda estuvo abierta "
               "un % mayor o menor de su horario que en el período anterior (el resto del Δ venta es demanda, ticket, "
               "días del período). 'Venta perdida est.' = horas cerradas × venta por hora abierta. Ambas son "
               "ESTIMACIONES; algunos cierres, como feriados, son planificados.")

    # ---- explicación en palabras (las 5 tiendas con más venta perdida)
    if not t.empty and t["Venta perdida est."].notna().any():
        top = t.dropna(subset=["Venta perdida est."]).sort_values("Venta perdida est.", ascending=False).head(5)
        lines = []
        for r in top.to_dict("records"):
            if not r["Horas cerradas"]:
                continue
            txt = (f"- **{r['Tienda']} · {r['Plataforma']}**: cerrada {num(r['Horas cerradas'], 1)} h "
                   f"({pctf(1 - (r['Disponibilidad %'] or 0) / 100, False, 1)} de su horario) ≈ "
                   f"{money(r['Venta perdida est.'])} de venta no realizada (est.)")
            ed = r["Por cambio de disponibilidad"]
            if ed is not None and not pd.isna(ed) and r["Δ venta"]:
                txt += (f"; de su variación de venta vs el período anterior ({money(r['Δ venta'])}), "
                        f"{money(ed)} se explica por el cambio de disponibilidad "
                        f"({'+' if (r['Δ disp. pp'] or 0) >= 0 else ''}{num(r['Δ disp. pp'], 1)} pp)")
            lines.append(txt + ".")
        if lines:
            st.markdown("##### Dónde más pesó la operación\n" + "\n".join(lines))

    # ---- mapa de calor por día
    st.markdown("##### Disponibilidad por día")
    pl = st.selectbox("Plataforma", con_horario, format_func=PN.get, key=f"op_plat_{'_'.join(sorted(SEL_BRANDS))}",
                      index=con_horario.index("pedidosya") if "pedidosya" in con_horario else 0)
    h = cur[(cur["platform_id"] == pl) & cur["scheduled_minutes"].fillna(0).gt(0)].copy()
    if h.empty:
        st.info("Sin horario informado para esta plataforma en el período.")
    else:
        h["disp"] = (h["open_minutes"] / h["scheduled_minutes"] * 100).clip(0, 100)
        mat = h.pivot_table(index="branch_id", columns="business_date", values="disp", aggfunc="mean")
        mat = mat.loc[mat.mean(axis=1).sort_values(ascending=False).index]   # el eje Y dibuja de abajo hacia arriba
        fig = go.Figure(go.Heatmap(
            z=mat.values, x=[f"{d:%d/%m}" for d in mat.columns], y=[BN_ALL.get(x, x) for x in mat.index],
            zmin=0, zmax=100, colorscale=[[0, "#d03b3b"], [0.8, "#f6c3ad"], [0.95, "#f3f2ee"], [1, "#1baf7a"]],
            colorbar=dict(title="% abierta", ticksuffix="%"),
            hovertemplate="%{y} · %{x}: %{z:.0f}% del horario abierta<extra></extra>"))
        fig.update_layout(height=max(260, 26 * len(mat) + 120), margin=dict(l=8, r=8, t=10, b=8),
                          font=dict(family="system-ui, -apple-system, Segoe UI, sans-serif"))
        st.plotly_chart(fig, use_container_width=True, theme="streamlit")
        st.caption("Verde = abierta todo su horario; rojo = cerrada. Las tiendas con peor disponibilidad van arriba.")

    # ---- motivos (PedidosYa)
    mt = sql("SELECT branch_id, metric, SUM(value) v FROM store_day_metrics WHERE platform_id='pedidosya' "
             "AND business_date BETWEEN :a AND :b AND metric LIKE '%:%' GROUP BY branch_id, metric",
             a=a.isoformat(), b=b.isoformat())
    mt = mt[mt["branch_id"].isin(SB)] if not mt.empty else mt
    if not mt.empty and (not sel_p or "pedidosya" in sel_p):
        mt["tipo"] = mt["metric"].str.split(":").str[0]
        mt["motivo"] = mt["metric"].str.split(":").str[1].map(lambda x: OFF_REASON.get(x, x))
        off = mt[mt["tipo"] == "offline_min"]
        if not off.empty:
            st.markdown("##### PedidosYa · por qué estuvo cerrada")
            off = off.assign(horas=off["v"] / 60, Tienda=off["branch_id"].map(BN_ALL))
            orden = off.groupby("Tienda")["horas"].sum().sort_values().index.tolist()
            fig = go.Figure()
            pal = ["#2a78d6", "#eb6834", "#d03b3b", "#898781", "#1baf7a", "#e87ba4"]
            for i, (m_, g_) in enumerate(off.groupby("motivo")):
                fig.add_bar(y=g_["Tienda"], x=g_["horas"], name=m_, orientation="h",
                            marker=dict(color=pal[i % len(pal)]),
                            hovertemplate="%{y} · " + m_ + ": %{x:.1f} h<extra></extra>")
            fig.update_layout(barmode="stack", height=max(260, 24 * len(orden) + 120),
                              yaxis=dict(categoryorder="array", categoryarray=orden),
                              xaxis=dict(title="Horas sin disponibilidad", gridcolor="rgba(128,128,128,.18)"),
                              legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
                              margin=dict(l=8, r=8, t=30, b=8),
                              font=dict(family="system-ui, -apple-system, Segoe UI, sans-serif"))
            st.plotly_chart(fig, use_container_width=True, theme="streamlit")
            st.caption("Motivo que informa PedidosYa para cada cierre. 'Otro' suele ser un cierre manual desde la "
                       "tablet sin motivo.")
        oth = mt[mt["tipo"].isin(["cancel_evitable", "queja"])]
        if not oth.empty:
            tb = oth.assign(Tipo=oth["tipo"].map({"cancel_evitable": "Cancelación evitable", "queja": "Queja"}),
                            Tienda=oth["branch_id"].map(BN_ALL)).pivot_table(
                index=["Tipo", "motivo"], columns="Tienda", values="v", aggfunc="sum", fill_value=0)
            with st.expander("PedidosYa · cancelaciones evitables y quejas por motivo"):
                st.dataframe(tb, use_container_width=True)


def _ads_por_tienda_dia(a: date, b: date, stores: list) -> pd.DataFrame:
    """Anuncios de Uber por tienda y día: clics, vistas, pedidos y ventas atribuidas, gasto.
    Real cuando hay reporte por tienda de UN día (campaign_location de 1 día) o gasto de facturación;
    si no, el total diario de las campañas de la marca se reparte según la participación de cada tienda en
    el reporte por tienda del período más corto que contiene ese día (ESTIMADO)."""
    cols = ["branch_id", "business_date", "clicks", "impressions", "orders", "sales", "spend", "estimado"]
    cp = sql("SELECT branch_id, kind, start_date, end_date, clicks, impressions, orders, sales, spend FROM campaigns "
             "WHERE platform_id='ubereats' AND kind IN ('ads','ads_tienda') AND end_date >= :a AND start_date <= :b",
             a=a.isoformat(), b=b.isoformat())
    spd = sql("SELECT branch_id, business_date, SUM(spend_real) spend FROM ad_spend WHERE platform_id='ubereats' "
              "AND business_date BETWEEN :a AND :b GROUP BY branch_id, business_date", a=a.isoformat(), b=b.isoformat())
    if cp.empty and spd.empty:
        return pd.DataFrame(columns=cols)
    m = ["clicks", "impressions", "orders", "sales"]
    for c in ["start_date", "end_date"]:
        cp[c] = pd.to_datetime(cp[c]).dt.date
    brand_of = lambda x: x[4:] if str(x).startswith("ALL_") else config.brand_of(x)  # noqa: E731
    cp["brand"] = cp["branch_id"].map(brand_of)
    tienda = cp[cp["kind"] == "ads_tienda"]
    real = tienda[tienda["start_date"] == tienda["end_date"]]
    per = tienda[tienda["start_date"] < tienda["end_date"]]
    camp = cp[(cp["kind"] == "ads") & (cp["start_date"] == cp["end_date"])]
    brands = {config.brand_of(x) for x in stores}
    rows = []
    for d in pd.date_range(a, b).date:
        for br_ in brands:
            bs = [x for x in stores if config.brand_of(x) == br_]
            r_d = real[(real["start_date"] == d) & real["branch_id"].isin(bs)]
            if not r_d.empty:
                for r in r_d.itertuples():
                    rows.append({"branch_id": r.branch_id, "business_date": d, **{c: getattr(r, c) for c in m},
                                 "estimado": False})
                continue
            pool = camp[(camp["start_date"] == d) & (camp["brand"] == br_)][m].sum()
            if not pool.any():
                continue
            cand = per[(per["start_date"] <= d) & (per["end_date"] >= d) & (per["brand"] == br_)]
            if cand.empty:
                continue
            dur = (pd.to_datetime(cand["end_date"]) - pd.to_datetime(cand["start_date"])).dt.days
            best = cand[dur == dur.min()]
            best = best[(best["start_date"] == best["start_date"].iloc[0]) & (best["end_date"] == best["end_date"].iloc[0])]
            tot = best[m].sum()
            for r in best[best["branch_id"].isin(bs)].itertuples():
                rows.append({"branch_id": r.branch_id, "business_date": d,
                             **{c: pool[c] * (getattr(r, c) / tot[c]) if tot[c] else None for c in m},
                             "estimado": True})
    out = pd.DataFrame(rows, columns=[c for c in cols if c != "spend"])
    if not spd.empty:
        spd["business_date"] = pd.to_datetime(spd["business_date"]).dt.date
        out = out.merge(spd[spd["branch_id"].isin(stores)], on=["branch_id", "business_date"], how="outer")
    else:
        out["spend"] = None
    out["estimado"] = out["estimado"].fillna(False).astype(bool)
    return out[cols]


def _redondear(t: pd.DataFrame) -> pd.DataFrame:
    t = t.copy()
    for c in t.columns:
        if c in ("Marca", "Tienda", "Estimado"):
            continue
        t[c] = pd.to_numeric(t[c], errors="coerce")
        t[c] = t[c].round(1 if ("%" in c or c == "ROAS") else 0)
    return t


def page_organico_ads():
    header("Orgánico vs Ads")
    c1, c2 = st.columns([3, 2])
    opt = c1.radio("Período", list(PERIOD_OPTS_LONG), horizontal=True, index=1, key="oa_periodo")
    a, b = PERIOD_OPTS_LONG[opt]()
    plats = [p for p in ("ubereats", "rappi") if any(p in BRANDS.get(config.brand_of(x), {}).get("platforms", [p])
                                                    for x in SB)]
    if not plats:
        st.info("Las marcas elegidas no venden en Uber Eats ni Rappi.")
        return
    plat = c2.radio("Plataforma", plats, format_func=PN.get, horizontal=True, key="oa_plat")
    if plat == "rappi":
        return _organico_ads_rappi(a, b)
    stores = [x for x in SB if "ubereats" in BRANDS.get(config.brand_of(x), {}).get("platforms", ["ubereats"])]
    ads = _ads_por_tienda_dia(a, b, stores)
    pan = panel[(panel["platform_id"] == "ubereats") & panel["branch_id"].isin(stores)]
    pan = kpis.filt(pan, a, b)[["business_date", "branch_id", "orders", "gross", "net"]]
    f = sql("SELECT branch_id, start_date, menu_views, orders AS ped_embudo FROM funnel_period "
            "WHERE platform_id='ubereats' AND start_date = end_date AND start_date BETWEEN :a AND :b",
            a=a.isoformat(), b=b.isoformat())
    f = f[f["branch_id"].isin(stores)].rename(columns={"start_date": "business_date", "menu_views": "sesiones"})
    f["business_date"] = pd.to_datetime(f["business_date"]).dt.date
    if ads.empty:
        st.info("Sin datos de Uber Ads Manager para esta selección. Se cargan con los reportes de Ads Manager "
                "(facturación por tienda, métricas por campaña y por tienda), uno por cuenta de anuncios.")
        return
    d = pan.merge(ads, on=["branch_id", "business_date"], how="left").merge(
        f[["branch_id", "business_date", "sesiones", "ped_embudo"]], on=["branch_id", "business_date"], how="left")
    for c in ["clicks", "impressions", "orders_y", "sales", "spend", "sesiones", "ped_embudo"]:
        d[c] = pd.to_numeric(d[c], errors="coerce")
    d = d.rename(columns={"orders_x": "pedidos", "orders_y": "ped_ads", "gross": "venta", "sales": "venta_ads",
                          "clicks": "clics"})
    # embudo incompleto (descarga parcial del día): el embudo registra menos del 80% de los pedidos reales
    malo = d["sesiones"].notna() & ((d["sesiones"] <= 0) | (d["ped_embudo"] < 0.8 * d["pedidos"]))
    d.loc[malo, "sesiones"] = None
    d["estimado"] = d["estimado"].fillna(False).astype(bool)
    d["fecha"] = d["business_date"]
    if kpis.sales_col() == "net":     # Uber Ads informa ventas a precio de lista
        ratio = (d["net"] / d["venta"]).where(d["venta"] > 0).fillna(1.0)
        d["venta_ads"] = d["venta_ads"] * ratio
        d["venta"] = d["net"]
    marcas_sin = sorted({BRANDS[config.brand_of(x)]["name"] for x in stores} -
                        {BRANDS[config.brand_of(x)]["name"] for x in ads["branch_id"].unique()})
    if marcas_sin:
        st.warning("Sin datos de Ads Manager para: " + ", ".join(marcas_sin) + ". Para esas marcas se ve solo el total.")

    def agg(g):
        con = g[g["sesiones"].notna()]                      # días con embudo completo
        ped, pa = g["pedidos"].sum(), g["ped_ads"].sum(min_count=1)
        v, va = g["venta"].sum(), g["venta_ads"].sum(min_count=1)
        sp, cl = g["spend"].sum(min_count=1), g["clics"].sum(min_count=1)
        ses, ped_c = con["sesiones"].sum(), con["pedidos"].sum()
        cl_c, pa_c = con["clics"].sum(), con["ped_ads"].sum()
        org_p_c = max(ped_c - pa_c, 0)
        org_s = ses - cl_c if ses and (ses - cl_c) >= 0.15 * ses else None     # separable solo si sobra margen
        return pd.Series({
            "Sesiones": ses or None, "Conv. total %": ped_c / ses * 100 if ses else None,
            "Clics Ads": cl, "Clics Ads / sesiones %": cl_c / ses * 100 if ses and cl_c else None,
            "Sesiones orgánicas (est.)": org_s,
            "Conv. Ads %": pa_c / cl_c * 100 if cl_c else None,
            "Conv. orgánica % (est.)": org_p_c / org_s * 100 if org_s else None,
            "Pedidos": ped, "Pedidos Ads": pa, "Pedidos orgánicos": max(ped - pa, 0) if pd.notna(pa) else None,
            "% pedidos Ads": pa / ped * 100 if ped and pd.notna(pa) else None,
            "Venta": v, "Venta Ads": va, "Venta orgánica": max(v - va, 0) if pd.notna(va) else None,
            "Inversión Ads": sp, "Costo por clic": sp / cl if cl and pd.notna(sp) else None,
            "Costo por pedido Ads": sp / pa if pa and pd.notna(sp) else None,
            "ROAS": va / sp if sp and pd.notna(va) else None,
            "Días con embudo": con["fecha"].nunique(), "Estimado": bool(g["estimado"].any())})

    tot = agg(d)
    P_ = lambda v, dec=1: pctf(v / 100, False, dec) if v is not None and pd.notna(v) else "–"  # noqa: E731
    k = st.columns(4)
    metric(k[0], "Sesiones (vieron el menú)", num(tot["Sesiones"]),
           help="Usuarios que abrieron el menú de la tienda (embudo de Uber), en los días con embudo completo.")
    metric(k[1], "Conversión total", P_(tot["Conv. total %"]), help="Pedidos / sesiones (misma definición que Uber).")
    metric(k[2], "Clics en Ads / sesiones", P_(tot["Clics Ads / sesiones %"], 0),
           help="Clics en anuncios / sesiones. Es un máximo: un mismo usuario puede hacer clic más de una vez.")
    metric(k[3], "Pedidos atribuidos a Ads", P_(tot["% pedidos Ads"], 0),
           help="Pedidos que Uber atribuye a un clic en anuncio (incluye pedidos hechos días después del clic).")
    k = st.columns(4)
    metric(k[0], "Conv. Ads (por clic)", P_(tot["Conv. Ads %"]), help="Pedidos atribuidos / clics, según Uber Ads.")
    metric(k[1], "Conv. orgánica (est.)", P_(tot["Conv. orgánica % (est.)"]),
           help="(Pedidos − pedidos Ads) / (sesiones − clics). No se muestra cuando los clics se acercan al total de "
                "sesiones: ahí la resta no es confiable.")
    metric(k[2], "Costo por clic", money(tot["Costo por clic"]) if tot["Costo por clic"] else "–")
    metric(k[3], "Costo por pedido Ads", money(tot["Costo por pedido Ads"]) if tot["Costo por pedido Ads"] else "–")
    st.caption(f"Uber Eats, {a:%d/%m} – {b:%d/%m/%Y}. Sesiones = 'Vieron el menú' del embudo de Uber ({tot['Días con embudo']} "
               "días con embudo completo; se excluyen días con descarga parcial). Clics y pedidos atribuidos = Uber Ads "
               "Manager. Pedidos, ventas e inversión usan todo el período."
               + (" Algunas cifras por tienda son ESTIMADAS (total diario de la marca repartido según el reporte por "
                  "tienda del período)." if tot["Estimado"] else ""))
    if tot["Sesiones"] and tot["Conv. orgánica % (est.)"] is None:
        st.info("Los clics en anuncios equivalen a casi todas las sesiones, así que no se puede separar cuántas sesiones "
                "son orgánicas: Uber cuenta clics (un usuario puede hacer varios) y el embudo cuenta usuarios únicos. "
                "Lo medible: qué parte de los pedidos y de la venta atribuye Uber a los anuncios, y su costo.")

    # ---- gráfico diario: sesiones (motor), pedidos orgánicos/Ads y conversión
    dd = d.groupby("business_date").apply(agg).reset_index().sort_values("business_date")
    from plotly.subplots import make_subplots
    x = [f"{z:%d/%m}" for z in dd["business_date"]]
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_bar(x=x, y=dd["Sesiones"], name="Sesiones", marker_color="#b7cff0", offsetgroup="s")
    fig.add_bar(x=x, y=dd["Pedidos orgánicos"], name="Pedidos orgánicos", marker_color="#2a78d6", offsetgroup="p")
    fig.add_bar(x=x, y=dd["Pedidos Ads"], name="Pedidos por Ads", marker_color="#eb6834", offsetgroup="p",
                base=dd["Pedidos orgánicos"])
    fig.add_scatter(x=x, y=dd["Clics Ads"], name="Clics en Ads", mode="lines",
                    line=dict(color="#eb6834", width=1.5, dash="dash"))
    fig.add_scatter(x=x, y=dd["Conv. total %"], name="Conversión total %", mode="lines+markers",
                    line=dict(color="#202020", width=2), secondary_y=True)
    fig.add_scatter(x=x, y=dd["Conv. Ads %"], name="Conv. Ads %", mode="lines+markers",
                    line=dict(color="#b8461b", width=2, dash="dot"), secondary_y=True)
    fig.update_layout(barmode="group", height=420, margin=dict(l=8, r=8, t=30, b=8),
                      legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
                      font=dict(family="system-ui, -apple-system, Segoe UI, sans-serif"))
    fig.update_yaxes(title_text="Sesiones / pedidos / clics", gridcolor="rgba(128,128,128,.18)", secondary_y=False)
    fig.update_yaxes(title_text="Conversión %", ticksuffix="%", tickformat=".0f", showgrid=False, rangemode="tozero",
                     secondary_y=True)
    st.plotly_chart(fig, use_container_width=True, theme="streamlit")
    st.caption("Barra celeste = sesiones del día; barra apilada = pedidos (azul orgánicos, naranja atribuidos a Ads). "
               "Días sin barra celeste: embudo aún no descargado o incompleto.")

    fig2 = make_subplots(specs=[[{"secondary_y": True}]])
    fig2.add_bar(x=x, y=dd["Venta orgánica"], name="Venta orgánica", marker_color="#2a78d6")
    fig2.add_bar(x=x, y=dd["Venta Ads"], name="Venta por Ads", marker_color="#eb6834")
    fig2.add_scatter(x=x, y=dd["Sesiones"], name="Sesiones (eje der.)", mode="lines+markers",
                     line=dict(color="#6f9fd8", width=2), secondary_y=True)
    fig2.add_scatter(x=x, y=dd["Inversión Ads"] / 100, name="Inversión Ads ÷ 100 (eje der.)", mode="lines",
                     line=dict(color="#202020", width=1.5, dash="dot"), secondary_y=True)
    fig2.update_yaxes(title_text="Venta", gridcolor="rgba(128,128,128,.18)", secondary_y=False)
    fig2.update_yaxes(title_text="Sesiones / inversión÷100", showgrid=False, rangemode="tozero", secondary_y=True)
    fig2.update_layout(barmode="stack", height=360, margin=dict(l=8, r=8, t=30, b=8),
                       legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
                       font=dict(family="system-ui, -apple-system, Segoe UI, sans-serif"))
    st.plotly_chart(fig2, use_container_width=True, theme="streamlit")

    # ---- tablas
    loc = st.column_config.NumberColumn(format="localized")
    pc = st.column_config.NumberColumn(format="%.1f%%")
    cfg = {c: loc for c in ["Sesiones", "Clics Ads", "Sesiones orgánicas (est.)", "Pedidos", "Pedidos Ads",
                            "Pedidos orgánicos", "Venta", "Venta Ads", "Venta orgánica", "Inversión Ads",
                            "Costo por clic", "Costo por pedido Ads"]}
    cfg.update({c: pc for c in ["Conv. total %", "Clics Ads / sesiones %", "Conv. Ads %", "Conv. orgánica % (est.)",
                                "% pedidos Ads"]})
    cfg["ROAS"] = st.column_config.NumberColumn(format="%.1fx")
    d["Marca"] = d["branch_id"].map(lambda x: BRANDS.get(config.brand_of(x), {}).get("name", ""))
    d["Tienda"] = d["branch_id"].map(BN_ALL)
    if len(SEL_BRANDS) > 1:
        st.markdown("##### Por marca")
        st.dataframe(_redondear(d.groupby("Marca").apply(agg).reset_index()), hide_index=True,
                     use_container_width=True, column_config=cfg)
    st.markdown("##### Por tienda")
    t = d.groupby(["Marca", "Tienda"]).apply(agg).reset_index()
    st.dataframe(_redondear(t), hide_index=True, use_container_width=True, column_config=cfg)
    st.caption("Conv. total = pedidos / sesiones ('Vieron el menú'). Conv. Ads = pedidos atribuidos / clics (Uber Ads). "
               "Uber atribuye a Ads pedidos hechos hasta días después del clic, aunque la compra ocurra en otra visita, "
               "por eso '% pedidos Ads' es un máximo. Costo por clic e inversión sin IVA. Venta = venta real (precio de "
               "lista − descuentos del local); la venta por Ads se ajusta con el % de descuento de la tienda ese día.")
    sinf = sorted({BN_ALL.get(x, x) for x in d.loc[d["sesiones"].isna(), "branch_id"].unique()} -
                  {BN_ALL.get(x, x) for x in d.loc[d["sesiones"].notna(), "branch_id"].unique()})
    if sinf:
        st.info("Sin embudo diario en el período (no se calculan sesiones ni conversión): " + ", ".join(sinf))
    st.caption("Rappi, Justo y PedidosYa no informan clics ni pedidos atribuidos a anuncios por tienda en los reportes "
               "cargados; su inversión en Ads está en 'Ads y promociones'.")

def _organico_ads_rappi(a: date, b: date):
    """Rappi: el gasto en Ads viene de la Relación de ventas (por campaña y tienda, repartido en los días de la
    campaña). Resultados atribuidos (clics, pedidos, ventas) solo si se cargó el reporte de campañas de Rappi Ads
    o la plantilla de campañas; sesiones solo si se cargó la conversión diaria (plantilla de embudo)."""
    stores = [x for x in SB if "rappi" in BRANDS.get(config.brand_of(x), {}).get("platforms", ["rappi"])]
    pan = kpis.filt(panel[(panel["platform_id"] == "rappi") & panel["branch_id"].isin(stores)], a, b)
    if pan.empty:
        st.info("Sin ventas de Rappi cargadas para esta selección y período.")
        return
    d = pan.groupby(["business_date", "branch_id"], as_index=False).agg(
        pedidos=("orders", "sum"), venta=("sales", "sum"), venta_lista=("gross", "sum"), sesiones=("sessions", "sum"))
    d["sesiones"] = d["sesiones"].where(d["sesiones"] > 0)
    ad = kpis.ads_daily(a, b, stores, ["rappi"])
    d = d.merge(ad[["business_date", "branch_id", "ads"]] if not ad.empty else
                pd.DataFrame(columns=["business_date", "branch_id", "ads"]), on=["business_date", "branch_id"], how="outer")
    d["ads"] = pd.to_numeric(d["ads"], errors="coerce").fillna(0.0)
    for c in ["pedidos", "venta", "venta_lista"]:
        d[c] = pd.to_numeric(d[c], errors="coerce").fillna(0.0)
    # resultados por campaña (si existen): repartidos en partes iguales entre los días de cada campaña
    cp = sql("SELECT branch_id, start_date, end_date, clicks, impressions, orders, sales, spend FROM campaigns "
             "WHERE platform_id='rappi' AND kind='ads' AND end_date >= :a AND start_date <= :b",
             a=a.isoformat(), b=b.isoformat())
    res_rows = []
    for r in cp.itertuples():
        ds = list(pd.date_range(pd.to_datetime(r.start_date), pd.to_datetime(r.end_date)).date) or [r.start_date]
        targets = [r.branch_id] if r.branch_id in stores else (
            [x for x in stores if config.brand_of(x) == str(r.branch_id)[4:]] if str(r.branch_id).startswith("ALL_") else [])
        for dd_ in ds:
            if not (a <= dd_ <= b):
                continue
            for t_ in targets:
                res_rows.append({"business_date": dd_, "branch_id": t_,
                                 **{c: (getattr(r, c) or 0) / len(ds) / len(targets) for c in
                                    ["clicks", "impressions", "orders", "sales", "spend"]}})
    if res_rows:
        rr = pd.DataFrame(res_rows).groupby(["business_date", "branch_id"], as_index=False).sum()
        d = d.merge(rr.rename(columns={"clicks": "clics", "orders": "ped_ads", "sales": "venta_ads",
                                       "spend": "inv_neta"}),
                    on=["business_date", "branch_id"], how="left")
        if kpis.sales_col() == "net":
            d["venta_ads"] = d["venta_ads"] * (d["venta"] / d["venta_lista"]).where(d["venta_lista"] > 0).fillna(1.0)
    else:
        d["clics"] = d["ped_ads"] = d["venta_ads"] = d["inv_neta"] = np.nan
    con_res = bool(res_rows)

    def agg(g):
        ped, v, sp = g["pedidos"].sum(), g["venta"].sum(), g["ads"].sum()
        pa, va, cl = g["ped_ads"].sum(min_count=1), g["venta_ads"].sum(min_count=1), g["clics"].sum(min_count=1)
        spn = g["inv_neta"].sum(min_count=1)       # inversión sin IVA del reporte de campañas (base del ROAS)
        con = g[g["sesiones"].notna()]
        ses = con["sesiones"].sum()
        return pd.Series({
            "Sesiones (est.)": ses or None, "Conv. total %": con["pedidos"].sum() / ses * 100 if ses else None,
            "Pedidos": ped, "Venta": v, "Inversión Ads": sp, "Ads % de la venta": sp / v * 100 if v else None,
            "Venta por $1 de Ads": v / sp if sp else None,
            "Clics Ads": cl, "Pedidos Ads": pa, "% pedidos Ads": pa / ped * 100 if ped and pd.notna(pa) else None,
            "Inversión Ads sin IVA": spn,
            "Venta Ads": va, "ROAS": va / spn if spn and pd.notna(va) else None,
            "Costo por clic": spn / cl if cl and pd.notna(spn) else None,
            "Costo por pedido Ads": spn / pa if pa and pd.notna(spn) else None,
            "Conv. Ads %": pa / cl * 100 if cl and pd.notna(pa) else None,
            "Pedidos orgánicos": max(ped - pa, 0) if pd.notna(pa) else None})

    tot = agg(d)
    k = st.columns(4)
    metric(k[0], "Inversión en Rappi Ads", money(tot["Inversión Ads"]),
           help="Cuota de Rappi Ads + IVA, según la Relación de ventas. Cada campaña se reparte en sus días.")
    metric(k[1], "Ads % de la venta", pctf(tot["Ads % de la venta"] / 100, False, 1) if tot["Ads % de la venta"] else "–")
    metric(k[2], "Venta por $1 de Ads", f"${tot['Venta por $1 de Ads']:.1f}".replace(".", ",") if tot["Venta por $1 de Ads"] else "–",
           help="Venta total de Rappi / inversión en Ads. No es ROAS: incluye toda la venta, no solo la de los anuncios.")
    metric(k[3], "Conversión total (est.)", pctf(tot["Conv. total %"] / 100, False, 1) if tot["Conv. total %"] else "–",
           help="Solo días con la conversión de Rappi cargada (plantilla de embudo).")
    if con_res:
        k = st.columns(4)
        metric(k[0], "Pedidos atribuidos a Ads", pctf(tot["% pedidos Ads"] / 100, False, 0) if tot["% pedidos Ads"] else "–")
        metric(k[1], "ROAS", f"{tot['ROAS']:.1f}x".replace(".", ",") if tot["ROAS"] else "–")
        metric(k[2], "Costo por pedido Ads", money(tot["Costo por pedido Ads"]) if tot["Costo por pedido Ads"] else "–")
        metric(k[3], "Costo por clic", money(tot["Costo por clic"]) if tot["Costo por clic"] else "–")
    else:
        st.info("Rappi no informa clics ni pedidos atribuidos en la Relación de ventas, así que aquí se ve el gasto contra "
                "la venta total. Para ver orgánico vs Ads en Rappi hay que cargar el reporte de campañas de Rappi Ads "
                "(pedidos y ventas por campaña), o la plantilla de campañas con esos datos.")
    st.caption(f"Rappi, {a:%d/%m} – {b:%d/%m/%Y}. 'Inversión en Rappi Ads' = lo facturado (con IVA). ROAS, costo por "
               "pedido y por clic usan la inversión sin IVA del reporte de campañas (misma base que Uber Ads Manager). "
               "Pedidos y ventas atribuidos según Rappi Ads. Venta = venta real (precio de lista − descuentos del local)."
               + (" Días sin resultados de campañas cargados no suman pedidos atribuidos." if con_res else ""))

    dd = d.groupby("business_date").apply(agg).reset_index().sort_values("business_date")
    from plotly.subplots import make_subplots
    x = [f"{pd.to_datetime(z):%d/%m}" for z in dd["business_date"]]
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    if dd["Sesiones (est.)"].notna().any():
        fig.add_bar(x=x, y=dd["Sesiones (est.)"], name="Sesiones (est.)", marker_color="#b7cff0", offsetgroup="s")
    if con_res:
        fig.add_bar(x=x, y=dd["Pedidos orgánicos"], name="Pedidos orgánicos", marker_color="#2a78d6", offsetgroup="p")
        fig.add_bar(x=x, y=dd["Pedidos Ads"], name="Pedidos por Ads", marker_color="#eb6834", offsetgroup="p",
                    base=dd["Pedidos orgánicos"])
    else:
        fig.add_bar(x=x, y=dd["Pedidos"], name="Pedidos", marker_color="#2a78d6", offsetgroup="p")
    fig.add_scatter(x=x, y=dd["Inversión Ads"], name="Inversión Ads (eje der.)", mode="lines+markers",
                    line=dict(color="#202020", width=2), secondary_y=True)
    fig.update_layout(barmode="group", height=380, margin=dict(l=8, r=8, t=30, b=8),
                      legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
                      font=dict(family="system-ui, -apple-system, Segoe UI, sans-serif"))
    fig.update_yaxes(title_text="Pedidos / sesiones", gridcolor="rgba(128,128,128,.18)", secondary_y=False)
    fig.update_yaxes(title_text="Inversión Ads ($)", showgrid=False, rangemode="tozero", secondary_y=True)
    st.plotly_chart(fig, use_container_width=True, theme="streamlit")

    loc = st.column_config.NumberColumn(format="localized")
    pc = st.column_config.NumberColumn(format="%.1f%%")
    cfg = {c: loc for c in ["Sesiones (est.)", "Pedidos", "Venta", "Inversión Ads", "Inversión Ads sin IVA",
                            "Clics Ads", "Pedidos Ads",
                            "Venta Ads", "Costo por clic", "Costo por pedido Ads", "Pedidos orgánicos"]}
    cfg.update({c: pc for c in ["Conv. total %", "Ads % de la venta", "% pedidos Ads", "Conv. Ads %"]})
    cfg.update({"ROAS": st.column_config.NumberColumn(format="%.1fx"),
                "Venta por $1 de Ads": st.column_config.NumberColumn(format="%.1f")})
    d["Marca"] = d["branch_id"].map(lambda x: BRANDS.get(config.brand_of(x), {}).get("name", ""))
    d["Tienda"] = d["branch_id"].map(BN_ALL)
    t = _redondear(d.groupby(["Marca", "Tienda"]).apply(agg).reset_index())
    if not con_res:
        t = t.drop(columns=["Inversión Ads sin IVA", "Clics Ads", "Pedidos Ads", "% pedidos Ads", "Venta Ads", "ROAS",
                            "Costo por clic",
                            "Costo por pedido Ads", "Conv. Ads %", "Pedidos orgánicos"])
    if t["Sesiones (est.)"].isna().all():
        t = t.drop(columns=["Sesiones (est.)", "Conv. total %"])
    st.markdown("##### Por tienda")
    st.dataframe(t.sort_values("Ads % de la venta", ascending=False), hide_index=True, use_container_width=True,
                 column_config=cfg)

    # ¿las semanas con más Ads venden más? (por tienda)
    w = d.assign(sem=pd.to_datetime(d["business_date"]).dt.to_period("W-SUN").dt.start_time.dt.date)
    w = w.groupby(["sem", "branch_id"], as_index=False).agg(ads=("ads", "sum"), venta=("venta", "sum"),
                                                            dias=("pedidos", lambda s_: int((s_ > 0).sum())))
    w = w[(w["dias"] >= 6) & (w["ads"] > 0)]
    cors = [g["ads"].corr(g["venta"]) for _, g in w.groupby("branch_id") if len(g) >= 4]
    cors = [c for c in cors if pd.notna(c)]
    if cors:
        st.caption(f"Semanas con más Ads vs venta de la semana (mismo local): correlación promedio "
                   f"{np.mean(cors):+.2f} en {len(cors)} tiendas. Cerca de 0 = gastar más en Ads no se nota en la venta; "
                   "cerca de +1 = sí. Es una señal, no una prueba de causa.")


def page_mes_vs_anterior():
    header("Mes vs mes anterior")
    import calendar
    from plotly.subplots import make_subplots
    meses = []
    m0 = D.replace(day=1)
    for i in range(6):
        y, m = m0.year, m0.month - i
        while m <= 0:
            y, m = y - 1, m + 12
        meses.append(date(y, m, 1))
    c1_, c2_ = st.columns(2)
    mes = c1_.selectbox("Mes", meses, format_func=lambda d: f"{MESES[d.month - 1].capitalize()} {d.year}",
                        key="mvm_mes")
    tienda = c2_.selectbox("Tienda", ["__todas__"] + list(SB),
                           format_func=lambda x: "Todas las tiendas" if x == "__todas__" else BN.get(x, x),
                           key="mvm_tienda")
    tiendas = list(SB) if tienda == "__todas__" else [tienda]
    prev = (mes - timedelta(days=1)).replace(day=1)
    fin_mes = mes.replace(day=calendar.monthrange(mes.year, mes.month)[1])
    fin_prev = prev.replace(day=calendar.monthrange(prev.year, prev.month)[1])
    ult = min(fin_mes, D)
    pan = panel_for(fin_mes if fin_mes <= D else D, tuple(SB), tuple(sel_p)) if mes < D.replace(day=1) else panel
    pan = pan[(pan["business_date"] >= prev) & (pan["business_date"] <= fin_mes) & pan["branch_id"].isin(tiendas)]
    _todas = _daily_sessions(prev, fin_mes, list(PN), tiendas)
    con_ses = sorted(set(_todas["platform_id"])) if not _todas.empty else []
    con_ord = set(pan.loc[pan["orders"] > 0, "platform_id"])
    opciones = [p for p in (sel_p or list(PN)) if p in con_ord or p in con_ses] or list(sel_p or PN)
    plats = st.multiselect("Plataformas", opciones, default=opciones, format_func=PN.get, key="mvm_plats",
                           help="Órdenes: todas las plataformas elegidas. Sesiones y conversión: solo las que tienen "
                                "sesiones diarias cargadas.") or opciones
    sin_ses = [PN[p] for p in plats if p not in con_ses]
    if sin_ses:
        st.caption(f"⚠️ Sin sesiones diarias cargadas para: {', '.join(sin_ses)}. Sus órdenes están en las barras "
                   "naranjas, pero no entran en sesiones ni en conversión.")
    ses = _daily_sessions(prev, fin_mes, plats, tiendas)
    ordenes = pan[pan["platform_id"].isin(plats)].groupby("business_date")["orders"].sum()
    sd = ses.groupby("business_date")[["sessions", "orders_f"]].sum() if len(ses) else pd.DataFrame(
        columns=["sessions", "orders_f"])

    def serie(inicio, n):
        out = []
        for i in range(n):
            d = inicio + timedelta(days=i)
            s_ = sd["sessions"].get(d) if len(sd) else None
            of = sd["orders_f"].get(d) if len(sd) else None
            out.append({"dia": i + 1, "fecha": d, "orden": float(ordenes.get(d, 0) or 0),
                        "ses": float(s_) if s_ is not None and pd.notna(s_) else None,
                        "cvr": (float(of) / float(s_) * 100) if s_ and of is not None and pd.notna(of) else None})
        return pd.DataFrame(out)

    n_act = (ult - mes).days + 1
    act = serie(mes, n_act) if n_act > 0 else serie(mes, 0)
    ant = serie(prev, (fin_prev - prev).days + 1)
    # mismo número de días para comparar acumulados (mes en curso vs mismos días del mes anterior)
    ant_n = ant[ant["dia"] <= n_act]

    def tot(df):
        ok = df["ses"].notna() & df["cvr"].notna() & (df["ses"] > 0)
        s_ = df.loc[ok, "ses"].sum() if ok.any() else None
        fo = (df.loc[ok, "cvr"] / 100 * df.loc[ok, "ses"]).sum() if ok.any() else None
        return df["orden"].sum(), (df["ses"].sum(min_count=1) if df["ses"].notna().any() else None), \
            (fo / s_ if s_ else None)

    o1, s1, c1 = tot(act)
    o0, s0, c0 = tot(ant_n)
    k = st.columns(3)
    metric(k[0], "Órdenes", num(o1), pctf(kpis.pct(o1, o0)) if o0 else None)
    metric(k[1], "Sesiones", num(s1) if s1 else "–", pctf(kpis.pct(s1, s0)) if s1 and s0 else None)
    metric(k[2], "Conversión (CVR)", pctf(c1, False, 1) if c1 else "–", ppf(c1 - c0) if c1 and c0 else None)
    st.caption(f"{'Todas las tiendas' if tienda == '__todas__' else BN.get(tienda, tienda)} · del 1 al {ult.day} de "
               f"{MESES[mes.month - 1]} vs los mismos días de {MESES[prev.month - 1]}.")

    C_SES, C_SES0 = "#2a78d6", "#b7cff0"
    C_ORD, C_ORD0 = "#eb6834", "#f6c3ad"
    C_CVR = "#0b0b0b"
    m_act, m_ant = MESES[mes.month - 1].capitalize(), MESES[prev.month - 1].capitalize()
    dias = list(range(1, 32))
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_bar(x=ant["dia"], y=ant["ses"], name=f"Sesiones {m_ant}", marker=dict(color=C_SES0, cornerradius=2),
                offsetgroup="s", hovertemplate="Día %{x} · Sesiones " + m_ant + ": %{y:,.0f}<extra></extra>")
    fig.add_bar(x=act["dia"], y=act["ses"], name=f"Sesiones {m_act}", marker=dict(color=C_SES, cornerradius=2),
                offsetgroup="s2", hovertemplate="Día %{x} · Sesiones " + m_act + ": %{y:,.0f}<extra></extra>")
    fig.add_bar(x=ant["dia"], y=ant["orden"], name=f"Órdenes {m_ant}", marker=dict(color=C_ORD0, cornerradius=2),
                offsetgroup="o", hovertemplate="Día %{x} · Órdenes " + m_ant + ": %{y:,.0f}<extra></extra>")
    fig.add_bar(x=act["dia"], y=act["orden"], name=f"Órdenes {m_act}", marker=dict(color=C_ORD, cornerradius=2),
                offsetgroup="o2", hovertemplate="Día %{x} · Órdenes " + m_act + ": %{y:,.0f}<extra></extra>")
    fig.add_scatter(x=ant["dia"], y=ant["cvr"], name=f"CVR {m_ant}", mode="lines", connectgaps=False,
                    line=dict(color="#898781", width=2, dash="dot"), secondary_y=True,
                    hovertemplate="Día %{x} · CVR " + m_ant + ": %{y:.1f}%<extra></extra>")
    fig.add_scatter(x=act["dia"], y=act["cvr"], name=f"CVR {m_act}", mode="lines+markers", connectgaps=False,
                    line=dict(color=C_CVR, width=2.5), marker=dict(size=6), secondary_y=True,
                    hovertemplate="Día %{x} · CVR " + m_act + ": %{y:.1f}%<extra></extra>")
    fig.update_layout(barmode="group", bargap=0.18, bargroupgap=0.04, height=520,
                      margin=dict(l=8, r=8, t=40, b=8), hovermode="x unified",
                      legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
                      font=dict(family="system-ui, -apple-system, Segoe UI, sans-serif"))
    fig.update_xaxes(title_text="Día del mes", tickmode="array", tickvals=dias, showgrid=False, range=[0.4, 31.6])
    fig.update_yaxes(title_text="Sesiones y órdenes (cantidad)", tickformat=",.0f",
                     gridcolor="rgba(128,128,128,.18)", zeroline=False, secondary_y=False)
    cv = pd.concat([act["cvr"], ant["cvr"]]).dropna()
    fig.update_yaxes(title_text="Conversión (%)", ticksuffix="%", tickformat=".0f", showgrid=False, rangemode="tozero",
                     range=[0, max(cv.max() * 1.25, 1)] if len(cv) else None, secondary_y=True)
    st.plotly_chart(fig, use_container_width=True, theme="streamlit")

    falta_ses = act["ses"].isna().sum() + ant["ses"].isna().sum()
    if falta_ses:
        st.info(f"Hay {int(falta_ses)} días sin sesiones cargadas en estos dos meses (barras azules y línea de "
                "conversión vacías esos días). Las sesiones diarias se cargan descargando el embudo de cada tienda "
                "con rango de un día.")
    with st.expander("Ver tabla por día"):
        t = pd.DataFrame({"Día": dias})
        for lab, df in ((m_act, act), (m_ant, ant)):
            df2 = df.set_index("dia")
            t[f"Órdenes {lab}"] = t["Día"].map(df2["orden"])
            t[f"Sesiones {lab}"] = t["Día"].map(df2["ses"])
            t[f"CVR % {lab}"] = t["Día"].map(df2["cvr"])
        st.dataframe(t, hide_index=True, use_container_width=True,
                     column_config={c: st.column_config.NumberColumn(format="%.1f%%") for c in t.columns if "CVR" in c})
    st.caption("Órdenes: reales (pedidos completados). Sesiones: Uber Eats y PedidosYa = vistas del menú; Rappi = "
               "estimadas desde su % de conversión. Conversión: definición de cada plataforma (pedidos según el embudo "
               "/ vistas del menú), por eso no siempre coincide con órdenes ÷ sesiones de las barras.")


pages = [
    st.Page(page_resumen, title="Resumen ejecutivo", icon="🏠", url_path="resumen", default=True),
    st.Page(page_ultimos_dias, title="Últimos días", icon="📊", url_path="ultimos-dias"),
    st.Page(page_mes_vs_anterior, title="Mes vs mes anterior", icon="📈", url_path="mes-vs-anterior"),
    st.Page(lambda: (page_sucursales(), store_platform_section(), _sucursales_extra()), title="Sucursales", icon="🏪", url_path="sucursales"),
    st.Page(page_operacion, title="Operación", icon="⏱️", url_path="operacion"),
    st.Page(page_organico_ads, title="Orgánico vs Ads", icon="🎯", url_path="organico-ads"),
    st.Page(page_plataformas, title="Plataformas", icon="📱", url_path="plataformas"),
    st.Page(lambda: (page_mix(), uber_product_section()), title="Mix de productos", icon="🍔", url_path="mix"),
    st.Page(lambda: (page_semanal(), hourly_section()), title="Análisis semanal", icon="📅", url_path="semanal"),
    st.Page(page_mensual, title="Análisis mensual", icon="🗓️", url_path="mensual"),
    st.Page(page_embudo, title="Embudo y conversión", icon="🔎", url_path="embudo"),
    st.Page(page_ads, title="Ads y promociones", icon="📣", url_path="ads"),
    st.Page(page_rentabilidad, title="Rentabilidad y calidad", icon="💰", url_path="rentabilidad"),
    st.Page(page_alertas, title="Alertas", icon="🚨", url_path="alertas"),
    st.Page(page_ia, title="Analista IA", icon="🧠", url_path="analista"),
    st.Page(page_cargar, title="Cargar reportes", icon="📤", url_path="cargar"),
]
st.navigation(pages).run()
