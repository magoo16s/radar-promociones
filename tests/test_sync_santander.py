"""Tests unitarios 100% offline para scripts/sync_santander_turso.py."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import actualizar_promos_turso as apt  # noqa: E402
import api_promos as ap  # noqa: E402
from cobertura_niveles import cargar_config_cobertura, verificar_cobertura_y_niveles  # noqa: E402
from scripts import auditoria_diaria as aud  # noqa: E402
from scripts import sync_santander_turso as ss  # noqa: E402


def _crear_db_promociones() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE promociones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entidad TEXT,
            tipo_entidad TEXT,
            segmento TEXT,
            rubro TEXT,
            comercio TEXT,
            dias_semana TEXT,
            porcentaje REAL,
            tope_reintegro REAL,
            frecuencia_tope TEXT,
            medio_pago TEXT,
            cuotas_sin_interes INTEGER,
            vigencia_detalle TEXT,
            fuente TEXT,
            activa INTEGER,
            ultima_actualizacion TEXT,
            zona_geografica TEXT,
            canal_valido TEXT,
            rail_pago TEXT,
            url_fuente TEXT,
            fecha_fin TEXT,
            estado_auditoria TEXT,
            en_revision INTEGER DEFAULT 0,
            clave_externa TEXT
        )
        """
    )
    return conn


def _ejecutar_stmts_sqlite(conn: sqlite3.Connection, stmts: list[dict]) -> None:
    for st in stmts:
        args = [apt._turso_decode_value(a) for a in st.get("args", [])]
        conn.execute(st["sql"], args)
    conn.commit()


# ---------------------------------------------------------------------------
# Fixtures recortadas del JSON real de /bff-benefits/brands/{id}
# ---------------------------------------------------------------------------

PUB_CARREFOUR = {
    "id": 8475,
    "idPromotion": 14760,
    "startDatePublication": "2026-12-23T00:00:00",
    "endDatePublication": "2026-12-30T00:00:00",
    "monday": False,
    "tuesday": False,
    "wednesday": True,
    "thursday": False,
    "friday": False,
    "saturday": False,
    "sunday": False,
    "fullWeek": False,
    "customerDiscount": 10,
    "topAmount": 10000,
    "monthlyCut": True,
    "initialQuote": 0,
    "finalQuote": 0,
    "interestFreeFees": False,
    "additionalText": "<p>Pagando con QR a través de App Santander.</p>",
    "legal": "<p>Válida los miércoles en toda la República Argentina. Tope de reintegro $10.000 mensual.</p>",
    "paymentType": {"id": 3, "description": "QR + NFC - Modo", "code": "M"},
    "frecuency": {"id": 2, "description": "Mensual", "code": "M"},
    "tag": {"id": 5, "description": "Pagando con QR", "code": "PQR"},
    "categories": [
        {"id": 16, "description": "Supermercados", "code": "SUP"},
        {"id": 36, "description": "Modo", "code": "MOD"},
    ],
    "texts": {"title": "10% de ahorro", "description": "Tope de reintegro: $10.000 mensual"},
}

PUB_CUOTAS_SIN_INTERES = {
    "id": 8009,
    "idPromotion": 14100,
    "startDatePublication": "2026-12-01T00:00:00",
    "endDatePublication": "2027-02-28T00:00:00",
    "monday": True,
    "tuesday": False,
    "wednesday": False,
    "thursday": False,
    "friday": False,
    "saturday": False,
    "sunday": True,
    "fullWeek": False,
    "customerDiscount": 20,
    "topAmount": None,
    "initialQuote": 2,
    "finalQuote": 6,
    "interestFreeFees": True,
    "additionalText": "<p>Exclusivo Amex Santander.</p>",
    "legal": "<p>Válido en la República Argentina. Sin tope de reintegro.</p>",
    "paymentType": {"id": 1, "description": "No Aplica", "code": "N"},
    "frecuency": {"id": 1, "description": "No Aplica", "code": "N"},
    "tag": {"id": 8, "description": "Exclusivo Amex", "code": "EXA"},
    "categories": [
        {"id": 13, "description": "Indumentaria", "code": "IND"},
        {"id": 100, "description": "Exclusiva Amex", "code": "EXA"},
    ],
    "texts": {"title": "20% de ahorro + hasta 6 cuotas sin interés", "description": "Sin tope de reintegro"},
}

PUB_SOLO_CUOTAS_CON_INTERES = {
    "id": 9001,
    "endDatePublication": "2027-03-31T00:00:00",
    "fullWeek": True,
    "customerDiscount": 0,
    "topAmount": None,
    "initialQuote": 3,
    "finalQuote": 12,
    "interestFreeFees": False,
    "categories": [{"id": 12, "description": "Hogar", "code": "HOG"}],
    "texts": {"title": "12 cuotas fijas", "description": "Con interés"},
}

PUB_SELECT_MARDEL = {
    "id": 3948,
    "endDatePublication": "2027-03-31T00:00:00",
    "fullWeek": True,
    "customerDiscount": 25,
    "topAmount": None,
    "initialQuote": 0,
    "finalQuote": 0,
    "interestFreeFees": False,
    "additionalText": "<p>Válido en locales de Mar del Plata.</p>",
    "legal": "<p>Exclusivo clientes Santander Select en la ciudad de Mar del Plata. Sin tope de reintegro.</p>",
    "frecuency": {"id": 1, "description": "No Aplica", "code": "N"},
    "tag": {"id": 13, "description": "Select", "code": "EXS"},
    "categories": [
        {"id": 11, "description": "Gastronomía", "code": "GAS"},
        {"id": 65, "description": "Select", "code": "SEC"},
    ],
    "texts": {"title": "25% de ahorro", "description": "Sin tope de reintegro"},
}

PUB_SORPRESA_LIBRERIA = {
    "id": 8291,
    "endDatePublication": "2027-02-28T00:00:00",
    "monday": False,
    "tuesday": True,
    "wednesday": False,
    "thursday": False,
    "friday": False,
    "saturday": False,
    "sunday": False,
    "fullWeek": False,
    "customerDiscount": 25,
    "topAmount": 15000,
    "initialQuote": 0,
    "finalQuote": 0,
    "interestFreeFees": False,
    "legal": "<p>Para clientes suscriptos al programa Sorpresa Santander en la República Argentina.</p>",
    "frecuency": {"id": 2, "description": "Mensual", "code": "M"},
    "tag": {"id": 2, "description": "Sorpresa", "code": "SOR"},
    "categories": [
        {"id": 15, "description": "Librerías", "code": "LIB"},
        {"id": 61, "description": "Sorpresa", "code": "SOR"},
    ],
    "texts": {"title": "25% de ahorro", "description": "Tope de reintegro: $15.000 mensual"},
}

PUB_URUGUAY_VUR = {
    "id": 9991,
    "endDatePublication": "2027-02-28T00:00:00",
    "fullWeek": True,
    "customerDiscount": 25,
    "topAmount": 3750,
    "initialQuote": 0,
    "finalQuote": 0,
    "interestFreeFees": False,
    "legal": "<p>Válido en Uruguay. Tope $3.750 pesos uruguayos por compra.</p>",
    "categories": [
        {"id": 11, "description": "Gastronomía", "code": "GAS"},
        {"id": 99, "description": "Verano - Uruguay", "code": "VUR"},
    ],
    "texts": {"title": "25% de ahorro", "description": "Tope de reintegro: $3.750 por compra"},
}

PUB_VENCIDA = {
    "id": 9992,
    "endDatePublication": "2026-12-20T00:00:00",
    "fullWeek": True,
    "customerDiscount": 20,
    "topAmount": 10000,
    "initialQuote": 0,
    "finalQuote": 0,
    "interestFreeFees": False,
    "categories": [{"id": 10, "description": "Farmacias", "code": "FAR"}],
}


# ---------------------------------------------------------------------------
# Tests de parseo determinístico + guardrails + auditoria_diaria
# ---------------------------------------------------------------------------

def test_parsear_publicaciones_santander_campos_segmentos_rubros_y_descartes():
    # 1) Carrefour: descuento + tope mensual + día específico + MOD
    p_carr, m_carr = ss.parsear_publicacion_santander(86, "Carrefour", PUB_CARREFOUR, hoy_iso="2026-12-30")
    assert m_carr == "" and p_carr is not None
    assert p_carr["clave_externa"] == "santander:86:8475"
    assert p_carr["entidad"] == "Banco Santander"
    assert p_carr["tipo_entidad"] == "Banco"
    assert p_carr["rubro"] == "Supermercados"
    assert p_carr["segmento"] == "Cartera General"
    assert p_carr["porcentaje"] == 10
    assert p_carr["cuotas_sin_interes"] == 0
    assert p_carr["tope_reintegro"] == 10000
    assert p_carr["frecuencia_tope"] == "Por mes"
    assert p_carr["dias_semana"] == "Miércoles"
    assert p_carr["fecha_fin"] == "2026-12-30"
    assert p_carr["zona_geografica"] == "Todo el país"
    assert p_carr["_tiene_cat_modo"] is True

    # 2) Cuotas sin interés (interestFreeFees=True) + Sin tope
    p_csi, m_csi = ss.parsear_publicacion_santander(1782, "Shopping Days", PUB_CUOTAS_SIN_INTERES, hoy_iso="2026-12-30")
    assert m_csi == "" and p_csi is not None
    assert p_csi["porcentaje"] == 20
    assert p_csi["cuotas_sin_interes"] == 6
    assert p_csi["tope_reintegro"] == 0
    assert p_csi["frecuencia_tope"] == "Sin tope"
    assert p_csi["dias_semana"] == "Lunes, Domingo"

    # 3) Solo cuotas CON interés (interestFreeFees=False) -> descartada
    p_ci, m_ci = ss.parsear_publicacion_santander(500, "Mueblería X", PUB_SOLO_CUOTAS_CON_INTERES, hoy_iso="2026-12-30")
    assert p_ci is None and m_ci == "solo_cuotas_con_interes"

    # 4) Select + zona explícita Mar del Plata compatible con coincide_zona_jerarquica
    p_sel, m_sel = ss.parsear_publicacion_santander(177, "Fabric Sushi", PUB_SELECT_MARDEL, hoy_iso="2026-12-30")
    assert m_sel == "" and p_sel is not None
    assert p_sel["segmento"] == "Select"
    assert p_sel["frecuencia_tope"] == "Sin tope"
    assert p_sel["zona_geografica"] == "Mar del Plata"
    assert ap.coincide_zona_jerarquica("Costa Atlántica", p_sel["zona_geografica"], p_sel["comercio"])
    assert ap.coincide_zona_jerarquica("Mar del Plata", p_sel["zona_geografica"], p_sel["comercio"])

    # 5) Sorpresa + librería unificada a "Cines, Librerías y Ocio"
    p_lib, m_lib = ss.parsear_publicacion_santander(300, "Yenny", PUB_SORPRESA_LIBRERIA, hoy_iso="2026-12-30")
    assert m_lib == "" and p_lib is not None
    assert p_lib["segmento"] == "Sorpresa"
    assert p_lib["rubro"] == "Cines, Librerías y Ocio"
    assert p_lib["tope_reintegro"] == 15000
    assert p_lib["dias_semana"] == "Martes"

    # 6) Descartes: Uruguay (VUR) y vencida
    p_ur, m_ur = ss.parsear_publicacion_santander(4367, "Alcanfor", PUB_URUGUAY_VUR, hoy_iso="2026-12-30")
    assert p_ur is None and m_ur == "fuera_argentina"

    p_ven, m_ven = ss.parsear_publicacion_santander(400, "Farmacia Vieja", PUB_VENCIDA, hoy_iso="2026-12-30")
    assert p_ven is None and m_ven == "vencida"

    # 7) Validación contra auditoria_diaria (0 alertas)
    validas = [p_carr, p_csi, p_sel, p_lib]
    assert all(p["rubro"] in apt.RUBROS_VALIDOS for p in validas)
    filas_aud = [dict(p, id=i, activa=1, en_revision=0) for i, p in enumerate(validas, start=1)]
    assert aud.detectar_topes_sospechosos(filas_aud) == []
    assert aud.detectar_discrepancias_porcentaje(filas_aud) == []
    assert aud.detectar_vencidas_activas(filas_aud, hoy_iso="2026-12-30") == []
    cfg = cargar_config_cobertura()
    cob = verificar_cobertura_y_niveles(
        filas_aud,
        config={
            **cfg,
            "segmentos_esperados": {"Banco Santander": cfg["segmentos_esperados"]["Banco Santander"]},
            "anclas_criticas": [],
        },
    )
    assert cob["ok"] is True


# ---------------------------------------------------------------------------
# Tests de upsert en SQLite real + en_revision=1 + dedup PlayDigital/MODO
# ---------------------------------------------------------------------------

def test_upsert_sqlite_santander_respeta_en_revision_curados_y_deduplica_playdigital():
    conn = _crear_db_promociones()
    # 1) Fila existente santander:... vencida (en_revision=0) con tope curado y Hasta viejo
    conn.execute(
        """
        INSERT INTO promociones (
            entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
            porcentaje, tope_reintegro, frecuencia_tope, medio_pago,
            cuotas_sin_interes, vigencia_detalle, fuente, activa,
            ultima_actualizacion, zona_geografica, canal_valido, rail_pago,
            url_fuente, fecha_fin, estado_auditoria, en_revision, clave_externa
        ) VALUES (
            'Banco Santander', 'Banco', 'Cartera General', 'Supermercados', 'Carrefour', 'Miércoles',
            10, 12500, 'Por mes', 'Tarjetas Santander',
            0, 'Curado manual · Hasta 2026-12-20', 'API Santander Beneficios', 0,
            '20/12/2026 10:00', 'Todo el país', 'Presencial', 'Tarjeta Santander',
            'https://www.santander.com.ar/personas/beneficios#/brand/86', '2026-12-20', 'Vencida', 0, 'santander:86:8475'
        )
        """
    )
    # 2) Fila protegida en_revision=1
    conn.execute(
        """
        INSERT INTO promociones (
            entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
            porcentaje, tope_reintegro, frecuencia_tope, medio_pago,
            cuotas_sin_interes, vigencia_detalle, fuente, activa,
            ultima_actualizacion, zona_geografica, canal_valido, rail_pago,
            url_fuente, fecha_fin, estado_auditoria, en_revision, clave_externa
        ) VALUES (
            'Banco Santander', 'Banco', 'Select', 'Gastronomía', 'Fabric Sushi', 'Todos los días',
            25, 0, 'Sin tope', 'Tarjetas Santander',
            0, 'Intocable en revision', 'API Santander Beneficios', 1,
            '20/12/2026 10:00', 'Mar del Plata', 'Presencial', 'Tarjeta Santander',
            'https://www.santander.com.ar/personas/beneficios#/brand/177', '2026-12-20', 'Verificada', 1, 'santander:177:3948'
        )
        """
    )
    # 3) Fila activa ya cargada desde PlayDigital (Grido 10% Todos los días) -> debe deduplicarse
    conn.execute(
        """
        INSERT INTO promociones (
            entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
            porcentaje, tope_reintegro, frecuencia_tope, medio_pago,
            cuotas_sin_interes, vigencia_detalle, fuente, activa,
            ultima_actualizacion, zona_geografica, canal_valido, rail_pago,
            url_fuente, fecha_fin, estado_auditoria, en_revision, clave_externa
        ) VALUES (
            'Banco Santander', 'Banco', 'Cartera General', 'Gastronomía', 'Grido', 'Todos los días',
            10, 5000, 'Por mes', 'QR MODO / Tarjeta',
            0, '10% de reintegro', 'API PlayDigital', 1,
            '30/12/2026 10:00', 'Todo el país', 'Presencial', 'QR MODO',
            'https://www.santander.com.ar/personas/beneficios', '2027-03-31', 'Verificada', 0,
            'playdigital:banco santander:10off-grido-santander-landing-jul26'
        )
        """
    )
    conn.commit()

    p_carr, _ = ss.parsear_publicacion_santander(86, "Carrefour", PUB_CARREFOUR, hoy_iso="2026-12-30")
    p_sel, _ = ss.parsear_publicacion_santander(177, "Fabric Sushi", PUB_SELECT_MARDEL, hoy_iso="2026-12-30")
    p_lib, _ = ss.parsear_publicacion_santander(300, "Yenny", PUB_SORPRESA_LIBRERIA, hoy_iso="2026-12-30")
    p_grido_dup = {
        **p_carr,
        "comercio": "Grido",
        "rubro": "Gastronomía",
        "dias_semana": "Todos los días",
        "porcentaje": 10,
        "cuotas_sin_interes": 0,
        "clave_externa": "santander:999:1111",
    }

    candidatas = [p_carr, p_sel, p_lib, p_grido_dup]
    existentes = [dict(r) for r in conn.execute("SELECT * FROM promociones").fetchall()]

    to_insert, to_update, protected, dedup_ext = ss.planificar_sync(candidatas, existentes)
    assert [x["clave_externa"] for x in to_insert] == ["santander:300:8291"]
    assert [pid for pid, _ in to_update] == [1]
    assert len(protected) == 1
    assert len(dedup_ext) == 1 and dedup_ext[0]["existente_id"] == 3

    stmts = ss.construir_sentencias_turso(to_insert, to_update, now_str="30/12/2026 19:30")
    _ejecutar_stmts_sqlite(conn, stmts)

    filas = {r["clave_externa"]: dict(r) for r in conn.execute("SELECT * FROM promociones").fetchall()}
    assert len(filas) == 4  # 3 previas + 1 nueva (Yenny); Grido NO se duplicó

    # Fila 1 (Carrefour): reactivada desde Vencida, preserva tope curado 12500 y actualiza solo Hasta
    f1 = filas["santander:86:8475"]
    assert f1["activa"] == 1
    assert f1["estado_auditoria"] == "Verificada"
    assert f1["tope_reintegro"] == 12500
    assert f1["fecha_fin"] == "2026-12-30"
    assert f1["vigencia_detalle"] == "Curado manual · Hasta 2026-12-30"

    # Fila 2 (en_revision=1): intacta incluso forzando UPDATE SQL sobre su id
    stmts_forz = ss.construir_sentencias_turso([], [(2, p_sel)], now_str="30/12/2026 19:31")
    _ejecutar_stmts_sqlite(conn, stmts_forz)
    f2 = dict(conn.execute("SELECT * FROM promociones WHERE id = 2").fetchone())
    assert f2["vigencia_detalle"] == "Intocable en revision"
    assert f2["fecha_fin"] == "2026-12-20"

    # Segunda corrida idéntica: 0 INSERT (idempotente)
    existentes_2 = [dict(r) for r in conn.execute("SELECT * FROM promociones").fetchall()]
    to_ins_2, to_upd_2, prot_2, dedup_2 = ss.planificar_sync(candidatas, existentes_2)
    assert len(to_ins_2) == 0
    assert len(to_upd_2) == 2
    assert len(prot_2) == 1
    assert len(dedup_2) == 1

    # Colisión con MODO para candidata con categoría MOD
    col = ss.detectar_colisiones_modo(
        [p_carr, p_lib],
        [{"id": 500, "comercio": "Carrefour", "porcentaje": 10, "dias_semana": "Miércoles"}],
    )
    assert len(col) == 1 and col[0]["modo_id"] == 500
    conn.close()


def test_scope_core_vs_all_incluye_des_sec_rubros_core_y_excluye_var_ind_no_destacadas():
    class _FakeResp:
        def __init__(self, payload: dict):
            self.ok = True
            self.status_code = 200
            self._payload = payload

        def json(self):
            return self._payload

    class _FakeSession:
        def __init__(self):
            self.calls = []

        def get(self, url, params=None, timeout=15):
            params = params or {}
            self.calls.append((url, dict(params)))
            cat = params.get("categories")
            exc = params.get("exclusive")
            if cat == "DES":
                return _FakeResp({"totalItems": 2, "items": [{"id": 1, "name": "YPF"}, {"id": 2, "name": "Shopping Days"}]})
            if cat == "SUP":
                return _FakeResp({"totalItems": 2, "items": [{"id": 3, "name": "Carrefour"}, {"id": 4, "name": "Coto"}]})
            if cat == "FAR":
                return _FakeResp({"totalItems": 1, "items": [{"id": 5, "name": "Farmacity"}]})
            if exc == "SEC":
                return _FakeResp({"totalItems": 2, "items": [{"id": 1, "name": "YPF"}, {"id": 6, "name": "Fabric Sushi"}]})
            if not cat and not exc:
                return _FakeResp(
                    {
                        "totalItems": 8,
                        "items": [
                            {"id": 1, "name": "YPF"},
                            {"id": 2, "name": "Shopping Days"},
                            {"id": 3, "name": "Carrefour"},
                            {"id": 4, "name": "Coto"},
                            {"id": 5, "name": "Farmacity"},
                            {"id": 6, "name": "Fabric Sushi"},
                            {"id": 7, "name": "Boutique IND Local"},
                            {"id": 8, "name": "Comercio VAR Otros"},
                        ],
                    }
                )
            return _FakeResp({"totalItems": 0, "items": []})

    sess_core = _FakeSession()
    marcas_core, tot_core, err_core = ss.recolectar_marcas_santander(
        sess_core,
        base_url="https://ejemplo.test/bff-benefits",
        scope="core",
        delay_ms=0,
    )
    assert err_core == 0
    assert tot_core == 6
    nombres_core = [m["name"] for m in marcas_core]
    assert nombres_core == ["YPF", "Shopping Days", "Carrefour", "Coto", "Farmacity", "Fabric Sushi"]
    # Verificar que VAR e IND no se consultan en scope core
    cats_consultadas = {p.get("categories") for _, p in sess_core.calls if p.get("categories")}
    excs_consultadas = {p.get("exclusive") for _, p in sess_core.calls if p.get("exclusive")}
    assert "DES" in cats_consultadas and "SUP" in cats_consultadas and "FAR" in cats_consultadas
    assert "SEC" in excs_consultadas
    assert "VAR" not in cats_consultadas
    assert "IND" not in cats_consultadas

    sess_all = _FakeSession()
    marcas_all, tot_all, err_all = ss.recolectar_marcas_santander(
        sess_all,
        base_url="https://ejemplo.test/bff-benefits",
        scope="all",
        delay_ms=0,
    )
    assert err_all == 0
    assert tot_all == 8
    assert len(marcas_all) == 8
    assert any(m["name"] == "Boutique IND Local" for m in marcas_all)
    assert any(m["name"] == "Comercio VAR Otros" for m in marcas_all)


def test_guardrail_impide_desactivar_santander_ante_errores_http_parciales():
    candidatas = [{"clave_externa": "santander:86:8475"}]
    existentes = [
        {"id": 10, "activa": 1, "en_revision": 0, "clave_externa": "santander:86:8475"},
        {"id": 11, "activa": 1, "en_revision": 0, "clave_externa": "santander:131:8326"},
        {"id": 12, "activa": 1, "en_revision": 1, "clave_externa": "santander:177:3948"},
        {"id": 13, "activa": 1, "en_revision": 0, "clave_externa": "playdigital:banco santander:10off-grido"},
    ]

    # 1) Corrida con >5% de errores HTTP (ej. Akamai 403 parcial) -> bloquea desactivación
    stats_parcial_pct = {
        "marcas_consultadas": 100,
        "marcas_error": 6,
        "errores_listado": 0,
        "validas": 80,
    }
    ids_baja, motivo = ss.planificar_desactivacion_faltantes(candidatas, existentes, stats_parcial_pct)
    assert ids_baja == []
    assert motivo.startswith("bloqueado_por_guardrail:errores_marcas=6/100")

    # 2) Corrida con >10 errores absolutos aunque <5% -> también bloquea
    stats_parcial_abs = {
        "marcas_consultadas": 400,
        "marcas_error": 11,
        "errores_listado": 0,
        "validas": 350,
    }
    ids_baja_abs, motivo_abs = ss.planificar_desactivacion_faltantes(candidatas, existentes, stats_parcial_abs)
    assert ids_baja_abs == []
    assert motivo_abs.startswith("bloqueado_por_guardrail:errores_marcas=11/400")

    # 3) Corrida con error de listado -> bloquea
    stats_err_list = {
        "marcas_consultadas": 100,
        "marcas_error": 0,
        "errores_listado": 1,
        "validas": 100,
    }
    ids_baja_l, motivo_l = ss.planificar_desactivacion_faltantes(candidatas, existentes, stats_err_list)
    assert ids_baja_l == []
    assert motivo_l == "bloqueado_por_guardrail:errores_listado=1"

    # 4) Corrida sana (0 errores): solo sugiere santander:* faltante con en_revision=0 (id=11), nunca id=12 ni PlayDigital id=13
    stats_ok = {
        "marcas_consultadas": 350,
        "marcas_error": 0,
        "errores_listado": 0,
        "validas": 400,
    }
    ids_baja_ok, motivo_ok = ss.planificar_desactivacion_faltantes(candidatas, existentes, stats_ok)
    assert motivo_ok == "ok"
    assert ids_baja_ok == [11]


def test_fail_fast_en_listado_y_en_fetches_consecutivos_retorna_exit_1(monkeypatch):
    import pytest
    import requests

    # Evitar esperas reales durante retries en tests
    monkeypatch.setattr(ss.time, "sleep", lambda _s: None)

    # 1) Fail-fast en recolectar_marcas_santander ante 5 errores 403/timeout consecutivos
    class _Always403Resp:
        ok = False
        status_code = 403

    class _FailListSession:
        def __init__(self):
            self.calls = 0

        def get(self, url, params=None, timeout=15):
            self.calls += 1
            if self.calls % 2 == 0:
                raise requests.Timeout("read timed out")
            return _Always403Resp()

    sess_fail = _FailListSession()
    with pytest.raises(ss.SantanderFailFastError, match="5 errores consecutivos"):
        ss.recolectar_marcas_santander(
            sess_fail,
            base_url="https://ejemplo.test/bff-benefits",
            scope="core",
            delay_ms=0,
            fail_fast_errors=5,
        )
    # Cortó temprano sin recorrer las 16 consultas del scope core (máximo 5 consultas * retries)
    assert sess_fail.calls <= 15

    # 2) Fail-fast en recolectar_santander_en_vivo cuando /brands/{id} falla 5 veces seguidas sin éxitos
    class _ListOkDetailFailSession:
        def __init__(self):
            self.detail_calls = 0

        def get(self, url, params=None, timeout=15):
            if url.endswith("/brands"):
                class _OkBrands:
                    ok = True
                    status_code = 200

                    def json(self_inner):
                        return {
                            "totalItems": 12,
                            "items": [{"id": i, "name": f"Marca {i}"} for i in range(1, 13)],
                        }

                return _OkBrands()
            self.detail_calls += 1
            raise requests.Timeout("akamai tarpit")

        def close(self):
            pass

    shared_sess = _ListOkDetailFailSession()
    monkeypatch.setattr(ss, "crear_session_santander", lambda: shared_sess)

    with pytest.raises(ss.SantanderFailFastError, match="5 errores consecutivos"):
        ss.recolectar_santander_en_vivo(
            base_url="https://ejemplo.test/bff-benefits",
            hoy_iso="2026-12-30",
            scope="all",
            max_workers=1,
            delay_ms=0,
            fail_fast_errors=5,
        )
    # Con 1 worker y 12 marcas, abortó en la 5ta marca (no intentó las 12)
    assert shared_sess.detail_calls == 5 * ss.MAX_HTTP_RETRIES

    # 3) main() captura SantanderFailFastError y sale con código 1 (para notify_on_fail.sh)
    rc = ss.main(["--hoy", "2026-12-30", "--scope", "all", "--workers", "1", "--delay-ms", "0", "--fail-fast-errors", "5"])
    assert rc == 1
