"""Tests unitarios para _extraer_tope_texto_generico y limitAmount / Sin tope en Personal Pay."""

import json
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import actualizar_promos_turso as apt  # noqa: E402


def _armar_html_personal_pay(benefits: list[dict]) -> str:
    payload = {
        "props": {
            "pageProps": {
                "onDemandProps": {
                    "initialBenefits": {
                        "data": {
                            "benefits": benefits,
                        }
                    }
                }
            }
        }
    }
    return f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(payload)}</script>'


class TestExtraerTopeYPersonalPay(unittest.TestCase):
    def test_extraer_tope_texto_generico_reconoce_sin_tope_y_sin_limite(self):
        for texto in (
            "Sin tope de reintegro",
            "Promoción sin límite mensual",
            "Reintegro SIN LIMITE en compras",
        ):
            self.assertEqual(apt._extraer_tope_texto_generico(texto), (0, "Sin tope"))

        self.assertEqual(apt._extraer_tope_texto_generico("$15.000 por semana"), (15000, "Por semana"))
        self.assertEqual(apt._extraer_tope_texto_generico("12000"), (12000, "Por mes"))
        self.assertEqual(apt._extraer_tope_texto_generico(""), (0, "Por mes"))

    def test_personal_pay_sin_tope_limit_amount_numerico_y_none_none(self):
        benefits = [
            {
                "id": 1001,
                "title": "Farmalife",
                "discounts": "20%",
                "benefitValue": "20% de reintegro",
                "description": "Compra Online Exclusivo",
                "days": ["Todos los días"],
                "dueDate": "2027-02-28T00:00:00.000Z",
                "heading": "Farmacias",
                "limitAmount": "Sin tope",
                "limitAmountSubtitle": None,
                "legal": "",
                "levels": [{"name": "Todos los niveles"}],
                "paymentMethods": [{"name": "Tarjeta Visa Personal Pay"}],
            },
            {
                "id": 1002,
                "title": "Cooperativa Obrera",
                "discounts": "15%",
                "benefitValue": "15% de reintegro",
                "description": "Miércoles y jueves",
                "days": ["Miércoles", "Jueves"],
                "dueDate": "2027-02-28T00:00:00.000Z",
                "heading": "Supermercado",
                "limitAmount": 15000,
                "limitAmountSubtitle": None,
                "legal": "",
                "levels": [{"name": "Nivel 3"}],
                "paymentMethods": [{"name": "Tarjeta Visa Personal Pay"}],
            },
            {
                "id": 1003,
                "title": "Comercio Sin Tope Informado",
                "discounts": "10%",
                "benefitValue": "10% de reintegro",
                "description": "Beneficio general",
                "days": ["Viernes"],
                "dueDate": "2027-02-28T00:00:00.000Z",
                "heading": "Otro",
                "limitAmount": None,
                "limitAmountSubtitle": None,
                "legal": "",
                "levels": [{"name": "Todos"}],
                "paymentMethods": [{"name": "QR Personal Pay"}],
            },
        ]

        fake_resp = MagicMock(ok=True, status_code=200, text=_armar_html_personal_pay(benefits))
        with patch.object(apt.requests, "get", return_value=fake_resp):
            promos, estado = apt._consultar_personal_pay_nextdata(hoy_iso="2026-12-22")

        self.assertIn("OK", estado)
        self.assertEqual(len(promos), 3)
        por_id = {p["clave_externa"]: p for p in promos}

        # 1) Sin tope: tope=0, frecuencia_tope="Sin tope", reflejado en vigencia_detalle y Verificada
        p_sin_tope = por_id["personalpay:1001"]
        self.assertEqual(p_sin_tope["tope_reintegro"], 0)
        self.assertEqual(p_sin_tope["frecuencia_tope"], "Sin tope")
        self.assertIn("Sin tope", p_sin_tope["vigencia_detalle"])
        self.assertEqual(p_sin_tope["estado_auditoria"], "Verificada")
        _, motivos_san = apt.sanear_promo_antes_de_turso(p_sin_tope)
        self.assertNotIn("tope_0_sin_confirmar_en_legales", motivos_san)
        prep_st = apt.preparar_promo_para_guardado(p_sin_tope, hoy_iso="2026-12-22")
        self.assertIsNotNone(prep_st)
        estado_st, motivos_st = apt.evaluar_veracidad_promo(prep_st, hoy_iso="2026-12-22")
        self.assertEqual(estado_st, "Verificada")
        self.assertEqual(motivos_st, [])

        # 2) limitAmount numérico sin subtitle: extrae 15000 y queda Verificada
        p_num = por_id["personalpay:1002"]
        self.assertEqual(p_num["tope_reintegro"], 15000)
        self.assertEqual(p_num["frecuencia_tope"], "Por mes")
        self.assertEqual(p_num["estado_auditoria"], "Verificada")
        prep_num = apt.preparar_promo_para_guardado(p_num, hoy_iso="2026-12-22")
        self.assertIsNotNone(prep_num)
        estado_num, _ = apt.evaluar_veracidad_promo(prep_num, hoy_iso="2026-12-22")
        self.assertEqual(estado_num, "Verificada")

        # 3) None / None: sigue en Verificada_parcial
        p_none = por_id["personalpay:1003"]
        self.assertEqual(p_none["tope_reintegro"], 0)
        self.assertEqual(p_none["frecuencia_tope"], "Por mes")
        self.assertNotIn("sin tope", p_none["vigencia_detalle"].lower())
        self.assertEqual(p_none["estado_auditoria"], "Verificada_parcial")
        prep_none = apt.preparar_promo_para_guardado(p_none, hoy_iso="2026-12-22")
        self.assertIsNotNone(prep_none)
        estado_none, _ = apt.evaluar_veracidad_promo(prep_none, hoy_iso="2026-12-22")
        self.assertEqual(estado_none, "Verificada_parcial")

    def test_e2e_update_personal_pay_sin_tope_actualiza_frecuencia_y_pasa_a_verificada(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        try:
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
                    fuente TEXT DEFAULT 'Portal Personal Pay',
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
            conn.executemany(
                """
                INSERT INTO promociones (
                    id, entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
                    porcentaje, tope_reintegro, frecuencia_tope, medio_pago,
                    cuotas_sin_interes, vigencia_detalle, fuente, activa,
                    url_fuente, fecha_fin, estado_auditoria, clave_externa, url_fuente_es_generica
                ) VALUES (?, 'Personal Pay', 'Billetera', 'Cartera General', ?, ?, 'Todos los días',
                          20, 0, 'Por mes', 'Tarjeta Visa Personal Pay', 0, ?, 'Portal Personal Pay', 1,
                          'https://www.personal.com.ar/pay/beneficios', '2027-02-28',
                          'Verificada_parcial', ?, 1)
                """,
                [
                    (777, "Farmacias y Perfumerías", "Farmalife", "Compra Online Exclusivo", "personalpay:1001"),
                    (778, "Otros", "Comercio Sin Tope Informado", "Beneficio general", "personalpay:1003"),
                ],
            )
            conn.commit()

            benefits = [
                {
                    "id": 1001,
                    "title": "Farmalife",
                    "discounts": "20%",
                    "benefitValue": "20% de reintegro",
                    "description": "Compra Online Exclusivo",
                    "days": ["Todos los días"],
                    "dueDate": "2027-02-28T00:00:00.000Z",
                    "heading": "Farmacias",
                    "limitAmount": "Sin tope",
                    "limitAmountSubtitle": None,
                    "legal": "",
                    "levels": [{"name": "Todos los niveles"}],
                    "paymentMethods": [{"name": "Tarjeta Visa Personal Pay"}],
                },
                {
                    "id": 1003,
                    "title": "Comercio Sin Tope Informado",
                    "discounts": "10%",
                    "benefitValue": "10% de reintegro",
                    "description": "Beneficio general",
                    "days": ["Todos los días"],
                    "dueDate": "2027-02-28T00:00:00.000Z",
                    "heading": "Otro",
                    "limitAmount": None,
                    "limitAmountSubtitle": None,
                    "legal": "",
                    "levels": [{"name": "Todos"}],
                    "paymentMethods": [{"name": "QR Personal Pay"}],
                },
            ]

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

            fake_resp = MagicMock(ok=True, status_code=200, text=_armar_html_personal_pay(benefits))
            with (
                patch.object(apt, "FEEDS_OFICIALES", []),
                patch.object(apt, "PROMOS_CURADAS_PATH", ""),
                patch.object(apt, "recolectar_promos_bancos_ola1", return_value=([], [])),
                patch.object(apt, "obtener_promos_modo", return_value=([], "")),
                patch.object(apt, "_consultar_portal_fintech_con_fallback", return_value=([], "skip")),
                patch.object(apt.requests, "get", return_value=fake_resp),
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
                r["id"]: dict(r)
                for r in conn.execute("SELECT * FROM promociones").fetchall()
            }
            # Fila 777: actualizada a Sin tope -> frecuencia_tope='Sin tope', vigencia incluye Sin tope, sobrevive 5b como Verificada
            self.assertEqual(filas[777]["frecuencia_tope"], "Sin tope")
            self.assertEqual(filas[777]["tope_reintegro"], 0)
            self.assertIn("Sin tope", filas[777]["vigencia_detalle"])
            self.assertEqual(filas[777]["estado_auditoria"], "Verificada")

            # Fila 778: None/None -> sigue en Verificada_parcial con frecuencia_tope='Por mes'
            self.assertEqual(filas[778]["frecuencia_tope"], "Por mes")
            self.assertEqual(filas[778]["estado_auditoria"], "Verificada_parcial")
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
