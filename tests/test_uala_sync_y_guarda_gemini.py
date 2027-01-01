"""Tests unitarios para _sync_uala_en_turso, protección de campos curados y guarda anti-Gemini en Ualá."""

from __future__ import annotations

import sqlite3
from unittest.mock import patch

import actualizar_promos_turso as apt


def _crear_db_promociones_memoria() -> sqlite3.Connection:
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
            porcentaje INTEGER,
            tope_reintegro INTEGER,
            frecuencia_tope TEXT,
            medio_pago TEXT,
            cuotas_sin_interes INTEGER,
            vigencia_detalle TEXT,
            fuente TEXT,
            activa INTEGER,
            ultima_actualizacion TEXT,
            programa_loyalty TEXT,
            url_fuente TEXT,
            estado_auditoria TEXT,
            ultima_verificacion TEXT,
            fecha_fin TEXT,
            exclusiones_criticas TEXT,
            clave_externa TEXT,
            en_revision INTEGER DEFAULT 0
        )
        """
    )
    conn.commit()
    return conn


def _ejecutar_pipeline_sqlite(conn: sqlite3.Connection, stmts):
    resultados = []
    cur = conn.cursor()
    for sql, params in stmts:
        cur.execute(sql, params)
        if cur.description:
            cols = [d[0] for d in cur.description]
            resultados.append([dict(zip(cols, row)) for row in cur.fetchall()])
        else:
            resultados.append([])
    conn.commit()
    return resultados


def _promo_uala(idx: int, **overrides) -> dict:
    base = {
        "clave_externa": f"uala_clave_{idx:02d}",
        "entidad": "Ualá",
        "tipo_entidad": "Billetera",
        "segmento": "Cartera General",
        "rubro": "Combustibles" if idx == 1 else "Otros",
        "comercio": f"Comercio Ualá {idx}",
        "dias_semana": "Lunes",
        "porcentaje": 20,
        "tope_reintegro": 6000,
        "frecuencia_tope": "$6.000 semanal",
        "medio_pago": "Tarjeta de Crédito, Tarjeta Prepaga",
        "cuotas_sin_interes": 0,
        "vigencia_detalle": "20% de reintegro — 31 de diciembre de 2027",
        "fuente": "Ualá Next.js",
        "activa": 1,
        "ultima_actualizacion": "2026-12-30 18:00:00",
        "programa_loyalty": "Reintegro",
        "url_fuente": f"https://www.uala.com.ar/promociones/comercio-{idx}",
        "estado_auditoria": "Verificada",
        "ultima_verificacion": "2026-12-30 18:00:00",
        "fecha_fin": "2027-12-31",
        "exclusiones_criticas": "Términos oficiales",
    }
    base.update(overrides)
    return base


class TestSyncUalaEnTurso:
    def test_conteo_real_insert_vs_update_y_respeto_en_revision(self, monkeypatch):
        conn = _crear_db_promociones_memoria()
        monkeypatch.setattr(
            apt,
            "turso_execute_pipeline",
            lambda url, token, stmts: _ejecutar_pipeline_sqlite(conn, stmts),
        )

        promos_10 = [_promo_uala(i) for i in range(1, 11)]

        # Corrida 1: tabla vacía -> 10 insertadas, 0 actualizadas
        ins1, upd1 = apt._sync_uala_en_turso("https://fake/v2/pipeline", "tok", promos_10)
        assert (ins1, upd1) == (10, 0)
        assert conn.execute("SELECT COUNT(*) FROM promociones").fetchone()[0] == 10

        # Corrida 2: mismas 10 filas existentes -> 0 insertadas, 10 actualizadas (sin duplicar)
        ins2, upd2 = apt._sync_uala_en_turso("https://fake/v2/pipeline", "tok", promos_10)
        assert (ins2, upd2) == (0, 10)
        assert conn.execute("SELECT COUNT(*) FROM promociones").fetchone()[0] == 10

        # Marcar 2 filas con en_revision=1 y agregar 1 promo nueva -> 1 insertada, 8 actualizadas
        conn.execute(
            "UPDATE promociones SET en_revision = 1, porcentaje = 99 WHERE clave_externa IN ('uala_clave_01', 'uala_clave_02')"
        )
        conn.commit()

        promos_11 = promos_10 + [_promo_uala(11, comercio="Nueva Ualá")]
        ins3, upd3 = apt._sync_uala_en_turso("https://fake/v2/pipeline", "tok", promos_11)
        assert (ins3, upd3) == (1, 8)
        assert conn.execute("SELECT COUNT(*) FROM promociones").fetchone()[0] == 11

        # Las filas en_revision=1 NO deben haberse modificado
        pcts_rev = [
            r[0]
            for r in conn.execute(
                "SELECT porcentaje FROM promociones WHERE clave_externa IN ('uala_clave_01', 'uala_clave_02')"
            ).fetchall()
        ]
        assert pcts_rev == [99, 99]

    def test_no_pisa_campos_curados_manualmente_y_sanea_tope_anomalo(self, monkeypatch):
        conn = _crear_db_promociones_memoria()
        monkeypatch.setattr(
            apt,
            "turso_execute_pipeline",
            lambda url, token, stmts: _ejecutar_pipeline_sqlite(conn, stmts),
        )

        # Insertar dos filas iniciales
        apt._sync_uala_en_turso(
            "https://fake/v2/pipeline",
            "tok",
            [
                _promo_uala(
                    1,
                    comercio="YPF",
                    porcentaje=10,
                    tope_reintegro=15000,
                    frecuencia_tope="Por semana",
                    vigencia_detalle="Curado manualmente: lunes 10% tope $15.000",
                    dias_semana="Lunes",
                ),
                _promo_uala(
                    2,
                    comercio="Rappi Pro",
                    porcentaje=90,
                    tope_reintegro=0,
                    frecuencia_tope="Sin tope",
                    vigencia_detalle="90% de descuento — 31 de diciembre de 2027",
                ),
            ],
        )
        # Simular tope anómalo heredado (<100) en la fila 2
        conn.execute("UPDATE promociones SET tope_reintegro = 3 WHERE clave_externa = 'uala_clave_02'")
        conn.commit()

        # Re-sincronizar con datos empobrecidos (tope=0, frecuencia=Consultar, vigencia=Vigente, dias=Consultar)
        ins, upd = apt._sync_uala_en_turso(
            "https://fake/v2/pipeline",
            "tok",
            [
                _promo_uala(
                    1,
                    comercio="YPF",
                    tope_reintegro=0,
                    frecuencia_tope="Consultar",
                    vigencia_detalle="Vigente",
                    dias_semana="Consultar",
                ),
                _promo_uala(
                    2,
                    comercio="Rappi Pro",
                    porcentaje=90,
                    tope_reintegro=0,
                    frecuencia_tope="Consultar",
                    vigencia_detalle="90% de descuento — 31 de diciembre de 2027",
                ),
            ],
        )
        assert (ins, upd) == (0, 2)

        row_ypf = dict(
            conn.execute("SELECT * FROM promociones WHERE clave_externa = 'uala_clave_01'").fetchone()
        )
        assert row_ypf["tope_reintegro"] == 15000
        assert row_ypf["frecuencia_tope"] == "Por semana"
        assert row_ypf["vigencia_detalle"] == "Curado manualmente: lunes 10% tope $15.000"
        assert row_ypf["dias_semana"] == "Lunes"

        row_rappi = dict(
            conn.execute("SELECT * FROM promociones WHERE clave_externa = 'uala_clave_02'").fetchone()
        )
        # El tope anómalo 3 sí debe quedar saneado a 0
        assert row_rappi["tope_reintegro"] == 0


class TestGuardaGeminiYOrdenHookUala:
    def test_parsear_promos_con_gemini_nunca_llama_gemini_para_uala(self, monkeypatch):
        llamadas_gemini = []
        monkeypatch.setattr(
            apt,
            "_parsear_promos_con_gemini_lote",
            lambda *a, **k: llamadas_gemini.append(a) or [{"comercio": "Compras generales", "porcentaje": 25}],
        )

        res_html = apt.parsear_promos_con_gemini(
            entidad="Ualá",
            tipo_entidad="Billetera",
            url_fuente="https://www.uala.com.ar/promociones",
            texto_web="25% en compras generales · 10% Combustible · 20% Plan Anual",
            hoy_iso="2026-12-30",
        )
        assert res_html == []
        assert llamadas_gemini == []

    def test_guarda_es_promo_uala_generica_gemini(self):
        assert apt._es_promo_uala_generica_gemini(
            {
                "entidad": "Ualá",
                "comercio": "Plan Anual",
                "fuente": "Actualización Automática Gemini",
                "clave_externa": "",
            }
        )
        assert not apt._es_promo_uala_generica_gemini(
            {
                "entidad": "Ualá",
                "comercio": "YPF",
                "fuente": "Ualá Next.js",
                "clave_externa": "uala_bc594dbf9d50aea0",
            }
        )
        assert not apt._es_promo_uala_generica_gemini(
            {
                "entidad": "Banco Galicia",
                "comercio": "Coto",
                "fuente": "Actualización Automática Gemini",
                "clave_externa": "",
            }
        )

    def test_recolectar_promos_fintech_no_hace_fetch_duplicado_para_uala(self, monkeypatch):
        urls_pedidas = []

        def fake_portal(entidad, url, timeout=10.0):
            urls_pedidas.append((entidad, url))
            return [], "sin catálogo"

        monkeypatch.setattr(apt, "_consultar_personal_pay_nextdata", lambda **k: ([], "ok"))
        monkeypatch.setattr(apt, "_consultar_portal_fintech_con_fallback", fake_portal)

        _, logs = apt.recolectar_promos_fintech(promos_curadas=[], hoy_iso="2026-12-30")
        assert all("uala.com.ar" not in u for _, u in urls_pedidas)
        assert any("Ualá (Fintech): delegada al conector dedicado Ualá Next.js" in l for l in logs)

    def test_ejecutar_actualizacion_corre_uala_una_vez_antes_de_cache_y_telegram(self):
        eventos = []
        promos_uala = [_promo_uala(i) for i in range(1, 5)]

        def fake_cargar_uala():
            eventos.append("cargar_uala")
            return promos_uala

        def fake_sync_uala(p_url, tok, promos):
            eventos.append(("sync_uala", len(promos)))
            return (0, len(promos))

        def fake_cache_clear(url):
            eventos.append("cache_clear")
            return True

        def fake_telegram(msg):
            eventos.append("telegram")
            return True

        def fake_gemini_lote(*a, **k):
            raise AssertionError("No debe llamarse a Gemini genérico para Ualá")

        feeds_solo_uala = [
            {"entidad": "Ualá", "tipo_entidad": "Billetera", "nombre": "Ualá Next.js", "url": "https://www.uala.com.ar/promociones"},
        ]

        with (
            patch.object(apt, "FEEDS_OFICIALES", feeds_solo_uala),
            patch.object(apt, "turso_execute_pipeline", return_value=[[{"total": 10}], [{"total": 0}]]),
            patch.object(apt, "turso_query", return_value=[]),
            patch.object(apt, "asegurar_columnas_promociones_turso"),
            patch.object(apt, "consultar_conteos_vigentes_turso", return_value=({"uala": 4}, {}, 4)),
            patch.object(apt, "obtener_promos_modo", return_value=([], "mock")),
            patch.object(apt, "recolectar_promos_bancos_ola1", return_value=([], [])),
            patch.object(apt, "recolectar_promos_fintech", return_value=([], [])),
            patch.object(apt, "_cargar_promos_curadas", return_value=[]),
            patch.object(apt, "_cargar_promos_uala_externas", side_effect=fake_cargar_uala),
            patch.object(apt, "_sync_uala_en_turso", side_effect=fake_sync_uala),
            patch.object(apt, "_parsear_promos_con_gemini_lote", side_effect=fake_gemini_lote),
            patch.object(apt, "_ejecutar_en_lotes"),
            patch.object(apt, "verificar_cobertura_estacional"),
            patch.object(apt, "consultar_promedio_historico_entidades", return_value={}),
            patch.object(apt, "monitorear_salud_por_fuente", return_value=[]),
            patch.object(apt, "registrar_historial_salud_entidades"),
            patch.object(apt, "limpiar_cache_render", side_effect=fake_cache_clear),
            patch.object(apt, "enviar_notificacion_telegram", side_effect=fake_telegram),
        ):
            res = apt.ejecutar_actualizacion_turso(
                turso_url="libsql://fake.turso.io",
                turso_token="fake-token",
                cache_clear_url="https://fake/cache/clear",
            )

        assert eventos.count("cargar_uala") == 1
        assert ("sync_uala", 4) in eventos
        assert eventos.index(("sync_uala", 4)) < eventos.index("cache_clear")
        assert eventos.index("cache_clear") < eventos.index("telegram")
        assert res["insertadas"] == 0
        assert res["actualizadas"] == 4
