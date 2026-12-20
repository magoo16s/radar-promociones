"""Tests unitarios para scripts/migrar_desdoblar_base_turso.py."""

import sqlite3
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import migrar_desdoblar_base_turso as mig  # noqa: E402


def _crear_db_memoria(con_columnas_nuevas: bool = False) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    cols_extra = (
        ",\n clave_externa TEXT DEFAULT '',\n url_fuente_es_generica INTEGER DEFAULT 0,\n url_comercio_oficial TEXT DEFAULT ''"
        if con_columnas_nuevas
        else ""
    )
    conn.execute(
        f"""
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
            fecha_baja TEXT DEFAULT '',
            programa_loyalty TEXT DEFAULT 'Descuento Directo',
            zona_geografica TEXT DEFAULT 'Todo el país',
            estado_acumulable TEXT DEFAULT 'Ver requisitos',
            detalle_acumulable TEXT DEFAULT '',
            alerta_vencimiento TEXT DEFAULT '',
            canal_valido TEXT DEFAULT 'Presencial y Online',
            rail_pago TEXT DEFAULT '',
            exclusiones_criticas TEXT DEFAULT '',
            demora_acreditacion TEXT DEFAULT '',
            url_fuente TEXT DEFAULT '',
            fecha_fin TEXT DEFAULT '2027-12-31',
            estado_auditoria TEXT DEFAULT 'Verificada',
            reportes_count INTEGER DEFAULT 0,
            reportes INTEGER DEFAULT 0,
            en_revision INTEGER DEFAULT 0,
            ultima_verificacion TEXT DEFAULT ''
            {cols_extra}
        )
        """
    )
    return conn


def _poblar_promos_prueba(conn: sqlite3.Connection) -> None:
    filas = [
        # 1. Base Inicial agrupada (Cartera General) -> debe desdoblar en 2 (Hoyts [Cine], Yenny [Librería])
        (
            "Banco Macro", "Banco", "Cartera General", "Cines, Librerías y Ocio",
            "Hoyts / Yenny", "Viernes", 50, 15000, "Por mes", "Crédito Macro + MODO",
            3, "2x1 cine y librerías", "Base Inicial", 1, "https://www.macro.com.ar/beneficios",
        ),
        # 2. Universo Ampliado agrupada (Selecta, mismo banco distinto segmento) -> 3 hijas combustibles
        (
            "Banco Macro", "Banco", "Selecta", "Combustibles",
            "YPF / Axion / Shell", "Miércoles", 25, 15000, "Por mes", "QR MODO",
            0, "Miércoles Selecta", "Universo Ampliado", 1, "https://www.macro.com.ar/beneficios",
        ),
        # 3. Inclusión Social NO agrupada (barra genérica) -> NO debe desdoblar ni desactivar
        (
            "Banco Nación", "Banco", "Cartera General", "Educación",
            "Universidades / Facu", "Todos los días", 20, 10000, "Por mes", "BNA+",
            0, "Cuotas en universidades", "Inclusión Social", 1, "https://semananacion.com.ar/semananacion",
        ),
        # 4. Base Loyalty agrupada -> 2 hijas
        (
            "Banco Galicia", "Banco", "Éminent", "Supermercados",
            "Carrefour / Coto", "Jueves", 30, 20000, "Por mes", "QR MODO Éminent",
            0, "Jueves supermercados", "Base Loyalty", 1, "https://www.galicia.ar/personas/promociones",
        ),
        # 5. Actualización Automática Gemini agrupada -> 2 hijas
        (
            "BBVA", "Banco", "Cartera General", "Supermercados",
            "Jumbo / Disco", "Sábado", 20, 12000, "Por mes", "QR MODO BBVA",
            0, "Sábados supermercados", "Actualización Automática Gemini", 1, "https://www.bbva.com.ar/personas/beneficios.html",
        ),
        # 6. Fuente FUERA del alcance (API Pública MODO) agrupada -> NO tocar
        (
            "MODO", "Billetera", "Cartera General", "Supermercados",
            "Carrefour / Día", "Viernes", 20, 10000, "Por mes", "QR MODO",
            0, "Promo MODO", "API Pública MODO", 1, "https://www.modo.com.ar/promos",
        ),
        # 7. Base Inicial ya inactiva (activa = 0) -> NO tocar
        (
            "ICBC", "Banco", "Cartera General", "Combustibles",
            "YPF / Shell", "Martes", 20, 8000, "Por mes", "QR MODO ICBC",
            0, "Promo vieja", "Base Inicial", 0, "https://www.beneficios.icbc.com.ar/",
        ),
    ]
    conn.executemany(
        """
        INSERT INTO promociones (
            entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
            porcentaje, tope_reintegro, frecuencia_tope, medio_pago,
            cuotas_sin_interes, vigencia_detalle, fuente, activa, url_fuente
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        filas,
    )
    conn.commit()


class TestMigrarDesdoblarBaseTurso(unittest.TestCase):
    def _hacer_fakes_turso(self, conn: sqlite3.Connection):
        def fake_query(pipeline_url, auth_token, sql, params=()):
            rows = conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

        def fake_pipeline(pipeline_url, auth_token, stmts):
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

        return fake_query, fake_pipeline

    def test_dry_run_no_escribe_en_turso_ni_limpia_cache_y_proyecta_conteos(self):
        conn = _crear_db_memoria(con_columnas_nuevas=False)
        try:
            _poblar_promos_prueba(conn)
            fake_query, fake_pipeline = self._hacer_fakes_turso(conn)

            with (
                patch.object(mig, "turso_query", side_effect=fake_query),
                patch.object(mig, "turso_execute_pipeline", side_effect=fake_pipeline),
                patch.object(mig, "asegurar_columnas_promociones_turso") as mock_asegurar,
                patch.object(mig, "limpiar_cache_render", return_value=True) as mock_cache,
            ):
                res = mig.ejecutar_migracion(
                    turso_url="libsql://fake.turso.io",
                    turso_token="fake-token",
                    aplicar=False,
                )

            mock_asegurar.assert_not_called()
            mock_cache.assert_not_called()
            self.assertFalse(res["aplicar"])
            self.assertEqual(res["analizadas"], 5)
            self.assertEqual(res["padres_desdoblados"], 4)
            self.assertEqual(res["no_desdobladas"], 1)
            self.assertEqual(res["hijas_totales"], 9)
            self.assertEqual(res["a_insertar"], 9)
            self.assertEqual(res["a_actualizar"], 0)
            self.assertEqual(res["lotes_ejecutados"], 0)

            # Conteos antes vs proyectados después:
            # Total activas: 6 -> 6 - 4 + 9 = 11
            # Fuentes objetivo: 5 -> 5 - 4 + 9 = 10
            self.assertEqual(res["conteos_antes"]["total_activas"], 6)
            self.assertEqual(res["conteos_despues"]["total_activas"], 11)
            self.assertEqual(res["conteos_antes"]["objetivo_activas"], 5)
            self.assertEqual(res["conteos_despues"]["objetivo_activas"], 10)

            # Base de datos intacta (7 filas totales, 6 activas)
            total_db = conn.execute("SELECT COUNT(*) FROM promociones").fetchone()[0]
            activas_db = conn.execute("SELECT COUNT(*) FROM promociones WHERE activa = 1").fetchone()[0]
            self.assertEqual(total_db, 7)
            self.assertEqual(activas_db, 6)
        finally:
            conn.close()

    def test_apply_desdobla_upsert_desactiva_solo_padres_refresca_cache_y_es_idempotente(self):
        conn = _crear_db_memoria(con_columnas_nuevas=False)
        try:
            _poblar_promos_prueba(conn)
            fake_query, fake_pipeline = self._hacer_fakes_turso(conn)

            def fake_asegurar(pipeline_url, auth_token):
                cols = {r[1].lower() for r in conn.execute("PRAGMA table_info(promociones)").fetchall()}
                for col, ddl in (
                    ("clave_externa", "ALTER TABLE promociones ADD COLUMN clave_externa TEXT DEFAULT ''"),
                    ("url_fuente_es_generica", "ALTER TABLE promociones ADD COLUMN url_fuente_es_generica INTEGER DEFAULT 0"),
                    ("url_comercio_oficial", "ALTER TABLE promociones ADD COLUMN url_comercio_oficial TEXT DEFAULT ''"),
                ):
                    if col not in cols:
                        conn.execute(ddl)
                conn.commit()

            with (
                patch.object(mig, "turso_query", side_effect=fake_query),
                patch.object(mig, "turso_execute_pipeline", side_effect=fake_pipeline),
                patch.object(mig, "asegurar_columnas_promociones_turso", side_effect=fake_asegurar),
                patch.object(mig, "limpiar_cache_render", return_value=True) as mock_cache,
            ):
                res1 = mig.ejecutar_migracion(
                    turso_url="libsql://fake.turso.io",
                    turso_token="fake-token",
                    aplicar=True,
                )

            mock_cache.assert_called_once()
            self.assertTrue(res1["cache_cleared"])
            self.assertEqual(res1["conteos_antes"]["total_activas"], 6)
            self.assertEqual(res1["conteos_despues"]["total_activas"], 11)
            self.assertEqual(res1["conteos_antes"]["objetivo_activas"], 5)
            self.assertEqual(res1["conteos_despues"]["objetivo_activas"], 10)
            self.assertEqual(res1["padres_desdoblados"], 4)
            self.assertEqual(res1["hijas_totales"], 9)
            self.assertEqual(res1["a_insertar"], 9)
            self.assertEqual(res1["a_actualizar"], 0)

            # Verificar estados de filas originales:
            # Padres 1, 2, 4, 5 -> activa = 0
            # No desdoblada 3 (Universidades / Facu) -> activa = 1
            # Fuera de alcance 6 (API Pública MODO) -> activa = 1
            # Previamente inactiva 7 -> activa = 0
            estados = {
                r["id"]: r["activa"]
                for r in conn.execute("SELECT id, activa FROM promociones WHERE id <= 7").fetchall()
            }
            self.assertEqual(estados, {1: 0, 2: 0, 3: 1, 4: 0, 5: 0, 6: 1, 7: 0})

            # Verificar hijas creadas
            hijas = [
                dict(r)
                for r in conn.execute("SELECT * FROM promociones WHERE id > 7 ORDER BY id").fetchall()
            ]
            self.assertEqual(len(hijas), 9)
            por_comercio = {(h["fuente"], h["comercio"]): h for h in hijas}
            self.assertEqual(por_comercio[("Base Inicial", "Hoyts")]["rubro"], "Cine")
            self.assertEqual(por_comercio[("Base Inicial", "Yenny")]["rubro"], "Librería")
            self.assertEqual(por_comercio[("Base Inicial", "Hoyts")]["url_fuente_es_generica"], 1)
            self.assertEqual(
                por_comercio[("Base Inicial", "Hoyts")]["url_comercio_oficial"],
                "https://www.cinemarkhoyts.com.ar/",
            )
            self.assertEqual(por_comercio[("Universo Ampliado", "Axion Energy")]["rubro"], "Combustibles")
            self.assertEqual(por_comercio[("Universo Ampliado", "Axion Energy")]["segmento"], "Selecta")
            self.assertTrue(all(h["activa"] == 1 for h in hijas))
            self.assertTrue(all(bool(h["clave_externa"]) for h in hijas))

            # Segunda corrida idéntica: 0 cambios (idempotente)
            with (
                patch.object(mig, "turso_query", side_effect=fake_query),
                patch.object(mig, "turso_execute_pipeline", side_effect=fake_pipeline),
                patch.object(mig, "asegurar_columnas_promociones_turso", side_effect=fake_asegurar),
                patch.object(mig, "limpiar_cache_render", return_value=True) as mock_cache2,
            ):
                res2 = mig.ejecutar_migracion(
                    turso_url="libsql://fake.turso.io",
                    turso_token="fake-token",
                    aplicar=True,
                )

            mock_cache2.assert_called_once()
            self.assertEqual(res2["padres_desdoblados"], 0)
            self.assertEqual(res2["hijas_totales"], 0)
            self.assertEqual(res2["lotes_ejecutados"], 0)
            self.assertEqual(res2["conteos_antes"]["total_activas"], 11)
            self.assertEqual(res2["conteos_despues"]["total_activas"], 11)

            # Si se reactiva manualmente el padre #1 y se re-ejecuta --apply, hace UPDATE sin duplicar
            conn.execute("UPDATE promociones SET activa = 1 WHERE id = 1")
            conn.commit()
            with (
                patch.object(mig, "turso_query", side_effect=fake_query),
                patch.object(mig, "turso_execute_pipeline", side_effect=fake_pipeline),
                patch.object(mig, "asegurar_columnas_promociones_turso", side_effect=fake_asegurar),
                patch.object(mig, "limpiar_cache_render", return_value=True),
            ):
                res3 = mig.ejecutar_migracion(
                    turso_url="libsql://fake.turso.io",
                    turso_token="fake-token",
                    aplicar=True,
                )

            self.assertEqual(res3["padres_desdoblados"], 1)
            self.assertEqual(res3["a_insertar"], 0)
            self.assertEqual(res3["a_actualizar"], 2)
            self.assertEqual(res3["conteos_antes"]["total_activas"], 12)
            self.assertEqual(res3["conteos_despues"]["total_activas"], 11)
            total_filas_final = conn.execute("SELECT COUNT(*) FROM promociones").fetchone()[0]
            self.assertEqual(total_filas_final, 16)  # 7 originales + 9 hijas, sin duplicados
        finally:
            conn.close()

    def test_preserva_segmentos_distintos_con_mismo_banco_y_comercios(self):
        conn = _crear_db_memoria(con_columnas_nuevas=True)
        try:
            conn.executemany(
                """
                INSERT INTO promociones (
                    entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
                    porcentaje, tope_reintegro, frecuencia_tope, medio_pago,
                    cuotas_sin_interes, vigencia_detalle, fuente, activa, url_fuente
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        "Banco Macro", "Banco", "Cartera General", "Supermercados",
                        "Carrefour / Coto", "Miércoles", 20, 12000, "Por mes", "QR MODO",
                        0, "Miércoles", "Base Inicial", 1, "https://www.macro.com.ar/beneficios",
                    ),
                    (
                        "Banco Macro", "Banco", "Selecta", "Supermercados",
                        "Carrefour / Coto", "Miércoles", 30, 20000, "Por mes", "QR MODO",
                        0, "Miércoles Selecta", "Base Inicial", 1, "https://www.macro.com.ar/beneficios",
                    ),
                ],
            )
            conn.commit()
            fake_query, fake_pipeline = self._hacer_fakes_turso(conn)

            with (
                patch.object(mig, "turso_query", side_effect=fake_query),
                patch.object(mig, "turso_execute_pipeline", side_effect=fake_pipeline),
                patch.object(mig, "asegurar_columnas_promociones_turso"),
                patch.object(mig, "limpiar_cache_render", return_value=True),
            ):
                res = mig.ejecutar_migracion(
                    turso_url="libsql://fake.turso.io",
                    turso_token="fake-token",
                    aplicar=True,
                )

            self.assertEqual(res["padres_desdoblados"], 2)
            self.assertEqual(res["a_insertar"], 4)
            self.assertEqual(res["conteos_despues"]["total_activas"], 4)

            activas = [
                (r["segmento"], r["comercio"], r["porcentaje"])
                for r in conn.execute(
                    "SELECT segmento, comercio, porcentaje FROM promociones WHERE activa = 1 ORDER BY id"
                ).fetchall()
            ]
            self.assertEqual(
                activas,
                [
                    ("Cartera General", "Carrefour", 20),
                    ("Cartera General", "Coto", 20),
                    ("Selecta", "Carrefour", 30),
                    ("Selecta", "Coto", 30),
                ],
            )
        finally:
            conn.close()

    def test_parse_args_default_dry_run_y_apply(self):
        args_default = mig.parse_args([])
        self.assertFalse(args_default.apply)

        args_apply = mig.parse_args(["--apply"])
        self.assertTrue(args_apply.apply)


if __name__ == "__main__":
    unittest.main()
