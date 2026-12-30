"""Tests unitarios para atribución MODO vs Banco, niveles PlayDigital, no-colisión con en_revision=1 y desdoble Patagonia."""

from types import SimpleNamespace

import actualizar_promos_turso as apt


def _mock_response(status_code=200, json_data=None, text=""):
    return SimpleNamespace(
        ok=(200 <= status_code < 300),
        status_code=status_code,
        json=lambda: json_data,
        text=text,
    )


class TestModoAtribucionYMetadata:
    def test_modo_api_preserva_metadata_descarta_bancos_cubiertos_y_atribuye_no_cubiertos(self, monkeypatch):
        payload = {
            "slots": [
                {
                    "cards": [
                        {
                            "card_id": "cid-ypf-n1",
                            "card": {"validity_place": "YPF", "benefit": "30% de reintegro Nivel 1"},
                            "benefit": {
                                "name": "YPF Selecta",
                                "publication": {
                                    "slug": "30off-ypf1-macroselecta-oct26",
                                    "short_description": "2610-MacroSelecta-YPF-Nivel1-Presencial-30off",
                                },
                                "conditions": {
                                    "schedule": {
                                        "days_of_week": ["wednesday"],
                                        "stop_date": "2027-03-31",
                                    }
                                },
                            },
                        },
                        {
                            "card_id": "cid-agape-biz",
                            "card": {"validity_place": "AGAPE", "benefit": "30% de reintegro"},
                            "benefit": {
                                "name": "30% en AGAPE",
                                "publication": {
                                    "slug": "30off-agape-macrobusiness-jul26",
                                    "short_description": "2607-MacroBusiness-agape-Presencial-30off",
                                },
                                "conditions": {
                                    "schedule": {
                                        "days_of_week": ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"],
                                        "stop_date": "2027-03-31",
                                    }
                                },
                            },
                        },
                        {
                            "card_id": "cid-luccianos-icbc",
                            "card": {"validity_place": "Lucciano's", "benefit": "30% de reintegro"},
                            "benefit": {
                                "name": "30% en Lucciano's",
                                "publication": {
                                    "slug": "30-luccianos-icbc-ene26",
                                    "short_description": "2601-icbc-luccianos-presencial-30off",
                                },
                                "conditions": {
                                    "schedule": {
                                        "days_of_week": ["friday"],
                                        "stop_date": "2027-02-28",
                                    }
                                },
                            },
                        },
                        {
                            "card_id": "cid-corrientes-super",
                            "card": {"validity_place": "Supermercados", "benefit": "30% de reintegro"},
                            "benefit": {
                                "name": "30% en supermercados",
                                "publication": {
                                    "slug": "30-corrientes-supermercados-ene26",
                                    "short_description": "2601-corrientes-supermercados-presencialonline-30off",
                                },
                                "conditions": {
                                    "schedule": {
                                        "days_of_week": ["wednesday", "thursday"],
                                        "stop_date": "2026-12-31",
                                    }
                                },
                            },
                        },
                        {
                            "card_id": "cid-jumbo-modo",
                            "card": {"validity_place": "Jumbo", "benefit": "20% de reintegro"},
                            "benefit": {
                                "name": "20% en Jumbo",
                                "publication": {
                                    "slug": "jumbo-noviembre26",
                                    "short_description": "2611-Jumbo-Presencial-Online-20off",
                                },
                                "conditions": {
                                    "schedule": {
                                        "days_of_week": ["tuesday", "thursday"],
                                        "stop_date": "2027-01-31",
                                    }
                                },
                            },
                        },
                    ]
                }
            ]
        }

        monkeypatch.setattr(
            apt.requests,
            "get",
            lambda *args, **kwargs: _mock_response(200, json_data=payload),
        )

        ok, msg, texto = apt._consultar_modo_api(limit_total=50)
        assert ok is True
        # Macro (YPF, Agape) e ICBC (Lucciano's) se descartan ya desde _consultar_modo_api
        assert "2 promos" in msg
        assert "slug:30off-ypf1-macroselecta-oct26" not in texto
        assert "dias:Martes, Jueves" in texto
        assert "hasta 2027-01-31" in texto

        promos = apt._parsear_modo_directo(
            entidad="MODO",
            tipo_entidad="Billetera",
            url_fuente="https://www.modo.com.ar/promos",
            texto_web=texto,
            hoy_iso="2026-12-30",
        )

        # Macro (YPF, Agape) e ICBC (Lucciano's) se descartan porque tienen API directa
        assert len(promos) == 2
        por_entidad = {p["entidad"]: p for p in promos}
        assert set(por_entidad.keys()) == {"MODO", "Banco de Corrientes"}

        jumbo = por_entidad["MODO"]
        assert jumbo["comercio"] == "Jumbo"
        assert jumbo["dias_semana"] == "Martes, Jueves"
        assert jumbo["fecha_fin"] == "2027-01-31"
        assert jumbo["clave_externa"] == "modo_slot:cid-jumbo-modo"

        corrientes = por_entidad["Banco de Corrientes"]
        assert corrientes["comercio"] == "Supermercados"
        assert corrientes["dias_semana"] == "Miércoles, Jueves"
        assert corrientes["fecha_fin"] == "2026-12-31"
        assert corrientes["clave_externa"] == "playdigital:banco de corrientes:30-corrientes-supermercados-ene26"


class TestPlayDigitalNivelesYClaveExterna:
    def test_playdigital_macro_preserva_niveles_1_3_4_sin_truncamiento(self, monkeypatch):
        cards = []
        # Inyectar 140 cards de relleno para superar ampliamente los viejos 15.000 caracteres
        for i in range(140):
            cards.append(
                {
                    "slug": f"20off-comercio-{i}-macro-dic26",
                    "days_of_week": "LMXJVSD",
                    "stop_date": "2027-03-31",
                    "content": {
                        "row": [
                            {"text": f"Comercio Relleno Largo {i:03d}"},
                            {"text": "20% de reintegro"},
                            {"text": "20000"},
                            {"text": "Macro Preferencial"},
                        ]
                    },
                }
            )
        # Al final van los 3 niveles de YPF Selecta
        cards.extend(
            [
                {
                    "slug": "30off-ypf1-macroselecta-oct26",
                    "days_of_week": "X",
                    "stop_date": "2027-03-31",
                    "content": {
                        "row": [
                            {"text": "YPF"},
                            {"text": "30% de reintegro Nivel 1"},
                            {"text": "15000"},
                            {"text": "Macro Selecta"},
                        ]
                    },
                },
                {
                    "slug": "30off-ypf3-macroselecta-jun26",
                    "days_of_week": "X",
                    "stop_date": "2027-03-31",
                    "content": {
                        "row": [
                            {"text": "YPF"},
                            {"text": "30% de reintegro Nivel 3"},
                            {"text": "60000"},
                            {"text": "Macro Selecta"},
                        ]
                    },
                },
                {
                    "slug": "30off-ypf4-macroselecta-jun26",
                    "days_of_week": "X",
                    "stop_date": "2027-03-31",
                    "content": {
                        "row": [
                            {"text": "YPF"},
                            {"text": "30% de reintegro Nivel 4"},
                            {"text": "90000"},
                            {"text": "Macro Selecta"},
                        ]
                    },
                },
            ]
        )

        monkeypatch.setattr(
            apt.requests,
            "get",
            lambda *args, **kwargs: _mock_response(200, json_data={"data": {"cards": cards}}),
        )

        ok, _, texto = apt._consultar_playdigital_api(
            bank_uuid="6a089c91-a7d3-4199-a578-2132a3733f69",
            entidad="Macro",
            limit=200,
        )
        assert ok is True
        assert len(texto) > 15000

        promos = apt._parsear_playdigital_directo(
            entidad="Banco Macro",
            tipo_entidad="Banco",
            url_fuente="https://www.macro.com.ar/beneficios",
            texto_web=texto,
            hoy_iso="2026-12-30",
        )
        ypf_promos = [p for p in promos if p["comercio"] == "YPF"]
        assert len(ypf_promos) == 3

        por_seg = {p["segmento"]: p for p in ypf_promos}
        assert set(por_seg.keys()) == {
            "Selecta · Nivel 1",
            "Selecta · Nivel 3",
            "Selecta · Nivel 4",
        }
        assert por_seg["Selecta · Nivel 1"]["tope_reintegro"] == 15000
        assert por_seg["Selecta · Nivel 1"]["dias_semana"] == "Miércoles"
        assert por_seg["Selecta · Nivel 1"]["clave_externa"] == "playdigital:banco macro:30off-ypf1-macroselecta-oct26"

        assert por_seg["Selecta · Nivel 3"]["tope_reintegro"] == 60000
        assert por_seg["Selecta · Nivel 3"]["clave_externa"] == "playdigital:banco macro:30off-ypf3-macroselecta-jun26"

        assert por_seg["Selecta · Nivel 4"]["tope_reintegro"] == 90000
        assert por_seg["Selecta · Nivel 4"]["clave_externa"] == "playdigital:banco macro:30off-ypf4-macroselecta-jun26"

        # Deduplicación inteligente conserva las 3 filas por clave_externa
        dedup = apt.deduplicar_candidatas_inteligente(ypf_promos)
        assert len(dedup) == 3

    def test_segmentos_compuestos_en_normalizar_e_inferir(self):
        assert apt._normalizar_segmento_entidad("Banco Macro", "30% Nivel 5 Macro Selecta") == "Selecta · Nivel 5"
        assert apt._normalizar_segmento_entidad("Banco Macro", "Macro Business 30%") == "Macro Business"
        assert apt._normalizar_segmento_entidad("Banco Macro", "Macro Preferencial Nivel 2") == "Preferencial · Nivel 2"
        assert apt._normalizar_segmento_entidad("Banco Patagonia", "Clásica Plus") == "Clásica Plus"

        seg_inf = apt.inferir_segmento_paquete(
            {
                "entidad": "Banco Macro",
                "comercio": "YPF",
                "segmento": "Cartera General",
                "vigencia_detalle": "Exclusivo Macro Selecta · 30% de reintegro Nivel 3",
            }
        )
        assert seg_inf == "Selecta · Nivel 3"


class TestNoColisionConEnRevisionYMismaEntidad:
    def test_id_202_en_revision_no_bloquea_alta_de_niveles_ypf(self):
        existentes = [
            {
                "id": 202,
                "activa": 1,
                "en_revision": 1,
                "estado_auditoria": "En revisión",
                "entidad": "Banco Macro",
                "comercio": "YPF",
                "segmento": "General",
                "clave_externa": "",
            },
            {
                "id": 900,
                "activa": 1,
                "en_revision": 0,
                "estado_auditoria": "Verificada",
                "entidad": "Banco Macro",
                "comercio": "YPF",
                "segmento": "Selecta · Nivel 1",
                "clave_externa": "playdigital:banco macro:30off-ypf1-macroselecta-oct26",
            },
        ]

        # Nivel 1 coincide con id=900 por clave_externa
        m1 = apt._buscar_promo_existente(
            existentes,
            "Banco Macro",
            "YPF",
            clave_externa="playdigital:banco macro:30off-ypf1-macroselecta-oct26",
            segmento="Selecta · Nivel 1",
        )
        assert m1 is not None and m1["id"] == 900

        # Nivel 3 y Nivel 4 NO colisionan con id=202 (en_revision=1) ni con id=900 (Nivel 1)
        m3 = apt._buscar_promo_existente(
            existentes,
            "Banco Macro",
            "YPF",
            clave_externa="playdigital:banco macro:30off-ypf3-macroselecta-jun26",
            segmento="Selecta · Nivel 3",
        )
        m4 = apt._buscar_promo_existente(
            existentes,
            "Banco Macro",
            "YPF",
            clave_externa="playdigital:banco macro:30off-ypf4-macroselecta-jun26",
            segmento="Selecta · Nivel 4",
        )
        assert m3 is None
        assert m4 is None

        # Si el propio id=202 tuviera la MISMA clave_externa, sí la devuelve para proteger en_revision=1
        existentes_con_ext = [
            {**existentes[0], "clave_externa": "playdigital:banco macro:legacy-202"},
        ]
        m_rev = apt._buscar_promo_existente(
            existentes_con_ext,
            "Banco Macro",
            "YPF",
            clave_externa="playdigital:banco macro:legacy-202",
            segmento="General",
        )
        assert m_rev is not None and m_rev["id"] == 202


class TestPatagoniaDesdobleMultiPaquete:
    def test_patagonia_desdobla_clasica_plus_y_singular_sin_plan_sueldo(self):
        html = """
        <html><body><ul>
          <li class="product-item">
            <a href="https://ahorrosybeneficios.bancopatagonia.com.ar/ahorrosybeneficios/grido.html">
              <div class="product-item-name">Grido</div>
            </a>
            <div class="dias">Viernes</div>
            <div class="list-vigencia">DESDE 01/04/2026 AL 31/12/2026</div>
            <div class="list-tope">Ver tope</div>
            <div class="list-promo-footer">CLASICA PLUS 20 % SINGULAR 30 %</div>
          </li>
        </ul></body></html>
        """
        promos = apt._parsear_patagonia_html(html, hoy_iso="2026-04-20")
        assert len(promos) == 2
        por_seg = {p["segmento"]: p for p in promos}
        assert set(por_seg.keys()) == {"Clásica Plus", "Patagonia Singular"}
        assert por_seg["Clásica Plus"]["porcentaje"] == 20
        assert por_seg["Patagonia Singular"]["porcentaje"] == 30
        assert por_seg["Clásica Plus"]["dias_semana"] == "Viernes"
        assert por_seg["Patagonia Singular"]["dias_semana"] == "Viernes"
