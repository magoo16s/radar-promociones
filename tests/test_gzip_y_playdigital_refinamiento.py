"""Tests unitarios para GZipMiddleware + CORS en /promos, filtro 'Bancos adheridos' y mapeo de categorías PlayDigital."""

from types import SimpleNamespace

from fastapi.testclient import TestClient

import actualizar_promos_turso as apt
import api_promos


def _mock_response(status_code=200, json_data=None):
    return SimpleNamespace(
        ok=(200 <= status_code < 300),
        status_code=status_code,
        json=lambda: json_data,
    )


class TestGzipYCorsApiPromos:
    def test_promos_comprime_con_gzip_y_conserva_cors(self, monkeypatch):
        mock_rows = [
            {
                "id": i,
                "entidad": "Banco Macro" if i % 2 == 0 else "Banco Galicia",
                "tipo_entidad": "Banco",
                "segmento": "Selecta · Nivel 4" if i % 2 == 0 else "Éminent",
                "rubro": "Combustibles" if i % 2 == 0 else "Supermercados",
                "comercio": f"Comercio Ejemplo {i}",
                "dias_semana": "Miércoles",
                "porcentaje": 30,
                "tope_reintegro": 90000,
                "frecuencia_tope": "Por mes",
                "medio_pago": "QR MODO / Tarjeta",
                "cuotas_sin_interes": 0,
                "vigencia_detalle": f"30% de reintegro todos los miércoles en Comercio Ejemplo {i}",
                "fuente": "API PlayDigital",
                "activa": 1,
                "ultima_actualizacion": "2026-12-30",
                "programa_loyalty": "",
                "zona_geografica": "Todo el país",
                "estado_acumulable": "Acumulable",
                "detalle_acumulable": "",
                "alerta_vencimiento": "",
                "canal_valido": "Presencial",
                "rail_pago": "QR MODO",
                "exclusiones_criticas": "Verificar tarjetas participantes y vigencia",
                "demora_acreditacion": "30 días",
                "url_fuente": "https://www.macro.com.ar/beneficios",
                "fecha_fin": "2027-03-31",
                "estado_auditoria": "Verificada",
                "reportes_count": 0,
                "reportes": 0,
                "en_revision": 0,
                "ultima_verificacion": "30/12/2026 04:15",
                "url_fuente_es_generica": 1,
                "url_comercio_oficial": "",
                "exclusiones_tags": "[]",
                "exclusiones_habituales_super": 0,
                "exclusiones_habituales_texto": "",
            }
            for i in range(1, 51)
        ]
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: mock_rows)

        client = TestClient(api_promos.app)
        origin = "https://app.radarpromos.com"
        r_plain = client.get("/promos", headers={"Accept-Encoding": "identity", "Origin": origin})
        r_gzip = client.get("/promos", headers={"Accept-Encoding": "gzip", "Origin": origin})

        assert r_plain.status_code == 200
        assert r_gzip.status_code == 200
        assert r_gzip.headers.get("content-encoding") == "gzip"
        assert r_gzip.headers.get("access-control-allow-origin") in ("*", origin)
        assert r_gzip.json()["total"] == 50

        plain_bytes = len(r_plain.content)
        gzip_bytes = int(r_gzip.headers.get("content-length") or 0)
        assert plain_bytes > 10_000
        assert 0 < gzip_bytes < plain_bytes * 0.35

        # Preflight CORS sigue funcionando correctamente con GZipMiddleware activo
        r_opt = client.options(
            "/promos",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "GET",
            },
        )
        assert r_opt.status_code == 200
        assert r_opt.headers.get("access-control-allow-origin") in ("*", origin)


class TestFiltroBancosAdheridosPlayDigital:
    def test_descarta_bancos_adheridos_genericos_sin_perder_promos_propias(self, monkeypatch):
        payload = {
            "metadata": {"pagination": {"page": 1, "page_results": 4, "total_pages": 1, "total_results": 4}},
            "data": {
                "cards": [
                    {
                        "slug": "changomas-noviembre26",
                        "days_of_week": "L",
                        "stop_date": "2027-01-31",
                        "categories_whitelist": {"categories": [{"map_category": 1, "sub_categories": [43]}]},
                        "content": {"row": [{"text": "ChangoMás"}, {"text": "20% de reintegro"}, {"text": "0"}, {"text": "Bancos adheridos"}]},
                    },
                    {
                        "slug": "30off-ypf2-macroselecta-jun26",
                        "days_of_week": "X",
                        "stop_date": "2027-03-31",
                        "categories_whitelist": {"categories": [{"map_category": 5, "sub_categories": [28]}]},
                        "content": {"row": [{"text": "YPF"}, {"text": "30% de reintegro Nivel 2"}, {"text": "30000"}, {"text": "Macro Selecta"}]},
                    },
                    {
                        "slug": "20-en-gastronomia-2611",
                        "days_of_week": "XJV",
                        "stop_date": "2027-01-01",
                        "categories_whitelist": {"categories": [{"map_category": 2, "sub_categories": [29]}]},
                        "content": {"row": [{"text": "Heladerías"}, {"text": "20% de reintegro"}, {"text": "10000"}, {"text": "Macro Platinum"}]},
                    },
                    {
                        # Edge case de seguridad: si el slug nombra al banco propio, NO debe descartarse
                        "slug": "25off-local-macro-dic26",
                        "days_of_week": "V",
                        "stop_date": "2027-03-31",
                        "categories_whitelist": {"categories": [{"map_category": 2, "sub_categories": [12]}]},
                        "content": {"row": [{"text": "Restó del Sur"}, {"text": "25% de reintegro"}, {"text": "20000"}, {"text": "Bancos adheridos"}]},
                    },
                ]
            },
        }
        monkeypatch.setattr(apt.requests, "get", lambda *a, **k: _mock_response(200, json_data=payload))

        ok, msg, texto = apt._consultar_playdigital_api("uuid-macro", "Macro", limit=100)
        assert ok is True
        assert "-1 adh." in msg
        promos = apt._parsear_playdigital_directo(
            entidad="Banco Macro",
            tipo_entidad="Banco",
            url_fuente="https://www.macro.com.ar/beneficios",
            texto_web=texto,
            hoy_iso="2026-12-30",
        )
        comercios = {p["comercio"] for p in promos}
        assert comercios == {"YPF", "Heladerías", "Restó del Sur"}
        assert "ChangoMás" not in comercios


class TestMapeoCategoriasPlayDigital:
    def test_mapea_categories_whitelist_y_search_tags_a_rubros_validos(self, monkeypatch):
        payload = {
            "metadata": {"pagination": {"page": 1, "page_results": 8, "total_pages": 1, "total_results": 8}},
            "data": {
                "cards": [
                    {
                        "slug": "s1", "days_of_week": "LMXJVSD", "stop_date": "2027-03-31",
                        "categories_whitelist": {"categories": [{"map_category": 2, "sub_categories": [12, 30]}]},
                        "content": {"row": [{"text": "La Paloma"}, {"text": "30% de reintegro Nivel 4"}, {"text": "180000"}, {"text": "Macro Selecta"}]},
                    },
                    {
                        "slug": "s2", "days_of_week": "LMXJVSD", "stop_date": "2027-03-31",
                        "categories_whitelist": {"categories": [{"map_category": 7, "sub_categories": [19]}]},
                        "content": {"row": [{"text": "Giacosa"}, {"text": "20% de reintegro"}, {"text": "40000"}, {"text": "Macro"}]},
                    },
                    {
                        "slug": "s3", "days_of_week": "LMXJVSD", "stop_date": "2027-03-31",
                        "categories_whitelist": {"categories": [{"map_category": 10, "sub_categories": [36]}]},
                        "content": {"row": [{"text": "Pilisar"}, {"text": "15% de reintegro"}, {"text": "30000"}, {"text": "Macro"}]},
                    },
                    {
                        "slug": "s4", "days_of_week": "LMXJVSD", "stop_date": "2027-03-31",
                        "categories_whitelist": {"categories": [{"map_category": 12, "sub_categories": [56]}]},
                        "content": {"row": [{"text": "Animalia"}, {"text": "20% de reintegro"}, {"text": "15000"}, {"text": "Macro"}]},
                    },
                    {
                        "slug": "s5", "days_of_week": "LMXJVSD", "stop_date": "2027-03-31",
                        "categories_whitelist": {"categories": [{"map_category": 13, "sub_categories": [15]}]},
                        "content": {"row": [{"text": "El Campeón Didáctico"}, {"text": "25% de reintegro"}, {"text": "20000"}, {"text": "Macro"}]},
                    },
                    {
                        "slug": "s6", "days_of_week": "LMXJVSD", "stop_date": "2027-03-31",
                        "categories_whitelist": {"categories": [{"map_category": 14, "sub_categories": [31]}]},
                        "content": {"row": [{"text": "Almundo"}, {"text": "10% de reintegro"}, {"text": "100000"}, {"text": "Macro"}]},
                    },
                    {
                        "slug": "s7", "days_of_week": "LMXJVSD", "stop_date": "2027-03-31",
                        "categories_whitelist": {"categories": [{"map_category": 1, "sub_categories": [44]}]},
                        "content": {"row": [{"text": "Mignani"}, {"text": "20% de reintegro"}, {"text": "12000"}, {"text": "Macro"}]},
                    },
                    {
                        # map_category=15 (genérico) -> debe usar fallback de search_tags
                        "slug": "s8", "days_of_week": "LMXJVSD", "stop_date": "2027-03-31",
                        "categories_whitelist": {"categories": [{"map_category": 15, "sub_categories": [11]}]},
                        "search_tags": ["macro", "estetica", "presencial"],
                        "content": {"row": [{"text": "Ayma Wellness"}, {"text": "20% de reintegro"}, {"text": "15000"}, {"text": "Macro"}]},
                    },
                ]
            },
        }
        monkeypatch.setattr(apt.requests, "get", lambda *a, **k: _mock_response(200, json_data=payload))

        ok, _, texto = apt._consultar_playdigital_api("uuid-macro", "Macro", limit=100)
        assert ok is True
        promos = apt._parsear_playdigital_directo(
            entidad="Banco Macro",
            tipo_entidad="Banco",
            url_fuente="https://www.macro.com.ar/beneficios",
            texto_web=texto,
            hoy_iso="2026-12-30",
        )
        rubros = {p["comercio"]: p["rubro"] for p in promos}
        assert rubros == {
            "La Paloma": "Gastronomía",
            "Giacosa": "Hogar y Construcción",
            "Pilisar": "Electro y Tecnología",
            "Animalia": "Mascotas",
            "El Campeón Didáctico": "Jugueterías",
            "Almundo": "Turismo",
            "Mignani": "Carnicerías y Granjas",
            "Ayma Wellness": "Farmacias y Perfumerías",
        }
        for r in rubros.values():
            assert r in apt.RUBROS_VALIDOS

    def test_unifica_cine_y_libreria_en_playdigital_y_en_api_promos(self, monkeypatch):
        payload = {
            "metadata": {"pagination": {"page": 1, "page_results": 3, "total_pages": 1, "total_results": 3}},
            "data": {
                "cards": [
                    {
                        "slug": "lib-1", "days_of_week": "LMXJVSD", "stop_date": "2027-03-31",
                        "categories_whitelist": {"categories": [{"map_category": 13, "sub_categories": [20]}]},
                        "content": {"row": [{"text": "Estación del Libro"}, {"text": "20% de reintegro"}, {"text": "15000"}, {"text": "Macro"}]},
                    },
                    {
                        "slug": "lib-2", "days_of_week": "LMXJVSD", "stop_date": "2027-03-31",
                        "categories_whitelist": {"categories": [{"map_category": 15, "sub_categories": [11]}]},
                        "search_tags": ["macro", "libreria"],
                        "content": {"row": [{"text": "Ateneo Local"}, {"text": "15% de reintegro"}, {"text": "10000"}, {"text": "Macro"}]},
                    },
                    {
                        "slug": "cine-1", "days_of_week": "V", "stop_date": "2027-03-31",
                        "categories_whitelist": {"categories": [{"map_category": 14, "sub_categories": [9]}]},
                        "content": {"row": [{"text": "Cinemark"}, {"text": "30% de reintegro"}, {"text": "10000"}, {"text": "Macro"}]},
                    },
                ]
            },
        }
        monkeypatch.setattr(apt.requests, "get", lambda *a, **k: _mock_response(200, json_data=payload))

        ok, _, texto = apt._consultar_playdigital_api("uuid-macro", "Macro", limit=100)
        assert ok is True
        promos = apt._parsear_playdigital_directo(
            entidad="Banco Macro",
            tipo_entidad="Banco",
            url_fuente="https://www.macro.com.ar/beneficios",
            texto_web=texto,
            hoy_iso="2026-12-30",
        )
        assert all(p["rubro"] == "Cines, Librerías y Ocio" for p in promos)

        # Verificar también en GET /promos que filas históricas en Turso ('Cine', 'Librería')
        # se unifican y responden bajo el filtro 'Cines, Librerías y Ocio'
        filas_turso = [
            {"id": 1, "entidad": "Banco Macro", "tipo_entidad": "Banco", "segmento": "Cartera General", "rubro": "Cine", "comercio": "Hoyts", "dias_semana": "Viernes", "porcentaje": 50, "tope_reintegro": 15000, "frecuencia_tope": "Por mes", "vigencia_detalle": "50%", "estado_auditoria": "Verificada", "en_revision": 0, "activa": 1, "zona_geografica": "Todo el país"},
            {"id": 2, "entidad": "Banco Macro", "tipo_entidad": "Banco", "segmento": "Cartera General", "rubro": "Librería", "comercio": "Yenny", "dias_semana": "Jueves", "porcentaje": 20, "tope_reintegro": 12000, "frecuencia_tope": "Por mes", "vigencia_detalle": "20%", "estado_auditoria": "Verificada", "en_revision": 0, "activa": 1, "zona_geografica": "Todo el país"},
            {"id": 3, "entidad": "Banco Macro", "tipo_entidad": "Banco", "segmento": "Cartera General", "rubro": "Cines, Librerías y Ocio", "comercio": "Show LP", "dias_semana": "Sábado", "porcentaje": 25, "tope_reintegro": 20000, "frecuencia_tope": "Por mes", "vigencia_detalle": "25%", "estado_auditoria": "Verificada", "en_revision": 0, "activa": 1, "zona_geografica": "Todo el país"},
            {"id": 4, "entidad": "Banco Macro", "tipo_entidad": "Banco", "segmento": "Cartera General", "rubro": "Supermercados", "comercio": "Coto", "dias_semana": "Martes", "porcentaje": 25, "tope_reintegro": 20000, "frecuencia_tope": "Por mes", "vigencia_detalle": "25%", "estado_auditoria": "Verificada", "en_revision": 0, "activa": 1, "zona_geografica": "Todo el país"},
        ]
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: filas_turso)
        client = TestClient(api_promos.app)
        resp = client.get("/promos", params={"rubro": "Cines, Librerías y Ocio"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 3
        assert {it["comercio"] for it in body["items"]} == {"Hoyts", "Yenny", "Show LP"}
        assert all(it["rubro"] == "Cines, Librerías y Ocio" for it in body["items"])
