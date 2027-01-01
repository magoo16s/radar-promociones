"""Tests unitarios para la lógica de validación y reporte de scripts/auditoria_diaria.py."""

import json
import re
from unittest.mock import MagicMock

import pytest

from scripts import auditoria_diaria as aud


def _promo(
    pid: int,
    entidad: str = "Banco Galicia",
    tipo_entidad: str = "Banco",
    comercio: str = "Coto",
    porcentaje: float = 25,
    tope_reintegro: int = 15000,
    cuotas_sin_interes: int = 0,
    dias_semana: str = "Viernes",
    vigencia_detalle: str = "25% de descuento los viernes",
    fecha_fin: str = "2027-01-31",
    estado_auditoria: str = "Verificada",
    en_revision: int = 0,
    activa: int = 1,
    clave_externa: str = "",
    canal_valido: str = "",
) -> dict:
    return {
        "id": pid,
        "entidad": entidad,
        "tipo_entidad": tipo_entidad,
        "segmento": "Cartera General",
        "rubro": "Supermercados",
        "comercio": comercio,
        "canal_valido": canal_valido,
        "dias_semana": dias_semana,
        "porcentaje": porcentaje,
        "tope_reintegro": tope_reintegro,
        "frecuencia_tope": "Por mes",
        "cuotas_sin_interes": cuotas_sin_interes,
        "vigencia_detalle": vigencia_detalle,
        "fuente": "API Oficial",
        "fecha_fin": fecha_fin,
        "estado_auditoria": estado_auditoria,
        "en_revision": en_revision,
        "activa": activa,
        "clave_externa": clave_externa,
    }


def _dataset_mp_sano() -> list[dict]:
    """Conjunto realista de Mercado Pago incluyendo comercios con % y cuotas por separado."""
    return [
        _promo(
            1447,
            entidad="Mercado Pago",
            tipo_entidad="Billetera",
            comercio="Mercado Libre",
            porcentaje=0,
            tope_reintegro=0,
            cuotas_sin_interes=0,
            dias_semana="Todos los días",
            vigencia_detalle="$ 10.000 OFF",
            fecha_fin="2026-12-25",
        ),
        _promo(
            1448,
            entidad="Mercado Pago",
            tipo_entidad="Billetera",
            comercio="Burger King",
            porcentaje=40,
            tope_reintegro=0,
            dias_semana="Mar, Jue",
            vigencia_detalle="40% OFF",
            fecha_fin="2027-03-31",
        ),
        _promo(
            1451,
            entidad="Mercado Pago",
            tipo_entidad="Billetera",
            comercio="Mercado Libre",
            porcentaje=40,
            tope_reintegro=0,
            cuotas_sin_interes=18,
            dias_semana="Todos los días",
            vigencia_detalle="Hasta 40% OFF y 18 cuotas sin interés",
            fecha_fin="2026-12-26",
        ),
        _promo(
            1452,
            entidad="Mercado Pago",
            tipo_entidad="Billetera",
            comercio="Farmacity",
            porcentaje=0,
            tope_reintegro=0,
            cuotas_sin_interes=3,
            dias_semana="Todos los días",
            vigencia_detalle="3 cuotas sin interés",
            fecha_fin="2027-01-01",
        ),
        _promo(
            1463,
            entidad="Mercado Pago",
            tipo_entidad="Billetera",
            comercio="Plataforma 10",
            porcentaje=25,
            tope_reintegro=0,
            cuotas_sin_interes=0,
            dias_semana="Todos los días",
            vigencia_detalle="25% OFF",
            fecha_fin="2026-12-31",
        ),
        _promo(
            1464,
            entidad="Mercado Pago",
            tipo_entidad="Billetera",
            comercio="Plataforma 10",
            porcentaje=0,
            tope_reintegro=0,
            cuotas_sin_interes=3,
            dias_semana="Todos los días",
            vigencia_detalle="3 cuotas sin interés",
            fecha_fin="2026-12-26",
        ),
        _promo(
            1483,
            entidad="Mercado Pago",
            tipo_entidad="Billetera",
            comercio="Coto",
            porcentaje=20,
            tope_reintegro=0,
            dias_semana="Sábado, Domingo",
            vigencia_detalle="Hasta 2027-02-01 · Sin tope de descuento",
            fecha_fin="2027-02-01",
        ),
        _promo(
            1485,
            entidad="Mercado Pago",
            tipo_entidad="Billetera",
            comercio="Carrefour",
            porcentaje=15,
            tope_reintegro=0,
            dias_semana="Jueves",
            vigencia_detalle="Hasta 2027-02-01 · Sin tope de descuento",
            fecha_fin="2027-02-01",
        ),
    ]


class TestSoloLecturaSQLYHttp:
    def test_sql_turso_es_estrictamente_select(self):
        sql = aud.SQL_SELECT_ACTIVAS_TURSO.strip()
        assert sql.upper().startswith("SELECT")
        assert not re.search(
            r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|REPLACE|CREATE|PRAGMA)\b",
            sql,
            flags=re.IGNORECASE,
        )

    def test_consultar_promos_render_soporta_lista_y_dict(self, monkeypatch):
        resp_list = MagicMock()
        resp_list.json.return_value = [{"id": 1}, {"id": 2}]
        resp_list.raise_for_status.return_value = None
        monkeypatch.setattr(aud.requests, "get", lambda *a, **k: resp_list)
        assert len(aud.consultar_promos_render("https://fake.onrender.com")) == 2

        resp_dict = MagicMock()
        resp_dict.json.return_value = {"items": [{"id": 10}]}
        resp_dict.raise_for_status.return_value = None
        monkeypatch.setattr(aud.requests, "get", lambda *a, **k: resp_dict)
        assert aud.consultar_promos_render("https://fake.onrender.com") == [{"id": 10}]


class TestParidadTursoRender:
    def test_paridad_exacta_ok(self):
        turso = [_promo(1), _promo(2)]
        render = [{"id": 1}, {"id": 2}]
        res = aud.verificar_paridad_turso_render(turso, render)
        assert res["ok"] is True
        assert res["total_activas_turso"] == 2
        assert res["total_visibles_turso"] == 2
        assert res["total_render"] == 2
        assert res["diff_activas"] == 0
        assert res["faltan_en_render"] == []
        assert res["sobran_en_render"] == []

    def test_detecta_desfase_duplicados_y_en_revision(self):
        turso = [
            _promo(1),
            _promo(2),
            _promo(3, en_revision=1),
        ]
        # Render omite id=2, trae id=99 sobrante y duplica id=1
        render = [{"id": 1}, {"id": 1}, {"id": 99}]
        res = aud.verificar_paridad_turso_render(turso, render)
        assert res["ok"] is False
        assert res["total_activas_turso"] == 3
        assert res["total_visibles_turso"] == 2
        assert res["en_revision_turso"] == 1
        assert res["duplicados_render"] == 1
        assert res["faltan_en_render"] == [2]
        assert res["sobran_en_render"] == [99]

    def test_paridad_ok_si_visibles_coinciden_con_render_pese_a_en_revision_y_vencida(self):
        turso = [
            _promo(1),
            _promo(2),
            _promo(202, entidad="Banco Macro", comercio="YPF", en_revision=1, estado_auditoria="En revisión"),
            _promo(2254, entidad="Naranja X", comercio="Dexter", en_revision=0, estado_auditoria="Vencida"),
        ]
        render = [{"id": 1}, {"id": 2}]
        res = aud.verificar_paridad_turso_render(turso, render)
        assert res["ok"] is True
        assert res["total_activas_turso"] == 4
        assert res["total_visibles_turso"] == 2
        assert res["total_render"] == 2
        assert res["diff_visibles"] == 0
        assert res["diff_activas"] == -2
        assert res["en_revision_turso"] == 1
        assert res["vencidas_estado_turso"] == 1

        diag = aud.ejecutar_auditoria(
            promos_turso_activas=turso + _dataset_mp_sano(),
            promos_render=render + _dataset_mp_sano(),
            hoy_iso="2026-12-30",
            mp_min_promos=8,
        )
        assert diag["paridad"]["ok"] is True
        txt = aud.formatear_reporte_telegram(diag)
        assert "✅ Turso vs Render: 12 activas (visibles 10) vs 10 Render (Δ +0) [en_rev=1, venc_estado=1]" in txt


class TestVencidasActivas:
    def test_detecta_solo_fecha_fin_anterior_a_hoy_con_activa_1(self):
        filas = [
            _promo(10, comercio="Vencida ayer", fecha_fin="2026-12-22", activa=1),
            _promo(11, comercio="Vence hoy", fecha_fin="2026-12-23", activa=1),
            _promo(12, comercio="Vigente futura", fecha_fin="2027-01-15", activa=1),
            _promo(13, comercio="Sin fecha", fecha_fin="", activa=1),
            _promo(14, comercio="Fecha invalida", fecha_fin="2026-02-30", activa=1),
            _promo(15, comercio="Vencida inactiva", fecha_fin="2026-11-01", activa=0),
        ]
        hallazgos = aud.detectar_vencidas_activas(filas, hoy_iso="2026-12-23")
        assert [h["id"] for h in hallazgos] == [10]
        assert hallazgos[0]["fecha_fin"] == "2026-12-22"

    def test_hoy_iso_invalido_lanza_error(self):
        with pytest.raises(ValueError):
            aud.detectar_vencidas_activas([], hoy_iso="23/12/2026")


class TestConteoEntidadYTipo:
    def test_cuenta_por_tipo_y_entidad_infiriendo_tipo_faltante(self):
        filas = [
            _promo(1, entidad="Banco Galicia", tipo_entidad="Banco"),
            _promo(2, entidad="Banco Galicia", tipo_entidad="Banco"),
            _promo(3, entidad="MODO", tipo_entidad=""),
            _promo(4, entidad="Mercado Pago", tipo_entidad="Billetera"),
        ]
        res = aud.contar_por_entidad_y_tipo(filas)
        assert res["total"] == 4
        assert res["por_tipo"]["Banco"] == 2
        assert res["por_tipo"]["Billetera"] == 2
        assert res["entidades_unicas_por_tipo"] == {"Banco": 1, "Billetera": 2}
        assert res["detalle"][0] == {
            "tipo_entidad": "Banco",
            "entidad": "Banco Galicia",
            "total": 2,
        }


class TestMercadoPago:
    def test_mp_sano_no_marca_falsos_duplicados_en_comercio_con_pct_y_cuotas(self):
        filas = _dataset_mp_sano()
        res = aud.verificar_mercado_pago(
            filas,
            min_esperadas=8,
            comercios_esperados=(
                "Coto",
                "Carrefour",
                "Mercado Libre",
                "Burger King",
                "Farmacity",
            ),
        )
        assert res["ok"] is True
        assert res["total"] == 8
        assert res["bajo_minimo"] is False
        assert res["faltantes_esperados"] == []
        assert res["duplicados"] == []

    def test_mp_detecta_bajo_minimo_faltantes_y_duplicados_reales(self):
        filas = _dataset_mp_sano()
        # Sacamos Burger King y agregamos duplicados reales (por firma y por clave_externa)
        filas = [f for f in filas if f["comercio"] != "Burger King"]
        filas.append(
            _promo(
                2001,
                entidad="Mercado Pago",
                tipo_entidad="Billetera",
                comercio="Carrefour",
                porcentaje=15,
                tope_reintegro=0,
                dias_semana="Jueves",
                vigencia_detalle="Jueves en supermercados",
            )
        )
        filas[0]["clave_externa"] = "mp_ml_10000"
        filas.append(
            _promo(
                2002,
                entidad="Mercado Pago",
                tipo_entidad="Billetera",
                comercio="Mercado Libre",
                porcentaje=0,
                tope_reintegro=0,
                cuotas_sin_interes=0,
                dias_semana="Todos los días",
                vigencia_detalle="Otra descripción",
                clave_externa="mp_ml_10000",
            )
        )
        res = aud.verificar_mercado_pago(
            filas,
            min_esperadas=15,
            comercios_esperados=("Carrefour", "Burger King"),
        )
        assert res["ok"] is False
        assert res["bajo_minimo"] is True
        assert res["faltantes_esperados"] == ["Burger King"]
        assert len(res["duplicados"]) == 2
        criterios = {d["criterio"] for d in res["duplicados"]}
        assert criterios == {"clave_externa", "comercio_beneficio"}

    def test_mp_distingue_online_vs_presencial_por_canal_valido(self):
        assert "canal_valido" in aud.SQL_SELECT_ACTIVAS_TURSO
        filas = _dataset_mp_sano() + [
            _promo(
                1965,
                entidad="Mercado Pago",
                tipo_entidad="Billetera",
                comercio="Farmalife",
                porcentaje=20,
                tope_reintegro=0,
                dias_semana="Todos los días",
                vigencia_detalle="Hasta 2027-01-01",
                canal_valido="Solo online",
                clave_externa="mp_hub:181eb74a",
            ),
            _promo(
                2016,
                entidad="Mercado Pago",
                tipo_entidad="Billetera",
                comercio="Farmalife",
                porcentaje=20,
                tope_reintegro=0,
                dias_semana="Todos los días",
                vigencia_detalle="Hasta 2027-01-01",
                canal_valido="Solo presencial en local",
                clave_externa="mp_hub:23d858de",
            ),
            _promo(
                1966,
                entidad="Mercado Pago",
                tipo_entidad="Billetera",
                comercio="Buses Lep",
                porcentaje=15,
                tope_reintegro=0,
                dias_semana="Miércoles",
                vigencia_detalle="Hasta 2027-01-01",
                canal_valido="Solo presencial en local",
                clave_externa="mp_hub:81fa9f1e",
            ),
            _promo(
                2170,
                entidad="Mercado Pago",
                tipo_entidad="Billetera",
                comercio="Buses Lep",
                porcentaje=15,
                tope_reintegro=0,
                dias_semana="Miércoles",
                vigencia_detalle="Hasta 2026-12-31",
                canal_valido="Solo online",
                clave_externa="mp_hub:ab67f995",
            ),
            _promo(
                1989,
                entidad="Mercado Pago",
                tipo_entidad="Billetera",
                comercio="The Food Market",
                porcentaje=25,
                tope_reintegro=0,
                dias_semana="Lunes, Domingo",
                vigencia_detalle="Hasta 2027-01-01",
                canal_valido="Solo online",
                clave_externa="mp_hub:50f2d464",
            ),
            _promo(
                1990,
                entidad="Mercado Pago",
                tipo_entidad="Billetera",
                comercio="The Food Market",
                porcentaje=25,
                tope_reintegro=0,
                dias_semana="Lunes, Domingo",
                vigencia_detalle="Hasta 2027-01-01",
                canal_valido="Solo presencial en local",
                clave_externa="mp_hub:68ee61a2",
            ),
        ]
        res = aud.verificar_mercado_pago(filas, min_esperadas=14)
        assert res["ok"] is True
        assert res["duplicados"] == []

        # Si hay dos filas en el mismo canal, sí debe marcarse como duplicado real
        filas.append(
            _promo(
                9999,
                entidad="Mercado Pago",
                tipo_entidad="Billetera",
                comercio="Farmalife",
                porcentaje=20,
                tope_reintegro=0,
                dias_semana="Todos los días",
                vigencia_detalle="Hasta 2027-01-01",
                canal_valido="Solo online",
                clave_externa="mp_hub:otro",
            )
        )
        res_dupe = aud.verificar_mercado_pago(filas, min_esperadas=14)
        assert res_dupe["ok"] is False
        assert len(res_dupe["duplicados"]) == 1
        assert res_dupe["duplicados"][0]["ids"] == [1965, 9999]

    def test_sync_mp_hub_turso_canal_y_update_sin_pisar_overrides(self, monkeypatch, tmp_path):
        import sqlite3
        from scripts import sync_mp_hub_turso as sync_mp

        candidatas = [
            {
                "comercio": "Farmalife",
                "categoria": "Salud",
                "descuento_pct": 20,
                "canal": "online",
                "dias": "Todos los días",
                "fecha_fin": "2027-01-01",
                "mp_id": "new-online-uuid",
            },
            {
                "comercio": "ChangoMás",
                "categoria": "Súper",
                "descuento_pct": 15,
                "canal": "in-store",
                "dias": "Jue",
                "fecha_fin": "2027-02-01",
                "mp_id": "chango-uuid",
            },
        ]
        cand_file = tmp_path / "mp_hub_candidatas.json"
        cand_file.write_text(json.dumps(candidatas), encoding="utf-8")
        monkeypatch.setattr(sync_mp, "CANDIDATAS_PATH", cand_file)

        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            CREATE TABLE promociones (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entidad TEXT, tipo_entidad TEXT, segmento TEXT, rubro TEXT, comercio TEXT,
                dias_semana TEXT, porcentaje INTEGER, tope_reintegro INTEGER, frecuencia_tope TEXT,
                medio_pago TEXT, cuotas_sin_interes INTEGER, vigencia_detalle TEXT,
                fuente TEXT, activa INTEGER, ultima_actualizacion TEXT, zona_geografica TEXT,
                canal_valido TEXT, rail_pago TEXT, url_fuente TEXT, fecha_fin TEXT,
                en_revision INTEGER, clave_externa TEXT
            )
            """
        )
        # Existente presencial sin clave_externa: NO debe machear con candidata online
        conn.execute(
            """
            INSERT INTO promociones (
                id, entidad, tipo_entidad, rubro, comercio, dias_semana, porcentaje,
                tope_reintegro, frecuencia_tope, vigencia_detalle, fuente, activa,
                canal_valido, fecha_fin, en_revision, clave_externa
            ) VALUES (
                2016, 'Mercado Pago', 'Billetera', 'Salud', 'Farmalife', 'Todos los días', 20,
                0, 'Consultar en app', 'Hasta 2027-01-01', 'mp_infinity_slots', 1,
                'Solo presencial en local', '2027-01-01', 0, ''
            )
            """
        )
        # Existente legacy Fintech con overrides manuales (tope, frecuencia, dias, vigencia)
        conn.execute(
            """
            INSERT INTO promociones (
                id, entidad, tipo_entidad, rubro, comercio, dias_semana, porcentaje,
                tope_reintegro, frecuencia_tope, vigencia_detalle, fuente, activa,
                canal_valido, fecha_fin, en_revision, clave_externa
            ) VALUES (
                739, 'Mercado Pago', 'Fintech', 'Supermercados', 'ChangoMás', 'Martes', 15,
                6000, 'Por semana', 'Martes pagando con Mercado Pago · Hasta 2027-01-01',
                'Base Inicial', 1, 'Solo presencial en local', '2027-01-01', 0, 'mp_hub:chango-uuid'
            )
            """
        )
        conn.commit()

        def fake_turso_exec(statements):
            results = []
            for st in statements:
                args = [
                    None if a.get("type") == "null" else (int(a["value"]) if a.get("type") == "integer" else a.get("value"))
                    for a in st.get("args", [])
                ]
                cur = conn.execute(st["sql"], args)
                cols = [d[0] for d in cur.description] if cur.description else []
                rows = [dict(r) for r in cur.fetchall()] if cur.description else []
                results.append({"cols": cols, "rows": rows})
            conn.commit()
            return results

        monkeypatch.setattr(sync_mp, "_turso_exec", fake_turso_exec)
        monkeypatch.setattr("sys.argv", ["sync_mp_hub_turso.py", "--apply"])
        sync_mp.main()

        rows = {
            r["id"]: dict(r)
            for r in conn.execute("SELECT * FROM promociones ORDER BY id").fetchall()
        }
        # Farmalife online se inserta aparte sin pisar el presencial id=2016
        farmalife_rows = [r for r in rows.values() if r["comercio"] == "Farmalife"]
        assert len(farmalife_rows) == 2
        assert {r["canal_valido"] for r in farmalife_rows} == {
            "Solo online",
            "Solo presencial en local",
        }
        # id=739 normalizó tipo_entidad='Billetera' y preservó overrides manuales
        r739 = rows[739]
        assert r739["tipo_entidad"] == "Billetera"
        assert r739["dias_semana"] == "Martes"
        assert r739["tope_reintegro"] == 6000
        assert r739["frecuencia_tope"] == "Por semana"
        assert r739["vigencia_detalle"] == "Martes pagando con Mercado Pago · Hasta 2027-02-01"
        assert r739["en_revision"] == 0
        assert r739["fecha_fin"] == "2027-02-01"
        conn.close()


class TestTopesSospechososYDiscrepanciasPct:
    def test_detecta_topes_anomalos_sin_tope_contradictorio_y_desfase_vigencia(self):
        filas = [
            _promo(1291, entidad="Banco Comafi", comercio="El Tunel", porcentaje=25, tope_reintegro=2026, vigencia_detalle="25% de reintegro"),
            _promo(1471, entidad="Ualá", tipo_entidad="Billetera", comercio="Rappi Pro", porcentaje=90, tope_reintegro=3, vigencia_detalle="90% de descuento — Vigente"),
            _promo(
                1400,
                entidad="Banco Ciudad",
                comercio="Navidad en Shoppings",
                porcentaje=30,
                tope_reintegro=10000,
                vigencia_detalle="¡Navidad en shoppings! -30% de descuento. Tope: $30.000 por cliente.",
            ),
            _promo(1500, entidad="Banco Macro", comercio="Yenny", porcentaje=10, tope_reintegro=5000, vigencia_detalle="10% reintegro · Sin tope"),
            _promo(1501, entidad="Personal Pay", tipo_entidad="Billetera", comercio="Recargas Personal", porcentaje=20, tope_reintegro=2000, vigencia_detalle="Compra Online Exclusivo"),
            _promo(1502, entidad="Banco Ciudad", comercio="Combustible", porcentaje=20, tope_reintegro=15000, vigencia_detalle="20% en combustible. Tope: $15.000 por mes."),
        ]
        hallazgos = aud.detectar_topes_sospechosos(filas)
        por_id = {h["id"]: h["motivo"] for h in hallazgos}
        assert set(por_id.keys()) == {1291, 1471, 1400, 1500}
        assert por_id[1291] == "tope_parece_anio:2026"
        assert por_id[1471] == "tope_muy_bajo:3"
        assert por_id[1400] == "tope_difiere_de_vigencia:10000_vs_30000"
        assert por_id[1500] == "tope_positivo_con_texto_sin_tope"

    def test_detecta_tope_excesivo_sin_respaldo_api_y_permite_playdigital(self):
        p_pp = _promo(
            1326,
            entidad="Personal Pay",
            tipo_entidad="Billetera",
            comercio="Go Bar",
            porcentaje=15,
            tope_reintegro=300000,
            vigencia_detalle="Compra Online Exclusivo",
        )
        p_pp["fuente"] = "Portal Personal Pay"

        p_macro = _promo(
            3490,
            entidad="Banco Macro",
            comercio="Almundo",
            porcentaje=30,
            tope_reintegro=450000,
            vigencia_detalle="30% de reintegro Nivel 4",
        )
        p_macro["fuente"] = "API PlayDigital"

        hallazgos = aud.detectar_topes_sospechosos([p_pp, p_macro])
        por_id = {h["id"]: h["motivo"] for h in hallazgos}
        assert por_id == {1326: "tope_excesivo_sin_respaldo_api:300000"}

    def test_excepcion_acotada_api_galicia_hasta_500k_con_evidencia(self):
        assert "url_fuente" in aud.SQL_SELECT_ACTIVAS_TURSO
        assert "exclusiones_criticas" in aud.SQL_SELECT_ACTIVAS_TURSO

        # 1) Galicia verificada 250.000 y 500.000 con url /detalle/ y monto en exclusiones -> NO alerta
        gal_250 = _promo(2411, entidad="Banco Galicia", comercio="Mistura", tope_reintegro=250000)
        gal_250["fuente"] = "API Galicia"
        gal_250["url_fuente"] = "https://beneficios.galicia.ar/detalle/193007"
        gal_250["exclusiones_criticas"] = "Tope de reintegro: $250.000 por cliente por mes."

        gal_500 = _promo(294, entidad="Banco Galicia", comercio="Mistura", tope_reintegro=500000)
        gal_500["fuente"] = "API Galicia"
        gal_500["url_fuente"] = "https://beneficios.galicia.ar/detalle/193018"
        gal_500["exclusiones_criticas"] = "Tope de reintegro: $500.000 por cliente por mes."

        # 2) Galicia > 500.000 -> SÍ alerta
        gal_600 = _promo(9901, entidad="Banco Galicia", comercio="Lujo", tope_reintegro=600000)
        gal_600["fuente"] = "API Galicia"
        gal_600["url_fuente"] = "https://beneficios.galicia.ar/detalle/999999"
        gal_600["exclusiones_criticas"] = "Tope de reintegro: $600.000 por cliente por mes."

        # 3) Galicia <= 500.000 pero SIN mención del monto en exclusiones_criticas -> SÍ alerta
        gal_sin_txt = _promo(9902, entidad="Banco Galicia", comercio="SinTexto", tope_reintegro=250000)
        gal_sin_txt["fuente"] = "API Galicia"
        gal_sin_txt["url_fuente"] = "https://beneficios.galicia.ar/detalle/193008"
        gal_sin_txt["exclusiones_criticas"] = "Verificar topes en el portal oficial"

        # 4) Otra entidad/fuente con 250.000 -> SÍ alerta
        otra_250 = _promo(9903, entidad="Personal Pay", tipo_entidad="Billetera", comercio="Tienda", tope_reintegro=250000)
        otra_250["fuente"] = "Portal Personal Pay"
        otra_250["url_fuente"] = "https://www.personal.com.ar/pay/beneficios"
        otra_250["exclusiones_criticas"] = "Tope de reintegro: $250.000"

        hallazgos = aud.detectar_topes_sospechosos([gal_250, gal_500, gal_600, gal_sin_txt, otra_250])
        por_id = {h["id"]: h["motivo"] for h in hallazgos}
        assert set(por_id.keys()) == {9901, 9902, 9903}
        assert all(m.startswith("tope_excesivo_sin_respaldo_api:") for m in por_id.values())

    def test_detecta_discrepancias_porcentaje_e_ignora_2x1_y_cuotas(self):
        filas = [
            _promo(581, entidad="Banco Supervielle", comercio="Supermercados Día", porcentaje=30, vigencia_detalle="20% de ahorro los viernes y sábados en Dia"),
            _promo(332, entidad="Banco Macro", comercio="Farmacias del Puente", porcentaje=25, vigencia_detalle="15% de reintegro"),
            _promo(592, entidad="Banco Supervielle", comercio="Mercado Municipal", porcentaje=20, vigencia_detalle="20% de ahorro los martes en Mercado Municipal"),
            _promo(700, entidad="Banco Ciudad", comercio="Cinemark", porcentaje=50, vigencia_detalle="2x1 en entradas y 10% en combos"),
            _promo(701, entidad="Banco Ciudad", comercio="Tienda Ciudad", porcentaje=0, cuotas_sin_interes=18, vigencia_detalle="Hasta 18 cuotas sin interés (TNA 0%)"),
            _promo(1379, entidad="Banco Patagonia", comercio="Carrefour", porcentaje=20, vigencia_detalle="CLASICA 20 % PLUS 25 % SINGULAR 35 %"),
        ]
        hallazgos = aud.detectar_discrepancias_porcentaje(filas)
        por_id = {h["id"]: h["motivo"] for h in hallazgos}
        assert set(por_id.keys()) == {332, 581}
        assert por_id[581] == "pct_no_coincide_vigencia:30_vs_20"
        assert por_id[332] == "pct_no_coincide_vigencia:25_vs_15"


class TestOrquestadorReporteTelegramYCli:
    def test_reporte_telegram_ok_y_con_alertas_corto_y_legible(self):
        base = _dataset_mp_sano() + [
            _promo(100, entidad="Banco Galicia", comercio="Coto", porcentaje=25, tope_reintegro=15000, vigencia_detalle="25% en Coto"),
        ]
        res_ok = aud.ejecutar_auditoria(
            promos_turso_activas=base,
            promos_render=base,
            hoy_iso="2026-12-23",
            mp_min_promos=8,
        )
        assert res_ok["ok"] is True
        txt_ok = aud.formatear_reporte_telegram(res_ok)
        assert txt_ok.startswith("✅ Auditoría diaria Radar Promos (2026-12-23) · OK")
        assert "Turso vs Render: 9 activas (visibles 9) vs 9 Render (Δ +0)" in txt_ok
        assert "Vencidas con activa=1: 0" in txt_ok
        assert "Mercado Pago: 8 activas" in txt_ok
        assert "Topes sospechosos: 0" in txt_ok
        assert "Discrepancias % vs vigencia: 0" in txt_ok
        assert len(txt_ok) < 2000

        # Escenario con múltiples alertas y truncado de muestras
        turso_alerta = base + [
            _promo(901, entidad="Banco Comafi", comercio="El Tunel", porcentaje=25, tope_reintegro=2027, vigencia_detalle="25% de reintegro", fecha_fin="2026-12-20"),
            _promo(902, entidad="Banco Supervielle", comercio="Supermercados Día", porcentaje=30, tope_reintegro=20000, vigencia_detalle="20% de ahorro los viernes y sábados en Dia", fecha_fin="2026-12-21"),
            _promo(903, entidad="Banco Macro", comercio="Coto", porcentaje=20, tope_reintegro=2026, vigencia_detalle="20% de ahorro", fecha_fin="2026-12-19"),
        ]
        res_alerta = aud.ejecutar_auditoria(
            promos_turso_activas=turso_alerta,
            promos_render=base,  # faltan 901, 902, 903 en Render
            hoy_iso="2026-12-23",
            mp_min_promos=10,
        )
        assert res_alerta["ok"] is False
        txt_alerta = aud.formatear_reporte_telegram(res_alerta, max_muestra=2)
        assert txt_alerta.startswith("⚠️ Auditoría diaria Radar Promos (2026-12-23) · 5 alerta(s)")
        assert "+1 más" in txt_alerta
        assert "tope_parece_anio:2027" in txt_alerta
        assert "pct_no_coincide_vigencia:30_vs_20" in txt_alerta
        assert len(txt_alerta) < 4096

    def test_cli_main_solo_lectura_exit_codes_y_json(self, monkeypatch, capsys):
        base = _dataset_mp_sano()
        monkeypatch.setenv("TURSO_DATABASE_URL", "libsql://fake.turso.io")
        monkeypatch.setenv("TURSO_AUTH_TOKEN", "fake-token")
        monkeypatch.setattr(aud, "consultar_health_render", lambda base_url: {"ok": True, "status_code": 200, "status": "ok"})
        monkeypatch.setattr(aud, "consultar_activas_turso", lambda url, tok: base)
        monkeypatch.setattr(aud, "consultar_promos_render", lambda base_url: base)

        rc_ok = aud.main(["--hoy", "2026-12-23", "--mp-min-promos", "8", "--parity-retry-delay", "0"])
        assert rc_ok == 0
        out_ok = capsys.readouterr().out
        assert "✅ Auditoría diaria Radar Promos (2026-12-23) · OK" in out_ok

        rc_json = aud.main(["--hoy", "2026-12-23", "--mp-min-promos", "20", "--parity-retry-delay", "0", "--json"])
        assert rc_json == 1
        payload = json.loads(capsys.readouterr().out)
        assert payload["ok"] is False
        assert payload["mercado_pago"]["bajo_minimo"] is True


class TestOperacionAutonomaRojasVsSemanales:
    def _dataset_tiers_frescos(self, fecha_ua: str = "01/01/2027 05:00") -> list[dict]:
        """Construye al menos 1 promo fresca por cada entidad Tier 1 y Tier 2 (plus MP válido)."""
        filas = []
        pid = 1000
        # 5 comercios esperados de Mercado Pago (Tier 1)
        for com in aud.MP_COMERCIOS_ESPERADOS_DEFAULT:
            pid += 1
            p = _promo(pid, entidad="Mercado Pago", tipo_entidad="Billetera", comercio=com, fecha_fin="2027-03-31")
            p["ultima_actualizacion"] = fecha_ua
            filas.append(p)
        for ent in aud.TIER_1_ENTIDADES:
            if ent == "Mercado Pago":
                continue
            pid += 1
            p = _promo(pid, entidad=ent, tipo_entidad="Billetera" if ent == "MODO" else "Banco", comercio=f"Local {ent}", fecha_fin="2027-03-31")
            p["ultima_actualizacion"] = fecha_ua
            filas.append(p)
        for ent in aud.TIER_2_ENTIDADES:
            pid += 1
            p = _promo(pid, entidad=ent, tipo_entidad="Banco" if "Banco" in ent or "Petersen" in ent else "Billetera", comercio=f"Local {ent}", fecha_fin="2027-03-31")
            p["ultima_actualizacion"] = fecha_ua
            filas.append(p)
        return filas

    def test_paquetes_en_cero_y_tier2_stale_o_en_cero_dan_warning_semanal_exit_0(self, monkeypatch, capsys):
        from datetime import datetime

        filas = self._dataset_tiers_frescos("01/01/2027 05:00")
        # Banco Patagonia (Tier 2) > 48h stale y Ualá (Tier 2) ausente (en 0)
        filas = [f for f in filas if f["entidad"] != "Ualá"]
        for f in filas:
            if f["entidad"] == "Banco Patagonia":
                f["ultima_actualizacion"] = "2026-12-28"
        # Además una fila vencida pero con en_revision = 1 -> warning semanal, NO roja
        p_rev = _promo(9999, entidad="Banco Macro", comercio="EnRev", fecha_fin="2026-12-20", en_revision=1)
        p_rev["ultima_actualizacion"] = "2026-12-20"
        filas_turso = filas + [p_rev]
        filas_render = list(filas)  # Render excluye en_revision=1

        cfg = {
            "segmentos_esperados": {
                "Banco Nación": ["Cartera General", "Black"],
                "Ualá": ["Cartera General"],
            },
            "anclas_criticas": [],
        }

        monkeypatch.setenv("TURSO_DATABASE_URL", "libsql://fake.turso.io")
        monkeypatch.setenv("TURSO_AUTH_TOKEN", "fake-token")
        monkeypatch.setattr(aud, "consultar_health_render", lambda base_url: {"ok": True, "status_code": 200, "status": "ok"})
        monkeypatch.setattr(aud, "consultar_activas_turso", lambda url, tok: filas_turso)
        monkeypatch.setattr(aud, "consultar_promos_render", lambda base_url: filas_render)
        monkeypatch.setattr(aud, "cargar_config_cobertura", lambda p=None: cfg)
        monkeypatch.setattr(aud, "cargar_snapshot_cobertura", lambda: None)

        res = aud.ejecutar_auditoria(
            promos_turso_activas=filas_turso,
            promos_render=filas_render,
            hoy_iso="2027-01-01",
            mp_min_promos=5,
            cobertura_config=cfg,
            render_health={"ok": True, "status_code": 200, "status": "ok"},
            ahora_art=datetime(2027, 1, 1, 11, 0, tzinfo=aud.TZ_ART),
            evaluar_staleness=True,
            modo="daily",
        )
        assert res["ok"] is True
        assert res["alertas_rojas"] == []
        assert any("Banco Nación: Black" in w for w in res["warnings_semanales"])
        assert any("Ualá" in w for w in res["warnings_semanales"])
        assert any("Banco Patagonia" in w for w in res["warnings_semanales"])
        assert any("en_revision=1" in w for w in res["warnings_semanales"])

        # CLI --mode daily -> exit=0
        rc = aud.main([
            "--mode", "daily",
            "--hoy", "2027-01-01",
            "--mp-min-promos", "5",
            "--forzar-staleness",
            "--cobertura-config", "dummy.json",
            "--parity-retry-delay", "0",
        ])
        assert rc == 0
        out = capsys.readouterr().out
        assert "✅ Auditoría diaria Radar Promos (2027-01-01) · OK" in out
        assert "Banco Nación: Black" in out

    def test_alertas_rojas_health_paridad_vencida_y_tier1_stale_dan_exit_1(self):
        from datetime import datetime

        base = self._dataset_tiers_frescos("01/01/2027 05:00")
        ahora = datetime(2027, 1, 1, 11, 0, tzinfo=aud.TZ_ART)

        # 1) /health caído -> roja
        r_health = aud.ejecutar_auditoria(
            promos_turso_activas=base,
            promos_render=base,
            hoy_iso="2027-01-01",
            mp_min_promos=5,
            render_health={"ok": False, "status_code": 503, "error": "HTTP 503"},
            ahora_art=ahora,
            evaluar_staleness=True,
        )
        assert r_health["ok"] is False
        assert any("render_health_caido" in a for a in r_health["alertas_rojas"])

        # 2) Paridad rota persistente -> roja
        r_par = aud.ejecutar_auditoria(
            promos_turso_activas=base,
            promos_render=base[:-1],
            hoy_iso="2027-01-01",
            mp_min_promos=5,
            ahora_art=ahora,
            evaluar_staleness=True,
        )
        assert r_par["ok"] is False
        assert any("paridad_turso_render" in a for a in r_par["alertas_rojas"])

        # 3) Vencida con en_revision=0 post-sanitizador -> roja
        con_venc = base + [_promo(8888, entidad="Banco Galicia", comercio="Vencida", fecha_fin="2026-12-31", en_revision=0)]
        con_venc[-1]["ultima_actualizacion"] = "01/01/2027 05:00"
        r_ven = aud.ejecutar_auditoria(
            promos_turso_activas=con_venc,
            promos_render=con_venc,
            hoy_iso="2027-01-01",
            mp_min_promos=5,
            ahora_art=ahora,
            evaluar_staleness=True,
        )
        assert r_ven["ok"] is False
        assert "vencidas_activas=1" in r_ven["alertas_rojas"]

        # 4) Tier 1 > 48h sin actualizar -> roja (incluso con formato DD/MM/YYYY y YYYY-MM-DD mezclados)
        con_stale = [dict(f) for f in base]
        for f in con_stale:
            if f["entidad"] == "Banco Galicia":
                f["ultima_actualizacion"] = "29/12/2026 04:00"
            elif f["entidad"] == "Banco Santander":
                # 01/01/2027 04:30 > 31/12/2026 14:44 cronológicamente (aunque '0' < '3' lexicográfico)
                f["ultima_actualizacion"] = "01/01/2027 04:30"
        # Agregamos una fila vieja de Santander con '31/12/2026 14:44' para verificar que toma el MAX cronológico
        extra_sant = _promo(8899, entidad="Banco Santander", comercio="Otra Sant", fecha_fin="2027-03-31")
        extra_sant["ultima_actualizacion"] = "28/12/2026 14:44"
        con_stale.append(extra_sant)

        r_stale = aud.ejecutar_auditoria(
            promos_turso_activas=con_stale,
            promos_render=con_stale,
            hoy_iso="2027-01-01",
            mp_min_promos=5,
            ahora_art=ahora,
            evaluar_staleness=True,
        )
        assert r_stale["ok"] is False
        assert any("staleness_tier1" in a and "Banco Galicia" in a for a in r_stale["alertas_rojas"])
        # Santander NO debe marcar stale porque tiene una fila fresca de 01/01/2027 04:30
        assert not any("Banco Santander" in a for a in r_stale["alertas_rojas"])

    def test_paridad_transitoria_recuperada_en_reintento_devuelve_exit_0(self, monkeypatch, capsys):
        base = _dataset_mp_sano()
        llamadas_render = {"n": 0}

        def fake_render(base_url):
            llamadas_render["n"] += 1
            # 1er intento: falta 1 promo (desfase transitorio); 2do intento: OK
            return base[:-1] if llamadas_render["n"] == 1 else base

        monkeypatch.setenv("TURSO_DATABASE_URL", "libsql://fake.turso.io")
        monkeypatch.setenv("TURSO_AUTH_TOKEN", "fake-token")
        monkeypatch.setattr(aud, "consultar_health_render", lambda base_url: {"ok": True, "status_code": 200, "status": "ok"})
        monkeypatch.setattr(aud, "consultar_activas_turso", lambda url, tok: base)
        monkeypatch.setattr(aud, "consultar_promos_render", fake_render)

        rc = aud.main(["--mode", "daily", "--hoy", "2026-12-23", "--mp-min-promos", "8", "--parity-retry-delay", "0"])
        assert rc == 0
        assert llamadas_render["n"] == 2
        out = capsys.readouterr().out
        assert "recuperada en reintento" in out

    def test_mode_weekly_y_auto_lunes_incluye_paquetes_tier2_y_busquedas(self, monkeypatch, capsys):
        # 2027-01-04 es lunes; 2027-01-05 es martes
        assert aud.resolver_modo_auditoria("auto", "2027-01-04") == "weekly"
        assert aud.resolver_modo_auditoria("auto", "2027-01-05") == "daily"

        filas = self._dataset_tiers_frescos("04/01/2027 05:00")
        for f in filas:
            if f["entidad"] == "Banco Patagonia":
                f["ultima_actualizacion"] = "2026-12-28"
        cfg = {
            "segmentos_esperados": {"Banco Nación": ["Cartera General", "Black"]},
            "anclas_criticas": [],
        }

        monkeypatch.setenv("TURSO_DATABASE_URL", "libsql://fake.turso.io")
        monkeypatch.setenv("TURSO_AUTH_TOKEN", "fake-token")
        monkeypatch.setattr(aud, "consultar_health_render", lambda base_url: {"ok": True, "status_code": 200, "status": "ok"})
        monkeypatch.setattr(aud, "consultar_activas_turso", lambda url, tok: filas)
        monkeypatch.setattr(aud, "consultar_promos_render", lambda base_url: filas)
        monkeypatch.setattr(aud, "cargar_config_cobertura", lambda p=None: cfg)
        monkeypatch.setattr(aud, "cargar_snapshot_cobertura", lambda: None)
        monkeypatch.setattr(
            aud,
            "consultar_top_busquedas_fallidas_turso",
            lambda **k: [{"query_norm": "promos en farmacia", "total": 4}],
        )

        rc = aud.main([
            "--mode", "auto",
            "--hoy", "2027-01-04",
            "--mp-min-promos", "5",
            "--forzar-staleness",
            "--cobertura-config", "dummy.json",
            "--parity-retry-delay", "0",
        ])
        assert rc == 0
        out = capsys.readouterr().out
        assert out.startswith("📊 Resumen semanal Radar Promos (2027-01-04) · OK")
        assert "Banco Nación: Black" in out
        assert "Banco Patagonia" in out
        assert "Tier 1:" in out and "Tier 2:" in out
        assert "🔎 Top búsquedas sin match exacto (7 días):" in out
        assert "promos en farmacia (4)" in out
