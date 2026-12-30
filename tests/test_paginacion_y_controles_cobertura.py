"""Tests unitarios para paginación PlayDigital y controles diarios de cobertura, niveles y fuga MODO."""

from types import SimpleNamespace

import actualizar_promos_turso as apt
import cobertura_niveles as cob
from scripts import auditoria_diaria as aud


def _mock_response(status_code=200, json_data=None):
    return SimpleNamespace(
        ok=(200 <= status_code < 300),
        status_code=status_code,
        json=lambda: json_data,
    )


class TestPaginacionPlayDigital:
    def test_pagina_todas_las_paginas_deduplica_por_slug_y_recupera_nivel_2(self, monkeypatch):
        apt.resetear_metricas_api()
        paginas_llamadas = []

        paginas = {
            1: {
                "metadata": {"pagination": {"page": 1, "page_results": 2, "total_pages": 3, "total_results": 5}},
                "data": {
                    "cards": [
                        {
                            "slug": "30off-ypf1-macroselecta-oct26",
                            "days_of_week": "X",
                            "stop_date": "2027-04-01T02:59:59.999Z",
                            "content": {"row": [{"text": "YPF"}, {"text": "30% de reintegro Nivel 1"}, {"text": "15000"}, {"text": "Macro Selecta"}]},
                        },
                        {
                            "slug": "30off-ypf3-macroselecta-jun26",
                            "days_of_week": "X",
                            "stop_date": "2027-04-01T02:59:59.999Z",
                            "content": {"row": [{"text": "YPF"}, {"text": "30% de reintegro Nivel 3"}, {"text": "60000"}, {"text": "Macro Selecta"}]},
                        },
                    ]
                },
            },
            2: {
                "metadata": {"pagination": {"page": 2, "page_results": 2, "total_pages": 3, "total_results": 5}},
                "data": {
                    "cards": [
                        # Duplicado de pág 1 -> debe deduplicarse por slug
                        {
                            "slug": "30off-ypf3-macroselecta-jun26",
                            "days_of_week": "X",
                            "stop_date": "2027-04-01T02:59:59.999Z",
                            "content": {"row": [{"text": "YPF"}, {"text": "30% de reintegro Nivel 3"}, {"text": "60000"}, {"text": "Macro Selecta"}]},
                        },
                        {
                            "slug": "30off-ypf2-macroselecta-jun26",
                            "days_of_week": "X",
                            "stop_date": "2027-04-01T02:59:59.999Z",
                            "content": {"row": [{"text": "YPF"}, {"text": "30% de reintegro Nivel 2"}, {"text": "30000"}, {"text": "Macro Selecta"}]},
                        },
                    ]
                },
            },
            3: {
                "metadata": {"pagination": {"page": 3, "page_results": 2, "total_pages": 3, "total_results": 5}},
                "data": {
                    "cards": [
                        {
                            "slug": "30off-ypf4-macroselecta-jun26",
                            "days_of_week": "X",
                            "stop_date": "2027-04-01T02:59:59.999Z",
                            "content": {"row": [{"text": "YPF"}, {"text": "30% de reintegro Nivel 4"}, {"text": "90000"}, {"text": "Macro Selecta"}]},
                        },
                        {
                            "slug": "20off-ypf-macro-oct26",
                            "days_of_week": "X",
                            "stop_date": "2027-04-01T02:59:59.999Z",
                            "content": {"row": [{"text": "YPF"}, {"text": "20% de reintegro"}, {"text": "10000"}, {"text": "Macro"}]},
                        },
                    ]
                },
            },
        }

        def fake_get(url, params=None, headers=None, timeout=None):
            page = int((params or {}).get("page", 1))
            paginas_llamadas.append(page)
            return _mock_response(200, json_data=paginas[page])

        monkeypatch.setattr(apt.requests, "get", fake_get)

        ok, msg, texto = apt._consultar_playdigital_api(
            bank_uuid="6a089c91-a7d3-4199-a578-2132a3733f69",
            entidad="Macro",
            limit=2,
            max_pages=10,
        )
        assert ok is True
        assert paginas_llamadas == [1, 2, 3]
        assert "5 promos (3 pág.)" in msg

        metricas = apt.obtener_metricas_api()
        assert len(metricas) == 1
        assert metricas[0]["truncada"] is False
        assert metricas[0]["paginas_leidas"] == 3
        assert metricas[0]["total_pages"] == 3

        promos = apt._parsear_playdigital_directo(
            entidad="Banco Macro",
            tipo_entidad="Banco",
            url_fuente="https://www.macro.com.ar/beneficios",
            texto_web=texto,
            hoy_iso="2026-12-30",
        )
        assert len(promos) == 5
        por_seg = {p["segmento"]: p["tope_reintegro"] for p in promos}
        assert por_seg == {
            "Cartera General": 10000,
            "Selecta · Nivel 1": 15000,
            "Selecta · Nivel 2": 30000,
            "Selecta · Nivel 3": 60000,
            "Selecta · Nivel 4": 90000,
        }

    def test_alerta_truncamiento_si_max_pages_corta_antes_de_total_pages(self, monkeypatch):
        apt.resetear_metricas_api()

        def fake_get(url, params=None, headers=None, timeout=None):
            p = int((params or {}).get("page", 1))
            return _mock_response(
                200,
                json_data={
                    "metadata": {"pagination": {"page": p, "page_results": 1, "total_pages": 5, "total_results": 5}},
                    "data": {
                        "cards": [
                            {
                                "slug": f"slug-p{p}",
                                "days_of_week": "X",
                                "stop_date": "2027-03-31",
                                "content": {"row": [{"text": f"Comercio {p}"}, {"text": "20% de reintegro"}, {"text": "10000"}]},
                            }
                        ]
                    },
                },
            )

        monkeypatch.setattr(apt.requests, "get", fake_get)
        ok, _, _ = apt._consultar_playdigital_api("uuid", "Banco Macro", limit=1, max_pages=2)
        assert ok is True
        metricas = apt.obtener_metricas_api()
        assert metricas[0]["truncada"] is True

        truncs = cob.detectar_truncamientos_api(metricas)
        assert len(truncs) == 1
        assert truncs[0]["entidad"] == "Banco Macro"

    def test_guarda_antiloop_corta_si_api_repite_pagina_sin_metadata(self, monkeypatch):
        llamadas = []

        def fake_get(url, params=None, headers=None, timeout=None):
            llamadas.append(int((params or {}).get("page", 1)))
            return _mock_response(
                200,
                json_data={
                    "data": {
                        "cards": [
                            {
                                "slug": "mismo-slug",
                                "days_of_week": "X",
                                "stop_date": "2027-03-31",
                                "content": {"row": [{"text": "YPF"}, {"text": "30% de reintegro"}, {"text": "15000"}]},
                            }
                        ]
                    }
                },
            )

        monkeypatch.setattr(apt.requests, "get", fake_get)
        ok, _, _ = apt._consultar_playdigital_api("uuid", "Macro", limit=1, max_pages=10)
        assert ok is True
        assert llamadas == [1, 2]  # Corta en pág 2 por 0 nuevos en vez de loopear hasta 10


class TestControlesDiariosCoberturaYNiveles:
    def test_detecta_saltos_de_nivel_e_ignora_en_revision(self):
        promos = [
            {"id": 1, "entidad": "Banco Macro", "comercio": "YPF", "dias_semana": "Miércoles", "segmento": "Selecta · Nivel 1", "activa": 1, "en_revision": 0},
            {"id": 2, "entidad": "Banco Macro", "comercio": "YPF", "dias_semana": "Miércoles", "segmento": "Selecta · Nivel 3", "activa": 1, "en_revision": 0},
            {"id": 3, "entidad": "Banco Macro", "comercio": "YPF", "dias_semana": "Miércoles", "segmento": "Selecta · Nivel 4", "activa": 1, "en_revision": 0},
            # Nivel 2 en en_revision=1 NO cuenta como visible -> debe seguir alertando que falta Nivel 2
            {"id": 4, "entidad": "Banco Macro", "comercio": "YPF", "dias_semana": "Miércoles", "segmento": "Selecta · Nivel 2", "activa": 1, "en_revision": 1},
            # Otro comercio con salto [2, 4] -> faltan 1 y 3
            {"id": 5, "entidad": "Banco Macro", "comercio": "Amayta", "dias_semana": "Todos los días", "segmento": "Selecta · Nivel 2", "activa": 1, "en_revision": 0},
            {"id": 6, "entidad": "Banco Macro", "comercio": "Amayta", "dias_semana": "Todos los días", "segmento": "Selecta · Nivel 4", "activa": 1, "en_revision": 0},
            # Personal Pay solo Nivel 1 -> NO es salto
            {"id": 7, "entidad": "Personal Pay", "comercio": "Día", "dias_semana": "Lunes", "segmento": "Nivel 1", "activa": 1, "en_revision": 0},
        ]

        saltos = cob.detectar_saltos_nivel(promos)
        por_com = {s["comercio"]: s for s in saltos}
        assert set(por_com.keys()) == {"YPF", "Amayta"}
        assert por_com["YPF"]["niveles_presentes"] == [1, 3, 4]
        assert por_com["YPF"]["niveles_faltantes"] == [2]
        assert por_com["Amayta"]["niveles_presentes"] == [2, 4]
        assert por_com["Amayta"]["niveles_faltantes"] == [1, 3]

    def test_detecta_truncamiento_limit_igual_recibidas_sin_metadata(self):
        truncs = cob.detectar_truncamientos_api([
            {"fuente": "API PlayDigital", "entidad": "BBVA", "limit_usado": 60, "recibidas": 60, "paginas_leidas": 1},
            {"fuente": "API PlayDigital", "entidad": "Patagonia", "limit_usado": 60, "recibidas": 4, "paginas_leidas": 1},
        ])
        assert len(truncs) == 1
        assert truncs[0]["entidad"] == "BBVA"
        assert truncs[0]["motivo"] == "recibidas_igual_a_limit:60==60"

    def test_detecta_fuga_modo_sin_falsos_positivos(self):
        promos = [
            {"id": 171, "entidad": "MODO", "comercio": "YPF", "porcentaje": 30, "vigencia_detalle": "30% de reintegro Nivel 1", "clave_externa": "30off-ypf1-macroselecta-oct26", "activa": 1, "en_revision": 0},
            {"id": 366, "entidad": "MODO", "comercio": "Supermiércoles Santander", "porcentaje": 25, "vigencia_detalle": "25%", "clave_externa": "", "activa": 1, "en_revision": 0},
            {"id": 125, "entidad": "MODO", "comercio": "Jumbo", "porcentaje": 20, "vigencia_detalle": "20% de reintegro", "clave_externa": "modo_slot:e6a1af64", "activa": 1, "en_revision": 0},
        ]
        fugas = cob.detectar_fugas_modo(promos)
        assert [f["id"] for f in fugas] == [171, 366]
        assert fugas[0]["banco_detectado"] == "Banco Macro"
        assert fugas[1]["banco_detectado"] == "Banco Santander"

    def test_cobertura_paquetes_anclas_y_caidas_en_auditoria_diaria(self):
        cfg = {
            "caida_fuerte_pct": 35,
            "min_prev_para_caida": 5,
            "segmentos_esperados": {
                "Banco Macro": ["Cartera General", "Selecta · Nivel 1", "Selecta · Nivel 2"],
                "Banco Hipotecario": ["Cartera General", "Búho One"],
                "Brubank": ["Cartera General"],
            },
            "anclas_criticas": [
                {
                    "nombre": "Banco Macro · YPF · Miércoles",
                    "entidad": "Banco Macro",
                    "comercio": "YPF",
                    "dia": "Miércoles",
                    "min_promos": 2,
                    "niveles_esperados": [1, 2],
                }
            ],
        }
        snapshot_prev = {"por_entidad": {"Banco Hipotecario": 20}}
        promos = [
            {"id": 1, "entidad": "Banco Macro", "tipo_entidad": "Banco", "comercio": "YPF", "dias_semana": "Miércoles", "segmento": "Selecta · Nivel 1", "porcentaje": 30, "tope_reintegro": 15000, "vigencia_detalle": "30%", "fecha_fin": "2027-03-31", "activa": 1, "en_revision": 0},
            {"id": 2, "entidad": "Banco Hipotecario", "tipo_entidad": "Banco", "comercio": "Coto", "dias_semana": "Viernes", "segmento": "Cartera General", "porcentaje": 20, "tope_reintegro": 10000, "vigencia_detalle": "20%", "fecha_fin": "2027-03-31", "activa": 1, "en_revision": 0},
        ]

        res = aud.ejecutar_auditoria(
            promos_turso_activas=promos,
            promos_render=promos,
            hoy_iso="2026-12-30",
            mp_min_promos=0,
            mp_comercios_esperados=(),
            cobertura_config=cfg,
            snapshot_anterior=snapshot_prev,
        )
        assert res["ok"] is False
        diag = res["cobertura_niveles"]
        assert diag["anclas_fallidas"][0]["niveles_faltantes"] == [2]
        assert diag["cobertura_paquetes"]["entidades_en_cero"] == ["Brubank"]
        assert any(p["entidad"] == "Banco Hipotecario" and "Búho One" in p["segmentos_faltantes"] for p in diag["cobertura_paquetes"]["paquetes_en_cero"])
        assert diag["cobertura_paquetes"]["caidas_fuertes"][0]["entidad"] == "Banco Hipotecario"

        rep = aud.formatear_reporte_telegram(res)
        assert "Ancla crítica Banco Macro · YPF · Miércoles" in rep
        assert "Entidades en 0 (1): Brubank" in rep
        assert "Caídas vs corrida anterior: Banco Hipotecario" in rep
