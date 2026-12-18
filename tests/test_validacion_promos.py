"""Tests unitarios con unittest para validaciones y guardrails de actualizar_promos_turso."""

import inspect
import json
import os
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import actualizar_promos_turso as apt  # noqa: E402


class TestNormalizarVigenciaDetalle(unittest.TestCase):
    def test_limpia_fechas_duplicadas_y_preserva_condiciones(self):
        casos = [
            ("hasta 2026-12-31", "2026-12-31", ""),
            ("hasta 2026-12-31.", "2026-12-31", ""),
            ("Vigente hasta 2026-12-31", "2026-12-31", ""),
            ("  vigente   hasta 2026-12-31. ", "2026-12-31", ""),
            ("Vigente hasta 2026-11-30", "2026-12-31", "Vigente hasta 2026-11-30"),
            (
                "Vigente hasta 2026-12-31 solo con QR MODO",
                "2026-12-31",
                "Vigente hasta 2026-12-31 solo con QR MODO",
            ),
            ("hasta 2026-02-30", "2026-02-30", "hasta 2026-02-30"),
            ("hasta 2026-12-31", "", "hasta 2026-12-31"),
            ("", "2026-12-31", ""),
            (None, "2026-12-31", ""),
        ]
        for vigencia, fecha_fin, esperado in casos:
            with self.subTest(vigencia=vigencia, fecha_fin=fecha_fin):
                self.assertEqual(apt.normalizar_vigencia_detalle(vigencia, fecha_fin), esperado)


class TestElegirVigenciaDetalleMerge(unittest.TestCase):
    def test_generica_no_pisa_existente_especifico(self):
        res = apt.elegir_vigencia_detalle_merge(
            "Solo con tarjeta Visa Signature en sucursales adheridas",
            "Vigente según portal oficial",
            "2026-12-31",
        )
        self.assertEqual(res, "Solo con tarjeta Visa Signature en sucursales adheridas")

    def test_nuevo_especifico_reemplaza_existente_generico(self):
        res = apt.elegir_vigencia_detalle_merge(
            "Vigente según portal oficial",
            "Tope mensual por cuenta, válido con QR MODO",
            "2026-12-31",
        )
        self.assertEqual(res, "Tope mensual por cuenta, válido con QR MODO")

    def test_duplicado_en_existente_se_limpia_en_merge(self):
        res = apt.elegir_vigencia_detalle_merge(
            "Vigente hasta 2026-12-31.",
            "hasta 2026-12-31",
            "2026-12-31",
        )
        self.assertEqual(res, "")


class TestValidarFechaIsoEstricta(unittest.TestCase):
    def test_fechas_validas_e_invalidas(self):
        self.assertEqual(apt.validar_fecha_iso_estricta("2026-12-31"), "2026-12-31")
        self.assertEqual(apt.validar_fecha_iso_estricta("2028-02-29"), "2028-02-29")
        for invalida in (
            "",
            None,
            "2026-02-30",
            "2026-13-01",
            "2026-00-10",
            "31/12/2026",
            "2026-12-31T23:59:59Z",
            "2026-1-5",
            "sin fecha",
        ):
            with self.subTest(invalida=invalida):
                self.assertEqual(apt.validar_fecha_iso_estricta(invalida), "")


class TestExtraerFechaFinDesdeTexto(unittest.TestCase):
    def test_casos_extraccion_fecha_fin(self):
        casos = [
            (("hasta 2026-12-31",), "2026-12-31"),
            (("vigente hasta 2027-10-31",), "2027-10-31"),
            (("Promo válida · Vigente hasta 2027-10-31.",), "2027-10-31"),
            (("hasta 2026-02-30",), ""),
            (("hasta 12 cuotas sin interés",), ""),
            (("", None), ""),
            (("Miércoles", "hasta 2027-03-15", "Banco Nación"), "2027-03-15"),
        ]
        for textos, esperado in casos:
            with self.subTest(textos=textos):
                self.assertEqual(apt.extraer_fecha_fin_desde_texto(*textos), esperado)


class TestRescateFechaFinYSinFechaVencida(unittest.TestCase):
    def test_caso_id_208_rescata_fecha_y_limpia_vigencia_detalle(self):
        promo = {
            "entidad": "Banco Galicia",
            "comercio": "Coto",
            "porcentaje": 25,
            "fecha_fin": "",
            "vigencia_detalle": "vigente hasta 2027-10-31",
        }
        limpia = apt.preparar_promo_para_guardado(promo, hoy_iso="2026-12-18")
        self.assertIsNotNone(limpia)
        assert limpia is not None
        self.assertEqual(limpia["fecha_fin"], "2027-10-31")
        self.assertEqual(limpia["vigencia_detalle"], "")

    def test_fecha_fin_vacia_no_se_descarta_en_parsers_ni_filtro(self):
        galicia = apt._parsear_galicia_directo(
            "Banco Galicia",
            "Banco",
            "https://www.galicia.ar/personas/promociones",
            "- Coto (Supermercados): 25% OFF | Miércoles",
            hoy_iso="2026-12-18",
        )
        self.assertEqual(len(galicia), 1)
        self.assertEqual(galicia[0]["fecha_fin"], "")

        bna = apt._parsear_bna_directo(
            "Banco Nación",
            "Banco",
            "https://semananacion.com.ar/semananacion",
            "- YPF [Combustibles]: 25% de descuento | Tope $15.000 | Viernes | Banco Nación",
            hoy_iso="2026-12-18",
        )
        self.assertEqual(len(bna), 1)
        self.assertEqual(bna[0]["fecha_fin"], "")

        playdigital = apt._parsear_playdigital_directo(
            "Banco Macro",
            "Banco",
            "https://www.macro.com.ar/beneficios",
            "- Carrefour: 30% OFF y hasta 12 cuotas sin interés | Tope $20.000",
        )
        self.assertEqual(len(playdigital), 1)
        self.assertEqual(playdigital[0]["fecha_fin"], "")

        modo = apt._parsear_modo_directo(
            "MODO",
            "Billetera",
            "https://www.modo.com.ar/promos",
            "- Jumbo: 20% de reintegro",
        )
        self.assertEqual(len(modo), 1)
        self.assertEqual(modo[0]["fecha_fin"], "")

        # Filtro de vigencia tipo promos_modo_vigentes no descarta fecha_fin=""
        hoy_iso = "2026-12-18"
        filtradas = [p for p in modo if not p.get("fecha_fin") or p.get("fecha_fin", "") >= hoy_iso]
        self.assertEqual(len(filtradas), 1)


class TestNormalizarEstadoAcumulable(unittest.TestCase):
    def test_default_ver_requisitos_para_bancos(self):
        self.assertEqual(apt.normalizar_estado_acumulable(None, "Banco Galicia"), "Ver requisitos")
        self.assertEqual(apt.normalizar_estado_acumulable("", "Banco Nación"), "Ver requisitos")

    def test_startswith_condicional_reemplaza_sin_afectar_otros(self):
        self.assertEqual(apt.normalizar_estado_acumulable("Condicional", "Banco Macro"), "Ver requisitos")
        self.assertEqual(
            apt.normalizar_estado_acumulable("  Condicional · según bases ", "BBVA"),
            "Ver requisitos",
        )
        # No debe usar coincidencia amplia por substring
        self.assertEqual(
            apt.normalizar_estado_acumulable("No condicional", "Banco Galicia"),
            "No condicional",
        )

    def test_modo_conserva_acumulable_por_defecto(self):
        self.assertEqual(
            apt.normalizar_estado_acumulable(None, "MODO"),
            "Acumulable · Con bancos adheridos",
        )
        self.assertEqual(
            apt.normalizar_estado_acumulable("Condicional · bases", "modo"),
            "Acumulable · Con bancos adheridos",
        )

    def test_respeta_otros_estados_validos(self):
        self.assertEqual(
            apt.normalizar_estado_acumulable("No acumulable", "Banco Galicia"),
            "No acumulable",
        )


class TestPrepararPromoParaGuardado(unittest.TestCase):
    def test_maneja_falta_de_fecha_fin_y_claves_opcionales_sin_keyerror(self):
        promo_minima = {
            "entidad": "Banco Galicia",
            "comercio": "Coto",
            "porcentaje": 25,
        }
        limpia = apt.preparar_promo_para_guardado(promo_minima, hoy_iso="2026-12-18")
        self.assertIsNotNone(limpia)
        assert limpia is not None
        self.assertEqual(limpia["entidad"], "Banco Galicia")
        self.assertEqual(limpia["comercio"], "Coto")
        self.assertEqual(limpia["fecha_fin"], "")
        self.assertEqual(limpia["porcentaje"], 25)
        self.assertEqual(limpia["tope_reintegro"], 0)
        self.assertEqual(limpia["cuotas_sin_interes"], 0)
        self.assertEqual(limpia["estado_acumulable"], "Ver requisitos")
        self.assertEqual(limpia["vigencia_detalle"], "")

    def test_fecha_fin_invalida_no_se_guarda_ni_rompe_comparacion(self):
        promo = {
            "entidad": "Banco Nación",
            "comercio": "YPF",
            "porcentaje": 25,
            "fecha_fin": "2026-02-30",
            "vigencia_detalle": "hasta 2026-02-30",
        }
        limpia = apt.preparar_promo_para_guardado(promo, hoy_iso="2026-12-18")
        self.assertIsNotNone(limpia)
        assert limpia is not None
        self.assertEqual(limpia["fecha_fin"], "")

    def test_limpia_vigencia_duplicada_y_evita_condicional(self):
        promo = {
            "entidad": "Banco Nación",
            "comercio": "YPF",
            "porcentaje": 30,
            "tope_reintegro": 15000,
            "cuotas_sin_interes": 3,
            "fecha_fin": "2026-12-31",
            "vigencia_detalle": "Vigente hasta 2026-12-31.",
            "estado_acumulable": "Condicional · revisar",
        }
        limpia = apt.preparar_promo_para_guardado(promo, hoy_iso="2026-12-18")
        self.assertIsNotNone(limpia)
        assert limpia is not None
        self.assertEqual(limpia["vigencia_detalle"], "")
        self.assertEqual(limpia["estado_acumulable"], "Ver requisitos")
        self.assertEqual(limpia["cuotas_sin_interes"], 3)

    def test_descarta_descuentos_fuera_de_rango_o_invalidos(self):
        for pct_invalido in (-1, -25, 101, 150, "veinte", True, False):
            with self.subTest(pct_invalido=pct_invalido):
                promo = {
                    "entidad": "Banco Macro",
                    "comercio": "Carrefour",
                    "porcentaje": pct_invalido,
                    "fecha_fin": "2026-12-31",
                }
                self.assertIsNone(apt.preparar_promo_para_guardado(promo, hoy_iso="2026-12-18"))

    def test_acepta_descuentos_dentro_de_rango_0_a_100(self):
        for pct_valido in (0, 15, 100):
            with self.subTest(pct_valido=pct_valido):
                promo = {
                    "entidad": "Banco Macro",
                    "comercio": "Carrefour",
                    "porcentaje": pct_valido,
                    "cuotas_sin_interes": 6 if pct_valido == 0 else 0,
                }
                limpia = apt.preparar_promo_para_guardado(promo, hoy_iso="2026-12-18")
                self.assertIsNotNone(limpia)
                assert limpia is not None
                self.assertEqual(limpia["porcentaje"], pct_valido)

    def test_descarta_cuotas_negativas_o_invalidas(self):
        for cuotas_inv in (-1, -6, "tres", True):
            with self.subTest(cuotas_inv=cuotas_inv):
                promo = {
                    "entidad": "Banco Santander",
                    "comercio": "Farmacity",
                    "porcentaje": 20,
                    "cuotas_sin_interes": cuotas_inv,
                }
                self.assertIsNone(apt.preparar_promo_para_guardado(promo, hoy_iso="2026-12-18"))

    def test_descarta_promo_vencida_y_sin_entidad_o_comercio(self):
        vencida = {
            "entidad": "Banco Galicia",
            "comercio": "Coto",
            "porcentaje": 20,
            "fecha_fin": "2026-11-30",
        }
        self.assertIsNone(apt.preparar_promo_para_guardado(vencida, hoy_iso="2026-12-18"))
        self.assertIsNone(apt.preparar_promo_para_guardado({"entidad": "", "comercio": "Coto", "porcentaje": 20}))
        self.assertIsNone(apt.preparar_promo_para_guardado({"entidad": "BBVA", "comercio": "", "porcentaje": 20}))
        self.assertIsNone(apt.preparar_promo_para_guardado(None))


class TestLlamarClaudeFallback(unittest.TestCase):
    @staticmethod
    def _mock_urlopen_body(body_dict: dict):
        resp = MagicMock()
        resp.read.return_value = json.dumps(body_dict).encode("utf-8")
        cm = MagicMock()
        cm.__enter__.return_value = resp
        cm.__exit__.return_value = False
        return cm

    def test_json_valido_default_y_env_max_tokens_y_timeout_90(self):
        body = {
            "stop_reason": "end_turn",
            "content": [{"type": "text", "text": '[{"comercio":"Coto","porcentaje":25}]'}],
        }
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "fake-key"}, clear=False):
            os.environ.pop("ANTHROPIC_MAX_TOKENS", None)
            with patch("urllib.request.urlopen", return_value=self._mock_urlopen_body(body)) as mock_open:
                res = apt._llamar_claude_fallback("Prompt base", "Banco Ciudad")

        self.assertEqual(res, [{"comercio": "Coto", "porcentaje": 25}])
        req_arg, kwargs = mock_open.call_args.args[0], mock_open.call_args.kwargs
        self.assertEqual(kwargs.get("timeout"), 90)
        sent = json.loads(req_arg.data.decode("utf-8"))
        self.assertEqual(sent["max_tokens"], 8192)
        self.assertIn("una sola línea", sent["messages"][0]["content"].lower())

        with patch.dict(
            os.environ,
            {"ANTHROPIC_API_KEY": "fake-key", "ANTHROPIC_MAX_TOKENS": "6144"},
            clear=False,
        ):
            with patch("urllib.request.urlopen", return_value=self._mock_urlopen_body(body)) as mock_open_env:
                res_env = apt._llamar_claude_fallback("Prompt base", "Banco Ciudad")
        self.assertEqual(res_env, [{"comercio": "Coto", "porcentaje": 25}])
        sent_env = json.loads(mock_open_env.call_args.args[0].data.decode("utf-8"))
        self.assertEqual(sent_env["max_tokens"], 6144)

        for invalido in ("500", "no-entero"):
            with self.subTest(invalido=invalido):
                with patch.dict(
                    os.environ,
                    {"ANTHROPIC_API_KEY": "fake-key", "ANTHROPIC_MAX_TOKENS": invalido},
                    clear=False,
                ):
                    with patch("urllib.request.urlopen", return_value=self._mock_urlopen_body(body)) as mock_inv:
                        apt._llamar_claude_fallback("Prompt base", "Banco Ciudad")
                sent_inv = json.loads(mock_inv.call_args.args[0].data.decode("utf-8"))
                self.assertEqual(sent_inv["max_tokens"], 8192)

    def test_respuesta_truncada_max_tokens_rescata_objetos_completos(self):
        raw_truncado = (
            '[{"comercio":"Coto","porcentaje":25,"tope_reintegro":10000},'
            '{"comercio":"Farmacity","porcentaje":20,"tope_reintegro":8000},'
            '{"comercio":"Carrefour","porcentaje":30,"vigencia_detalle":"Válido solo con Buepp y tarje'
        )
        body = {
            "stop_reason": "max_tokens",
            "content": [{"type": "text", "text": raw_truncado}],
        }
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "fake-key"}, clear=False):
            with patch("urllib.request.urlopen", return_value=self._mock_urlopen_body(body)):
                res = apt._llamar_claude_fallback("Prompt Banco Ciudad", "Banco Ciudad")

        self.assertEqual(
            res,
            [
                {"comercio": "Coto", "porcentaje": 25, "tope_reintegro": 10000},
                {"comercio": "Farmacity", "porcentaje": 20, "tope_reintegro": 8000},
            ],
        )

    def test_json_decode_error_con_end_turn_no_rescata_y_devuelve_none(self):
        raw_roto = '[{"comercio":"Coto","porcentaje":25},{"comercio":"YPF","porcentaje":'
        body = {
            "stop_reason": "end_turn",
            "content": [{"type": "text", "text": raw_roto}],
        }
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "fake-key"}, clear=False):
            with patch("urllib.request.urlopen", return_value=self._mock_urlopen_body(body)):
                res = apt._llamar_claude_fallback("Prompt Banco Ciudad", "Banco Ciudad")

        self.assertIsNone(res)


class TestParsearCiudadDirecto(unittest.TestCase):
    URL_CIUDAD = "https://www.bancociudad.com.ar/beneficios/"

    def test_mascara_dias_ciudad(self):
        casos = [
            ("L----SD", "Lunes, Sábado, Domingo"),
            ("---J---", "Jueves"),
            ("------D", "Domingo"),
            ("LMMJVSD", "Todos los días"),
            ("", ""),
            ("-------", ""),
            ("INVALID", ""),
        ]
        for mascara, esperado in casos:
            with self.subTest(mascara=mascara):
                self.assertEqual(apt._decodificar_dias_ciudad(mascara), esperado)

    def test_rouge_16057_cuotas_sin_tope_y_fechas_art(self):
        payload = {
            "beneficios": [
                {
                    "id": 16057,
                    "nombreRubro": "Navidad",
                    "comercio_nombre": "Rouge",
                    "descuento": 30,
                    "cuotas": 12,
                    "sin_tope": True,
                    "dias": "L----SD",
                    "medios_pago": [{"nombre": "VISA"}, {"nombre": "MASTERCARD"}, {"nombre": "BUEPP"}],
                    "resumen": "Especial Navidad -30% SIN TOPE y hasta 10 cuotas sin interés en perfumerías Rouge.",
                    "fechaDesde": "2026-12-19T03:00:00.000+00:00",
                    "fechaHasta": "2026-12-21T03:00:00.000+00:00",
                    "legales": "<p>Promoción válida en perfumerías Rouge.</p>",
                }
            ]
        }
        promos = apt._parsear_ciudad_directo(
            "Banco Ciudad", "Banco", self.URL_CIUDAD, json.dumps(payload), hoy_iso="2026-12-18"
        )
        self.assertEqual(len(promos), 1)
        p = promos[0]
        self.assertEqual(p["comercio"], "Rouge")
        self.assertEqual(p["porcentaje"], 30)
        self.assertEqual(p["cuotas_sin_interes"], 12)
        self.assertEqual(p["tope_reintegro"], 0)
        self.assertEqual(p["frecuencia_tope"], "Sin tope")
        self.assertEqual(p["dias_semana"], "Lunes, Sábado, Domingo")
        self.assertEqual(p["fecha_inicio"], "2026-12-19")
        self.assertEqual(p["fecha_fin"], "2026-12-21")
        self.assertEqual(p["rubro"], "Farmacias y Perfumerías")
        self.assertEqual(p["url_fuente"], self.URL_CIUDAD)

    def test_promo_vencida_se_omite(self):
        payload = {
            "beneficios": [
                {
                    "id": 999,
                    "nombreRubro": "Supermercados",
                    "comercio_nombre": "Coto",
                    "descuento": 20,
                    "cuotas": 0,
                    "sin_tope": False,
                    "dias": "L------",
                    "fechaDesde": "2026-11-01T03:00:00.000+00:00",
                    "fechaHasta": "2026-12-01T03:00:00.000+00:00",
                    "legales": "Tope de reintegro de $10.000 mensual.",
                }
            ]
        }
        promos = apt._parsear_ciudad_directo(
            "Banco Ciudad", "Banco", self.URL_CIUDAD, json.dumps(payload), hoy_iso="2026-12-18"
        )
        self.assertEqual(promos, [])

    def test_promo_sin_fecha_hasta_deja_fecha_fin_vacia(self):
        payload = {
            "beneficios": [
                {
                    "id": 1001,
                    "nombreRubro": "Electro",
                    "comercio_nombre": "Frávega",
                    "descuento": 15,
                    "cuotas": 6,
                    "sin_tope": False,
                    "dias": "---J---",
                    "fechaDesde": "",
                    "fechaHasta": "",
                    "legales": "",
                }
            ]
        }
        promos = apt._parsear_ciudad_directo(
            "Banco Ciudad", "Banco", self.URL_CIUDAD, json.dumps(payload), hoy_iso="2026-12-18"
        )
        self.assertEqual(len(promos), 1)
        self.assertEqual(promos[0]["fecha_fin"], "")
        self.assertNotIn(promos[0]["fecha_fin"], ("2026-12-31", "2099-12-31"))

    def test_extraccion_tope_desde_legales_y_diferenciacion_combustible(self):
        payload = {
            "beneficios": [
                {
                    "id": 15787,
                    "nombreRubro": "Combustible",
                    "comercio_nombre": "Combustible.",
                    "descuento": 10,
                    "cuotas": 0,
                    "sin_tope": False,
                    "dias": "------D",
                    "resumen": "10% en estaciones YPF, SHELL y AXION los domingos.",
                    "fechaDesde": "2026-07-01T03:00:00.000+00:00",
                    "fechaHasta": "2026-12-31T03:00:00.000+00:00",
                    "legales": "<p>Con un tope m&aacute;ximo de devoluci&oacute;n mensual por cliente de $10.000.</p>",
                },
                {
                    "id": 15981,
                    "nombreRubro": "Combustible",
                    "comercio_nombre": "Combustible.",
                    "descuento": 20,
                    "cuotas": 0,
                    "sin_tope": False,
                    "dias": "------D",
                    "resumen": "¡Exclusivo para clientes con acreditación haberes y jubilados! 20% en combustible.",
                    "fechaDesde": "2026-10-01T03:00:00.000+00:00",
                    "fechaHasta": "2026-12-31T03:00:00.000+00:00",
                    "legales": "<p>Tope de reintegro mensual por cliente de $15.000.</p>",
                },
            ]
        }
        promos = apt._parsear_ciudad_directo(
            "Banco Ciudad", "Banco", self.URL_CIUDAD, json.dumps(payload), hoy_iso="2026-12-18"
        )
        self.assertEqual(len(promos), 2)
        self.assertEqual(promos[0]["comercio"], "Combustible")
        self.assertEqual(promos[0]["tope_reintegro"], 10000)
        self.assertEqual(promos[0]["frecuencia_tope"], "Por mes")
        self.assertEqual(promos[0]["rubro"], "Combustibles")
        self.assertEqual(promos[1]["comercio"], "Combustible (Haberes y Jubilados)")
        self.assertEqual(promos[1]["tope_reintegro"], 15000)
        self.assertEqual(promos[1]["segmento"], "Plan Sueldo / Jubilados")


class TestBuscarPromoExistenteYRubroUpdate(unittest.TestCase):
    def test_match_exacto_prioriza_sobre_subcadena(self):
        existentes = [
            {
                "id": 531,
                "activa": 1,
                "entidad": "Banco Ciudad",
                "comercio": "Combustible (Haberes y Jubilados)",
            },
            {
                "id": 252,
                "activa": 1,
                "entidad": "Banco Ciudad",
                "comercio": "Combustible",
            },
        ]
        encontrada = apt._buscar_promo_existente(existentes, "Banco Ciudad", "Combustible")
        self.assertIsNotNone(encontrada)
        assert encontrada is not None
        self.assertEqual(encontrada["id"], 252)

    def test_busqueda_combustible_haberes_devuelve_exacto(self):
        existentes = [
            {
                "id": 252,
                "activa": 1,
                "entidad": "Banco Ciudad",
                "comercio": "Combustible",
            },
            {
                "id": 531,
                "activa": 1,
                "entidad": "Banco Ciudad",
                "comercio": "Combustible (Haberes y Jubilados)",
            },
        ]
        encontrada = apt._buscar_promo_existente(
            existentes, "Banco Ciudad", "Combustible (Haberes y Jubilados)"
        )
        self.assertIsNotNone(encontrada)
        assert encontrada is not None
        self.assertEqual(encontrada["id"], 531)

    def test_fallback_subcadena_cuando_no_hay_exacto(self):
        existentes = [
            {
                "id": 100,
                "activa": 1,
                "entidad": "Banco Galicia",
                "comercio": "Coto / Coto Digital",
            },
        ]
        encontrada = apt._buscar_promo_existente(existentes, "Banco Galicia", "Coto")
        self.assertIsNotNone(encontrada)
        assert encontrada is not None
        self.assertEqual(encontrada["id"], 100)

    def test_sql_update_incluye_clausula_rubro_conservadora(self):
        fuente = inspect.getsource(apt.ejecutar_actualizacion_turso)
        clausula = (
            "rubro = CASE WHEN COALESCE(NULLIF(TRIM(rubro), ''), 'Otros') = 'Otros' "
            "AND ? != 'Otros' THEN ? ELSE rubro END,"
        )
        self.assertIn("UPDATE promociones", fuente)
        self.assertIn(clausula, fuente)

        # Verificación en SQLite en memoria de que solo reemplaza Otros/vacío/NULL
        conn = sqlite3.connect(":memory:")
        try:
            conn.execute("CREATE TABLE promociones (id INTEGER PRIMARY KEY, rubro TEXT)")
            conn.executemany(
                "INSERT INTO promociones (id, rubro) VALUES (?, ?)",
                [(1, "Otros"), (2, ""), (3, None), (4, "Supermercados")],
            )
            sql_test = (
                "UPDATE promociones "
                "SET rubro = CASE WHEN COALESCE(NULLIF(TRIM(rubro), ''), 'Otros') = 'Otros' "
                "AND ? != 'Otros' THEN ? ELSE rubro END"
            )
            conn.execute(sql_test, ("Combustibles", "Combustibles"))
            res = dict(conn.execute("SELECT id, rubro FROM promociones").fetchall())
            self.assertEqual(
                res,
                {1: "Combustibles", 2: "Combustibles", 3: "Combustibles", 4: "Supermercados"},
            )
        finally:
            conn.close()


class TestNuevosRubrosCanonicos(unittest.TestCase):
    URL_CIUDAD = "https://www.bancociudad.com.ar/beneficios/"

    def test_rubros_nuevos_en_rubros_validos_y_normalizar_rubro(self):
        nuevos = (
            ("Turismo", "turismo"),
            ("Mascotas", "mascotas"),
            ("Educación", "educacion"),
            ("Transporte y Movilidad", "transporte y movilidad"),
        )
        for canonico, variante in nuevos:
            with self.subTest(rubro=canonico):
                self.assertIn(canonico, apt.RUBROS_VALIDOS)
                self.assertEqual(apt.normalizar_rubro(canonico), canonico)
                self.assertEqual(apt.normalizar_rubro(variante), canonico)

    def test_parsear_ciudad_directo_clasifica_nuevos_rubros_y_mantiene_impuestos_en_otros(self):
        payload = {
            "beneficios": [
                {
                    "id": 2001,
                    "nombreRubro": "Turismo",
                    "comercio_nombre": "Aerolíneas Argentinas",
                    "descuento": 0,
                    "cuotas": 6,
                    "sin_tope": True,
                    "dias": "LMMJVSD",
                    "resumen": "6 cuotas sin interés en pasajes de Aerolíneas Argentinas.",
                    "fechaHasta": "2026-12-31T03:00:00.000+00:00",
                },
                {
                    "id": 2002,
                    "nombreRubro": "Otros",
                    "comercio_nombre": "Almundo",
                    "descuento": 10,
                    "cuotas": 6,
                    "sin_tope": False,
                    "dias": "LMMJVSD",
                    "resumen": "10% en hoteles y viajes en Almundo.",
                    "fechaHasta": "2026-12-31T03:00:00.000+00:00",
                },
                {
                    "id": 2003,
                    "nombreRubro": "Otros",
                    "comercio_nombre": "Centro Pet",
                    "descuento": 20,
                    "cuotas": 0,
                    "sin_tope": False,
                    "dias": "--M----",
                    "resumen": "20% en alimento balanceado en Centro Pet.",
                    "fechaHasta": "2026-12-31T03:00:00.000+00:00",
                },
                {
                    "id": 2004,
                    "nombreRubro": "Mascotas",
                    "comercio_nombre": "Ikeipet",
                    "descuento": 25,
                    "cuotas": 3,
                    "sin_tope": False,
                    "dias": "---J---",
                    "resumen": "25% en pet shop Ikeipet.",
                    "fechaHasta": "2026-12-31T03:00:00.000+00:00",
                },
                {
                    "id": 2005,
                    "nombreRubro": "Otros",
                    "comercio_nombre": "Colegio Público de Abogados",
                    "descuento": 0,
                    "cuotas": 3,
                    "sin_tope": False,
                    "dias": "LMMJVSD",
                    "resumen": "3 cuotas sin interés en matrícula.",
                    "fechaHasta": "2026-12-31T03:00:00.000+00:00",
                },
                {
                    "id": 2006,
                    "nombreRubro": "Otros",
                    "comercio_nombre": "Cpce",
                    "descuento": 0,
                    "cuotas": 6,
                    "sin_tope": False,
                    "dias": "LMMJVSD",
                    "resumen": "6 cuotas sin interés en Consejo Profesional.",
                    "fechaHasta": "2026-12-31T03:00:00.000+00:00",
                },
                {
                    "id": 2007,
                    "nombreRubro": "Otros",
                    "comercio_nombre": "Subte",
                    "descuento": 100,
                    "cuotas": 0,
                    "sin_tope": False,
                    "dias": "LMMJVSD",
                    "resumen": "Reintegro pagando Subte con contactless.",
                    "fechaHasta": "2026-12-31T03:00:00.000+00:00",
                },
                {
                    "id": 2008,
                    "nombreRubro": "Impuestos",
                    "comercio_nombre": "Impuestos AGIP",
                    "descuento": 20,
                    "cuotas": 0,
                    "sin_tope": False,
                    "dias": "LMMJVSD",
                    "resumen": "20% en pago de impuestos AGIP con Buepp.",
                    "fechaHasta": "2026-12-31T03:00:00.000+00:00",
                },
            ]
        }
        promos = apt._parsear_ciudad_directo(
            "Banco Ciudad", "Banco", self.URL_CIUDAD, json.dumps(payload), hoy_iso="2026-12-18"
        )
        por_comercio = {p["comercio"]: p["rubro"] for p in promos}
        self.assertEqual(por_comercio["Aerolíneas Argentinas"], "Turismo")
        self.assertEqual(por_comercio["Almundo"], "Turismo")
        self.assertEqual(por_comercio["Centro Pet"], "Mascotas")
        self.assertEqual(por_comercio["Ikeipet"], "Mascotas")
        self.assertEqual(por_comercio["Colegio Público de Abogados"], "Educación")
        self.assertEqual(por_comercio["Cpce"], "Educación")
        self.assertEqual(por_comercio["Subte"], "Transporte y Movilidad")
        self.assertEqual(por_comercio["Impuestos AGIP"], "Otros")

    def test_seo_resuelve_slugs_nuevos_rubros(self):
        import seo_paginas

        xml = seo_paginas.generar_sitemap_xml(
            base_url="https://radar-promociones.onrender.com",
            fecha_iso="2026-12-18",
        )
        for slug, esperado in (
            ("turismo", "Turismo"),
            ("mascotas", "Mascotas"),
            ("educacion", "Educación"),
            ("transporte-y-movilidad", "Transporte y Movilidad"),
        ):
            with self.subTest(slug=slug):
                info = seo_paginas.resolver_rubro_seo(slug)
                self.assertIsNotNone(info)
                assert info is not None
                self.assertEqual(info["nombre_db"], esperado)
                self.assertIn(f"/promos/{slug}/", xml)


class TestExtraerJsonObjeto(unittest.TestCase):
    def test_json_valido_limpio(self):
        self.assertEqual(
            apt._extraer_json_objeto('{"Almundo": "Turismo", "Ikeipet": "Mascotas"}'),
            {"Almundo": "Turismo", "Ikeipet": "Mascotas"},
        )

    def test_json_valido_seguido_de_texto_extra_con_otra_llave(self):
        raw = '{"Almundo": "Turismo"}\nNota adicional: formato {"comercio": "rubro"} aplicado.'
        self.assertEqual(apt._extraer_json_objeto(raw), {"Almundo": "Turismo"})

    def test_json_envuelto_en_markdown_seguido_de_nota(self):
        raw = '```json\n{"Centro Pet": "Mascotas"}\n```\nNota: el resto queda en Otros.'
        self.assertEqual(apt._extraer_json_objeto(raw), {"Centro Pet": "Mascotas"})

    def test_texto_sin_json_valido_devuelve_none(self):
        for caso in ("", "sin llaves aquí", "texto {roto: sin comillas}", "[1, 2, 3]"):
            with self.subTest(caso=caso):
                self.assertIsNone(apt._extraer_json_objeto(caso))


class TestParsearSupervielleDirecto(unittest.TestCase):
    URL_SUPERVIELLE = "https://www.supervielle.com.ar/personas/beneficios"

    HTML_FIXTURE = """
    <html><body>
      <article>
        <img alt="Changomás" src="/img/changomas.png" />
        <p>Supermercados</p>
        <h3>3 cuotas sin interés todos los días en Changomás</h3>
        <ul>
          <li>Sin interés</li>
          <li>Con tarjeta de crédito</li>
          <li>Vigente hasta el 31/01/2027</li>
        </ul>
      </article>
      <article>
        <img alt="COTO" src="/img/coto.png" />
        <p>Supermercados</p>
        <h3>25% de ahorro los martes en COTO</h3>
        <ul>
          <li>Sin tope de reintegro</li>
          <li>Con crédito y débito</li>
          <li>Pagando con MODO</li>
          <li>Vigente hasta el 31/01/2027</li>
        </ul>
      </article>
      <article>
        <img alt="Dia" src="/img/dia.jpg" />
        <p>Supermercados</p>
        <h3>20% de ahorro los viernes y sábados en Dia</h3>
        <ul>
          <li>Tope $20.000 por transacción</li>
          <li>Con crédito y débito</li>
          <li>Pagando con MODO</li>
          <li>Vigente hasta el 31/12/2026</li>
        </ul>
      </article>
      <article>
        <img alt="Toledo" src="/img/toledo.png" />
        <p>Supermercados</p>
        <h3>15% de ahorro los viernes en Toledo</h3>
        <ul>
          <li>Sin tope de reintegro</li>
          <li>Con crédito y débito</li>
          <li>Vigente hasta el 30/10/2026</li>
        </ul>
      </article>
    </body></html>
    """

    def test_parsear_supervielle_directo_con_fixtures_html(self):
        fake_resp = MagicMock()
        fake_resp.ok = True
        fake_resp.status_code = 200
        fake_resp.text = self.HTML_FIXTURE

        with patch.object(apt.requests, "get", return_value=fake_resp):
            ok, estado, texto_resumen = apt._parsear_supervielle_directo(
                self.URL_SUPERVIELLE, hoy_iso="2026-12-18"
            )

        self.assertTrue(ok)
        self.assertIn("3 promos vigentes", estado)

        promos = apt.parsear_promos_con_gemini(
            entidad="Banco Supervielle",
            tipo_entidad="Banco",
            url_fuente=self.URL_SUPERVIELLE,
            texto_web=texto_resumen,
            hoy_iso="2026-12-18",
        )
        self.assertEqual(len(promos), 3)
        por_comercio = {p["comercio"]: p for p in promos}
        self.assertNotIn("Toledo", por_comercio)

        chango = por_comercio["ChangoMás"]
        self.assertEqual(chango["porcentaje"], 0)
        self.assertEqual(chango["cuotas_sin_interes"], 3)
        self.assertEqual(chango["dias_semana"], "Todos los días")
        self.assertEqual(chango["fecha_fin"], "2027-01-31")
        self.assertEqual(chango["rubro"], "Supermercados")

        coto = por_comercio["Coto"]
        self.assertEqual(coto["porcentaje"], 25)
        self.assertEqual(coto["tope_reintegro"], 0)
        self.assertEqual(coto["frecuencia_tope"], "Sin tope")
        self.assertEqual(coto["dias_semana"], "Martes")
        self.assertEqual(coto["fecha_fin"], "2027-01-31")
        self.assertIn("MODO", coto["medio_pago"])

        dia = por_comercio["Supermercados Día"]
        self.assertEqual(dia["porcentaje"], 20)
        self.assertEqual(dia["tope_reintegro"], 20000)
        self.assertEqual(dia["frecuencia_tope"], "Por transacción")
        self.assertEqual(dia["dias_semana"], "Viernes, Sábado")
        self.assertEqual(dia["fecha_fin"], "2026-12-31")

    def test_dedup_supervielle_no_colisiona_con_modo_ni_inclusion_social(self):
        existentes = [
            {"id": 10, "activa": 1, "entidad": "MODO", "comercio": "Coto"},
            {"id": 11, "activa": 1, "entidad": "Banco Supervielle", "comercio": "Supermercados (Jubilados)"},
            {"id": 12, "activa": 1, "entidad": "Banco Supervielle", "comercio": "Coto"},
        ]
        encontrada = apt._buscar_promo_existente(existentes, "Banco Supervielle", "Coto")
        self.assertIsNotNone(encontrada)
        assert encontrada is not None
        self.assertEqual(encontrada["id"], 12)


class TestAislamientoFalloFuente(unittest.TestCase):
    def test_fuente_con_cero_registros_se_omite_sin_abortar_upsert_de_otras_fuentes(self):
        feeds_prueba = [
            {
                "entidad": "Cuenta DNI",
                "tipo_entidad": "Billetera",
                "nombre": "Cuenta DNI / Banco Provincia",
                "url": "https://www.bancoprovincia.com.ar/cuentadni/contenidos/cdniBeneficios",
            },
            {
                "entidad": "Banco Supervielle",
                "tipo_entidad": "Banco",
                "nombre": "Banco Supervielle Beneficios",
                "url": "https://www.supervielle.com.ar/personas/beneficios",
            },
        ]
        existentes_turso = [
            {
                "id": 1,
                "entidad": "Cuenta DNI",
                "rubro": "Supermercados",
                "comercio": "Comercios de Barrio",
                "porcentaje": 20,
                "tope_reintegro": 6000,
                "dias_semana": "Lunes, Martes",
                "fecha_fin": "2026-12-31",
                "vigencia_detalle": "Promo vigente",
                "frecuencia_tope": "Por semana",
                "alerta_vencimiento": "",
                "estado_auditoria": "Verificada",
                "activa": 1,
                "url_fuente": "https://www.bancoprovincia.com.ar/cuentadni/contenidos/cdniBeneficios",
                "ultima_verificacion": "10/12/2026 04:00",
            },
            {
                "id": 2,
                "entidad": "Banco Supervielle",
                "rubro": "Supermercados",
                "comercio": "Coto",
                "porcentaje": 20,
                "tope_reintegro": 10000,
                "dias_semana": "Martes",
                "fecha_fin": "2026-12-31",
                "vigencia_detalle": "",
                "frecuencia_tope": "Por mes",
                "alerta_vencimiento": "",
                "estado_auditoria": "Verificada",
                "activa": 1,
                "url_fuente": "https://www.supervielle.com.ar/personas/beneficios",
                "ultima_verificacion": "10/12/2026 04:00",
            },
        ]

        promos_supervielle = [
            {
                "entidad": "Banco Supervielle",
                "tipo_entidad": "Banco",
                "segmento": "Cartera General",
                "rubro": "Supermercados",
                "comercio": "Coto",
                "dias_semana": "Martes",
                "porcentaje": 25,
                "tope_reintegro": 0,
                "frecuencia_tope": "Sin tope",
                "medio_pago": "QR MODO / Tarjeta de Crédito y Débito",
                "cuotas_sin_interes": 0,
                "vigencia_detalle": "25% de ahorro los martes en Coto",
                "fuente": "Portal Supervielle",
                "fecha_fin": "2027-01-31",
                "url_fuente": "https://www.supervielle.com.ar/personas/beneficios",
                "exclusiones_criticas": "Verificar topes en portal",
                "solo_actualizar_si_no_es_modo": False,
            },
            {
                "entidad": "Banco Supervielle",
                "tipo_entidad": "Banco",
                "segmento": "Cartera General",
                "rubro": "Supermercados",
                "comercio": "ChangoMás",
                "dias_semana": "Todos los días",
                "porcentaje": 0,
                "tope_reintegro": 0,
                "frecuencia_tope": "",
                "medio_pago": "Tarjeta de Crédito",
                "cuotas_sin_interes": 3,
                "vigencia_detalle": "3 cuotas sin interés en ChangoMás",
                "fuente": "Portal Supervielle",
                "fecha_fin": "2027-01-31",
                "url_fuente": "https://www.supervielle.com.ar/personas/beneficios",
                "exclusiones_criticas": "Verificar topes en portal",
                "solo_actualizar_si_no_es_modo": False,
            },
        ]

        stmts_escritos = []

        def fake_consultar(feed):
            if "bancoprovincia" in feed["url"]:
                return True, "HTTP 200 · 0 reglas", ""
            return True, "Portal Supervielle · 2 promos vigentes", json.dumps({"promos": promos_supervielle})

        def fake_parsear(entidad, tipo_entidad, url_fuente, texto_web, hoy_iso=""):
            if "bancoprovincia" in url_fuente:
                return []  # Simula Cuenta DNI devolviendo 0 registros
            return list(promos_supervielle)

        def fake_ejecutar_lotes(pipeline_url, auth_token, stmts):
            stmts_escritos.extend(stmts)

        def fake_pipeline(pipeline_url, auth_token, stmts):
            if any("SELECT COUNT(*)" in sql for sql, _ in stmts):
                return [[{"total": 3}], [{"total": 0}]]
            return []

        with (
            patch.object(apt, "FEEDS_OFICIALES", feeds_prueba),
            patch.object(apt, "turso_execute_pipeline", side_effect=fake_pipeline),
            patch.object(apt, "asegurar_columnas_promociones_turso"),
            patch.object(
                apt,
                "consultar_conteos_vigentes_turso",
                return_value=({"cuenta dni": 1, "banco supervielle": 1}, {}, 2),
            ),
            patch.object(apt, "turso_query", return_value=existentes_turso),
            patch.object(apt, "obtener_promos_modo", return_value=([], "")),
            patch.object(apt, "consultar_portal_oficial", side_effect=fake_consultar),
            patch.object(apt, "parsear_promos_con_gemini", side_effect=fake_parsear),
            patch.object(apt, "_reclasificar_otros_con_claude", side_effect=lambda x: x),
            patch.object(apt, "_ejecutar_en_lotes", side_effect=fake_ejecutar_lotes),
            patch.object(apt, "limpiar_cache_render", return_value=True),
            patch.object(apt, "enviar_notificacion_telegram", return_value=False),
            patch.object(apt.time, "sleep"),
        ):
            res = apt.ejecutar_actualizacion_turso(
                turso_url="libsql://fake.turso.io",
                turso_token="fake-token",
            )

        # Solo Banco Supervielle contó como fuente OK y se upserteó completo
        self.assertEqual(res["fuentes_ok"], 1)
        self.assertEqual(res["actualizadas"], 1)
        self.assertEqual(res["insertadas"], 1)
        self.assertTrue(any("Cuenta DNI" in adv for adv in res["fuentes_protegidas"]))

        # La fila existente de Cuenta DNI (id=1) NO fue tocada ni dada de baja
        stmts_id_1 = [
            (sql, params)
            for sql, params in stmts_escritos
            if params and params[-1] == 1
        ]
        self.assertEqual(stmts_id_1, [])

        # Confirmar que se emitió UPDATE para id=2 (Coto) e INSERT para ChangoMás
        self.assertTrue(
            any("UPDATE promociones" in sql and params and params[-1] == 2 for sql, params in stmts_escritos)
        )
        self.assertTrue(
            any("INSERT INTO promociones" in sql and "ChangoMás" in params for sql, params in stmts_escritos)
        )


if __name__ == "__main__":
    unittest.main()
