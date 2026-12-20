"""Tests para exposición y normalización de url_fuente_es_generica y url_comercio_oficial en GET /promos."""

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

import api_promos

client = TestClient(api_promos.app)


def test_normalizadores_url_fuente_generica_y_comercio_oficial():
    for falso in (None, "", "   ", 0, 0.0, False, "0", "false", "FALSE", "no", "null"):
        assert api_promos.normalizar_url_fuente_es_generica(falso) is False

    for verdadero in (1, 2, True, "1", "true", "TRUE", "si", "sí", "yes"):
        assert api_promos.normalizar_url_fuente_es_generica(verdadero) is True

    for vacio in (None, "", "   "):
        assert api_promos.normalizar_url_comercio_oficial(vacio) is None

    assert (
        api_promos.normalizar_url_comercio_oficial("  https://www.cinemarkhoyts.com.ar/  ")
        == "https://www.cinemarkhoyts.com.ar/"
    )


def test_get_promos_expone_y_normaliza_campos_auxiliares(monkeypatch):
    filas = [
        {
            "id": 10,
            "entidad": "Banco Macro",
            "tipo_entidad": "Banco",
            "segmento": "Cartera General",
            "rubro": "Cine",
            "comercio": "Hoyts",
            "dias_semana": "Viernes",
            "porcentaje": 50,
            "tope_reintegro": 15000,
            "frecuencia_tope": "Por mes",
            "medio_pago": "Crédito Macro",
            "cuotas_sin_interes": 0,
            "vigencia_detalle": "2x1 en entradas",
            "estado_auditoria": "Verificada",
            "url_fuente": "https://www.macro.com.ar/beneficios",
            "url_fuente_es_generica": 1,
            "url_comercio_oficial": " https://www.cinemarkhoyts.com.ar/ ",
        },
        {
            "id": 11,
            "entidad": "Banco Galicia",
            "tipo_entidad": "Banco",
            "segmento": "Cartera General",
            "rubro": "Supermercados",
            "comercio": "Coto",
            "dias_semana": "Jueves",
            "porcentaje": 25,
            "tope_reintegro": 12000,
            "frecuencia_tope": "Por mes",
            "medio_pago": "QR MODO",
            "cuotas_sin_interes": 0,
            "vigencia_detalle": "Jueves en Coto",
            "estado_auditoria": "Verificada",
            "url_fuente": "https://www.galicia.ar/personas/promociones/coto-25",
            "url_fuente_es_generica": 0,
            "url_comercio_oficial": "",
        },
        {
            "id": 12,
            "entidad": "Banco Ciudad",
            "tipo_entidad": "Banco",
            "segmento": "Cartera General",
            "rubro": "Educación",
            "comercio": "Universidades / Facu",
            "dias_semana": "Todos los días",
            "porcentaje": 20,
            "tope_reintegro": 10000,
            "frecuencia_tope": "Por mes",
            "medio_pago": "Buepp",
            "cuotas_sin_interes": 3,
            "vigencia_detalle": "",
            "estado_auditoria": "Verificada",
            "url_fuente": "https://www.bancociudad.com.ar/beneficios/",
            # Sin url_fuente_es_generica ni url_comercio_oficial (entorno legacy)
        },
    ]
    monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: [dict(r) for r in filas])

    resp = client.get("/promos")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 3

    por_id = {it["id"]: it for it in body["items"]}
    assert por_id[10]["url_fuente_es_generica"] is True
    assert por_id[10]["url_comercio_oficial"] == "https://www.cinemarkhoyts.com.ar/"
    assert por_id[10]["url_fuente"] == "https://www.macro.com.ar/beneficios"

    assert por_id[11]["url_fuente_es_generica"] is False
    assert por_id[11]["url_comercio_oficial"] is None

    assert por_id[12]["url_fuente_es_generica"] is False
    assert por_id[12]["url_comercio_oficial"] is None


def test_get_promos_turso_fallback_defensivo_si_faltan_columnas_en_lectura(monkeypatch):
    monkeypatch.setenv("TURSO_DATABASE_URL", "libsql://fake.turso.io")
    monkeypatch.setenv("TURSO_AUTH_TOKEN", "readonly-token")
    monkeypatch.setattr(api_promos, "_schema_asegurado_por_backend", set())

    queries_ejecutadas = []

    def fake_turso_query(sql, params=()):
        queries_ejecutadas.append(sql)
        if "PRAGMA table_info(promociones)" in sql:
            return [
                {"name": "id"},
                {"name": "reportes"},
                {"name": "en_revision"},
                {"name": "ultima_verificacion"},
                {"name": "url_fuente"},
            ]
        if sql == api_promos.SQL_PROMOS_VIGENTES:
            raise RuntimeError("SQL_INPUT_ERROR: no such column: url_fuente_es_generica")
        if sql == api_promos.SQL_PROMOS_VIGENTES_FALLBACK:
            return [
                {
                    "id": 99,
                    "entidad": "Banco Macro",
                    "tipo_entidad": "Banco",
                    "segmento": "Cartera General",
                    "rubro": "Combustibles",
                    "comercio": "YPF",
                    "dias_semana": "Miércoles",
                    "porcentaje": 25,
                    "tope_reintegro": 12000,
                    "frecuencia_tope": "Por mes",
                    "medio_pago": "QR MODO",
                    "cuotas_sin_interes": 0,
                    "vigencia_detalle": "Miércoles",
                    "fuente": "API",
                    "activa": 1,
                    "ultima_actualizacion": "2026-12-20",
                    "programa_loyalty": "Descuento Directo",
                    "zona_geografica": "Todo el país",
                    "estado_acumulable": "Ver requisitos",
                    "detalle_acumulable": "",
                    "alerta_vencimiento": "",
                    "canal_valido": "Presencial",
                    "rail_pago": "QR MODO",
                    "exclusiones_criticas": "",
                    "demora_acreditacion": "",
                    "url_fuente": "https://www.macro.com.ar/beneficios",
                    "fecha_fin": "2027-01-31",
                    "estado_auditoria": "Verificada",
                    "reportes_count": 0,
                    "reportes": 0,
                    "en_revision": 0,
                    "ultima_verificacion": "20/12/2026 15:00",
                    "url_fuente_es_generica": 0,
                    "url_comercio_oficial": None,
                }
            ]
        raise AssertionError(f"Query inesperada: {sql}")

    def fake_turso_pipeline(stmts, timeout=15.0):
        raise RuntimeError("UNAUTHORIZED: read-only token cannot execute ALTER TABLE")

    monkeypatch.setattr(api_promos, "turso_query", fake_turso_query)
    monkeypatch.setattr(api_promos, "turso_execute_pipeline", fake_turso_pipeline)

    resp = client.get("/promos")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    item = body["items"][0]
    assert item["comercio"] == "YPF"
    assert item["url_fuente_es_generica"] is False
    assert item["url_comercio_oficial"] is None
    assert api_promos.SQL_PROMOS_VIGENTES in queries_ejecutadas
    assert api_promos.SQL_PROMOS_VIGENTES_FALLBACK in queries_ejecutadas


def test_get_promos_sqlite_fallback_defensivo_sin_columnas_nuevas(monkeypatch, tmp_path: Path):
    db_file = tmp_path / "legacy_promos.db"
    conn = sqlite3.connect(db_file)
    conn.execute(
        """
        CREATE TABLE promociones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entidad TEXT, tipo_entidad TEXT, segmento TEXT, rubro TEXT, comercio TEXT,
            dias_semana TEXT, porcentaje INTEGER, tope_reintegro INTEGER, frecuencia_tope TEXT,
            medio_pago TEXT, cuotas_sin_interes INTEGER, vigencia_detalle TEXT, fuente TEXT,
            activa INTEGER, ultima_actualizacion TEXT, programa_loyalty TEXT, zona_geografica TEXT,
            estado_acumulable TEXT, detalle_acumulable TEXT, alerta_vencimiento TEXT,
            canal_valido TEXT, rail_pago TEXT, exclusiones_criticas TEXT, demora_acreditacion TEXT,
            url_fuente TEXT, fecha_fin TEXT, estado_auditoria TEXT, reportes_count INTEGER,
            reportes INTEGER, en_revision INTEGER, ultima_verificacion TEXT
        )
        """
    )
    conn.execute(
        """
        INSERT INTO promociones VALUES (
            1, 'Banco Macro', 'Banco', 'Cartera General', 'Cine', 'Hoyts',
            'Viernes', 50, 15000, 'Por mes', 'Crédito', 0, '2x1', 'API',
            1, '2026-12-20', 'Descuento Directo', 'Todo el país', 'Ver requisitos',
            '', '', 'Presencial', 'Crédito', '', '', 'https://www.macro.com.ar/beneficios',
            '2027-01-31', 'Verificada', 0, 0, 0, '20/12/2026 15:00'
        )
        """
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(api_promos, "DB_PATH", str(db_file))
    # Simula entorno donde asegurar_columnas_reportes no pudo alterar el esquema
    monkeypatch.setattr(api_promos, "asegurar_columnas_reportes", lambda: None)

    resp = client.get("/promos")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    item = body["items"][0]
    assert item["comercio"] == "Hoyts"
    assert item["url_fuente_es_generica"] is False
    assert item["url_comercio_oficial"] is None
