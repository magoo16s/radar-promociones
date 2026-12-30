import sqlite3
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

import actualizar_promos_turso as apt


def test_monitor_estacional_navidad_reconoce_indumentaria_y_shoppings_y_deportes_y_calzado(monkeypatch):
    filas_turso = [
        # Banco Macro cubierto en Indumentaria vía Indumentaria y Shoppings
        {"entidad": "Banco Macro", "rubro": "Jugueterías", "total": 2},
        {"entidad": "Banco Macro", "rubro": "Indumentaria y Shoppings", "total": 2},
        {"entidad": "Banco Macro", "rubro": "Electro y Tecnología", "total": 1},
        # Banco Santander cubierto en Indumentaria vía Deportes y Calzado
        {"entidad": "Banco Santander", "rubro": "Jugueterías", "total": 1},
        {"entidad": "Banco Santander", "rubro": "Deportes y Calzado", "total": 4},
        {"entidad": "Banco Santander", "rubro": "Electro y Tecnología", "total": 2},
        # Banco Galicia, Ciudad, Nación, MODO, Cuenta DNI cubiertos
        {"entidad": "Banco Galicia", "rubro": "Jugueterías", "total": 1},
        {"entidad": "Banco Galicia", "rubro": "Indumentaria y Shoppings", "total": 29},
        {"entidad": "Banco Galicia", "rubro": "Electro y Tecnología", "total": 1},
        {"entidad": "Banco Ciudad", "rubro": "Jugueterías", "total": 3},
        {"entidad": "Banco Ciudad", "rubro": "Indumentaria y Shoppings", "total": 19},
        {"entidad": "Banco Ciudad", "rubro": "Electro y Tecnología", "total": 2},
        {"entidad": "Banco Nación", "rubro": "Jugueterías", "total": 1},
        {"entidad": "Banco Nación", "rubro": "Indumentaria y Shoppings", "total": 2},
        {"entidad": "Banco Nación", "rubro": "Electro y Tecnología", "total": 1},
        {"entidad": "MODO", "rubro": "Jugueterías", "total": 1},
        {"entidad": "MODO", "rubro": "Indumentaria y Shoppings", "total": 3},
        {"entidad": "MODO", "rubro": "Electro y Tecnología", "total": 1},
        {"entidad": "Cuenta DNI", "rubro": "Jugueterías", "total": 1},
        {"entidad": "Cuenta DNI", "rubro": "Indumentaria y Shoppings", "total": 3},
        {"entidad": "Cuenta DNI", "rubro": "Electro y Tecnología", "total": 1},
        # Banco Supervielle SIN Indumentaria/Shoppings/Deportes (único hueco real)
        {"entidad": "Banco Supervielle", "rubro": "Jugueterías", "total": 1},
        {"entidad": "Banco Supervielle", "rubro": "Electro y Tecnología", "total": 1},
    ]
    mensajes_tg = []

    monkeypatch.setattr(apt, "turso_query", lambda *args, **kwargs: filas_turso)
    monkeypatch.setattr(apt, "enviar_notificacion_telegram", lambda msg: mensajes_tg.append(msg) or True)

    faltantes = apt.verificar_cobertura_estacional(
        pipeline_url="https://fake.turso.io/v2/pipeline",
        auth_token="fake-token",
        hoy=datetime(2026, 12, 22, 11, 0),
        hoy_iso="2026-12-22",
    )

    assert faltantes == ["Navidad · Indumentaria y Calzado · Banco Supervielle"]
    assert len(mensajes_tg) == 1
    assert "Banco Macro" not in mensajes_tg[0]
    assert "Banco Santander" not in mensajes_tg[0]
    assert "MODO" not in mensajes_tg[0]
    assert "Banco Supervielle" in mensajes_tg[0]


def test_modo_slots_clasifica_samsung_y_shoppings_adheridos_fuera_de_supermercados(monkeypatch):
    payload_slots = {
        "slots": [
            {
                "id": "web-modo-hub-destacadas",
                "cards": [
                    {
                        "card_id": "c-samsung",
                        "card": {"validity_place": "Samsung", "benefit": "10% de reintegro"},
                        "benefit": {"name": "Samsung"},
                    },
                    {
                        "card_id": "c-shoppings",
                        "card": {"validity_place": "Shoppings adheridos", "benefit": "10% de reintegro"},
                        "benefit": {"name": "Shoppings adheridos"},
                    },
                    {
                        "card_id": "c-47street",
                        "card": {"validity_place": "47 Street", "benefit": "30% de reintegro"},
                        "benefit": {"name": "47 Street"},
                    },
                    {
                        "card_id": "c-nova",
                        "card": {"validity_place": "Tienda Nova", "benefit": "30% de reintegro"},
                        "benefit": {"name": "Tienda Nova"},
                    },
                    {
                        "card_id": "c-rapanui",
                        "card": {"validity_place": "Rapanui", "benefit": "30% de reintegro"},
                        "benefit": {"name": "Rapanui"},
                    },
                    {
                        "card_id": "c-coto",
                        "card": {"validity_place": "Coto", "benefit": "25% de reintegro"},
                        "benefit": {"name": "Coto"},
                    },
                ],
            }
        ]
    }

    monkeypatch.setattr(
        apt.requests,
        "get",
        lambda *args, **kwargs: SimpleNamespace(ok=True, status_code=200, json=lambda: payload_slots),
    )

    ok, _, texto = apt._consultar_modo_api(limit_total=20)
    assert ok
    promos = apt._parsear_modo_directo(
        "MODO",
        "Billetera Virtual",
        "https://www.modo.com.ar/promos",
        texto,
    )
    rubros = {p["comercio"]: p["rubro"] for p in promos}

    assert rubros["Samsung"] == "Electro y Tecnología"
    assert rubros["Shoppings adheridos"] == "Indumentaria y Shoppings"
    assert rubros["47 Street"] == "Indumentaria y Shoppings"
    assert rubros["Tienda Nova"] == "Indumentaria y Shoppings"
    assert rubros["Rapanui"] == "Gastronomía"
    assert rubros["Coto"] == "Supermercados"


def test_sanear_promo_corrige_samsung_y_shoppings_adheridos_en_supermercados():
    p_sam, mot_sam = apt.sanear_promo_antes_de_turso({
        "entidad": "MODO",
        "comercio": "Samsung",
        "rubro": "Supermercados",
        "porcentaje": 10,
        "tope_reintegro": 0,
    })
    assert p_sam["rubro"] == "Electro y Tecnología"
    assert "rubro_corregido_electro" in mot_sam

    p_shop, mot_shop = apt.sanear_promo_antes_de_turso({
        "entidad": "MODO",
        "comercio": "Shoppings adheridos",
        "rubro": "Supermercados",
        "porcentaje": 10,
        "tope_reintegro": 0,
    })
    assert p_shop["rubro"] == "Indumentaria y Shoppings"
    assert "rubro_corregido_indumentaria" in mot_shop

    p_super, mot_super = apt.sanear_promo_antes_de_turso({
        "entidad": "MODO",
        "comercio": "Carrefour",
        "rubro": "Supermercados",
        "porcentaje": 20,
        "tope_reintegro": 10000,
    })
    assert p_super["rubro"] == "Supermercados"
    assert not any(m.startswith("rubro_corregido_") for m in mot_super)


def test_e2e_upsert_y_limpieza_corrigen_rubro_existente_modo_samsung_y_shoppings(monkeypatch):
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
            zona_geografica TEXT DEFAULT 'Todo el país',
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

    # 3 filas MODO existentes mal etiquetadas como Supermercados (Samsung + Shoppings adheridos) y 1 real (Coto)
    conn.execute(
        """
        INSERT INTO promociones (
            id, entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
            porcentaje, tope_reintegro, frecuencia_tope, medio_pago, cuotas_sin_interes,
            vigencia_detalle, fuente, fecha_fin, url_fuente, estado_auditoria, activa,
            clave_externa, url_fuente_es_generica, exclusiones_habituales_super, exclusiones_habituales_texto
        ) VALUES
        (
            203, 'MODO', 'Billetera Virtual', 'Billetera Virtual', 'Supermercados', 'Samsung', 'Todos los días',
            10, 0, 'Por mes', 'MODO', 0,
            '10% de reintegro', 'API Pública MODO', '', 'https://www.modo.com.ar/promos',
            'Verificada_parcial', 1, '', 1, 1, ?
        ),
        (
            631, 'MODO', 'Billetera Virtual', 'Billetera Virtual', 'Supermercados', 'Shoppings adheridos', 'Todos los días',
            10, 0, 'Por mes', 'MODO', 0,
            '10% de reintegro', 'API MODO', '', 'https://www.modo.com.ar/promos',
            'Verificada_parcial', 1, '', 1, 1, ?
        ),
        (
            121, 'MODO', 'Billetera Virtual', 'Billetera Virtual', 'Supermercados', 'Coto', 'Todos los días',
            25, 10000, 'Por mes', 'MODO', 0,
            '25% de reintegro', 'API MODO', '2026-12-31', 'https://www.modo.com.ar/promos',
            'Verificada', 1, '', 1, 1, ?
        )
        """,
        (
            apt.EXCLUSIONES_HABITUALES_SUPER_TEXTO,
            apt.EXCLUSIONES_HABITUALES_SUPER_TEXTO,
            apt.EXCLUSIONES_HABITUALES_SUPER_TEXTO,
        ),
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

    # En la corrida actual, MODO slots trae Samsung (actualiza id=203 vía UPDATE)
    # y NO trae Shoppings adheridos (id=631 se corrige vía limpieza de filas existentes)
    modo_slots_texto = "- Samsung: 10% de reintegro\n- Coto: 25% de reintegro"
    feeds_test = [
        {
            "nombre": "MODO",
            "entidad": "MODO",
            "tipo_entidad": "Billetera Virtual",
            "url": "https://www.modo.com.ar/promos",
        }
    ]

    monkeypatch.setenv("TURSO_DATABASE_URL", "libsql://fake.turso.io")
    monkeypatch.setenv("TURSO_AUTH_TOKEN", "fake-token")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")

    with (
        patch.object(apt, "PROMOS_CURADAS_PATH", ""),
        patch.object(apt, "FEEDS_OFICIALES", feeds_test),
        patch.object(apt, "turso_execute_pipeline", side_effect=fake_turso_execute_pipeline),
        patch.object(apt, "turso_query", side_effect=fake_turso_query),
        patch.object(apt, "asegurar_columnas_promociones_turso", return_value=None),
        patch.object(apt, "asegurar_tabla_salud_historial_turso", return_value=None),
        patch.object(apt, "obtener_promos_modo", return_value=([], "")),
        patch.object(apt, "consultar_portal_oficial", return_value=(True, "API MODO · 2 promos", modo_slots_texto)),
        patch.object(apt, "recolectar_promos_bancos_ola1", return_value=([], [])),
        patch.object(apt, "recolectar_promos_fintech", return_value=([], [])),
        patch.object(apt, "enviar_notificacion_telegram", return_value=False),
        patch.object(apt.time, "sleep", return_value=None),
    ):
        resumen = apt.ejecutar_actualizacion_turso(
            turso_url="libsql://fake.turso.io",
            turso_token="fake-token",
            cache_clear_url="",
            mediodia=False,
        )

    assert isinstance(resumen, dict)
    assert resumen["actualizadas"] >= 1
    rows = {
        r["id"]: dict(r)
        for r in conn.execute(
            "SELECT id, comercio, rubro, exclusiones_habituales_super, exclusiones_habituales_texto "
            "FROM promociones WHERE id IN (203, 631, 121)"
        ).fetchall()
    }

    # id=203 Samsung: reclasificado en UPDATE a Electro y Tecnología sin exclusiones de supermercado
    assert rows[203]["rubro"] == "Electro y Tecnología"
    assert rows[203]["exclusiones_habituales_super"] == 0
    assert rows[203]["exclusiones_habituales_texto"] == ""

    # id=631 Shoppings adheridos: reclasificado en limpieza a Indumentaria y Shoppings sin exclusiones de supermercado
    assert rows[631]["rubro"] == "Indumentaria y Shoppings"
    assert rows[631]["exclusiones_habituales_super"] == 0
    assert rows[631]["exclusiones_habituales_texto"] == ""

    # id=121 Coto: sigue siendo Supermercados con sus exclusiones habituales
    assert rows[121]["rubro"] == "Supermercados"
    assert rows[121]["exclusiones_habituales_super"] == 1
