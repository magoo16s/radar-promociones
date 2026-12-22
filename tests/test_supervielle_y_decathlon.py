import json
import sqlite3
from unittest.mock import patch

import actualizar_promos_turso as apt


HTML_SUPERVIELLE_BENTO_Y_FLIGHT = """
<html><body>
<article>
  <img alt="Decathlon" src="/legacy-decathlon.png" />
  <h3>6 cuotas sin interés en Decathlon</h3>
  <p>Con tu Tarjeta Supervielle de crédito</p>
</article>
<article>
  <img alt="Adidas" src="/legacy-adidas.png" />
  <h3>6 cuotas en Outlet Adidas Factory</h3>
  <p>Con tu Tarjeta Supervielle de crédito</p>
</article>
<article>
  <img alt="Toledo" src="/toledo.png" />
  <p>Supermercados</p>
  <h3>30% de ahorro los miércoles en Toledo</h3>
  <ul>
    <li>Tope: $12.000 por mes</li>
    <li>Vigente del 1 al 31 de enero de 2027</li>
  </ul>
</article>
<script>self.__next_f.push([1,"[{\\"id\\":\\"d4c8\\",\\"name\\":\\"Decathlon \\",\\"oferta\\":\\"12 cuotas sin interés\\",\\"vigencia\\":\\"23/12/26 al 24/12/26\\"},{\\"id\\":\\"a518\\",\\"name\\":\\"Decathlon \\",\\"oferta\\":\\"6 cuotas sin interés\\",\\"vigencia\\":\\"04/12/26 al 31/03/27\\"}]"])</script>
</body></html>
"""


def test_parsear_fecha_supervielle_formatos_reales_y_sin_inventar():
    assert apt._parsear_fecha_supervielle("04/12/26 al 31/03/27") == "2027-03-31"
    assert apt._parsear_fecha_supervielle("Vigente hasta el 31/12/2026") == "2026-12-31"
    assert (
        apt._parsear_fecha_supervielle(
            "Vigente todos los días del 4 de diciembre de 2026 al 31 de marzo de 2027"
        )
        == "2027-03-31"
    )
    assert apt._parsear_fecha_supervielle("Vigente del 1 al 31 de diciembre de 2026") == "2026-12-31"
    assert apt._parsear_fecha_supervielle("Vigente el 23 y 24 de diciembre de 2026") == "2026-12-24"
    # Sin fecha publicada o sin año explícito -> nunca inventar fecha
    assert apt._parsear_fecha_supervielle("6 cuotas sin interés en Outlet Adidas Factory") == ""
    assert apt._parsear_fecha_supervielle("Vigente hasta el 31 de marzo") == ""


def test_parsear_supervielle_html_extrae_fecha_fin_de_legales_y_flight_y_clasifica_decathlon():
    promos = apt._parsear_supervielle_html(
        HTML_SUPERVIELLE_BENTO_Y_FLIGHT,
        hoy_iso="2026-12-22",
    )
    por_comercio = {p["comercio"]: p for p in promos}

    # Decathlon toma la fecha de 6 cuotas (2027-03-31, no la de 12 cuotas 2026-12-24) y rubro Deportes y Calzado
    dec = por_comercio["Decathlon"]
    assert dec["rubro"] == "Deportes y Calzado"
    assert dec["cuotas_sin_interes"] == 6
    assert dec["fecha_fin"] == "2027-03-31"

    # Adidas no tiene fecha publicada en el HTML ni en Flight -> queda vacío (sin inventar)
    adi = por_comercio["Adidas"]
    assert adi["rubro"] == "Deportes y Calzado"
    assert adi["fecha_fin"] == ""

    # Toledo extrae fecha en texto español desde legales/lista del <article>
    tol = por_comercio["Toledo"]
    assert tol["rubro"] == "Supermercados"
    assert tol["fecha_fin"] == "2027-01-31"

    # Roundtrip vía _parsear_supervielle_directo
    ok, _, payload_json = apt._parsear_supervielle_directo(
        html_text=HTML_SUPERVIELLE_BENTO_Y_FLIGHT,
        hoy_iso="2026-12-22",
    )
    assert ok
    data = json.loads(payload_json)
    dec_dir = next(p for p in data["promos"] if p["comercio"] == "Decathlon")
    assert dec_dir["rubro"] == "Deportes y Calzado"
    assert dec_dir["fecha_fin"] == "2027-03-31"


def test_sanear_promo_reclasifica_decathlon_y_preserva_supermercados_reales():
    dec, motivos_dec = apt.sanear_promo_antes_de_turso({
        "entidad": "Banco Supervielle",
        "comercio": "Decathlon",
        "rubro": "Supermercados",
        "porcentaje": 0,
        "cuotas_sin_interes": 6,
        "tope_reintegro": 0,
    })
    assert dec["rubro"] == "Deportes y Calzado"
    assert "rubro_corregido_deportes" in motivos_dec

    for super_real in ("Carrefour", "ChangoMás", "Coto", "Toledo"):
        p_sup, mot_sup = apt.sanear_promo_antes_de_turso({
            "entidad": "Banco Supervielle",
            "comercio": super_real,
            "rubro": "Supermercados",
            "porcentaje": 20,
            "tope_reintegro": 15000,
        })
        assert p_sup["rubro"] == "Supermercados"
        assert not any(m.startswith("rubro_corregido_") for m in mot_sup)


def test_e2e_reclasifica_decathlon_id_603_y_actualiza_fecha_fin_preservando_supermercados(monkeypatch):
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
            zona_geografica TEXT DEFAULT 'Todo el país',
            canal_valido TEXT DEFAULT '',
            rail_pago TEXT DEFAULT '',
            demora_acreditacion TEXT DEFAULT '',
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

    conn.executemany(
        """
        INSERT INTO promociones (
            id, entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
            porcentaje, tope_reintegro, frecuencia_tope, medio_pago, cuotas_sin_interes,
            vigencia_detalle, fuente, fecha_fin, url_fuente, estado_auditoria, activa,
            clave_externa, url_fuente_es_generica, exclusiones_habituales_super, exclusiones_habituales_texto
        ) VALUES (?, 'Banco Supervielle', 'Banco', 'Cartera General', 'Supermercados', ?, 'Todos los días',
                  ?, ?, 'Por mes', 'Tarjeta de Crédito', ?, ?, 'Portal Supervielle', ?,
                  'https://www.supervielle.com.ar/personas/beneficios', ?, 1, '', 1, 1, ?)
        """,
        [
            (
                603, "Decathlon", 0, 0, 6, "6 cuotas sin interés en Decathlon", "",
                "Verificada_parcial", apt.EXCLUSIONES_HABITUALES_SUPER_TEXTO,
            ),
            (
                604, "Decathlon Online", 0, 0, 6, "6 cuotas sin interés en Decathlon Online", "2027-03-31",
                "Verificada_parcial", apt.EXCLUSIONES_HABITUALES_SUPER_TEXTO,
            ),
            (
                579, "ChangoMás", 0, 0, 3, "3 cuotas sin interés todos los días en Changomás", "2027-01-31",
                "Verificada", apt.EXCLUSIONES_HABITUALES_SUPER_TEXTO,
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

    ok_sv, msg_sv, payload_sv = apt._parsear_supervielle_directo(
        html_text=HTML_SUPERVIELLE_BENTO_Y_FLIGHT,
        hoy_iso="2026-12-22",
    )
    assert ok_sv

    feeds_test = [
        {
            "entidad": "Banco Supervielle",
            "tipo_entidad": "Banco",
            "nombre": "Banco Supervielle Beneficios",
            "url": "https://www.supervielle.com.ar/personas/beneficios",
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
        patch.object(apt, "consultar_portal_oficial", return_value=(True, msg_sv, payload_sv)),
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
    rows = {
        r["id"]: dict(r)
        for r in conn.execute(
            "SELECT id, comercio, rubro, fecha_fin, estado_auditoria, "
            "exclusiones_habituales_super, exclusiones_habituales_texto "
            "FROM promociones WHERE id IN (603, 604, 579)"
        ).fetchall()
    }

    # id=603 Decathlon: reclasificado a Deportes y Calzado, fecha_fin 2027-03-31 y promovido a Verificada
    assert rows[603]["rubro"] == "Deportes y Calzado"
    assert rows[603]["fecha_fin"] == "2027-03-31"
    assert rows[603]["estado_auditoria"] == "Verificada"
    assert rows[603]["exclusiones_habituales_super"] == 0
    assert rows[603]["exclusiones_habituales_texto"] == ""

    # id=604 Decathlon Online (no tocada por el feed): corregida vía pasada 5c
    assert rows[604]["rubro"] == "Deportes y Calzado"
    assert rows[604]["exclusiones_habituales_super"] == 0

    # id=579 ChangoMás: supermercado real intacto
    assert rows[579]["rubro"] == "Supermercados"
    assert rows[579]["exclusiones_habituales_super"] == 1
