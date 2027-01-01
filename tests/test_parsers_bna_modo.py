"""Tests unitarios para parsers directos de Banco Nación y MODO en actualizar_promos_turso."""

from datetime import date
import json
from unittest.mock import MagicMock

import actualizar_promos_turso as apt


def _mock_response(status_code=200, json_data=None, text=""):
    resp = MagicMock()
    resp.status_code = status_code
    resp.ok = 200 <= status_code < 300
    resp.text = text
    resp.json.return_value = json_data
    return resp


class TestParserBancoNacion:
    def test_consultar_bna_api_y_parsear_sin_slugs_entre_parentesis(self, monkeypatch):
        fin_iso = f"{date.today().year + 1}-12-31"
        fin_futuro = f"{fin_iso}T23:59:59Z"
        payload_bna = [
            {
                "promotionTitle": "ChangoMás",
                "name": "supermercados-changomas-miercoles-2026",
                "categories": [{"label": "Supermercados"}],
                "incentive": {"discount": {"value": 30, "cashbackLimit": 12000}},
                "activeDays": ["WE"],
                "endDate": fin_futuro,
            },
            {
                "promotionTitle": "YPF",
                "name": "combustibles-ypf-bna-mas",
                "categories": [{"label": "Combustibles"}],
                "incentive": {"discount": {"value": 25, "cashbackLimit": 15000}},
                "activeDays": ["MO", "TU", "WE", "TH", "FR", "SA", "SU"],
                "endDate": fin_futuro,
            },
            {
                # Sin promotionTitle: debe usar el slug limpio sin paréntesis
                "promotionTitle": "",
                "name": "farmacity-viernes",
                "categories": [{"label": "Farmacias"}],
                "incentive": {"discount": {"value": 20, "cashbackLimit": None}},
                "activeDays": ["FR"],
                "endDate": fin_futuro,
            },
            {
                # Porcentaje 0: debe ignorarse
                "promotionTitle": "Sin Descuento",
                "name": "sin-descuento-slug",
                "categories": [{"label": "Otros"}],
                "incentive": {"discount": {"value": 0, "cashbackLimit": 5000}},
                "activeDays": ["MO"],
                "endDate": fin_futuro,
            },
        ]

        monkeypatch.setattr(
            apt.requests,
            "get",
            lambda *args, **kwargs: _mock_response(200, json_data=payload_bna),
        )

        ok, msg, texto_bna = apt._consultar_bna_api(limit_total=25)
        assert ok is True
        assert "3 promos" in msg
        # Ninguna línea generada debe contener slugs entre paréntesis
        for linea in texto_bna.splitlines():
            assert "(" not in linea and ")" not in linea
            assert "supermercados-changomas" not in linea
            assert "combustibles-ypf" not in linea

        promos = apt._parsear_bna_directo(
            entidad="Banco Nación",
            tipo_entidad="Banco",
            url_fuente="https://semananacion.com.ar/semananacion",
            texto_web=texto_bna,
            hoy_iso="2026-12-18",
        )

        assert len(promos) == 3

        por_comercio = {p["comercio"]: p for p in promos}
        assert set(por_comercio.keys()) == {"ChangoMás", "YPF", "Farmacity Viernes"}
        for nombre in por_comercio:
            assert "(" not in nombre and ")" not in nombre

        chango = por_comercio["ChangoMás"]
        assert chango["porcentaje"] == 30
        assert chango["tope_reintegro"] == 12000
        assert chango["dias_semana"] == "Miércoles"
        assert chango["rubro"] == "Supermercados"
        assert chango["fecha_fin"] == fin_iso
        assert chango["fuente"] == "API BNA"

        ypf = por_comercio["YPF"]
        assert ypf["porcentaje"] == 25
        assert ypf["tope_reintegro"] == 15000
        assert ypf["dias_semana"] == "Todos los días"
        assert ypf["rubro"] == "Combustibles"

        farma = por_comercio["Farmacity Viernes"]
        assert farma["porcentaje"] == 20
        assert farma["tope_reintegro"] == 0
        assert farma["dias_semana"] == "Viernes"
        assert farma["rubro"] == "Farmacias y Perfumerías"

    def test_parsear_bna_directo_topes_con_puntos_cuotas_vencidas_y_dedup(self):
        texto = "\n".join([
            "- Coto [Supermercados]: 30% de descuento y 3 cuotas sin interés | Tope $15.000 | Miércoles | hasta 2026-12-31 | Banco Nación",
            # Duplicado exacto (mismo comercio, pct, cuotas, tope) -> debe deduplicarse
            "- coto [Supermercados]: 30% de descuento y 3 cuotas sin interés | Tope $15.000 | Miércoles | hasta 2026-12-31 | Banco Nación",
            # Vencida respecto a hoy_iso -> debe filtrarse
            "- Carrefour [Supermercados]: 25% de descuento | Tope $10.000 | Jueves | hasta 2026-11-30 | Banco Nación",
            # Porcentaje fuera de rango (>80%) -> debe filtrarse
            "- Promo Inválida [Otros]: 90% de descuento | Tope $5.000 | Lunes | hasta 2026-12-31 | Banco Nación",
            # Sin tope y múltiples días
            "- Shell [Combustibles]: 20% de descuento | Lunes, Viernes | hasta 2027-01-15 | Banco Nación",
        ])

        promos = apt._parsear_bna_directo(
            entidad="Banco Nación",
            tipo_entidad="Banco",
            url_fuente="https://semananacion.com.ar/semananacion",
            texto_web=texto,
            hoy_iso="2026-12-18",
        )

        assert len(promos) == 2

        coto = promos[0]
        assert coto["comercio"] == "Coto"
        assert "(" not in coto["comercio"]
        assert coto["porcentaje"] == 30
        assert coto["tope_reintegro"] == 15000
        assert coto["cuotas_sin_interes"] == 3
        assert coto["dias_semana"] == "Miércoles"
        assert coto["rubro"] == "Supermercados"

        shell = promos[1]
        assert shell["comercio"] == "Shell"
        assert shell["porcentaje"] == 20
        assert shell["tope_reintegro"] == 0
        assert shell["dias_semana"] == "Lunes, Viernes"
        assert shell["rubro"] == "Combustibles"
        assert shell["fecha_fin"] == "2027-01-15"


class TestParserMODO:
    def test_consultar_modo_api_y_parsear_modo_directo(self, monkeypatch):
        payload_modo = {
            "slots": [
                {
                    "cards": [
                        {
                            "card_id": "c1",
                            "card": {
                                "validity_place": "changomas",
                                "benefit": "30% de reintegro",
                            },
                            "benefit": {"name": "slug-changomas-web"},
                        },
                        {
                            # Duplicado por card_id -> ignorado
                            "card_id": "c1",
                            "card": {
                                "validity_place": "changomas",
                                "benefit": "30% de reintegro",
                            },
                            "benefit": {"name": "slug-changomas-web"},
                        },
                        {
                            "card_id": "c2",
                            "card": {
                                "validity_place": "Farmacity",
                                "benefit": "25% OFF y 3 cuotas sin interés",
                            },
                            "benefit": {"name": "farmacity-promo-2026"},
                        },
                        {
                            # Fallback a benefit.name cuando falta validity_place
                            "card_id": "c3",
                            "card": {
                                "validity_place": "",
                                "benefit": "20% de reintegro en combustible",
                            },
                            "benefit": {"name": "YPF"},
                        },
                    ]
                }
            ]
        }

        monkeypatch.setattr(
            apt.requests,
            "get",
            lambda *args, **kwargs: _mock_response(200, json_data=payload_modo),
        )

        ok, msg, texto_modo = apt._consultar_modo_api(limit_total=50)
        assert ok is True
        assert "3 promos" in msg

        promos = apt._parsear_modo_directo(
            entidad="MODO",
            tipo_entidad="Billetera",
            url_fuente="https://www.modo.com.ar/promos",
            texto_web=texto_modo,
        )

        assert len(promos) == 3
        por_comercio = {p["comercio"]: p for p in promos}
        assert set(por_comercio.keys()) == {"ChangoMás", "Farmacity", "YPF"}

        for p in promos:
            assert "(" not in p["comercio"] and ")" not in p["comercio"]
            assert p["fuente"] == "API MODO"
            assert p["medio_pago"] == "MODO"
            assert p["tope_reintegro"] == 0
            assert p["dias_semana"] == "Todos los días"

        assert por_comercio["ChangoMás"]["porcentaje"] == 30
        assert por_comercio["ChangoMás"]["rubro"] == "Supermercados"

        assert por_comercio["Farmacity"]["porcentaje"] == 25
        assert por_comercio["Farmacity"]["cuotas_sin_interes"] == 3
        assert por_comercio["Farmacity"]["rubro"] == "Farmacias y Perfumerías"

        assert por_comercio["YPF"]["porcentaje"] == 20
        assert por_comercio["YPF"]["rubro"] == "Combustibles"

    def test_parsear_modo_directo_filtra_porcentajes_invalidos_y_deduplica(self):
        texto = "\n".join([
            "- dia: 25% de reintegro",
            "- Supermercado Dia: 25% OFF",  # alias normaliza ambos a "Supermercados Día" -> dedup
            "- Jumbo: 30% de reintegro y 6 cuotas sin interés",
            "- Sin Porcentaje: 3 cuotas sin interés",
            "- Porcentaje Alto: 95% OFF",
            "- Porcentaje Cero: 0% OFF",
        ])

        promos = apt._parsear_modo_directo(
            entidad="MODO",
            tipo_entidad="Billetera",
            url_fuente="https://www.modo.com.ar/promos",
            texto_web=texto,
        )

        assert len(promos) == 2
        assert promos[0]["comercio"] == "Supermercados Día"
        assert promos[0]["porcentaje"] == 25
        assert promos[0]["rubro"] == "Supermercados"

        assert promos[1]["comercio"] == "Jumbo"
        assert promos[1]["porcentaje"] == 30
        assert promos[1]["cuotas_sin_interes"] == 6

    def test_obtener_promos_modo_flight_stream_sintetico(self, monkeypatch):
        separador = " " + ("metadata_card_layout " * 8)
        chunk_1 = 'Banco Galicia miércoles "30% de reintegro · Carrefour · vigente hasta 2026-12-31"' + separador
        chunk_2 = separador + 'Promo general viernes "20% en Coto" y basura "50% en https://malo.com"'
        html_sintetico = (
            f"<script>self.__next_f.push([1,{json.dumps(chunk_1)}])</script>"
            f"<script>self.__next_f.push([1,{json.dumps(chunk_2)}])</script>"
        )

        monkeypatch.setattr(
            apt.requests,
            "get",
            lambda *args, **kwargs: _mock_response(200, text=html_sintetico),
        )

        promos, fuente = apt.obtener_promos_modo()

        assert fuente == "https://promoshub.modo.com.ar/promos"
        assert len(promos) == 2

        por_comercio = {p["comercio"]: p for p in promos}
        assert set(por_comercio.keys()) == {"Carrefour", "Coto"}

        carrefour = por_comercio["Carrefour"]
        assert carrefour["entidad"] == "Banco Galicia"
        assert carrefour["porcentaje"] == 30
        assert carrefour["fecha_fin"] == "2026-12-31"
        assert carrefour["dias_semana"] == "Miércoles"
        assert "(" not in carrefour["comercio"]

        coto = por_comercio["Coto"]
        assert coto["entidad"] == "MODO"
        assert coto["porcentaje"] == 20
        assert coto["dias_semana"] == "Viernes"
        assert "(" not in coto["comercio"]

    def test_parsear_promos_con_gemini_usa_parsers_directos_sin_llamar_llms(self, monkeypatch):
        def _prohibido(*args, **kwargs):
            raise AssertionError("No debe invocar Gemini ni Claude para BNA o MODO")

        monkeypatch.setattr(apt, "_parsear_promos_con_gemini_lote", _prohibido)
        monkeypatch.setattr(apt, "_llamar_claude_fallback", _prohibido)

        promos_bna = apt.parsear_promos_con_gemini(
            entidad="Banco Nación",
            tipo_entidad="Banco",
            url_fuente="https://semananacion.com.ar/semananacion",
            texto_web="- Coto [Supermercados]: 30% de descuento | Tope $12.000 | Viernes | hasta 2026-12-31 | Banco Nación",
            hoy_iso="2026-12-18",
        )
        assert len(promos_bna) == 1
        assert promos_bna[0]["comercio"] == "Coto"
        assert promos_bna[0]["porcentaje"] == 30
        assert promos_bna[0]["tope_reintegro"] == 12000

        promos_modo = apt.parsear_promos_con_gemini(
            entidad="MODO",
            tipo_entidad="Billetera",
            url_fuente="https://www.modo.com.ar/promos",
            texto_web="- Carrefour: 25% de reintegro",
            hoy_iso="2026-12-18",
        )
        assert len(promos_modo) == 1
        assert promos_modo[0]["comercio"] == "Carrefour"
        assert promos_modo[0]["porcentaje"] == 25
        assert promos_modo[0]["tope_reintegro"] == 0
