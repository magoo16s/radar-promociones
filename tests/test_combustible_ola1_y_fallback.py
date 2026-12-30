import inspect
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import actualizar_promos_turso as apt
import api_promos
import sync_uala_next


REPO_ROOT = Path(__file__).resolve().parent.parent


class TestCombustibleUnificadoApi(unittest.TestCase):
    def test_resolver_rubros_filtro_unifica_singular_y_plural(self):
        disp_mixto = {"combustible", "combustibles", "supermercados"}
        self.assertEqual(
            api_promos._resolver_rubros_filtro("Combustible", disp_mixto),
            {"combustible", "combustibles"},
        )
        self.assertEqual(
            api_promos._resolver_rubros_filtro("Combustibles", disp_mixto),
            {"combustible", "combustibles"},
        )
        self.assertEqual(
            api_promos._resolver_rubros_filtro("nafta", disp_mixto),
            {"combustible", "combustibles"},
        )

        disp_solo_plural = {"combustibles", "supermercados"}
        self.assertEqual(
            api_promos._resolver_rubros_filtro("Combustible", disp_solo_plural),
            {"combustibles"},
        )
        self.assertEqual(
            api_promos._resolver_rubros_filtro("Combustibles", disp_solo_plural),
            {"combustibles"},
        )

        disp_solo_singular = {"combustible", "supermercados"}
        self.assertEqual(
            api_promos._resolver_rubros_filtro("Combustible", disp_solo_singular),
            {"combustible"},
        )
        self.assertEqual(
            api_promos._resolver_rubros_filtro("Combustibles", disp_solo_singular),
            {"combustible"},
        )

        # Otros rubros conservan coincidencia directa sin mezclar rubros cercanos
        self.assertEqual(
            api_promos._resolver_rubros_filtro(
                "Supermercados",
                {"supermercados", "carnicerias y granjas"},
            ),
            {"supermercados"},
        )

    def test_listar_promociones_mismo_universo_para_combustible_y_combustibles(self):
        rows = [
            {
                "id": 10,
                "entidad": "Banco Nación",
                "rubro": "Combustibles",
                "comercio": "YPF",
                "dias_semana": "Lunes",
                "porcentaje": 25,
                "tope_reintegro": 15000,
                "frecuencia_tope": "Por mes",
                "vigencia_detalle": "Todos los lunes",
                "zona_geografica": "Todo el país",
                "estado_auditoria": "Verificada",
                "en_revision": 0,
                "activa": 1,
            },
            {
                "id": 11,
                "entidad": "Ualá",
                "rubro": "Combustible",
                "comercio": "Axion Energy",
                "dias_semana": "Sábado",
                "porcentaje": 15,
                "tope_reintegro": 6000,
                "frecuencia_tope": "Por mes",
                "vigencia_detalle": "Sábados en Axion",
                "zona_geografica": "Todo el país",
                "estado_auditoria": "Verificada",
                "en_revision": 0,
                "activa": 1,
            },
            {
                "id": 12,
                "entidad": "Banco Galicia",
                "rubro": "Supermercados",
                "comercio": "Coto",
                "dias_semana": "Viernes",
                "porcentaje": 30,
                "tope_reintegro": 15000,
                "frecuencia_tope": "Por mes",
                "vigencia_detalle": "Viernes en Coto",
                "zona_geografica": "Todo el país",
                "estado_auditoria": "Verificada",
                "en_revision": 0,
                "activa": 1,
            },
        ]

        with patch.object(api_promos, "get_promos_vigentes", return_value=rows):
            res_sing = api_promos.listar_promociones(
                entidades=None,
                rubro="Combustible",
                dia=None,
                zona=None,
                solo_verificadas=False,
                excluir_pendientes=False,
                monto_simulador=0.0,
            )
            res_plur = api_promos.listar_promociones(
                entidades=None,
                rubro="Combustibles",
                dia=None,
                zona=None,
                solo_verificadas=False,
                excluir_pendientes=False,
                monto_simulador=0.0,
            )

        ids_sing = sorted(item["id"] for item in res_sing["items"])
        ids_plur = sorted(item["id"] for item in res_plur["items"])
        self.assertEqual(ids_sing, [10, 11])
        self.assertEqual(ids_plur, [10, 11])
        self.assertTrue(all(item["rubro"] == "Combustibles" for item in res_sing["items"]))
        self.assertTrue(all(item["rubro"] == "Combustibles" for item in res_plur["items"]))


class TestDryRunPatagoniaFallbackHtmlYEnRevision(unittest.TestCase):
    def test_dry_run_fuente_patagonia_matchea_ola1_y_llama_patagonia_html(self):
        fake_html_promo = {
            "entidad": "Banco Patagonia",
            "tipo_entidad": "Banco",
            "segmento": "Patagonia Singular",
            "rubro": "Gastronomía",
            "comercio": "Rapanui",
            "porcentaje": 30,
            "tope_reintegro": 20000,
            "frecuencia_tope": "Por vigencia",
            "dias_semana": "Sábado, Domingo",
            "medio_pago": "Tarjeta Banco Patagonia",
            "cuotas_sin_interes": 0,
            "vigencia_detalle": "Sábados y Domingos",
            "fecha_fin": "2026-12-31",
            "url_fuente": apt.PATAGONIA_BENEFICIOS_URL,
            "fuente": "Portal Banco Patagonia HTML",
        }
        with (
            patch.object(apt, "_consultar_playdigital_api", return_value=(False, "HTTP 403", "")) as mock_pd,
            patch.object(
                apt,
                "obtener_promos_patagonia_html",
                return_value=([fake_html_promo], "Portal Patagonia HTML · 1 promos"),
            ) as mock_pat_html,
        ):
            rc = apt.main(["--dry-run", "--fuente", "patagonia"])

        self.assertEqual(rc, 0)
        self.assertEqual(mock_pd.call_count, 1)
        self.assertEqual(mock_pat_html.call_count, 1)

    def test_dry_run_fuente_inexistente_retorna_error(self):
        rc = apt.main(["--dry-run", "--fuente", "banco_fantasma_xyz"])
        self.assertEqual(rc, 1)

    def test_consultar_portal_oficial_spa_sin_bloques_no_reporta_reglas_activas(self):
        html_spa = """
        <html>
          <head>
            <script>
              window.__STATE__ = {"promo": "30% descuento y reintegro con tope $15000 en cuotas sin interés"};
            </script>
          </head>
          <body>
            <div id="root"></div>
          </body>
        </html>
        """
        feed = {
            "entidad": "Cuenta DNI",
            "tipo_entidad": "Billetera",
            "nombre": "Cuenta DNI / Banco Provincia",
            "url": "https://www.bancoprovincia.com.ar/cuentadni/contenidos/cdniBeneficios",
        }
        with patch.object(
            apt.requests,
            "get",
            return_value=SimpleNamespace(status_code=200, text=html_spa),
        ):
            ok, estado, texto = apt.consultar_portal_oficial(feed)

        self.assertFalse(ok)
        self.assertEqual(texto, "")
        self.assertNotIn("reglas activas", estado.lower())
        self.assertIn("0 bloques html parseables", estado.lower())

    def test_consultar_portal_oficial_html_con_bloques_visibles_extrae_senales(self):
        html_real = """
        <html>
          <body>
            <article>
              <p>Todos los viernes 30% de descuento y reintegro en supermercados con tope de $15.000 por mes.</p>
            </article>
          </body>
        </html>
        """
        feed = {
            "entidad": "Portal Genérico",
            "tipo_entidad": "Banco",
            "nombre": "Portal Genérico",
            "url": "https://beneficios.ejemplo.com.ar/promos",
        }
        with patch.object(
            apt.requests,
            "get",
            return_value=SimpleNamespace(status_code=200, text=html_real),
        ):
            ok, estado, texto = apt.consultar_portal_oficial(feed)

        self.assertTrue(ok)
        self.assertIn("30% de descuento", texto)
        self.assertIn("bloques html", estado.lower())

    def test_sync_uala_next_sigue_parseando_next_data(self):
        next_payload = {
            "props": {
                "pageProps": {
                    "page": {
                        "components": [
                            {
                                "promociones": [
                                    {
                                        "brand": "Axion Energy",
                                        "previewTitle": "15% de reintegro",
                                        "mobileDate": "Vigente",
                                        "PromotionSpecs": [
                                            {
                                                "fields": {
                                                    "PromotionDate": "Hasta el 31 de diciembre de 2026",
                                                    "titularDescuento": "15%",
                                                    "PromotionCashback": "Tope $6.000 por mes",
                                                    "PromotionDays": ["Sábados"],
                                                    "promotionPayment": ["Tarjeta Ualá"],
                                                }
                                            }
                                        ],
                                        "PromotionCategory": [
                                            {"fields": {"Category": "Combustible"}}
                                        ],
                                    }
                                ]
                            }
                        ]
                    }
                }
            }
        }
        html_uala = (
            '<html><body><script id="__NEXT_DATA__" type="application/json">'
            + json.dumps(next_payload)
            + "</script></body></html>"
        )
        with patch.object(
            sync_uala_next.requests,
            "get",
            return_value=SimpleNamespace(
                text=html_uala,
                raise_for_status=lambda: None,
            ),
        ):
            promos = sync_uala_next.fetch_uala_promos()

        self.assertEqual(len(promos), 1)
        self.assertEqual(promos[0]["comercio"], "Axion Energy")
        self.assertEqual(promos[0]["porcentaje"], 15)
        self.assertEqual(promos[0]["tope_reintegro"], 6000)

    def test_en_revision_protegida_en_curadas_y_upsert_principal(self):
        self.assertTrue(apt._es_fila_en_revision({"en_revision": 1, "estado_auditoria": "Verificada"}))
        self.assertTrue(apt._es_fila_en_revision({"en_revision": 0, "estado_auditoria": "En revisión"}))
        self.assertFalse(apt._es_fila_en_revision({"en_revision": 0, "estado_auditoria": "Verificada"}))

        promo_curada = {
            "clave_externa": "curada:test:ypf",
            "entidad": "Banco Nación",
            "tipo_entidad": "Banco",
            "segmento": "Cartera General",
            "rubro": "Combustibles",
            "comercio": "YPF",
            "dias_semana": "Lunes",
            "porcentaje": 25,
            "tope_reintegro": 15000,
            "frecuencia_tope": "Por mes",
            "medio_pago": "MODO BNA+",
            "cuotas_sin_interes": 0,
            "vigencia_detalle": "Lunes en YPF",
            "fecha_fin": "2026-12-31",
            "url_fuente": "https://semananacion.com.ar/semananacion",
            "fuente": "curada",
            "estado_auditoria": "Verificada",
        }
        existentes = [
            {
                "id": 99,
                "clave_externa": "curada:test:ypf",
                "en_revision": 1,
                "estado_auditoria": "En revisión",
            }
        ]
        ids_actualizados = set()
        stmts, upd, ins = apt._construir_stmts_promos_curadas(
            promos_curadas=[promo_curada],
            existentes=existentes,
            hoy_iso="2026-12-30",
            ahora_str="30/12/2026 09:00",
            ids_actualizados=ids_actualizados,
        )
        self.assertEqual(stmts, [])
        self.assertEqual((upd, ins), (0, 0))
        self.assertIn(99, ids_actualizados)

        src = inspect.getsource(apt.ejecutar_actualizacion_turso)
        self.assertIn("COALESCE(en_revision, 0) AS en_revision", src)
        self.assertIn("WHERE id = ? AND COALESCE(en_revision, 0) = 0", src)

    def test_actualizar_lunes_sh_usa_pipeline_vigente_con_lock_y_logs(self):
        script = (REPO_ROOT / "actualizar_lunes.sh").read_text(encoding="utf-8")
        self.assertNotIn("scraper_promos.py", script)
        self.assertIn(".venv/bin/python", script)
        self.assertIn("actualizar_promos_turso.py", script)
        self.assertIn("flock -n", script)
        self.assertIn("logs/actualizar_lunes_", script)


if __name__ == "__main__":
    unittest.main()
