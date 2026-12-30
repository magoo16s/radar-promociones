"""Tests unitarios para clasificación de Daytona (Personal Pay) y watchlist de shoppings."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import requests

import actualizar_promos_turso as apt
from scrapers import rescue_shoppings_payway as rsp
from scrapers import watchlist_payway as wp


class TestRubroDaytona:
    def test_daytona_clasifica_en_rubro_canonico_transporte_y_movilidad(self):
        assert "Transporte y Movilidad" in apt.RUBROS_VALIDOS
        assert apt.MAPA_RUBRO_POR_COMERCIO["daytona"] == "Transporte y Movilidad"
        assert apt._inferir_rubro_modo("Daytona") == "Transporte y Movilidad"
        assert apt._inferir_rubro_modo("Daytona Neumáticos") == "Transporte y Movilidad"

    def test_sanear_promo_corrige_rubro_erroneo_de_daytona_y_respeta_en_revision(self):
        for rubro_malo in ("Gastronomía", "Deportes y Calzado", "Otros", ""):
            saneada, motivos = apt.sanear_promo_antes_de_turso(
                {
                    "entidad": "Personal Pay",
                    "comercio": "Daytona",
                    "rubro": rubro_malo,
                    "porcentaje": 20,
                    "tope_reintegro": 0,
                    "vigencia_detalle": "Compra Online Exclusivo · Sin tope",
                    "fuente": "Portal Personal Pay",
                    "en_revision": 0,
                }
            )
            assert saneada["rubro"] == "Transporte y Movilidad"
            assert "rubro_corregido_transporte_daytona" in motivos

        # Respeta en_revision = 1 sin modificar rubro
        protegida, motivos_rev = apt.sanear_promo_antes_de_turso(
            {
                "entidad": "Personal Pay",
                "comercio": "Daytona",
                "rubro": "Gastronomía",
                "porcentaje": 15,
                "en_revision": 1,
            }
        )
        assert protegida["rubro"] == "Gastronomía"
        assert motivos_rev == ["en_revision_protegida"]

    def test_personal_pay_nextdata_clasifica_daytona_sin_caer_en_otros(self, monkeypatch):
        nd = {
            "props": {
                "pageProps": {
                    "onDemandProps": {
                        "initialBenefits": {
                            "data": {
                                "benefits": [
                                    {
                                        "id": 9497,
                                        "title": "Daytona",
                                        "heading": "Otro",
                                        "discounts": "15%",
                                        "benefitValue": "15% de descuento",
                                        "limitAmount": 0,
                                        "limitAmountSubtitle": "Sin tope",
                                        "days": ["Todos los días"],
                                        "dueDate": "2028-08-31T00:00:00.000Z",
                                        "description": "Compra Online Exclusivo",
                                        "levels": [],
                                        "paymentMethods": [{"name": "Tarjeta Visa Personal Pay"}],
                                        "legal": "",
                                    }
                                ]
                            }
                        }
                    }
                }
            }
        }
        html = f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(nd)}</script></html>'
        monkeypatch.setattr(
            apt.requests,
            "get",
            lambda *a, **k: SimpleNamespace(ok=True, status_code=200, text=html),
        )
        promos, _ = apt._consultar_personal_pay_nextdata(hoy_iso="2026-12-30")
        assert len(promos) == 1
        assert promos[0]["comercio"] == "Daytona"
        assert promos[0]["rubro"] == "Transporte y Movilidad"


class TestWatchlistShoppingsClasificacionYUrls:
    def test_clasificacion_errores_http_y_excepciones(self):
        assert wp.clasificar_error_http(403)[0] == "HTTP_WAF_403"
        assert wp.clasificar_error_http(429)[0] == "HTTP_WAF_403"
        assert wp.clasificar_error_http(404)[0] == "HTTP_404"
        assert wp.clasificar_error_http(503)[0] == "HTTP_5XX"

        assert wp.clasificar_excepcion_request(requests.exceptions.SSLError("certificate verify failed"))[0] == "SSL_ERROR"
        assert wp.clasificar_excepcion_request(requests.exceptions.ReadTimeout("timed out"))[0] == "TIMEOUT"
        assert (
            wp.clasificar_excepcion_request(
                requests.exceptions.ConnectionError("NameResolutionError: Failed to resolve 'x'")
            )[0]
            == "DNS_ERROR"
        )

    def test_revisar_tienda_devuelve_error_tipo_sin_desactivar_tls(self, monkeypatch):
        kwargs_recibidos = {}

        def fake_get(url, **kwargs):
            kwargs_recibidos.update(kwargs)
            return SimpleNamespace(status_code=403, text="Forbidden")

        monkeypatch.setattr(wp.requests, "get", fake_get)
        res = wp.revisar_tienda({"nombre": "Galerías Pacífico", "url": "https://www.galeriaspacifico.com.ar/", "rubro": "Shopping", "zona": ["CABA"]})
        assert res["error_tipo"] == "HTTP_WAF_403"
        assert kwargs_recibidos.get("verify", True) is not False

    def test_watchlist_json_y_rescue_targets_sin_dominios_muertos_conocidos(self):
        tiendas = json.loads(Path("data/watchlist_tiendas.json").read_text(encoding="utf-8"))
        por_nombre = {t["nombre"]: t["url"] for t in tiendas}
        assert por_nombre["Patio Bullrich"] == "https://www.patiobullrich.com.ar/"
        assert por_nombre["Dot Baires Shopping"] == "https://www.dotbairesshopping.com/novedades-y-promociones/"
        assert por_nombre["Alcorta Shopping"] == "https://www.alcortashopping.com.ar/"
        assert por_nombre["Abasto Shopping"] == "https://www.abasto-shopping.com.ar/"
        assert por_nombre["Alto Rosario"] == "https://www.alto-rosario.com.ar/"
        assert por_nombre["Córdoba Shopping"] == "https://www.cordobashopping.com.ar/"
        assert all(u.startswith("https://") for u in por_nombre.values())

        bases_rescue = [b for t in rsp.TARGETS for b in t["bases"]]
        assert "https://www.shoppingbullrich.com.ar" not in bases_rescue
        assert "https://www.altorosario.com.ar" not in bases_rescue
        assert "https://www.dotbairesshopping.com.ar" not in bases_rescue
