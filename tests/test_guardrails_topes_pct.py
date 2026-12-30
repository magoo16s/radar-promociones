"""Tests unitarios y E2E en memoria para guardrails de topes anómalos y consistencia de porcentaje."""

import json
import sqlite3
from unittest.mock import MagicMock, patch

import pytest

import actualizar_promos_turso as apt


def _mock_response(status_code=200, json_data=None, text=""):
    resp = MagicMock()
    resp.status_code = status_code
    resp.ok = 200 <= status_code < 300
    resp.text = text
    resp.json.return_value = json_data
    return resp


def _crear_db_turso_memoria() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE promociones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entidad TEXT,
            tipo_entidad TEXT,
            segmento TEXT,
            rubro TEXT,
            comercio TEXT,
            dias_semana TEXT,
            porcentaje REAL,
            tope_reintegro INTEGER,
            frecuencia_tope TEXT,
            medio_pago TEXT,
            cuotas_sin_interes INTEGER,
            vigencia_detalle TEXT,
            fuente TEXT,
            fecha_fin TEXT,
            ultima_actualizacion TEXT,
            ultima_verificacion TEXT,
            alerta_vencimiento TEXT,
            url_fuente TEXT,
            exclusiones_criticas TEXT,
            programa_loyalty TEXT DEFAULT 'Descuento Directo',
            zona_geografica TEXT DEFAULT 'Todo el país',
            estado_acumulable TEXT,
            detalle_acumulable TEXT,
            canal_valido TEXT DEFAULT 'Presencial y tienda online oficial',
            rail_pago TEXT DEFAULT '',
            demora_acreditacion TEXT DEFAULT 'En resumen o en cuenta según condiciones',
            reportes INTEGER DEFAULT 0,
            reportes_count INTEGER DEFAULT 0,
            estado_auditoria TEXT DEFAULT 'Verificada',
            en_revision INTEGER DEFAULT 0,
            activa INTEGER DEFAULT 1,
            clave_externa TEXT DEFAULT '',
            url_fuente_es_generica INTEGER DEFAULT 0,
            url_comercio_oficial TEXT DEFAULT '',
            exclusiones_tags TEXT DEFAULT '[]',
            exclusiones_habituales_super INTEGER DEFAULT 0,
            exclusiones_habituales_texto TEXT DEFAULT ''
        );
        CREATE TABLE metadata_actualizacion (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha_hora TEXT,
            fuentes_ok INTEGER,
            fuentes_total INTEGER,
            detalle_log TEXT
        );
        CREATE TABLE log_actualizaciones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha_hora TEXT,
            origen TEXT,
            fuentes_ok INTEGER,
            promos_activas INTEGER,
            promos_dadas_baja INTEGER,
            detalle TEXT
        );
        CREATE TABLE salud_entidades_historial (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha_hora TEXT,
            entidad TEXT,
            promos_activas INTEGER
        );
        """
    )
    return conn


def _ejecutar_pipeline_sqlite(conn: sqlite3.Connection, statements):
    resultados = []
    cur = conn.cursor()
    for sql, params in statements:
        sql_clean = sql.strip()
        sql_up = sql_clean.upper()
        if sql_up in ("BEGIN", "COMMIT", "ROLLBACK"):
            resultados.append([])
            continue
        cur.execute(sql_clean, tuple(params))
        if cur.description:
            cols = [d[0] for d in cur.description]
            resultados.append([dict(zip(cols, r)) for r in cur.fetchall()])
        else:
            resultados.append([])
    conn.commit()
    return resultados


class TestGuardrailTopesAnomalos:
    @pytest.mark.parametrize(
        "tope,esperado_anomalo,prefijo_motivo",
        [
            (0, False, ""),
            (100, False, ""),
            (750, False, ""),
            (2000, False, ""),
            (2500, False, ""),
            (6000, False, ""),
            (10000, False, ""),
            (20000, False, ""),
            (30000, False, ""),
            (5_000_000, False, ""),
            (-500, True, "tope_negativo:"),
            (3, True, "tope_muy_bajo:"),
            (12, True, "tope_muy_bajo:"),
            (99, True, "tope_muy_bajo:"),
            (2020, True, "tope_parece_anio:"),
            (2025, True, "tope_parece_anio:"),
            (2026, True, "tope_parece_anio:"),
            (2027, True, "tope_parece_anio:"),
            (2030, True, "tope_parece_anio:"),
            (2039, True, "tope_parece_anio:"),
            (15_892_980, True, "tope_excesivo:"),
        ],
    )
    def test_es_tope_anomalo_clasifica_anios_montos_bajos_y_presupuestos(
        self, tope, esperado_anomalo, prefijo_motivo
    ):
        es_anom, motivo = apt.es_tope_anomalo(tope)
        assert es_anom is esperado_anomalo
        if prefijo_motivo:
            assert motivo.startswith(prefijo_motivo)
        else:
            assert motivo == ""

    def test_sanear_y_preparar_anulan_topes_anio_2026_2027_y_preservan_validos(self):
        # Caso real id=1291 (Banco Comafi · El Tunel · API PlayDigital) con tope anómalo 2026
        promo_1291_anio = {
            "id": 1291,
            "entidad": "Banco Comafi",
            "comercio": "El Tunel",
            "rubro": "Supermercados",
            "porcentaje": 25,
            "tope_reintegro": 2026,
            "frecuencia_tope": "Por mes",
            "vigencia_detalle": "25% de reintegro",
            "fuente": "API PlayDigital",
            "fecha_fin": "2026-12-31",
            "url_fuente": "https://www.comafi.com.ar/beneficios-unico.aspx",
        }
        saneada, motivos = apt.sanear_promo_antes_de_turso(promo_1291_anio)
        assert saneada["tope_reintegro"] == 0
        assert "tope_anomalo_anulado:tope_parece_anio:2026" in motivos

        preparada = apt.preparar_promo_para_guardado(promo_1291_anio, hoy_iso="2026-12-22")
        assert preparada is not None
        assert preparada["tope_reintegro"] == 0
        assert preparada["frecuencia_tope"] == "Por mes"

        # Evaluador de veracidad también detecta tope=2027 si llega sin sanear
        estado, motivos_ver = apt.evaluar_veracidad_promo(
            {**promo_1291_anio, "tope_reintegro": 2027},
            hoy_iso="2026-12-22",
        )
        assert estado == "Pendiente_verificacion"
        assert "tope_anomalo:tope_parece_anio:2027" in motivos_ver

        # Con tope real $6.000 de id=1291 se conserva intacto
        preparada_ok = apt.preparar_promo_para_guardado(
            {**promo_1291_anio, "tope_reintegro": 6000},
            hoy_iso="2026-12-22",
        )
        assert preparada_ok is not None
        assert preparada_ok["tope_reintegro"] == 6000


class TestParsersPlayDigitalCiudadModo:
    def test_playdigital_id_1291_el_tunel_ignora_anio_2026_2027_y_toma_tope_real(self, monkeypatch):
        payload = {
            "data": {
                "cards": [
                    {
                        "slug": "el-tunel-2026",
                        "days_of_week": "J",
                        "stop_date": "2026-12-31T23:59:59Z",
                        "content": {
                            "row": [
                                {"text": "El Tunel"},
                                {"text": "25% de reintegro"},
                                {"text": "2026"},
                            ]
                        },
                    },
                    {
                        "slug": "el-tunel-tope-real",
                        "days_of_week": "J",
                        "stop_date": "2026-12-31T23:59:59Z",
                        "content": {
                            "row": [
                                {"text": "El Tunel"},
                                {"text": "25% de reintegro"},
                                {"text": "2027"},
                                {"text": "6000"},
                            ]
                        },
                    },
                ]
            }
        }
        monkeypatch.setattr(
            apt.requests,
            "get",
            lambda *args, **kwargs: _mock_response(200, json_data=payload),
        )

        ok, _, texto = apt._consultar_playdigital_api(
            bank_uuid="ce8aabb1-f663-4832-82ec-de9b5b572aa1",
            entidad="Banco Comafi",
        )
        assert ok is True
        assert "Tope $2026" not in texto
        assert "Tope $2027" not in texto
        assert "Tope $6000" in texto

        promos = apt._parsear_playdigital_directo(
            entidad="Banco Comafi",
            tipo_entidad="Banco",
            url_fuente="https://www.comafi.com.ar/beneficios-unico.aspx",
            texto_web=texto,
            hoy_iso="2026-12-22",
        )
        topes = sorted(p["tope_reintegro"] for p in promos)
        assert topes == [0, 6000]

        # Incluso si el texto plano trae Tope $2026 o $2027 directamente, el parser lo anula
        directas = apt._parsear_playdigital_directo(
            entidad="Banco Comafi",
            tipo_entidad="Banco",
            url_fuente="https://www.comafi.com.ar/beneficios-unico.aspx",
            texto_web=(
                "- El Tunel: 25% de reintegro | Tope $2026 | Jueves | hasta 2026-12-31 | Banco Comafi\n"
                "- Farmacias del Puente: 15% de reintegro | Tope $2027 | hasta 2027-02-20 | Banco Comafi"
            ),
            hoy_iso="2026-12-22",
        )
        assert len(directas) == 2
        assert all(p["tope_reintegro"] == 0 for p in directas)

    def test_ciudad_id_1400_navidad_shoppings_descarta_presupuesto_y_anio_y_extrae_30000(self):
        # Caso real id=1400 (Banco Ciudad · Navidad en Shoppings)
        payload = {
            "beneficios": [
                {
                    "id": 1400,
                    "nombreRubro": "Moda y Accesorios",
                    "comercio_nombre": "Navidad en Shoppings",
                    "descuento": 30,
                    "cuotas": 0,
                    "sin_tope": False,
                    "dias": "--M----",
                    "medios_pago": [{"nombre": "VISA"}, {"nombre": "BUEPP"}],
                    "resumen": (
                        "¡Navidad en shoppings! De 17 a 23:59 hs no te pierdas -30% de descuento "
                        "en shoppings y locales adheridos. Tope: $30.000 por cliente."
                    ),
                    "fechaDesde": "2026-12-23T03:00:00.000+00:00",
                    "fechaHasta": "2026-12-23T23:59:00.000-03:00",
                    "legales": (
                        "<p>Promoción ofrecida por el Banco de la Ciudad de Buenos Aires, cuit 30-99903208-3 "
                        "(Banco Ciudad) válida el 23/12/2026 entre las 17:00 y las 23:59 horas o hasta alcanzar "
                        "el tope presupuestario de $15.892.980. Referencia tope $2.026 campaña anual.</p>"
                    ),
                }
            ]
        }
        promos = apt._parsear_ciudad_directo(
            entidad="Banco Ciudad",
            tipo_entidad="Banco",
            url_fuente="https://www.bancociudad.com.ar/beneficios/",
            texto_web=json.dumps(payload),
            hoy_iso="2026-12-22",
        )
        assert len(promos) == 1
        p = promos[0]
        assert p["comercio"] == "Navidad en Shoppings"
        assert p["porcentaje"] == 30
        assert p["tope_reintegro"] == 30000
        ok_pct, motivo_pct, pcts_vig = apt.validar_porcentaje_vs_vigencia_detalle(p)
        assert ok_pct is True
        assert motivo_pct == ""
        assert pcts_vig == [30.0]

        # Si legales solo contiene un tope anómalo tipo 2026 y el resumen no tiene tope -> se anula (0)
        tope_solo_anio, _ = apt._extraer_tope_ciudad(
            "Promoción con tope de reintegro $2.026 vigente en diciembre.",
            "30% de descuento en shoppings adheridos.",
        )
        assert tope_solo_anio == 0

    def test_modo_directo_ignora_tna_0_y_extrae_descuento_real(self):
        texto = "- Farmacias del Puente: TNA 0% · 15% de reintegro y 3 cuotas sin interés"
        promos = apt._parsear_modo_directo(
            entidad="MODO",
            tipo_entidad="Billetera",
            url_fuente="https://www.modo.com.ar/promos",
            texto_web=texto,
        )
        assert len(promos) == 1
        assert promos[0]["porcentaje"] == 15
        assert promos[0]["cuotas_sin_interes"] == 3


class TestGuardrailPorcentajeVsVigenciaDetalle:
    @pytest.mark.parametrize(
        "caso_id,promo",
        [
            (
                1400,
                {
                    "entidad": "Banco Ciudad",
                    "comercio": "Navidad en Shoppings",
                    "porcentaje": 30,
                    "tope_reintegro": 30000,
                    "vigencia_detalle": (
                        "¡Navidad en shoppings! De 17 a 23:59 hs no te pierdas -30% de descuento "
                        "en shoppings y locales adheridos. Tope: $30.000 por cliente."
                    ),
                },
            ),
            (
                1291,
                {
                    "entidad": "Banco Comafi",
                    "comercio": "El Tunel",
                    "porcentaje": 25,
                    "tope_reintegro": 6000,
                    "vigencia_detalle": "25% de reintegro",
                },
            ),
            (
                332,
                {
                    "entidad": "Banco Macro",
                    "comercio": "Farmacias del Puente",
                    "porcentaje": 15,
                    "tope_reintegro": 6000,
                    "vigencia_detalle": "15% de reintegro",
                },
            ),
            (
                581,
                {
                    "entidad": "Banco Supervielle",
                    "comercio": "Supermercados Día",
                    "porcentaje": 20,
                    "tope_reintegro": 20000,
                    "vigencia_detalle": "20% de ahorro los viernes y sábados en Dia",
                },
            ),
            (
                584,
                {
                    "entidad": "Banco Supervielle",
                    "comercio": "Diarco Pueblo",
                    "porcentaje": 15,
                    "tope_reintegro": 0,
                    "frecuencia_tope": "Sin tope",
                    "vigencia_detalle": "15% de ahorro los viernes, sábados y domingos en Diarco Pueblo",
                },
            ),
            (
                592,
                {
                    "entidad": "Banco Supervielle",
                    "comercio": "Mercado Municipal",
                    "porcentaje": 20,
                    "tope_reintegro": 15000,
                    "vigencia_detalle": "20% de ahorro los martes en Mercado Municipal",
                },
            ),
        ],
    )
    def test_casos_reales_consistentes_pasan_y_desfasados_se_bloquean(self, caso_id, promo):
        ok_valid, motivo_valid, _ = apt.validar_porcentaje_vs_vigencia_detalle(promo)
        assert ok_valid is True, f"id={caso_id} válido falló: {motivo_valid}"
        prep_ok = apt.preparar_promo_para_guardado(
            {**promo, "fecha_fin": "2027-02-28"},
            hoy_iso="2026-12-22",
        )
        assert prep_ok is not None

        # Mismo registro pero con porcentaje desfasado respecto a vigencia_detalle -> debe bloquearse
        pct_malo = 10 if promo["porcentaje"] != 10 else 35
        promo_mal = {**promo, "porcentaje": pct_malo, "fecha_fin": "2027-02-28"}
        ok_bad, motivo_bad, _ = apt.validar_porcentaje_vs_vigencia_detalle(promo_mal)
        assert ok_bad is False
        assert motivo_bad.startswith(f"pct_no_coincide_vigencia:{pct_malo}_vs_")
        assert apt.preparar_promo_para_guardado(promo_mal, hoy_iso="2026-12-22") is None

        estado, motivos_ver = apt.evaluar_veracidad_promo(
            {
                **promo_mal,
                "fuente": "API Pública MODO",
                "url_fuente": "https://www.modo.com.ar/promos",
            },
            hoy_iso="2026-12-22",
        )
        assert estado == "Pendiente_verificacion"
        assert any(m.startswith("pct_no_coincide_vigencia:") for m in motivos_ver)

    def test_ignora_promos_2x1_y_solo_cuotas_sin_interes(self):
        casos_ignorados = [
            {
                "entidad": "Banco Ciudad",
                "comercio": "Cinemark Hoyts",
                "porcentaje": 50,
                "cuotas_sin_interes": 0,
                "vigencia_detalle": "2x1 en entradas y 10% en combos",
                "fecha_fin": "2027-01-31",
            },
            {
                "entidad": "Banco Ciudad",
                "comercio": "Showcase",
                "porcentaje": 0,
                "cuotas_sin_interes": 0,
                "promoDosPorUno": "S",
                "vigencia_detalle": "Dos por uno en entradas (15% en pochoclos)",
                "fecha_fin": "2027-01-31",
            },
            {
                "entidad": "Banco Ciudad",
                "comercio": "Tienda Ciudad",
                "porcentaje": 0,
                "cuotas_sin_interes": 18,
                "vigencia_detalle": "Hasta en 18 cuotas sin interés (TNA 0%, CFT 0%)",
                "fecha_fin": "2027-01-31",
            },
            {
                "entidad": "Banco Ciudad",
                "comercio": "Fravega",
                "porcentaje": 0,
                "cuotas_sin_interes": 12,
                "vigencia_detalle": "12 cuotas sin interés y 10% en efectivo presencial",
                "fecha_fin": "2027-01-31",
            },
        ]
        for pm in casos_ignorados:
            ok, motivo, _ = apt.validar_porcentaje_vs_vigencia_detalle(pm)
            assert ok is True, f"Debió ignorar {pm['comercio']}: {motivo}"
            prep = apt.preparar_promo_para_guardado(pm, hoy_iso="2026-12-22")
            assert prep is not None

        # Pero si tiene porcentaje > 0 + cuotas y el porcentaje NO coincide -> SÍ se rechaza
        mixta_inconsistente = {
            "entidad": "Banco Ciudad",
            "comercio": "Atlántica",
            "porcentaje": 35,
            "cuotas_sin_interes": 3,
            "vigencia_detalle": "20% de descuento y 3 cuotas sin interés",
            "fecha_fin": "2027-01-31",
        }
        assert apt.validar_porcentaje_vs_vigencia_detalle(mixta_inconsistente)[0] is False
        assert apt.preparar_promo_para_guardado(mixta_inconsistente, hoy_iso="2026-12-22") is None

    def test_soporta_escalones_multiples_sumas_y_tasas_financieras(self):
        # Escalones por segmento (Patagonia / Macro)
        patagonia = {
            "entidad": "Banco Patagonia",
            "comercio": "Carrefour",
            "porcentaje": 20,
            "vigencia_detalle": "CLASICA 20 % PLUS 25 % SINGULAR 35 %",
        }
        assert apt.validar_porcentaje_vs_vigencia_detalle(patagonia)[0] is True

        # Suma explícita con '+'
        suma = {
            "entidad": "Banco Ciudad",
            "comercio": "Atlántica",
            "porcentaje": 25,
            "vigencia_detalle": "20% de descuento + 5%, 3 cuotas sin interés",
        }
        assert apt.validar_porcentaje_vs_vigencia_detalle(suma)[0] is True

        # Ignora IVA / TNA / CFT
        con_tasa = {
            "entidad": "Banco Macro",
            "comercio": "Coto",
            "porcentaje": 20,
            "vigencia_detalle": "20% de ahorro · TNA 0% · CFT 0% · IVA 21%",
        }
        assert apt.extraer_porcentajes_explicitos_vigencia(con_tasa["vigencia_detalle"]) == [20.0]
        assert apt.validar_porcentaje_vs_vigencia_detalle(con_tasa)[0] is True
        assert apt.validar_porcentaje_vs_vigencia_detalle({**con_tasa, "porcentaje": 21})[0] is False


class TestE2EUpsertGuardrailsCasosReales:
    def test_e2e_upsert_protege_ids_332_581_584_592_1291_1400_sin_tocar_turso(self, monkeypatch):
        conn = _crear_db_turso_memoria()
        conn.execute(
            """
            INSERT INTO promociones (
                id, entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
                porcentaje, tope_reintegro, frecuencia_tope, medio_pago, cuotas_sin_interes,
                vigencia_detalle, fuente, fecha_fin, url_fuente, estado_auditoria, activa
            ) VALUES
            (332, 'Banco Macro', 'Banco', 'Cartera General', 'Farmacias y Perfumerías', 'Farmacias del Puente',
             'Todos los días', 15, 6000, 'Por banco / campaña', 'Banco Macro', 0,
             '15% de reintegro', 'API Pública MODO', '2027-02-20', 'https://www.macro.com.ar/beneficios', 'Verificada', 1),
            (581, 'Banco Supervielle', 'Banco', 'Cartera General', 'Supermercados', 'Supermercados Día',
             'Viernes, Sábado', 20, 20000, 'Por transacción', 'QR MODO / Tarjeta de Crédito y Débito', 0,
             '20% de ahorro los viernes y sábados en Dia', 'Portal Supervielle', '2027-03-31',
             'https://www.supervielle.com.ar/personas/beneficios', 'Verificada', 1),
            (584, 'Banco Supervielle', 'Banco', 'Cartera General', 'Supermercados', 'Diarco Pueblo',
             'Viernes, Sábado, Domingo', 15, 0, 'Sin tope', 'QR MODO / Tarjeta de Crédito y Débito', 0,
             '15% de ahorro los viernes, sábados y domingos en Diarco Pueblo', 'Portal Supervielle', '2027-02-28',
             'https://www.supervielle.com.ar/personas/beneficios', 'Verificada', 1),
            (592, 'Banco Supervielle', 'Banco', 'Cartera General', 'Supermercados', 'Mercado Municipal',
             'Martes', 20, 15000, 'Por transacción', 'QR MODO / Tarjeta de Crédito y Débito', 0,
             '20% de ahorro los martes en Mercado Municipal', 'Portal Supervielle', '2027-05-31',
             'https://www.supervielle.com.ar/personas/beneficios', 'Verificada', 1),
            (1291, 'Banco Comafi', 'Banco', 'Cartera General', 'Supermercados', 'El Tunel',
             'Jueves', 25, 2026, 'Por mes', 'QR MODO / Tarjeta', 0,
             '25% de reintegro', 'API PlayDigital', '2026-12-31',
             'https://www.comafi.com.ar/beneficios-unico.aspx', 'Verificada', 1),
            (1400, 'Banco Ciudad', 'Banco', 'Cartera General', 'Indumentaria y Shoppings', 'Navidad en Shoppings',
             'Miércoles', 30, 2026, 'Por mes', 'Tarjeta / Buepp / App Ciudad', 0,
             '¡Navidad en shoppings! De 17 a 23:59 hs no te pierdas -30% de descuento en shoppings y locales adheridos. Tope: $30.000 por cliente.',
             'API Banco Ciudad', '2026-12-23', 'https://www.bancociudad.com.ar/beneficios/', 'Verificada', 1)
            """
        )
        conn.commit()

        # MODO llega con porcentajes contradictorios para 332, 581, 584, 592 (texto genérico)
        promos_modo_ruidosas = [
            {
                "entidad": "Banco Macro",
                "tipo_entidad": "Banco",
                "rubro": "Farmacias y Perfumerías",
                "comercio": "Farmacias del Puente",
                "porcentaje": 30,
                "tope_reintegro": 0,
                "frecuencia_tope": "Por banco / campaña",
                "dias_semana": "Todos los días",
                "vigencia_detalle": "Sincronizado automáticamente desde MODO",
                "fuente": "API Pública MODO",
                "fecha_fin": "2027-02-20",
                "url_fuente": "https://www.modo.com.ar/promos",
                "solo_actualizar_si_no_es_modo": True,
            },
            {
                "entidad": "Banco Supervielle",
                "tipo_entidad": "Banco",
                "rubro": "Supermercados",
                "comercio": "Supermercados Día",
                "porcentaje": 30,
                "tope_reintegro": 0,
                "frecuencia_tope": "Por banco / campaña",
                "dias_semana": "Viernes, Sábado",
                "vigencia_detalle": "Sincronizado automáticamente desde MODO",
                "fuente": "API Pública MODO",
                "fecha_fin": "2027-03-31",
                "url_fuente": "https://www.modo.com.ar/promos",
                "solo_actualizar_si_no_es_modo": True,
            },
            {
                "entidad": "Banco Supervielle",
                "tipo_entidad": "Banco",
                "rubro": "Supermercados",
                "comercio": "Diarco Pueblo",
                "porcentaje": 25,
                "tope_reintegro": 0,
                "frecuencia_tope": "Por banco / campaña",
                "dias_semana": "Viernes, Sábado, Domingo",
                "vigencia_detalle": "Sincronizado automáticamente desde MODO",
                "fuente": "API Pública MODO",
                "fecha_fin": "2027-02-28",
                "url_fuente": "https://www.modo.com.ar/promos",
                "solo_actualizar_si_no_es_modo": True,
            },
            {
                "entidad": "Banco Supervielle",
                "tipo_entidad": "Banco",
                "rubro": "Supermercados",
                "comercio": "Mercado Municipal",
                "porcentaje": 10,
                "tope_reintegro": 0,
                "frecuencia_tope": "Por banco / campaña",
                "dias_semana": "Martes",
                "vigencia_detalle": "Sincronizado automáticamente desde MODO",
                "fuente": "API Pública MODO",
                "fecha_fin": "2027-05-31",
                "url_fuente": "https://www.modo.com.ar/promos",
                "solo_actualizar_si_no_es_modo": True,
            },
        ]

        # Luego llegan las fuentes oficiales limpias:
        # - Supervielle actualiza legítimamente id=592 de 20% a 25% con vigencia consistente
        # - Comafi PlayDigital llega con tope=2027 (anómalo -> se anula y sanea el 2026 existente en DB a 0)
        # - Banco Ciudad llega con id=1400 tope=30000 válido -> corrige el 2026 existente a 30000
        promos_ola1_y_ciudad = [
            {
                "entidad": "Banco Supervielle",
                "tipo_entidad": "Banco",
                "rubro": "Supermercados",
                "comercio": "Mercado Municipal",
                "porcentaje": 25,
                "tope_reintegro": 15000,
                "frecuencia_tope": "Por transacción",
                "dias_semana": "Martes",
                "vigencia_detalle": "25% de ahorro los martes en Mercado Municipal",
                "fuente": "Portal Supervielle",
                "fecha_fin": "2027-05-31",
                "url_fuente": "https://www.supervielle.com.ar/personas/beneficios",
                "solo_actualizar_si_no_es_modo": False,
            },
            {
                "entidad": "Banco Comafi",
                "tipo_entidad": "Banco",
                "rubro": "Supermercados",
                "comercio": "El Tunel",
                "porcentaje": 25,
                "tope_reintegro": 2027,
                "frecuencia_tope": "Por mes",
                "dias_semana": "Jueves",
                "vigencia_detalle": "25% de reintegro",
                "fuente": "API PlayDigital",
                "fecha_fin": "2026-12-31",
                "url_fuente": "https://www.comafi.com.ar/beneficios-unico.aspx",
                "solo_actualizar_si_no_es_modo": False,
            },
            {
                "entidad": "Banco Ciudad",
                "tipo_entidad": "Banco",
                "rubro": "Indumentaria y Shoppings",
                "comercio": "Navidad en Shoppings",
                "porcentaje": 30,
                "tope_reintegro": 30000,
                "frecuencia_tope": "Por mes",
                "dias_semana": "Miércoles",
                "vigencia_detalle": (
                    "¡Navidad en shoppings! De 17 a 23:59 hs no te pierdas -30% de descuento "
                    "en shoppings y locales adheridos. Tope: $30.000 por cliente."
                ),
                "fuente": "API Banco Ciudad",
                "fecha_fin": "2026-12-23",
                "url_fuente": "https://www.bancociudad.com.ar/beneficios/",
                "solo_actualizar_si_no_es_modo": False,
            },
        ]

        monkeypatch.setattr(apt, "FEEDS_OFICIALES", [])
        monkeypatch.setattr(apt, "obtener_promos_modo", lambda: (promos_modo_ruidosas, "mock_modo"))
        monkeypatch.setattr(
            apt,
            "recolectar_promos_bancos_ola1",
            lambda hoy_iso="": (promos_ola1_y_ciudad, ["Mock Ola1"]),
        )
        monkeypatch.setattr(apt, "recolectar_promos_fintech", lambda **kwargs: ([], []))
        monkeypatch.setattr(apt, "_cargar_promos_curadas", lambda *a, **k: [])
        monkeypatch.setattr(apt, "_reclasificar_otros_con_claude", lambda promos: promos)
        monkeypatch.setattr(apt, "asegurar_columnas_promociones_turso", lambda *a, **k: None)
        monkeypatch.setattr(apt, "asegurar_columnas_reportes_turso", lambda *a, **k: None)
        monkeypatch.setattr(apt, "asegurar_tabla_salud_historial_turso", lambda *a, **k: None)
        monkeypatch.setattr(apt, "verificar_cobertura_estacional", lambda **k: [])
        monkeypatch.setattr(apt, "limpiar_cache_render", lambda *a, **k: True)
        monkeypatch.setattr(apt, "enviar_notificacion_telegram", lambda *a, **k: True)
        monkeypatch.setattr(
            apt,
            "turso_execute_pipeline",
            lambda url, token, stmts: _ejecutar_pipeline_sqlite(conn, stmts),
        )
        monkeypatch.setattr(
            apt,
            "turso_query",
            lambda url, token, sql, params=(): _ejecutar_pipeline_sqlite(conn, [(sql, params)])[0],
        )

        with patch.object(apt, "datetime") as mock_dt:
            from datetime import datetime as real_datetime

            mock_dt.now.return_value = real_datetime(2026, 12, 22, 12, 0, tzinfo=apt.TZ_AR)
            mock_dt.fromisoformat = real_datetime.fromisoformat
            apt.ejecutar_actualizacion_turso(
                turso_url="libsql://fake.turso.io",
                turso_token="fake-token",
                cache_clear_url="",
            )

        filas = {
            row["id"]: dict(row)
            for row in conn.execute("SELECT * FROM promociones").fetchall()
        }

        # 332, 581, 584: UPDATE ruidoso de MODO bloqueado -> conservan sus porcentajes consistentes
        assert filas[332]["porcentaje"] == 15
        assert filas[332]["vigencia_detalle"] == "15% de reintegro"
        assert filas[581]["porcentaje"] == 20
        assert filas[581]["vigencia_detalle"] == "20% de ahorro los viernes y sábados en Dia"
        assert filas[584]["porcentaje"] == 15
        assert filas[584]["vigencia_detalle"] == "15% de ahorro los viernes, sábados y domingos en Diarco Pueblo"

        # 592: el ruido de MODO (10%) fue bloqueado y NO impidió el UPDATE legítimo de Supervielle (25%)
        assert filas[592]["porcentaje"] == 25
        assert filas[592]["vigencia_detalle"] == "25% de ahorro los martes en Mercado Municipal"

        # 1291: tope anómalo 2027 entrante anulado a 0 Y tope anómalo 2026 existente en DB saneado a 0
        assert filas[1291]["porcentaje"] == 25
        assert filas[1291]["tope_reintegro"] == 0

        # 1400: tope anómalo 2026 existente reemplazado por el tope real $30.000
        assert filas[1400]["porcentaje"] == 30
        assert filas[1400]["tope_reintegro"] == 30000

    def test_sync_uala_anula_tope_anomalo_y_omite_porcentaje_inconsistente(self, monkeypatch):
        ejecutadas = []
        monkeypatch.setattr(
            apt,
            "turso_execute_pipeline",
            lambda url, token, stmts: ejecutadas.extend(stmts) or [[], [{"id": 1}]],
        )
        promos_uala = [
            {
                "clave_externa": "uala_rappi",
                "entidad": "Ualá",
                "comercio": "Rappi Pro",
                "porcentaje": 90,
                "tope_reintegro": 3,  # anómalo (<100) -> debe anularse a 0
                "vigencia_detalle": "90% de descuento — Vigente",
                "ultima_actualizacion": "2026-12-22 12:00:00",
            },
            {
                "clave_externa": "uala_inconsistente",
                "entidad": "Ualá",
                "comercio": "Comercio Roto",
                "porcentaje": 35,
                "tope_reintegro": 10000,
                "vigencia_detalle": "20% de descuento — Vigente",
                "ultima_actualizacion": "2026-12-22 12:00:00",
            },
        ]
        ins, _ = apt._sync_uala_en_turso("https://fake/v2/pipeline", "tok", promos_uala)
        assert ins == 1
        assert len(ejecutadas) == 2  # UPDATE + INSERT solo para uala_rappi
        # Verificar que tope_reintegro (arg índice 7 en SQL_UPDATE_UALA) se saneó a 0
        update_args = ejecutadas[0][1]
        assert update_args[4] == "Rappi Pro"
        assert update_args[6] == 90
        assert update_args[7] == 0

    def test_update_sanea_tope_existente_excesivo_sin_respaldo_y_evita_cruce_cuotas(self, monkeypatch):
        """
        1) Si una fila existente en Turso (ej. #1326 Personal Pay · Go Bar) conservaba
           tope_reintegro=300000 de una corrida previa sin respaldo API, el UPDATE debe
           anularlo a 0 en vez de preservarlo vía ELSE tope_reintegro.
        2) Una promo de solo cuotas (0% / 12 CSI, ej. supermercado-todo.html) NO debe
           machear contra una promo de descuento (15% / tope $10.000, ej. todo5.html),
           y elegir_vigencia_detalle_merge corrige un 'Sin tope' arrastrado cuando tope_nuevo > 0.
        """
        assert apt.es_tope_excesivo_sin_respaldo(300000, "Portal Personal Pay")[0] is True
        assert apt.es_tope_excesivo_sin_respaldo(450000, "API PlayDigital")[0] is False

        # _buscar_promo_existente separa solo-cuotas vs descuento sin clave_externa
        fila_desc = {
            "id": 1377,
            "entidad": "Banco Patagonia",
            "comercio": "Supermercado TODO",
            "segmento": "Cartera General",
            "porcentaje": 15,
            "cuotas_sin_interes": 0,
            "vigencia_detalle": "15% (Cartera General)",
            "activa": 1,
            "estado_auditoria": "Verificada",
            "clave_externa": "",
        }
        assert (
            apt._buscar_promo_existente(
                [fila_desc],
                "Banco Patagonia",
                "Supermercado TODO",
                segmento="Cartera General",
                es_solo_cuotas=True,
            )
            is None
        )
        assert (
            apt._buscar_promo_existente(
                [fila_desc],
                "Banco Patagonia",
                "Supermercado TODO",
                segmento="Cartera General",
                es_solo_cuotas=False,
            )["id"]
            == 1377
        )

        # elegir_vigencia_detalle_merge reemplaza texto 'Sin tope' contradictorio si tope_nuevo > 0
        vig_fix = apt.elegir_vigencia_detalle_merge(
            "12 cuotas sin interés · Sin tope · Exclusivo Electro y Colchones",
            "15% (Cartera General)",
            "2027-03-31",
            porcentaje_nuevo=15,
            tope_nuevo=10000,
        )
        assert vig_fix == "15% (Cartera General)"

        # Simular UPDATE en Turso sobre #1326 (tope_reintegro=300000 en DB) con SQLite real
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            CREATE TABLE promociones (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entidad TEXT, tipo_entidad TEXT, segmento TEXT, rubro TEXT, comercio TEXT,
                dias_semana TEXT, porcentaje INTEGER, tope_reintegro INTEGER, frecuencia_tope TEXT,
                medio_pago TEXT, cuotas_sin_interes INTEGER, vigencia_detalle TEXT, fuente TEXT,
                activa INTEGER, ultima_actualizacion TEXT, ultima_verificacion TEXT,
                zona_geografica TEXT, estado_acumulable TEXT, detalle_acumulable TEXT,
                alerta_vencimiento TEXT, canal_valido TEXT, rail_pago TEXT,
                exclusiones_criticas TEXT, demora_acreditacion TEXT, url_fuente TEXT,
                fecha_fin TEXT, estado_auditoria TEXT, reportes_count INTEGER DEFAULT 0,
                reportes INTEGER DEFAULT 0, en_revision INTEGER DEFAULT 0,
                clave_externa TEXT DEFAULT '', url_fuente_es_generica INTEGER DEFAULT 0,
                url_comercio_oficial TEXT DEFAULT '', exclusiones_tags TEXT DEFAULT '[]',
                exclusiones_habituales_super INTEGER DEFAULT 0, exclusiones_habituales_texto TEXT DEFAULT ''
            )
            """
        )
        conn.execute(
            """
            INSERT INTO promociones (
                id, entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
                porcentaje, tope_reintegro, frecuencia_tope, medio_pago, cuotas_sin_interes,
                vigencia_detalle, fuente, activa, fecha_fin, estado_auditoria, clave_externa
            ) VALUES (
                1326, 'Personal Pay', 'Billetera', 'Cartera General', 'Gastronomía', 'Go Bar',
                'Todos los días', 15, 300000, 'Por mes', 'Tarjeta Visa Personal Pay', 0,
                'Compra Online Exclusivo', 'Portal Personal Pay', 1, '2027-01-31',
                'Verificada', 'personalpay:9357'
            )
            """
        )
        conn.commit()

        def fake_pipeline(pipeline_url, auth_token, stmts, timeout=25.0):
            resultados = []
            for sql, params in stmts:
                cur = conn.execute(sql, params)
                resultados.append([dict(r) for r in cur.fetchall()] if cur.description else [])
            conn.commit()
            return resultados

        monkeypatch.setattr(apt, "turso_execute_pipeline", fake_pipeline)
        monkeypatch.setattr(apt, "turso_query", lambda u, t, s, p=(): fake_pipeline(u, t, [(s, p)])[0])
        monkeypatch.setattr(apt, "FEEDS_OFICIALES", [])
        monkeypatch.setattr(apt, "obtener_promos_modo", lambda: ([], "mock"))
        monkeypatch.setattr(apt, "recolectar_promos_bancos_ola1", lambda **k: ([], []))
        monkeypatch.setattr(
            apt,
            "recolectar_promos_fintech",
            lambda **k: (
                [
                    {
                        "clave_externa": "personalpay:9357",
                        "entidad": "Personal Pay",
                        "tipo_entidad": "Billetera",
                        "segmento": "Cartera General",
                        "rubro": "Gastronomía",
                        "comercio": "Go Bar",
                        "dias_semana": "Todos los días",
                        "porcentaje": 15,
                        "tope_reintegro": 300000,
                        "frecuencia_tope": "Por mes",
                        "medio_pago": "Tarjeta Visa Personal Pay",
                        "cuotas_sin_interes": 0,
                        "vigencia_detalle": "Compra Online Exclusivo",
                        "fuente": "Portal Personal Pay",
                        "fecha_fin": "2027-01-31",
                        "url_fuente": "https://www.personal.com.ar/pay/beneficios",
                        "estado_auditoria": "Verificada",
                        "solo_actualizar_si_no_es_modo": False,
                    }
                ],
                [],
            ),
        )
        monkeypatch.setattr(apt, "_cargar_promos_curadas", lambda: [])
        monkeypatch.setattr(apt, "asegurar_columnas_promociones_turso", lambda *a, **k: None)
        monkeypatch.setattr(apt, "verificar_cobertura_estacional", lambda *a, **k: None)
        monkeypatch.setattr(apt, "consultar_promedio_historico_entidades", lambda *a, **k: {})
        monkeypatch.setattr(apt, "monitorear_salud_por_fuente", lambda *a, **k: [])
        monkeypatch.setattr(apt, "registrar_historial_salud_entidades", lambda *a, **k: None)
        monkeypatch.setattr(apt, "limpiar_cache_render", lambda *a, **k: True)
        monkeypatch.setattr(apt, "enviar_notificacion_telegram", lambda *a, **k: True)

        apt.ejecutar_actualizacion_turso(
            turso_url="libsql://fake.turso.io",
            turso_token="tok",
            cache_clear_url="",
        )

        row_1326 = dict(conn.execute("SELECT tope_reintegro FROM promociones WHERE id = 1326").fetchone())
        assert row_1326["tope_reintegro"] == 0
        conn.close()
