from datetime import datetime, timedelta
import sqlite3
from unittest.mock import patch

import actualizar_promos_turso as apt


def test_preparar_promo_normaliza_frecuencia_sin_tope_desde_vigencia_detalle():
    rouge = apt.preparar_promo_para_guardado(
        {
            "entidad": "Banco Ciudad",
            "comercio": "Rouge",
            "porcentaje": 10,
            "cuotas_sin_interes": 12,
            "tope_reintegro": 0,
            "frecuencia_tope": "Por mes",
            "vigencia_detalle": "Sin tope, 12 cuotas sin interés",
            "fecha_fin": "2026-12-31",
            "fuente": "API Banco Ciudad",
            "url_fuente": "https://www.bancociudad.com.ar/beneficios/",
        },
        hoy_iso="2026-12-22",
    )
    assert rouge is not None
    assert rouge["frecuencia_tope"] == "Sin tope"

    yenny = apt.preparar_promo_para_guardado(
        {
            "entidad": "Banco Macro",
            "comercio": "Yenny",
            "porcentaje": 10,
            "cuotas_sin_interes": 3,
            "tope_reintegro": 0,
            "frecuencia_tope": "Por mes",
            "vigencia_detalle": "10% reintegro y 3 cuotas sin interés. SIN TOPE. Presencial.",
            "fecha_fin": "2027-01-31",
            "fuente": "Portal Macro",
            "url_fuente": "https://www.macro.com.ar/beneficios",
        },
        hoy_iso="2026-12-22",
    )
    assert yenny is not None
    assert yenny["frecuencia_tope"] == "Sin tope"

    wico = apt.preparar_promo_para_guardado(
        {
            "entidad": "Banco Macro",
            "comercio": "Combustibles WICO",
            "porcentaje": 15,
            "cuotas_sin_interes": 0,
            "tope_reintegro": 0,
            "frecuencia_tope": "Por mes",
            "vigencia_detalle": "15% de reintegro",
            "fecha_fin": "2027-03-11",
            "fuente": "API PlayDigital",
            "url_fuente": "https://www.macro.com.ar/beneficios",
        },
        hoy_iso="2026-12-22",
    )
    assert wico is not None
    assert wico["frecuencia_tope"] == "Por mes"


def test_evaluar_veracidad_promueve_sin_tope_y_solo_cuotas_con_fecha_fin_sin_afectar_playdigital():
    estado_rouge, motivos_rouge = apt.evaluar_veracidad_promo(
        {
            "entidad": "Banco Ciudad",
            "comercio": "Rouge",
            "rubro": "Farmacias y Perfumerías",
            "porcentaje": 10,
            "cuotas_sin_interes": 12,
            "tope_reintegro": 0,
            "frecuencia_tope": "Por mes",
            "vigencia_detalle": "Sin tope, 12 cuotas sin interés",
            "fecha_fin": "2026-12-31",
            "fuente": "API Banco Ciudad",
            "url_fuente": "https://www.bancociudad.com.ar/beneficios/",
            "estado_auditoria": "Verificada_parcial",
        },
        hoy_iso="2026-12-22",
    )
    assert motivos_rouge == []
    assert estado_rouge == "Verificada"

    estado_cuotas, motivos_cuotas = apt.evaluar_veracidad_promo(
        {
            "entidad": "Banco Ciudad",
            "comercio": "Tienda Ciudad",
            "rubro": "Electro y Tecnología",
            "porcentaje": 0,
            "cuotas_sin_interes": 18,
            "tope_reintegro": 0,
            "frecuencia_tope": "Por mes",
            "vigencia_detalle": "Hasta en 18 cuotas sin interés en productos seleccionados",
            "fecha_fin": "2027-01-31",
            "fuente": "API Banco Ciudad",
            "url_fuente": "https://www.bancociudad.com.ar/beneficios/",
            "estado_auditoria": "Verificada_parcial",
        },
        hoy_iso="2026-12-22",
    )
    assert motivos_cuotas == []
    assert estado_cuotas == "Verificada"

    estado_cuotas_txt, motivos_cuotas_txt = apt.evaluar_veracidad_promo(
        {
            "entidad": "Banco Ciudad",
            "comercio": "Bici Urbana",
            "rubro": "Deportes y Calzado",
            "porcentaje": 0,
            "cuotas_sin_interes": 0,
            "tope_reintegro": 0,
            "frecuencia_tope": "Por mes",
            "vigencia_detalle": "24 cuotas sin interés",
            "fecha_fin": "2026-12-31",
            "fuente": "API Banco Ciudad",
            "url_fuente": "https://www.bancociudad.com.ar/beneficios/",
            "estado_auditoria": "Verificada_parcial",
        },
        hoy_iso="2026-12-22",
    )
    assert motivos_cuotas_txt == []
    assert estado_cuotas_txt == "Verificada"

    estado_cuotas_sin_fecha, _ = apt.evaluar_veracidad_promo(
        {
            "entidad": "Banco Ciudad",
            "comercio": "Fravega",
            "rubro": "Electro y Tecnología",
            "porcentaje": 0,
            "cuotas_sin_interes": 18,
            "tope_reintegro": 0,
            "frecuencia_tope": "Por mes",
            "vigencia_detalle": "18 cuotas sin interés",
            "fecha_fin": "",
            "fuente": "API Banco Ciudad",
            "url_fuente": "https://www.bancociudad.com.ar/beneficios/",
            "estado_auditoria": "Verificada_parcial",
        },
        hoy_iso="2026-12-22",
    )
    assert estado_cuotas_sin_fecha == "Verificada_parcial"

    # Play Digital con porcentaje > 0 y sin tope explícito NO debe promoverse a Verificada
    estado_wico, motivos_wico = apt.evaluar_veracidad_promo(
        {
            "entidad": "Banco Macro",
            "comercio": "Combustibles WICO",
            "rubro": "Combustibles",
            "porcentaje": 15,
            "cuotas_sin_interes": 0,
            "tope_reintegro": 0,
            "frecuencia_tope": "Por mes",
            "vigencia_detalle": "15% de reintegro",
            "fecha_fin": "2027-03-11",
            "fuente": "API PlayDigital",
            "url_fuente": "https://www.macro.com.ar/beneficios",
            "estado_auditoria": "Verificada_parcial",
        },
        hoy_iso="2026-12-22",
    )
    assert motivos_wico == []
    assert estado_wico == "Verificada_parcial"


def test_e2e_normalizacion_sin_tope_solo_cuotas_y_proteccion_playdigital(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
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
            tope_reintegro INTEGER,
            frecuencia_tope TEXT,
            medio_pago TEXT,
            cuotas_sin_interes INTEGER,
            vigencia_detalle TEXT,
            fuente TEXT,
            fecha_fin TEXT,
            ultima_actualizacion TEXT,
            ultima_verificacion TEXT,
            alerta_vencimiento TEXT,
            url_fuente TEXT,
            exclusiones_criticas TEXT,
            estado_acumulable TEXT,
            detalle_acumulable TEXT,
            reportes INTEGER DEFAULT 0,
            reportes_count INTEGER DEFAULT 0,
            estado_auditoria TEXT DEFAULT 'Verificada',
            en_revision INTEGER DEFAULT 0,
            activa INTEGER DEFAULT 1,
            clave_externa TEXT DEFAULT '',
            url_fuente_es_generica INTEGER DEFAULT 0,
            url_comercio_oficial TEXT DEFAULT '',
            exclusiones_tags TEXT DEFAULT '[]',
            exclusiones_habituales_super INTEGER DEFAULT 0,
            exclusiones_habituales_texto TEXT DEFAULT ''
        );
        CREATE TABLE metadata_actualizacion (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha_hora TEXT,
            fuentes_ok INTEGER,
            fuentes_total INTEGER,
            detalle_log TEXT
        );
        CREATE TABLE log_actualizaciones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha_hora TEXT,
            origen TEXT,
            fuentes_ok INTEGER,
            promos_activas INTEGER,
            promos_dadas_baja INTEGER,
            detalle TEXT
        );
        CREATE TABLE salud_entidades_historial (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha_hora TEXT,
            entidad TEXT,
            promos_activas INTEGER
        );
        """
    )

    fecha_futura_corta = (datetime.now(apt.TZ_AR) + timedelta(days=10)).strftime("%Y-%m-%d")
    fecha_futura_media = (datetime.now(apt.TZ_AR) + timedelta(days=30)).strftime("%Y-%m-%d")
    fecha_futura_larga = (datetime.now(apt.TZ_AR) + timedelta(days=60)).strftime("%Y-%m-%d")

    conn.executemany(
        """
        INSERT INTO promociones (
            id, entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
            porcentaje, tope_reintegro, frecuencia_tope, medio_pago, cuotas_sin_interes,
            vigencia_detalle, fuente, fecha_fin, url_fuente, estado_auditoria, activa,
            clave_externa, url_fuente_es_generica
        ) VALUES (?, ?, 'Banco', 'Cartera General', ?, ?, 'Todos los días', ?, ?, ?, 'Tarjeta', ?, ?, ?, ?, ?, ?, 1, '', 1)
        """,
        [
            # Caso 1: tope=0 + "sin tope" en vigencia_detalle + fecha_fin -> frecuencia='Sin tope', estado='Verificada'
            (
                238, "Banco Ciudad", "Farmacias y Perfumerías", "Rouge",
                10, 0, "Por mes", 12,
                "Sin tope, 12 cuotas sin interés", "API Banco Ciudad", fecha_futura_corta,
                "https://www.bancociudad.com.ar/beneficios/", "Verificada_parcial",
            ),
            (
                944, "Banco Macro", "Librería", "Yenny",
                10, 0, "Por mes", 3,
                "10% reintegro y 3 cuotas sin interés. Sin tope. Presencial.", "Portal Macro", fecha_futura_media,
                "https://www.macro.com.ar/beneficios", "Verificada_parcial",
            ),
            (
                945, "Banco Macro", "Librería", "El Ateneo",
                10, 0, "Por mes", 3,
                "10% reintegro y 3 cuotas sin interés. Sin tope. Presencial.", "Portal Macro", fecha_futura_media,
                "https://www.macro.com.ar/beneficios", "Verificada_parcial",
            ),
            # Caso 2: solo cuotas sin interés (pct=0, cuotas>0 o texto cuotas, fecha_fin presente) -> 'Verificada'
            (
                537, "Banco Ciudad", "Electro y Tecnología", "Tienda Ciudad",
                0, 0, "Por mes", 18,
                "Hasta en 18 cuotas sin interés en productos seleccionados", "API Banco Ciudad", fecha_futura_media,
                "https://www.bancociudad.com.ar/beneficios/", "Verificada_parcial",
            ),
            (
                599, "Banco Ciudad", "Deportes y Calzado", "Bici Urbana",
                0, 0, "Por mes", 0,
                "24 cuotas sin interés.", "API Banco Ciudad", fecha_futura_corta,
                "https://www.bancociudad.com.ar/beneficios/", "Verificada_parcial",
            ),
            # Solo cuotas SIN fecha_fin -> debe mantenerse Verificada_parcial
            (
                600, "Banco Ciudad", "Electro y Tecnología", "Samsung Cuotas Sin Fecha",
                0, 0, "Por mes", 18,
                "18 cuotas sin interés", "API Banco Ciudad", "",
                "https://www.bancociudad.com.ar/beneficios/", "Verificada_parcial",
            ),
            # Caso 3: Play Digital pct > 0, tope=0, SIN 'sin tope' -> deben permanecer en Verificada_parcial
            (
                402, "Banco Macro", "Combustibles", "Combustibles WICO",
                15, 0, "Por transacción", 0,
                "15% de reintegro", "API PlayDigital", fecha_futura_larga,
                "https://www.macro.com.ar/beneficios", "Verificada_parcial",
            ),
            (
                963, "Banco Macro", "Supermercados", "Coto",
                25, 0, "Por mes", 0,
                "25% de reintegro", "API PlayDigital", fecha_futura_larga,
                "https://www.macro.com.ar/beneficios", "Verificada_parcial",
            ),
            (
                318, "Banco Macro", "Supermercados", "Diarco Barrio",
                20, 0, "Por mes", 0,
                "20% de reintegro", "API PlayDigital", fecha_futura_corta,
                "https://www.macro.com.ar/beneficios", "Verificada_parcial",
            ),
            (
                337, "Banco Macro", "Supermercados", "Diarco Pueblo",
                20, 0, "Por mes", 0,
                "20% de reintegro", "API PlayDigital", fecha_futura_corta,
                "https://www.macro.com.ar/beneficios", "Verificada_parcial",
            ),
        ],
    )
    conn.commit()

    def fake_turso_execute_pipeline(_pipeline_url, _auth_token, statements):
        results = []
        cur = conn.cursor()
        for sql, params in statements:
            cur.execute(sql, tuple(params))
            if cur.description:
                cols = [d[0] for d in cur.description]
                results.append([dict(zip(cols, row)) for row in cur.fetchall()])
            else:
                results.append([])
        conn.commit()
        return results

    def fake_turso_query(pipeline_url, auth_token, sql, params=()):
        return fake_turso_execute_pipeline(pipeline_url, auth_token, [(sql, params)])[0]

    monkeypatch.setenv("TURSO_DATABASE_URL", "libsql://fake.turso.io")
    monkeypatch.setenv("TURSO_AUTH_TOKEN", "fake-token")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")

    with (
        patch.object(apt, "PROMOS_CURADAS_PATH", ""),
        patch.object(apt, "FEEDS_OFICIALES", []),
        patch.object(apt, "turso_execute_pipeline", side_effect=fake_turso_execute_pipeline),
        patch.object(apt, "turso_query", side_effect=fake_turso_query),
        patch.object(apt, "asegurar_columnas_promociones_turso", return_value=None),
        patch.object(apt, "asegurar_tabla_salud_historial_turso", return_value=None),
        patch.object(apt, "obtener_promos_modo", return_value=([], "")),
        patch.object(apt, "recolectar_promos_bancos_ola1", return_value=([], [])),
        patch.object(apt, "recolectar_promos_fintech", return_value=([], [])),
        patch.object(apt, "enviar_notificacion_telegram", return_value=False),
    ):
        resumen = apt.ejecutar_actualizacion_turso(
            turso_url="libsql://fake.turso.io",
            turso_token="fake-token",
            cache_clear_url="",
            mediodia=False,
        )

    assert isinstance(resumen, dict)
    rows = {
        r["id"]: dict(r)
        for r in conn.execute(
            "SELECT id, comercio, frecuencia_tope, estado_auditoria FROM promociones"
        ).fetchall()
    }

    # Caso 1: Rouge, Yenny, El Ateneo -> frecuencia_tope='Sin tope' y estado='Verificada'
    for pid in (238, 944, 945):
        assert rows[pid]["frecuencia_tope"] == "Sin tope", rows[pid]
        assert rows[pid]["estado_auditoria"] == "Verificada", rows[pid]

    # Caso 2: Solo cuotas con fecha_fin (Tienda Ciudad, Bici Urbana) -> 'Verificada'
    for pid in (537, 599):
        assert rows[pid]["estado_auditoria"] == "Verificada", rows[pid]

    # Solo cuotas SIN fecha_fin -> sigue en 'Verificada_parcial'
    assert rows[600]["estado_auditoria"] == "Verificada_parcial"

    # Caso 3: Play Digital (WICO, Coto, Diarco Barrio/Pueblo) -> siguen en 'Verificada_parcial'
    for pid in (402, 963, 318, 337):
        assert rows[pid]["estado_auditoria"] == "Verificada_parcial", rows[pid]
        assert rows[pid]["frecuencia_tope"].lower() != "sin tope", rows[pid]
