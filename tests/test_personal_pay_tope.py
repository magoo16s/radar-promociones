"""Tests unitarios para _extraer_tope_texto_generico y limitAmount / Sin tope en Personal Pay."""

import json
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


if __name__ == "__main__":
    unittest.main()
