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
    def test_detecta_huecos_internos_y_no_alerta_tiers_altos_sin_base(self):
        promos = [
            {"id": 1, "entidad": "Banco Macro", "comercio": "YPF", "dias_semana": "Miércoles", "segmento": "Selecta · Nivel 1", "activa": 1, "en_revision": 0},
            {"id": 2, "entidad": "Banco Macro", "comercio": "YPF", "dias_semana": "Miércoles", "segmento": "Selecta · Nivel 3", "activa": 1, "en_revision": 0},
            {"id": 3, "entidad": "Banco Macro", "comercio": "YPF", "dias_semana": "Miércoles", "segmento": "Selecta · Nivel 4", "activa": 1, "en_revision": 0},
            # Nivel 2 en en_revision=1 NO cuenta como visible -> debe seguir alertando que falta Nivel 2
            {"id": 4, "entidad": "Banco Macro", "comercio": "YPF", "dias_semana": "Miércoles", "segmento": "Selecta · Nivel 2", "activa": 1, "en_revision": 1},
            # Hueco interno en [2, 4] -> falta 3 (hueco interno real)
            {"id": 5, "entidad": "Banco Macro", "comercio": "Amayta", "dias_semana": "Todos los días", "segmento": "Selecta · Nivel 2", "activa": 1, "en_revision": 0},
            {"id": 6, "entidad": "Banco Macro", "comercio": "Amayta", "dias_semana": "Todos los días", "segmento": "Selecta · Nivel 4", "activa": 1, "en_revision": 0},
            # Tier exclusivo que arranca en N3 ([3, 4] Almundo) y [4] solo -> NO son huecos internos
            {"id": 8, "entidad": "Banco Macro", "comercio": "Almundo", "dias_semana": "Todos los días", "segmento": "Selecta · Nivel 3", "activa": 1, "en_revision": 0},
            {"id": 9, "entidad": "Banco Macro", "comercio": "Almundo", "dias_semana": "Todos los días", "segmento": "Selecta · Nivel 4", "activa": 1, "en_revision": 0},
            {"id": 10, "entidad": "Banco Macro", "comercio": "Solo N4", "dias_semana": "Todos los días", "segmento": "Selecta · Nivel 4", "activa": 1, "en_revision": 0},
            # Personal Pay solo Nivel 1 -> NO es salto
            {"id": 7, "entidad": "Personal Pay", "comercio": "Día", "dias_semana": "Lunes", "segmento": "Nivel 1", "activa": 1, "en_revision": 0},
        ]

        saltos = cob.detectar_saltos_nivel(promos)
        por_com = {s["comercio"]: s for s in saltos}
        assert set(por_com.keys()) == {"YPF", "Amayta"}
        assert por_com["YPF"]["niveles_presentes"] == [1, 3, 4]
        assert por_com["YPF"]["niveles_faltantes"] == [2]
        assert por_com["YPF"]["tipo"] == "hueco_interno"
        assert por_com["Amayta"]["niveles_presentes"] == [2, 4]
        assert por_com["Amayta"]["niveles_faltantes"] == [3]

        # Tiers altos sin base quedan registrados en informativo, NO en alertas
        diag = cob.verificar_cobertura_y_niveles(promos, evaluar_cobertura_global=False)
        tiers_altos = {t["comercio"]: t for t in diag["tiers_altos_sin_base"]}
        assert set(tiers_altos.keys()) == {"Almundo", "Solo N4"}
        assert tiers_altos["Almundo"]["niveles_presentes"] == [3, 4]
        assert "saltos_nivel=2" in diag["alertas"]


class TestBlindajeModoYClaudeJson:
    def test_modo_descarta_macroselecta_con_digito_y_escalas_nivel(self, monkeypatch):
        payload = {
            "slots": [
                {
                    "cards": [
                        {
                            "card_id": "cid-2513",
                            "card": {"validity_place": "De Mi Campo", "benefit": "30% de reintegro Nivel 1"},
                            "benefit": {
                                "name": "De Mi Campo Nivel 1",
                                "publication": {
                                    "slug": "2612-campo-nivel1-30off",
                                    "short_description": "2612-MacroSelecta1-DeMiCampo-Nivel1-Presencial-NFC-30off",
                                },
                                "conditions": {"schedule": {"days_of_week": ["monday"], "stop_date": "2027-03-31"}},
                            },
                        },
                        {
                            "card_id": "cid-2550",
                            "card": {"validity_place": "Piazza Ristorante", "benefit": "30% de reintegro Nivel 4"},
                            "benefit": {
                                "name": "PIAZZA RISTORANTE Nivel 4",
                                "publication": {
                                    "slug": "piazza-ristorante-nivel-4-2026-12",
                                    "short_description": "2612-MacroSelecta4-PiazzaRistorante-Nivel4-Presencial-NFC-30off",
                                },
                                "conditions": {"schedule": {"days_of_week": ["monday"], "stop_date": "2027-03-31"}},
                            },
                        },
                        {
                            "card_id": "cid-nivel-sin-banco",
                            "card": {"validity_place": "Local X", "benefit": "25% de reintegro Nivel 2"},
                            "benefit": {
                                "name": "Local X Nivel 2",
                                "publication": {"slug": "local-x-n2", "short_description": "2612-LocalX-Nivel2"},
                                "conditions": {"schedule": {"days_of_week": ["friday"], "stop_date": "2027-03-31"}},
                            },
                        },
                        {
                            "card_id": "cid-modo-ok",
                            "card": {"validity_place": "Jumbo", "benefit": "20% de reintegro"},
                            "benefit": {
                                "name": "20% en Jumbo",
                                "publication": {"slug": "jumbo-noviembre26", "short_description": "2611-Jumbo-20off"},
                                "conditions": {"schedule": {"days_of_week": ["tuesday"], "stop_date": "2027-01-31"}},
                            },
                        },
                    ]
                }
            ]
        }
        monkeypatch.setattr(apt.requests, "get", lambda *a, **k: _mock_response(200, json_data=payload))

        ok, _, texto = apt._consultar_modo_api(limit_total=50)
        assert ok is True
        promos = apt._parsear_modo_directo("MODO", "Billetera", "https://www.modo.com.ar/promos", texto, hoy_iso="2026-12-30")
        assert len(promos) == 1
        assert promos[0]["comercio"] == "Jumbo"
        assert promos[0]["entidad"] == "MODO"

    def test_extraer_json_objeto_resiliente_limpia_fences_y_rescata_truncado(self):
        con_fences = '```json\n{"La Paloma": "Gastronomía", "Pilisar": "Electro y Tecnología"}\n```'
        assert apt._extraer_json_objeto_resiliente(con_fences) == {
            "La Paloma": "Gastronomía",
            "Pilisar": "Electro y Tecnología",
        }

        truncado = '```json\n{\n  "Giacosa": "Hogar y Construcción",\n  "Animalia": "Mascotas",\n  "Comercio Corta'
        assert apt._extraer_json_objeto_resiliente(truncado) == {
            "Giacosa": "Hogar y Construcción",
            "Animalia": "Mascotas",
        }

    def test_reclasificar_otros_con_claude_usa_lotes_y_limpia_fences(self, monkeypatch):
        import io
        import json as _json
        import urllib.request as _urllib_req

        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-fake")
        llamadas_payload = []

        class _FakeResp:
            def __init__(self, body_str: str):
                self._data = body_str.encode("utf-8")

            def read(self):
                return self._data

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake_urlopen(req, timeout=25):
            body = _json.loads(req.data.decode("utf-8"))
            llamadas_payload.append(body)
            # Responder envuelto en ```json ... ```
            resp_json = {
                "content": [
                    {
                        "type": "text",
                        "text": '```json\n{"Comercio Uno": "Gastronomía", "Comercio Dos": "Mascotas"}\n```',
                    }
                ]
            }
            return _FakeResp(_json.dumps(resp_json))

        monkeypatch.setattr(_urllib_req, "urlopen", fake_urlopen)

        promos = [
            {"comercio": "Comercio Uno", "rubro": "Otros"},
            {"comercio": "Comercio Dos", "rubro": "Otros"},
            {"comercio": "YPF", "rubro": "Combustibles"},
        ]
        out = apt._reclasificar_otros_con_claude(promos, batch_size=2)
        assert len(llamadas_payload) == 1
        assert llamadas_payload[0]["max_tokens"] == 2048
        assert out[0]["rubro"] == "Gastronomía"
        assert out[1]["rubro"] == "Mascotas"
        assert out[2]["rubro"] == "Combustibles"


class TestDiffSaltosSnapshot:
    def test_diff_huecos_internos_nuevos_vs_conocidos_y_baseline_sin_snapshot(self, tmp_path):
        promos_dia1 = [
            {"id": 1, "entidad": "Banco Macro", "comercio": "Alba La Pergola", "dias_semana": "Todos los días", "segmento": "Selecta · Nivel 1", "activa": 1, "en_revision": 0},
            {"id": 2, "entidad": "Banco Macro", "comercio": "Alba La Pergola", "dias_semana": "Todos los días", "segmento": "Selecta · Nivel 2", "activa": 1, "en_revision": 0},
            {"id": 3, "entidad": "Banco Macro", "comercio": "Alba La Pergola", "dias_semana": "Todos los días", "segmento": "Selecta · Nivel 4", "activa": 1, "en_revision": 0},
        ]

        # 1) Sin snapshot previo (primera corrida / runner efímero): marca baseline inicial y NO dispara alerta
        diag_sin_snap = cob.verificar_cobertura_y_niveles(
            promos_dia1,
            config={},
            snapshot_anterior=None,
            evaluar_cobertura_global=True,
        )
        assert diag_sin_snap["saltos_baseline_inicial"] is True
        assert diag_sin_snap["saltos_conocidos"] == 1
        assert diag_sin_snap["saltos_nivel_nuevos"] == []
        assert diag_sin_snap["ok"] is True
        assert cob.formatear_alertas_cobertura(diag_sin_snap) == []
        info_lines = cob.formatear_alertas_cobertura(diag_sin_snap, incluir_informativas=True)
        assert any("baseline inicial" in ln for ln in info_lines)

        # Guardar snapshot y simular corrida siguiente sin cambios -> 0 alertas, saltos_conocidos=1
        snap_file = tmp_path / "cobertura_snapshot.json"
        cob.guardar_snapshot_cobertura(promos_dia1, fecha_iso="2026-12-30", snapshot_path=snap_file)
        snap = cob.cargar_snapshot_cobertura(snap_file)
        assert snap is not None and len(snap["saltos_nivel_claves"]) == 1

        diag_igual = cob.verificar_cobertura_y_niveles(
            promos_dia1,
            config={},
            snapshot_anterior=snap,
            evaluar_cobertura_global=True,
        )
        assert diag_igual["saltos_baseline_inicial"] is False
        assert diag_igual["saltos_nivel_nuevos"] == []
        assert diag_igual["saltos_conocidos"] == 1
        assert diag_igual["ok"] is True

        # 2) Corrida siguiente donde aparece un hueco NUEVO (Alpasion [1, 3, 4] falta N2) -> SOLO alerta el nuevo
        promos_dia2 = promos_dia1 + [
            {"id": 10, "entidad": "Banco Macro", "comercio": "Alpasion", "dias_semana": "Todos los días", "segmento": "Selecta · Nivel 1", "activa": 1, "en_revision": 0},
            {"id": 11, "entidad": "Banco Macro", "comercio": "Alpasion", "dias_semana": "Todos los días", "segmento": "Selecta · Nivel 3", "activa": 1, "en_revision": 0},
            {"id": 12, "entidad": "Banco Macro", "comercio": "Alpasion", "dias_semana": "Todos los días", "segmento": "Selecta · Nivel 4", "activa": 1, "en_revision": 0},
        ]
        diag_nuevo = cob.verificar_cobertura_y_niveles(
            promos_dia2,
            config={},
            snapshot_anterior=snap,
            evaluar_cobertura_global=True,
        )
        assert diag_nuevo["ok"] is False
        assert diag_nuevo["saltos_conocidos"] == 1
        assert [s["comercio"] for s in diag_nuevo["saltos_nivel_nuevos"]] == ["Alpasion"]
        assert "saltos_nivel_nuevos=1" in diag_nuevo["alertas"]
        lines_alerta = cob.formatear_alertas_cobertura(diag_nuevo)
        assert any("Alpasion" in ln and "[conocidos=1]" in ln for ln in lines_alerta)

    def test_snapshot_legacy_sin_clave_saltos_se_trata_como_baseline_inicial(self):
        promos = [
            {"id": 1, "entidad": "Banco Macro", "comercio": "Alba La Pergola", "dias_semana": "Todos los días", "segmento": "Selecta · Nivel 1", "activa": 1, "en_revision": 0},
            {"id": 2, "entidad": "Banco Macro", "comercio": "Alba La Pergola", "dias_semana": "Todos los días", "segmento": "Selecta · Nivel 2", "activa": 1, "en_revision": 0},
            {"id": 3, "entidad": "Banco Macro", "comercio": "Alba La Pergola", "dias_semana": "Todos los días", "segmento": "Selecta · Nivel 4", "activa": 1, "en_revision": 0},
        ]
        snapshot_legacy = {
            "fecha": "2026-12-29",
            "por_entidad": {"Banco Macro": 120},
        }
        for eval_global in (True, False):
            diag = cob.verificar_cobertura_y_niveles(
                promos,
                config={},
                snapshot_anterior=snapshot_legacy,
                evaluar_cobertura_global=eval_global,
            )
            assert diag["saltos_baseline_inicial"] is True
            assert diag["saltos_nivel_nuevos"] == []
            assert diag["saltos_conocidos"] == 1
            assert diag["ok"] is True
            assert cob.formatear_alertas_cobertura(diag) == []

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
