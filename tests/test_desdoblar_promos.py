"""Tests unitarios para el desdoble de promos agrupadas e idempotencia pre-UPSERT."""

import sqlite3
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import actualizar_promos_turso as apt  # noqa: E402


class TestDesdoblarPromosAgrupadas(unittest.TestCase):
    def test_desdobla_hoyts_y_yenny_con_rubro_id_y_trazabilidad_url(self):
        promo_agrupada = {
            "id": 109,
            "entidad": "Banco Macro",
            "tipo_entidad": "Banco",
            "segmento": "Cartera General",
            "rubro": "Cines, Librerías y Ocio",
            "comercio": "Hoyts / Yenny",
            "dias_semana": "Viernes, Sábado",
            "porcentaje": 50,
            "tope_reintegro": 15000,
            "frecuencia_tope": "Por mes",
            "medio_pago": "Crédito Macro + MODO",
            "cuotas_sin_interes": 3,
            "vigencia_detalle": "2x1 en cine y reintegro en librerías",
            "fecha_fin": "2027-01-31",
            "url_fuente": "https://www.macro.com.ar/beneficios",
        }

        desdobladas = apt.desdoblar_promos_agrupadas([promo_agrupada])

        self.assertEqual(len(desdobladas), 2)
        por_comercio = {p["comercio"]: p for p in desdobladas}
        self.assertEqual(set(por_comercio.keys()), {"Hoyts", "Yenny"})

        hoyts = por_comercio["Hoyts"]
        yenny = por_comercio["Yenny"]

        # Reasignación explícita de rubro por comercio
        self.assertEqual(hoyts["rubro"], "Cine")
        self.assertEqual(yenny["rubro"], "Librería")

        # Herencia completa de campos del registro original
        for fila in (hoyts, yenny):
            self.assertEqual(fila["entidad"], "Banco Macro")
            self.assertEqual(fila["dias_semana"], "Viernes, Sábado")
            self.assertEqual(fila["porcentaje"], 50)
            self.assertEqual(fila["tope_reintegro"], 15000)
            self.assertEqual(fila["vigencia_detalle"], "2x1 en cine y reintegro en librerías")
            self.assertEqual(fila["fecha_fin"], "2027-01-31")
            self.assertEqual(fila["medio_pago"], "Crédito Macro + MODO")
            self.assertEqual(fila["url_fuente"], "https://www.macro.com.ar/beneficios")
            self.assertTrue(fila["url_fuente_es_generica"])
            self.assertEqual(fila["id_origen"], 109)

        # Trazabilidad auxiliar sin inventar URLs profundas del banco
        self.assertEqual(hoyts["url_comercio_oficial"], "https://www.cinemarkhoyts.com.ar/")
        self.assertEqual(yenny["url_comercio_oficial"], "https://www.yenny-elateneo.com/")

        # IDs deterministas distintos derivados del original + comercio
        self.assertNotEqual(hoyts["id"], yenny["id"])
        self.assertTrue(str(hoyts["id"]).startswith("109::hoyts::"))
        self.assertTrue(str(yenny["id"]).startswith("109::yenny::"))
        self.assertEqual(hoyts["clave_externa"], hoyts["id"])
        self.assertEqual(yenny["clave_externa"], yenny["id"])

        # Preparar para guardado preserva los rubros Cine y Librería
        hoyts_listo = apt.preparar_promo_para_guardado(hoyts, hoy_iso="2026-12-20")
        yenny_listo = apt.preparar_promo_para_guardado(yenny, hoy_iso="2026-12-20")
        self.assertIsNotNone(hoyts_listo)
        self.assertIsNotNone(yenny_listo)
        assert hoyts_listo is not None and yenny_listo is not None
        self.assertEqual(hoyts_listo["rubro"], "Cine")
        self.assertEqual(yenny_listo["rubro"], "Librería")

    def test_desdobla_ypf_axion_shell_y_hereda_datos_y_rubro_combustibles(self):
        promo = {
            "id": 4,
            "entidad": "Banco Macro",
            "rubro": "Otros",
            "comercio": "YPF / Axion / Shell",
            "dias_semana": "Miércoles",
            "porcentaje": 25,
            "tope_reintegro": 15000,
            "vigencia_detalle": "Miércoles con MODO",
            "fecha_fin": "2027-02-28",
            "medio_pago": "QR MODO con Visa Signature",
            "url_fuente": "https://www.macro.com.ar/beneficios",
        }

        desdobladas = apt.desdoblar_promos_agrupadas([promo])

        self.assertEqual(len(desdobladas), 3)
        self.assertEqual(
            [p["comercio"] for p in desdobladas],
            ["YPF", "Axion Energy", "Shell"],
        )
        ids = [p["id"] for p in desdobladas]
        self.assertEqual(len(set(ids)), 3)

        dominios_esperados = {
            "YPF": "https://www.ypf.com/",
            "Axion Energy": "https://www.axionenergy.com/",
            "Shell": "https://www.shell.com.ar/",
        }
        for fila in desdobladas:
            self.assertEqual(fila["rubro"], "Combustibles")
            self.assertEqual(fila["entidad"], "Banco Macro")
            self.assertEqual(fila["dias_semana"], "Miércoles")
            self.assertEqual(fila["porcentaje"], 25)
            self.assertEqual(fila["tope_reintegro"], 15000)
            self.assertEqual(fila["vigencia_detalle"], "Miércoles con MODO")
            self.assertEqual(fila["fecha_fin"], "2027-02-28")
            self.assertEqual(fila["medio_pago"], "QR MODO con Visa Signature")
            self.assertEqual(fila["url_fuente"], "https://www.macro.com.ar/beneficios")
            self.assertTrue(fila["url_fuente_es_generica"])
            self.assertEqual(fila["url_comercio_oficial"], dominios_esperados[fila["comercio"]])

    def test_supermercados_fallback_rubro_original_y_contexto_puma(self):
        promos = [
            {
                "id": 20,
                "entidad": "Banco Galicia",
                "rubro": "Otros",
                "comercio": "Carrefour / Coto / Día",
                "porcentaje": 20,
                "url_fuente": "https://www.galicia.ar/personas/promociones/super-especifica",
            },
            {
                "id": 21,
                "entidad": "Banco Galicia",
                "rubro": "Indumentaria y Shoppings",
                "comercio": "Hoyts / Tienda Boutique Inexistente",
                "porcentaje": 15,
                "url_fuente": "https://www.galicia.ar/personas/promociones",
            },
            {
                "id": 22,
                "entidad": "Banco Galicia",
                "rubro": "Combustibles",
                "comercio": "Shell / Puma",
                "porcentaje": 25,
                "url_fuente": "https://www.galicia.ar/personas/promociones",
            },
            {
                "id": 23,
                "entidad": "Banco Galicia",
                "rubro": "Deportes y Calzado",
                "comercio": "Dexter / Puma",
                "porcentaje": 20,
                "url_fuente": "https://www.galicia.ar/personas/promociones",
            },
        ]

        res = apt.desdoblar_promos_agrupadas(promos)

        supers = [p for p in res if p.get("id_origen") == 20]
        self.assertEqual([p["comercio"] for p in supers], ["Carrefour", "Coto", "Supermercados Día"])
        for p in supers:
            self.assertEqual(p["rubro"], "Supermercados")
            # URL específica de promo: no es genérica y conserva la URL original intacta
            self.assertFalse(p["url_fuente_es_generica"])
            self.assertEqual(p["url_fuente"], "https://www.galicia.ar/personas/promociones/super-especifica")
            self.assertEqual(p["url_comercio_oficial"], "")

        mix = {p["comercio"]: p for p in res if p.get("id_origen") == 21}
        self.assertEqual(mix["Hoyts"]["rubro"], "Cine")
        self.assertEqual(mix["Tienda Boutique Inexistente"]["rubro"], "Indumentaria y Shoppings")
        self.assertEqual(mix["Tienda Boutique Inexistente"]["url_comercio_oficial"], "")

        puma_comb = next(p for p in res if p.get("id_origen") == 22 and p["comercio"] == "Puma")
        puma_dep = next(p for p in res if p.get("id_origen") == 23 and p["comercio"] == "Puma")
        self.assertEqual(puma_comb["rubro"], "Combustibles")
        self.assertEqual(puma_dep["rubro"], "Deportes y Calzado")

    def test_preserva_promos_genericas_y_barras_no_separadoras(self):
        casos_no_desdoblar = [
            ("Universidades / Facu", "Educación"),
            ("Marcas de Moda", "Indumentaria y Shoppings"),
            ("Marcas de Moda / Indumentaria", "Indumentaria y Shoppings"),
            ("Open 24/7", "Comercios de Barrio"),
            ("Carrefour 6 cuotas s/i", "Supermercados"),
            ("Promo 2x1 c/u", "Gastronomía"),
            ("Descuento y/o reintegro", "Otros"),
            ("Shell (App Shell Box / MODO)", "Combustibles"),
            ("Restaurantes / Bares / Cafeterías", "Gastronomía"),
        ]

        for idx, (comercio, rubro) in enumerate(casos_no_desdoblar, start=1):
            with self.subTest(comercio=comercio):
                entrada = {
                    "id": idx,
                    "entidad": "Banco Ciudad",
                    "rubro": rubro,
                    "comercio": comercio,
                    "dias_semana": "Todos los días",
                    "porcentaje": 20,
                    "tope_reintegro": 10000,
                    "medio_pago": "Tarjeta / Buepp",
                    "url_fuente": "https://www.bancociudad.com.ar/beneficios/",
                }
                salida = apt.desdoblar_promos_agrupadas([entrada])
                self.assertEqual(len(salida), 1)
                self.assertEqual(salida[0]["comercio"], comercio)
                self.assertEqual(salida[0]["rubro"], rubro)
                self.assertEqual(salida[0]["id"], idx)

    def test_ignora_cola_generica_en_grupo_mixto_y_mantiene_24_7_en_grupo(self):
        promos = [
            {
                "id": 106,
                "entidad": "ICBC",
                "rubro": "Indumentaria y Shoppings",
                "comercio": "Unicenter / Alto Palermo / Patio Bullrich / Marcas de Moda",
                "porcentaje": 30,
                "url_fuente": "https://www.beneficios.icbc.com.ar/",
            },
            {
                "id": 107,
                "entidad": "Banco Santander",
                "rubro": "Farmacias y Perfumerías",
                "comercio": "Farmacia 24/7 / Farmacity",
                "porcentaje": 25,
                "url_fuente": "https://www.santander.com.ar/banco/online/personas/beneficios",
            },
            {
                "id": 108,
                "entidad": "Banco Macro",
                "rubro": "Supermercados",
                "comercio": "Carrefour / Coto / Jumbo (Canje Macro Premia)",
                "porcentaje": 30,
                "vigencia_detalle": "Miércoles",
                "url_fuente": "https://www.macro.com.ar/beneficios",
            },
        ]

        res = apt.desdoblar_promos_agrupadas(promos)

        icbc = [p["comercio"] for p in res if p.get("id_origen") == 106]
        self.assertEqual(icbc, ["Unicenter", "Alto Palermo", "Patio Bullrich"])

        santander = [p["comercio"] for p in res if p.get("id_origen") == 107]
        self.assertEqual(santander, ["Farmacia 24/7", "Farmacity"])

        macro = [p for p in res if p.get("id_origen") == 108]
        self.assertEqual([p["comercio"] for p in macro], ["Carrefour", "Coto", "Jumbo"])
        for p in macro:
            self.assertIn("Canje Macro Premia", p["vigencia_detalle"])

    def test_idempotencia_en_reruns_de_funcion_y_sin_duplicados(self):
        entrada = [
            {
                "entidad": "Banco Macro",
                "rubro": "Cines, Librerías y Ocio",
                "comercio": "Hoyts / Yenny",
                "dias_semana": "Viernes",
                "porcentaje": 50,
                "tope_reintegro": 15000,
                "medio_pago": "Crédito Macro",
                "fecha_fin": "2027-01-31",
                "url_fuente": "https://www.macro.com.ar/beneficios",
            },
            {
                "entidad": "Banco Nación",
                "rubro": "Combustibles",
                "comercio": "YPF / Axion / Shell / YPF",
                "dias_semana": "Viernes, Sábado, Domingo",
                "porcentaje": 25,
                "tope_reintegro": 20000,
                "medio_pago": "MODO BNA+",
                "fecha_fin": "2027-01-31",
                "url_fuente": "https://semananacion.com.ar/semananacion",
            },
        ]

        corrida_1 = apt.desdoblar_promos_agrupadas(entrada)
        corrida_2 = apt.desdoblar_promos_agrupadas(entrada)
        reaplicada = apt.desdoblar_promos_agrupadas(corrida_1)
        duplicada = apt.desdoblar_promos_agrupadas(entrada + entrada)

        self.assertEqual(len(corrida_1), 5)  # 2 + 3 (YPF repetido deduplicado)
        self.assertEqual([p["id"] for p in corrida_1], [p["id"] for p in corrida_2])
        self.assertEqual([p["id"] for p in corrida_1], [p["id"] for p in reaplicada])
        self.assertEqual([p["id"] for p in corrida_1], [p["id"] for p in duplicada])


class TestIdempotenciaUpsertTursoDesdoblado(unittest.TestCase):
    @staticmethod
    def _crear_db_memoria() -> sqlite3.Connection:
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
                fuente TEXT DEFAULT '',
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
                url_comercio_oficial TEXT DEFAULT ''
            )
            """
        )
        return conn

    def test_dos_corridas_consecutivas_no_duplican_y_desdoblan_antes_del_upsert(self):
        conn = self._crear_db_memoria()
        try:
            feeds_prueba = [
                {
                    "entidad": "Banco Macro",
                    "tipo_entidad": "Banco",
                    "nombre": "Banco Macro Beneficios",
                    "url": "https://www.macro.com.ar/beneficios",
                },
            ]
            promos_feed = [
                {
                    "entidad": "Banco Macro",
                    "tipo_entidad": "Banco",
                    "segmento": "Cartera General",
                    "rubro": "Cines, Librerías y Ocio",
                    "comercio": "Hoyts / Yenny",
                    "dias_semana": "Viernes",
                    "porcentaje": 50,
                    "tope_reintegro": 15000,
                    "frecuencia_tope": "Por mes",
                    "medio_pago": "Crédito Macro + MODO",
                    "cuotas_sin_interes": 0,
                    "vigencia_detalle": "2x1 cine + librerías",
                    "fuente": "API PlayDigital",
                    "fecha_fin": "2027-12-31",
                    "url_fuente": "https://www.macro.com.ar/beneficios",
                    "solo_actualizar_si_no_es_modo": False,
                },
                {
                    "entidad": "Banco Macro",
                    "tipo_entidad": "Banco",
                    "segmento": "Cartera General",
                    "rubro": "Combustibles",
                    "comercio": "YPF / Axion / Shell",
                    "dias_semana": "Miércoles",
                    "porcentaje": 25,
                    "tope_reintegro": 12000,
                    "frecuencia_tope": "Por mes",
                    "medio_pago": "QR MODO",
                    "cuotas_sin_interes": 0,
                    "vigencia_detalle": "Miércoles combustibles",
                    "fuente": "API PlayDigital",
                    "fecha_fin": "2027-12-31",
                    "url_fuente": "https://www.macro.com.ar/beneficios",
                    "solo_actualizar_si_no_es_modo": False,
                },
                {
                    "entidad": "Banco Macro",
                    "tipo_entidad": "Banco",
                    "segmento": "Cartera General",
                    "rubro": "Educación",
                    "comercio": "Universidades / Facu",
                    "dias_semana": "Todos los días",
                    "porcentaje": 20,
                    "tope_reintegro": 10000,
                    "frecuencia_tope": "Por mes",
                    "medio_pago": "Tarjeta Macro",
                    "cuotas_sin_interes": 3,
                    "vigencia_detalle": "Cuotas en universidades",
                    "fuente": "API PlayDigital",
                    "fecha_fin": "2027-12-31",
                    "url_fuente": "https://www.macro.com.ar/beneficios",
                    "solo_actualizar_si_no_es_modo": False,
                },
            ]

            def fake_turso_query(pipeline_url, auth_token, sql, params=()):
                rows = conn.execute(sql, params).fetchall()
                return [dict(r) for r in rows]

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

            def ejecutar_corrida():
                with (
                    patch.object(apt, "FEEDS_OFICIALES", feeds_prueba),
                    patch.object(apt, "PROMOS_CURADAS_PATH", ""),
                    patch.object(apt, "turso_query", side_effect=fake_turso_query),
                    patch.object(apt, "turso_execute_pipeline", side_effect=fake_turso_pipeline),
                    patch.object(apt, "obtener_promos_modo", return_value=([], "")),
                    patch.object(apt, "consultar_portal_oficial", return_value=(True, "OK", "payload")),
                    patch.object(apt, "parsear_promos_con_gemini", return_value=[dict(p) for p in promos_feed]),
                    patch.object(apt, "_reclasificar_otros_con_claude", side_effect=lambda x: x),
                    patch.object(apt, "limpiar_cache_render", return_value=True),
                    patch.object(apt, "enviar_notificacion_telegram", return_value=False),
                    patch.object(apt.time, "sleep"),
                ):
                    return apt.ejecutar_actualizacion_turso(
                        turso_url="libsql://fake.turso.io",
                        turso_token="fake-token",
                    )

            # Corrida 1: inserta 6 filas (2 Hoyts/Yenny + 3 YPF/Axion/Shell + 1 genérica)
            res1 = ejecutar_corrida()
            self.assertEqual(res1["insertadas"], 6)
            self.assertEqual(res1["actualizadas"], 0)

            filas_1 = [dict(r) for r in conn.execute("SELECT * FROM promociones ORDER BY id").fetchall()]
            self.assertEqual(len(filas_1), 6)
            por_comercio = {r["comercio"]: r for r in filas_1}
            self.assertEqual(
                set(por_comercio.keys()),
                {"Hoyts", "Yenny", "YPF", "Axion Energy", "Shell", "Universidades / Facu"},
            )
            self.assertEqual(por_comercio["Hoyts"]["rubro"], "Cine")
            self.assertEqual(por_comercio["Yenny"]["rubro"], "Librería")
            self.assertEqual(por_comercio["YPF"]["rubro"], "Combustibles")
            self.assertEqual(por_comercio["Axion Energy"]["rubro"], "Combustibles")
            self.assertEqual(por_comercio["Shell"]["rubro"], "Combustibles")
            self.assertEqual(por_comercio["Universidades / Facu"]["rubro"], "Educación")
            self.assertEqual(por_comercio["Hoyts"]["url_fuente"], "https://www.macro.com.ar/beneficios")
            self.assertEqual(por_comercio["Hoyts"]["url_fuente_es_generica"], 1)
            self.assertEqual(por_comercio["Hoyts"]["url_comercio_oficial"], "https://www.cinemarkhoyts.com.ar/")
            self.assertTrue(bool(por_comercio["Hoyts"]["clave_externa"]))

            # Corrida 2 (re-run idéntico): 0 inserciones nuevas, 6 actualizaciones in-place
            res2 = ejecutar_corrida()
            self.assertEqual(res2["insertadas"], 0)
            self.assertEqual(res2["actualizadas"], 6)

            filas_2 = [dict(r) for r in conn.execute("SELECT * FROM promociones ORDER BY id").fetchall()]
            self.assertEqual(len(filas_2), 6)
            self.assertEqual([r["id"] for r in filas_1], [r["id"] for r in filas_2])
            self.assertEqual(
                [r["clave_externa"] for r in filas_1],
                [r["clave_externa"] for r in filas_2],
            )
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
