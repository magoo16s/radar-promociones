"""Tests unitarios para paginación de Banco Galicia y baja (activa = 0) de filas vencidas."""

import sqlite3
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import actualizar_promos_turso as apt  # noqa: E402


class TestGaliciaPaginacionYLineasCompletas(unittest.TestCase):
    def test_pagina_hasta_6_y_corta_cuando_items_menor_a_25(self):
        paginas_pedidas = []

        def fake_get(url, params=None, **kwargs):
            page = params["page"]
            paginas_pedidas.append(page)
            count = 25 if page <= 3 else (10 if page == 4 else 0)
            items = [
                {
                    "id": page * 1000 + i,
                    "titulo": f"Comercio P{page} #{i}",
                    "subtitulo": "Supermercados",
                    "promocion": "20% de ahorro con tope $10.000",
                    "leyendaDiasAplicacion": "Jueves",
                    "fechaHasta": "2027-01-31T23:59:59Z",
                    "eminent": False,
                }
                for i in range(count)
            ]
            return MagicMock(ok=True, status_code=200, json=lambda: {"data": {"list": items}})

        with patch.object(apt.requests, "get", side_effect=fake_get):
            ok, msg, texto = apt._consultar_galicia_api("https://www.galicia.ar/personas/promociones")

        self.assertTrue(ok, msg)
        # Paginó 1, 2, 3 (25 c/u) y cortó en la 4 (10 < 25) sin pedir 5 ni 6
        self.assertEqual(paginas_pedidas, [1, 2, 3, 4])
        lineas = texto.splitlines()
        self.assertEqual(len(lineas), 85)
        self.assertTrue(all("| id:" in ln for ln in lineas))

        promos = apt._parsear_galicia_directo(
            "Banco Galicia",
            "Banco",
            "https://www.galicia.ar/personas/promociones",
            texto,
            hoy_iso="2026-12-22",
        )
        self.assertEqual(len(promos), 85)
        self.assertEqual(promos[-1]["url_fuente"], "https://beneficios.galicia.ar/detalle/4009")

    def test_corte_max_chars_nunca_trunca_linea_a_medias(self):
        def fake_get(url, params=None, **kwargs):
            page = params["page"]
            if page > 1:
                return MagicMock(ok=True, status_code=200, json=lambda: {"data": {"list": []}})
            items = [
                {
                    "id": 5000 + i,
                    "titulo": f"Comercio Largo Numero {i}",
                    "subtitulo": "Supermercados",
                    "promocion": "25% de ahorro con tope $15.000",
                    "leyendaDiasAplicacion": "Miércoles",
                    "fechaHasta": "2027-02-28T23:59:59Z",
                    "eminent": False,
                }
                for i in range(10)
            ]
            return MagicMock(ok=True, status_code=200, json=lambda: {"data": {"list": items}})

        with patch.object(apt.requests, "get", side_effect=fake_get):
            ok, _, texto = apt._consultar_galicia_api(
                "https://www.galicia.ar/personas/promociones",
                max_chars=350,
            )

        self.assertTrue(ok)
        self.assertLessEqual(len(texto), 350)
        lineas = texto.splitlines()
        self.assertGreaterEqual(len(lineas), 2)
        # Ninguna línea queda cortada a medias: todas terminan con | id:<digits>
        for ln in lineas:
            self.assertRegex(ln, r"\|\s*id:\d+$")


class TestBajaDeVencidasActivaCero(unittest.TestCase):
    def _crear_db_memoria(self) -> sqlite3.Connection:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            CREATE TABLE promociones (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entidad TEXT NOT NULL,
                tipo_entidad TEXT NOT NULL,
                segmento TEXT NOT NULL,
                rubro TEXT NOT NULL,
                comercio TEXT NOT NULL,
                dias_semana TEXT NOT NULL,
                porcentaje INTEGER NOT NULL,
                tope_reintegro INTEGER NOT NULL,
                frecuencia_tope TEXT NOT NULL,
                medio_pago TEXT NOT NULL,
                cuotas_sin_interes INTEGER DEFAULT 0,
                vigencia_detalle TEXT NOT NULL,
                fuente TEXT DEFAULT 'Base Inicial',
                activa INTEGER DEFAULT 1,
                ultima_actualizacion TEXT DEFAULT '',
                ultima_verificacion TEXT DEFAULT '',
                zona_geografica TEXT DEFAULT 'Todo el país',
                estado_acumulable TEXT DEFAULT 'Ver requisitos',
                detalle_acumulable TEXT DEFAULT '',
                alerta_vencimiento TEXT DEFAULT '',
                canal_valido TEXT DEFAULT '',
                rail_pago TEXT DEFAULT '',
                exclusiones_criticas TEXT DEFAULT '',
                demora_acreditacion TEXT DEFAULT '',
                url_fuente TEXT DEFAULT '',
                fecha_fin TEXT DEFAULT '',
                estado_auditoria TEXT DEFAULT 'Verificada',
                reportes_count INTEGER DEFAULT 0,
                reportes INTEGER DEFAULT 0,
                en_revision INTEGER DEFAULT 0,
                clave_externa TEXT DEFAULT '',
                url_fuente_es_generica INTEGER DEFAULT 0,
                url_comercio_oficial TEXT DEFAULT '',
                exclusiones_tags TEXT DEFAULT '',
                exclusiones_habituales_super INTEGER DEFAULT 0,
                exclusiones_habituales_texto TEXT DEFAULT ''
            )
            """
        )
        return conn

    def test_buscar_promo_existente_ignora_filas_vencidas(self):
        existentes = [
            {
                "id": 557,
                "entidad": "Banco Macro",
                "comercio": "Carrefour",
                "activa": 1,
                "estado_auditoria": "Vencida",
                "clave_externa": "",
            }
        ]
        self.assertIsNone(apt._buscar_promo_existente(existentes, "Banco Macro", "Carrefour"))

    def test_pipeline_setea_activa_0_en_vencidas_existentes_y_nuevas(self):
        conn = self._crear_db_memoria()
        try:
            conn.executemany(
                """
                INSERT INTO promociones (
                    id, entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
                    porcentaje, tope_reintegro, frecuencia_tope, medio_pago,
                    cuotas_sin_interes, vigencia_detalle, fuente, activa,
                    fecha_fin, estado_auditoria, url_fuente
                ) VALUES (?, ?, 'Banco', 'Cartera General', 'Supermercados', ?, 'Miércoles',
                          20, 10000, 'Por mes', 'QR MODO', 0, 'Promo', 'Base Inicial', ?,
                          ?, ?, 'https://www.macro.com.ar/beneficios')
                """,
                [
                    # Ya marcada Vencida con activa=1 y fecha pasada (ej. 557)
                    (557, "Banco Macro", "Vencida Con Fecha", 1, "2026-11-30", "Vencida"),
                    # Ya marcada Vencida con activa=1 y sin fecha_fin (ej. 558)
                    (558, "Banco Macro", "Vencida Sin Fecha", 1, "", "Vencida"),
                    # Recién vencida (estado Verificada + fecha_fin < hoy) -> debe quedar Vencida y activa=0
                    (570, "Banco Macro", "Recien Vencida", 1, "2025-12-01", "Verificada"),
                    # Vigente -> debe seguir activa=1 y Verificada
                    (900, "Banco Macro", "Vigente OK", 1, "2027-12-31", "Verificada"),
                ],
            )
            conn.commit()

            def fake_turso_query(pipeline_url, auth_token, sql, params=()):
                return [dict(r) for r in conn.execute(sql, params).fetchall()]

            def fake_turso_pipeline(pipeline_url, auth_token, stmts):
                resultados = []
                for sql, params in stmts:
                    sql_up = sql.strip().upper()
                    if sql_up in ("BEGIN", "COMMIT"):
                        continue
                    cur = conn.execute(sql, params)
                    if cur.description is not None:
                        cols = [d[0] for d in cur.description]
                        resultados.append([dict(zip(cols, row)) for row in cur.fetchall()])
                    else:
                        resultados.append([])
                conn.commit()
                return resultados

            with (
                patch.object(apt, "FEEDS_OFICIALES", []),
                patch.object(apt, "PROMOS_CURADAS_PATH", ""),
                patch.object(apt, "recolectar_promos_bancos_ola1", return_value=([], [])),
                patch.object(apt, "recolectar_promos_fintech", return_value=([], [])),
                patch.object(apt, "obtener_promos_modo", return_value=([], "")),
                patch.object(apt, "turso_query", side_effect=fake_turso_query),
                patch.object(apt, "turso_execute_pipeline", side_effect=fake_turso_pipeline),
                patch.object(apt, "limpiar_cache_render", return_value=True),
                patch.object(apt, "enviar_notificacion_telegram", return_value=False),
            ):
                apt.ejecutar_actualizacion_turso(
                    turso_url="libsql://fake.turso.io",
                    turso_token="fake-token",
                )

            filas = {
                r["id"]: (r["activa"], r["estado_auditoria"])
                for r in conn.execute("SELECT id, activa, estado_auditoria FROM promociones").fetchall()
            }
            self.assertEqual(filas[557], (0, "Vencida"))
            self.assertEqual(filas[558], (0, "Vencida"))
            self.assertEqual(filas[570], (0, "Vencida"))
            self.assertEqual(filas[900], (1, "Verificada"))
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
