from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from cci import db, kpis
from cci.ingest import loader
from cci.ingest.normalize import business_date, to_number


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    db.init_db()


def test_business_day_cutoff():
    ts = pd.Series(pd.to_datetime(["2026-11-12 00:40", "2026-11-12 05:10", "2026-11-12 23:59"]))
    assert list(business_date(ts)) == [date(2026, 11, 11), date(2026, 11, 12), date(2026, 11, 12)]


def test_to_number_chilean_format():
    s = to_number(pd.Series(["$ 12.345", "1.234.567", "", "-500"]), decimal=",", thousands=".")
    assert s.iloc[0] == 12345 and s.iloc[1] == 1234567 and pd.isna(s.iloc[2]) and s.iloc[3] == -500


def test_orders_upsert_is_idempotent():
    df = pd.DataFrame({"order_id": ["A1", "A2", "A2"], "store": ["KLAREINA", "KLASCONDES", "KLASCONDES"],
                       "created_at": pd.to_datetime(["2026-11-10 13:00"] * 3), "status": ["completed"] * 3,
                       "gross_amount": [1000.0, 2000.0, 2500.0]})
    r1 = loader.load_orders(df, "rappi", "t1", "test")
    assert r1.inserted == 2 and r1.updated == 0  # duplicado dentro del archivo -> se queda la última versión
    r2 = loader.load_orders(df, "rappi", "t2", "test")
    assert r2.inserted == 0 and r2.updated == 2
    n = db.read_df("SELECT COUNT(*) n, SUM(gross_amount) s FROM orders WHERE source='test'")
    assert n.loc[0, "n"] == 2 and n.loc[0, "s"] == 3500


def test_unknown_store_is_rejected_and_reported():
    df = pd.DataFrame({"order_id": ["X"], "store": ["TIENDA-QUE-NO-EXISTE"],
                       "created_at": pd.to_datetime(["2026-11-10 13:00"]), "gross_amount": [1.0]})
    r = loader.load_orders(df, "ubereats", "t3", "test")
    assert r.rejected == 1 and any(i["check_name"] == "sucursal_desconocida" for i in r.issues)


def test_projection_uses_weekday_pattern():
    # Lunes a jueves pesan 1, viernes a domingo pesan 3 -> total semana = 13 unidades de peso
    w = {0: 1, 1: 1, 2: 1, 3: 1, 4: 3, 5: 3, 6: 3}
    start = date(2026, 11, 9)
    elapsed = [start + timedelta(days=i) for i in range(4)]
    period = [start + timedelta(days=i) for i in range(7)]
    proj, method = kpis.project(400.0, elapsed, period, w)
    assert method == "patrón día de semana" and proj == pytest.approx(1300.0)
    proj_lin, m2 = kpis.project(400.0, elapsed, period, None)
    assert m2 == "lineal" and proj_lin == pytest.approx(700.0)


def test_decomposition_adds_up():
    cur = {"sales_s": 900.0, "orders_s": 90.0, "sessions": 1000.0}
    base = {"sales_s": 1000.0, "orders_s": 100.0, "sessions": 1250.0}
    d = kpis.decompose(cur, base)
    assert d["sesiones"] + d["conversion"] + d["ticket"] == pytest.approx(d["delta"])
    assert d["sesiones"] < 0 and d["conversion"] > 0


def test_periods_homogeneous():
    P = kpis.Periods(date(2026, 11, 12))  # jueves
    assert P.wtd == (date(2026, 11, 9), date(2026, 11, 12))
    assert P.wtd_prev == (date(2026, 11, 2), date(2026, 11, 5))
    assert P.prev_mtd == (date(2026, 10, 1), date(2026, 10, 12))
    P31 = kpis.Periods(date(2026, 3, 31))
    assert P31.prev_mtd == (date(2026, 2, 1), date(2026, 2, 28))  # recorta al largo del mes anterior


def test_demo_end_to_end():
    from cci import alerts, demo, factpack, quality
    demo.load(date(2026, 11, 12), days=60)
    D = date(2026, 11, 12)
    quality.run_checks(D)
    al = alerts.generate(D)
    codes = {a["code"] for a in al}
    assert "open_time_bajo" in codes and "resarcimientos_alza" in codes
    fp = factpack.build(D)
    assert fp["es_demo"] is True and fp["PROYECCION_semana"][0]["sales_proj"] > 0
    demo.purge()
    assert db.read_df("SELECT COUNT(*) n FROM orders WHERE is_demo").loc[0, "n"] == 0


def test_template_csv_ingestion(tmp_path):
    from cci.ingest import files
    inbox, done = tmp_path / "inbox", tmp_path / "done"
    inbox.mkdir()
    (inbox / "plantilla_ordenes_test.csv").write_text(
        "plataforma,id_orden,tienda,fecha_hora,estado,venta_bruta,descuento_local,descuento_plataforma,"
        "comision,otros_cargos,liquidacion,motivo_cancelacion\n"
        "justo,T-1,KMMONTT,2026-11-11 20:15,completada,15990,0,0,800,0,15190,\n"
        "rappi,T-2,Kobo Sushi - Peñalolén,2026-11-12 01:30,cancelada,9990,0,0,,,,Sin repartidor\n", encoding="utf-8")
    out = files.ingest_inbox(inbox, done)
    assert out[0]["status"] == "ok", out
    o = db.read_df("SELECT platform_id, branch_id, business_date, status FROM orders WHERE order_id LIKE 'T-%' "
                   "ORDER BY order_id")
    assert list(o["branch_id"]) == ["KMMONTT", "KPENALOLEN"] and list(o["status"]) == ["completed", "cancelled"]
    assert str(o.loc[1, "business_date"])[:10] == "2026-11-11"  # 01:30 cuenta para el día anterior
    # reprocesar el mismo archivo no duplica
    (inbox / "plantilla_ordenes_test.csv").write_bytes((done / __import__("datetime").date.today().isoformat()
                                                        / "plantilla_ordenes_test.csv").read_bytes())
    assert files.ingest_inbox(inbox, done)[0]["status"].startswith("skipped")


def test_brands_are_separated():
    from cci import config, demo, factpack
    demo.load(date(2026, 11, 12), days=40)
    D = date(2026, 11, 12)
    rocoto = kpis.load_panel(D - timedelta(days=7), D, brand="rocoto")   # marca aún sin tiendas
    assert rocoto.empty
    kobo = kpis.load_panel(D - timedelta(days=7), D, brand="kobo")
    assert set(kobo["branch_id"]) == set(config.branches_of("kobo"))
    assert set(config.branches_of(["kobo", "rocoto"])) == set(config.branches_of("kobo"))
    fp = factpack.build(D, "kobo")
    assert fp["marca"] == "Kobo" and "Uber Eats" in fp["plataformas_de_la_marca"]
    demo.purge()


def test_rappi_spanish_datetime():
    from cci.ingest.rappi import parse_es_datetime
    assert parse_es_datetime("vie. 16 oct. 2026, 11:57:37 a. m.") == datetime(2026, 10, 16, 11, 57, 37)
    assert parse_es_datetime("mar. 01 sept. 2026, 12:17:34 p. m.") == datetime(2026, 9, 1, 12, 17, 34)
    assert parse_es_datetime("dom. 30 ago. 2026, 12:04:06 a. m.") == datetime(2026, 8, 30, 0, 4, 6)


def test_auto_register_new_brand_store(tmp_path, monkeypatch):
    from cci import config
    from cci.ingest.normalize import BranchResolver, match_brand
    monkeypatch.setattr(config, "AUTO_FILE", tmp_path / "branches_auto.yaml")
    config.reload()
    assert match_brand("Rocoto - Ñuñoa") == ("rocoto", "Ñuñoa")
    assert match_brand("Il Forno Pizzeria | Vitacura")[0] == "ilforno"
    assert match_brand("Restaurante Cualquiera") is None
    br = BranchResolver()
    b1 = br.resolve("ubereats", "uuid-roc-1", "Rocoto - Ñuñoa")
    b2 = BranchResolver().resolve("rappi", "900999", "Rocoto - Ñuñoa")
    assert b1 == b2 and b1.startswith("ROC-") and config.brand_of(b1) == "rocoto"
    assert BranchResolver().resolve("ubereats", "uuid-roc-1") == b1   # reconocida después por su ID
    assert BranchResolver().resolve("ubereats", "x", "Tienda sin marca") is None
    config.reload()


def test_zip_in_inbox_is_expanded(tmp_path):
    import zipfile
    from cci.ingest import files
    inbox, done = tmp_path / "inbox", tmp_path / "done"
    inbox.mkdir()
    with zipfile.ZipFile(inbox / "reportes.zip", "w") as zf:
        zf.writestr("carpeta/plantilla_ordenes_zip.csv",
                    "plataforma,id_orden,tienda,fecha_hora,estado,venta_bruta,descuento_local,descuento_plataforma,"
                    "comision,otros_cargos,liquidacion,motivo_cancelacion\n"
                    "justo,Z-1,KMMONTT,2026-11-11 20:15,completada,10000,0,0,0,0,10000,\n")
        zf.writestr("__MACOSX/._basura.csv", "x")
    out = files.ingest_inbox(inbox, done)
    assert [o["status"] for o in out] == ["ok"]
    assert not list(inbox.glob("*.zip"))


def test_funnel_store_text_for_whole_brand():
    from cci.ingest.loader import _brand_all
    assert _brand_all("Rocoto", "rappi") == "ALL_rocoto"
    assert _brand_all("TODAS Vamos Gohan", "ubereats") == "ALL_vamosgohan"
    assert _brand_all("Il Forno (todas)", "ubereats") == "ALL_ilforno"
    assert _brand_all("Kobo Sushi - La Reina", "ubereats") is None


def test_foreign_brand_stores_are_ignored_quietly():
    df = pd.DataFrame({"order_id": ["F1", "F2"], "store": ["uuid-ajena", "uuid-ajena-2"],
                       "store_name": ["Pizzeria Ajena - Centro", "Otra Marca SpA"],
                       "created_at": pd.to_datetime(["2026-11-10 13:00"] * 2), "gross_amount": [1.0, 2.0]})
    r = loader.load_orders(df, "ubereats", "t9", "test")
    assert r.rejected == 0 and r.status == "warning"
    assert any(i["check_name"] == "otras_marcas_ignoradas" for i in r.issues)
    assert not any(i["severity"] == "error" for i in r.issues)


def test_auto_stores_survive_losing_the_yaml_file():
    import os
    from cci import config
    from cci.ingest.normalize import BranchResolver
    b = BranchResolver().resolve("pedidosya", "999001", "Bariloche Restaurant - Mall Plaza Egaña")
    assert b and b.startswith("BAR-")
    os.remove(config.AUTO_FILE)          # en la nube el archivo se pierde al reiniciar
    config.reload()
    assert config.brand_of(b) == "bariloche"
    assert b in config.branches_of("bariloche")
    assert BranchResolver().resolve("pedidosya", "999001") == b
    assert BranchResolver().resolve("ubereats", "x-uuid", "Bariloche (Mall Plaza Egaña)") == b


def test_merge_duplicate_branch(tmp_path, monkeypatch):
    """Una tienda automática duplicada se une a la correcta: datos movidos, choques descartados, alias guardado."""
    from datetime import date
    from cci import config, db, maintenance
    db.init_db()
    db.upsert(db.branch, [{"branch_id": "KOB-ELGOLF", "name": "El Golf", "brand_id": "kobo", "active": True,
                           "location": "El Golf", "aliases": '["Kobo Sushi - El Golf"]'}])
    config.reload()
    from datetime import datetime
    base = {"platform_id": "ubereats", "business_date": date(2026, 12, 1), "created_at": datetime(2026, 12, 1, 13),
            "status": "completed", "gross_amount": 100.0,
            "is_demo": False, "source": "t", "run_id": "t"}
    db.upsert(db.orders, [{**base, "order_id": "dup1", "branch_id": "KOB-ELGOLF"}])
    db.upsert(db.store_day, [{"platform_id": "ubereats", "branch_id": b, "business_date": date(2026, 12, 1),
                              "open_minutes": m, "source": "t", "run_id": "t"} for b, m in
                             (("KOB-ELGOLF", 1.0), ("KTOBALABA", 2.0))])
    r = maintenance.merge_branch("KOB-ELGOLF", "KTOBALABA")
    assert r["movidas"]["orders"] == 1 and r["descartadas_por_duplicado"]["store_day"] == 1
    assert db.read_df("SELECT branch_id FROM orders WHERE order_id='dup1'")["branch_id"].iloc[0] == "KTOBALABA"
    assert "KOB-ELGOLF" not in {b["id"] for b in config.all_branches()}
    tob = next(b for b in config.all_branches() if b["id"] == "KTOBALABA")
    assert "Kobo Sushi - El Golf" in tob["aliases"]
    import pytest
    with pytest.raises(ValueError):
        maintenance.merge_branch("KTOBALABA", "KLAREINA")


def test_upsert_duplicate_keys_in_same_batch():
    """Claves repetidas dentro de una misma carga: queda la última (Postgres rechazaba toda la carga)."""
    from datetime import date
    from cci import db
    db.init_db()
    rows = [{"platform_id": "ubereats", "order_id": "x1", "branch_id": "KLAREINA", "business_date": date(2026, 12, 1),
             "accept_min": v, "source": "t", "run_id": "t"} for v in (1.0, 2.0)]
    db.upsert(db.order_ops, rows)
    assert db.read_df("SELECT accept_min FROM order_ops WHERE order_id='x1'")["accept_min"].tolist() == [2.0]
