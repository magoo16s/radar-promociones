"""Tests unitarios para guardrails de tope excesivo (>=250k) e inferencia automática de segmento/paquete."""

import pytest

import actualizar_promos_turso as apt


class TestGuardrailTopeExcesivo:
    @pytest.mark.parametrize("tope_absurdo", [250_000, 300_000, 3_000_000])
    def test_sanear_anula_topes_excesivos_y_registra_advertencia(self, tope_absurdo, capsys):
        promo = {
            "id": 1332,
            "entidad": "Personal Pay",
            "comercio": "Supermercados Día",
            "rubro": "Supermercados",
            "segmento": "Cartera General",
            "porcentaje": 15,
            "tope_reintegro": tope_absurdo,
            "frecuencia_tope": "Por mes",
            "vigencia_detalle": "15% de reintegro",
            "fuente": "Portal Personal Pay",
            "fecha_fin": "2027-03-31",
        }
        saneada, motivos = apt.sanear_promo_antes_de_turso(promo)
        captured = capsys.readouterr()

        assert saneada["tope_reintegro"] == 0
        assert f"tope_anomalo_excesivo:{tope_absurdo}" in motivos
        assert "[WARN][SANEAMIENTO]" in captured.out

        preparada = apt.preparar_promo_para_guardado(promo, hoy_iso="2026-12-30")
        assert preparada is not None
        assert preparada["tope_reintegro"] == 0

    @pytest.mark.parametrize("tope_valido", [15_000, 60_000, 90_000, 180_000, 200_000, 249_999])
    def test_sanear_preserva_topes_razonables_menores_a_250k(self, tope_valido):
        promo = {
            "entidad": "Banco Macro",
            "comercio": "BedTime",
            "rubro": "Hogar y Construcción",
            "segmento": "Cartera General",
            "porcentaje": 20,
            "tope_reintegro": tope_valido,
            "frecuencia_tope": "Por mes",
            "vigencia_detalle": "20% de reintegro",
            "fuente": "API PlayDigital",
            "fecha_fin": "2027-03-31",
        }
        saneada, motivos = apt.sanear_promo_antes_de_turso(promo)
        assert saneada["tope_reintegro"] == tope_valido
        assert not any(m.startswith("tope_anomalo") for m in motivos)

    @pytest.mark.parametrize("tope_real_api", [300_000, 400_000, 450_000, 600_000])
    def test_sanear_conserva_topes_altos_respaldados_por_api_estructurada(self, tope_real_api):
        promo = {
            "entidad": "Banco Macro",
            "comercio": "Almundo",
            "rubro": "Turismo",
            "segmento": "Selecta · Nivel 4",
            "porcentaje": 30,
            "tope_reintegro": tope_real_api,
            "frecuencia_tope": "Por mes",
            "vigencia_detalle": "30% de reintegro Nivel 4",
            "fuente": "API PlayDigital",
            "fecha_fin": "2027-03-31",
        }
        saneada, motivos = apt.sanear_promo_antes_de_turso(promo)
        assert saneada["tope_reintegro"] == tope_real_api
        assert f"tope_alto_respaldado_api:{tope_real_api}" in motivos
        assert not any(m.startswith("tope_anomalo") for m in motivos)

        # El segundo guardrail en preparar_promo_para_guardado también debe preservarlo
        preparada = apt.preparar_promo_para_guardado(promo, hoy_iso="2026-12-30")
        assert preparada is not None
        assert preparada["tope_reintegro"] == tope_real_api

    @pytest.mark.parametrize("fuente_no_estructurada", ["Portal Personal Pay", "Actualización Automática Gemini", ""])
    def test_preparar_bloquea_tope_300k_en_fuentes_no_estructuradas(self, fuente_no_estructurada):
        promo = {
            "entidad": "Personal Pay",
            "comercio": "Supermercados Día",
            "rubro": "Supermercados",
            "segmento": "Cartera General",
            "porcentaje": 15,
            "tope_reintegro": 300_000,
            "frecuencia_tope": "Por mes",
            "vigencia_detalle": "15% de reintegro",
            "fuente": fuente_no_estructurada,
            "fecha_fin": "2027-03-31",
        }
        preparada = apt.preparar_promo_para_guardado(promo, hoy_iso="2026-12-30")
        assert preparada is not None
        assert preparada["tope_reintegro"] == 0

    def test_sanear_bloquea_tope_desproporcionado_incluso_en_api_estructurada(self):
        promo = {
            "entidad": "Banco Macro",
            "comercio": "Almundo",
            "rubro": "Turismo",
            "segmento": "Selecta · Nivel 4",
            "porcentaje": 30,
            "tope_reintegro": 3_000_000,
            "frecuencia_tope": "Por mes",
            "vigencia_detalle": "30% de reintegro Nivel 4",
            "fuente": "API PlayDigital",
            "fecha_fin": "2027-03-31",
        }
        saneada, motivos = apt.sanear_promo_antes_de_turso(promo)
        assert saneada["tope_reintegro"] == 0
        assert "tope_anomalo_excesivo:3000000" in motivos

        preparada = apt.preparar_promo_para_guardado(promo, hoy_iso="2026-12-30")
        assert preparada is not None
        assert preparada["tope_reintegro"] == 0


class TestInferenciaSegmentoPaquete:
    @pytest.mark.parametrize(
        "segmento_in,entidad,comercio,pct,vigencia,exclusiones,esperado",
        [
            ("Cartera General", "Banco Nación", "Gastronomía Black", 35, "35% de descuento", "", "Black"),
            ("Cartera General", "Banco Macro", "Heladerias", 30, "30% de reintegro Nivel 4", "", "Nivel 4"),
            ("General", "Banco Macro", "YPF", 30, "Exclusivo clientes Selecta", "", "Selecta"),
            ("", "Banco Galicia", "Coto", 30, "Solo cartera Éminent", "", "Éminent"),
            ("Cartera General", "Banco Galicia", "Carrefour", 30, "", "Válido para clientes Eminent", "Éminent"),
            ("Cartera General", "Banco Supervielle", "Bodega", 30, "Exclusivo Identité", "", "Identité"),
            ("Cartera General", "Banco Patagonia", "Awada", 25, "Exclusivo Patagonia Singular", "", "Patagonia Singular"),
            ("Cartera General", "Banco Ciudad", "Farmacias Jubilados", 20, "20% de descuento", "", "Jubilados"),
            ("General", "Banco Nación", "Supermercados", 30, "Exclusivo Plan Sueldo", "", "Plan Sueldo"),
            ("Cartera General", "Banco Patagonia", "Carrefour", 30, "Plan Sueldo y Jubilados", "", "Plan Sueldo / Jubilados"),
        ],
    )
    def test_infiere_segmento_cuando_viene_general_o_vacio(
        self, segmento_in, entidad, comercio, pct, vigencia, exclusiones, esperado
    ):
        promo = {
            "entidad": entidad,
            "comercio": comercio,
            "rubro": "Gastronomía",
            "segmento": segmento_in,
            "porcentaje": pct,
            "tope_reintegro": 60_000,
            "frecuencia_tope": "Por mes",
            "vigencia_detalle": vigencia,
            "exclusiones_criticas": exclusiones,
            "fuente": "API BNA",
            "fecha_fin": "2027-03-31",
        }
        saneada, motivos = apt.sanear_promo_antes_de_turso(promo)
        assert saneada["segmento"] == esperado
        assert f"segmento_inferido:{esperado}" in motivos

        preparada = apt.preparar_promo_para_guardado(promo, hoy_iso="2026-12-30")
        assert preparada is not None
        assert preparada["segmento"] == esperado

    def test_no_confunde_black_friday_con_paquete_black(self):
        promo = {
            "entidad": "Banco Galicia",
            "comercio": "Frávega",
            "rubro": "Electro y Tecnología",
            "segmento": "Cartera General",
            "porcentaje": 20,
            "tope_reintegro": 25_000,
            "vigencia_detalle": "20% especial Black Friday",
            "fuente": "Portal Galicia",
        }
        saneada, motivos = apt.sanear_promo_antes_de_turso(promo)
        assert saneada["segmento"] == "Cartera General"
        assert not any(m.startswith("segmento_inferido") for m in motivos)

    def test_no_pisa_segmento_especifico_existente(self):
        promo = {
            "entidad": "Banco Macro",
            "comercio": "La Paloma",
            "rubro": "Gastronomía",
            "segmento": "Selecta",
            "porcentaje": 30,
            "tope_reintegro": 180_000,
            "vigencia_detalle": "30% de reintegro Nivel 4",
            "fuente": "API PlayDigital",
        }
        saneada, motivos = apt.sanear_promo_antes_de_turso(promo)
        assert saneada["segmento"] == "Selecta"
        assert not any(m.startswith("segmento_inferido") for m in motivos)

    def test_respeta_en_revision_1_sin_modificar_ni_reactivar(self):
        promo = {
            "id": 952,
            "entidad": "Banco Santander",
            "comercio": "Gastronomía Black",
            "rubro": "Gastronomía",
            "segmento": "Cartera General",
            "porcentaje": 30,
            "tope_reintegro": 3_000_000,
            "vigencia_detalle": "30% de reintegro Nivel 4",
            "en_revision": 1,
            "fuente": "API PlayDigital",
        }
        saneada, motivos = apt.sanear_promo_antes_de_turso(promo)
        assert saneada["en_revision"] == 1
        assert saneada["segmento"] == "Cartera General"
        assert saneada["tope_reintegro"] == 3_000_000
        assert motivos == ["en_revision_protegida"]

    def test_buho_cafe_macro_platinum_nunca_infiere_buho(self):
        # 1) Flujo completo PlayDigital -> saneamiento para #2830 (Banco Macro · Buho Cafe)
        texto_macro = (
            "- Buho Cafe: 20% de reintegro | Tope $20000 | Todos los días | hasta 2027-03-31 | "
            "rubro:Gastronomía | slug:20off-buhocafe-macro-platinum-mar26 | Banco Banco Macro"
        )
        promos = apt._parsear_playdigital_directo(
            entidad="Banco Macro",
            tipo_entidad="Banco",
            url_fuente="https://www.macro.com.ar/beneficios",
            texto_web=texto_macro,
            hoy_iso="2026-12-30",
        )
        assert len(promos) == 1
        assert promos[0]["segmento"] == "Platinum"
        saneada, motivos = apt.sanear_promo_antes_de_turso(promos[0])
        assert saneada["segmento"] == "Platinum"
        assert not any("Búho" in m for m in motivos)

        # 2) Incluso si entrara como Cartera General sin slug, Banco Macro · Buho Cafe NO infiere Búho
        saneada_cg, motivos_cg = apt.sanear_promo_antes_de_turso(
            {
                "entidad": "Banco Macro",
                "comercio": "Buho Cafe",
                "rubro": "Gastronomía",
                "segmento": "Cartera General",
                "porcentaje": 20,
                "tope_reintegro": 20_000,
                "vigencia_detalle": "20% de reintegro",
                "fuente": "API PlayDigital",
            }
        )
        assert saneada_cg["segmento"] == "Cartera General"
        assert not any(m.startswith("segmento_inferido") for m in motivos_cg)

        # 3) Otros paquetes propietarios no se filtran entre entidades, pero Banco Hipotecario sí infiere Búho One
        saneada_otro, _ = apt.sanear_promo_antes_de_turso(
            {
                "entidad": "Banco Galicia",
                "comercio": "Vinoteca Selecta",
                "rubro": "Gastronomía",
                "segmento": "Cartera General",
                "porcentaje": 20,
                "tope_reintegro": 15_000,
                "vigencia_detalle": "20% de descuento",
                "fuente": "Portal Galicia",
            }
        )
        assert saneada_otro["segmento"] == "Cartera General"

        saneada_hipo, motivos_hipo = apt.sanear_promo_antes_de_turso(
            {
                "entidad": "Banco Hipotecario",
                "comercio": "YPF",
                "rubro": "Combustibles",
                "segmento": "Cartera General",
                "porcentaje": 15,
                "tope_reintegro": 8_000,
                "vigencia_detalle": "Exclusivo clientes Búho One",
                "fuente": "API PlayDigital",
            }
        )
        assert saneada_hipo["segmento"] == "Búho One"
        assert "segmento_inferido:Búho One" in motivos_hipo
