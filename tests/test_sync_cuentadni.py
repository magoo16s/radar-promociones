"""Tests unitarios 100% offline para scripts/sync_cuentadni_turso.py."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone, timedelta

import pytest

from scripts import sync_cuentadni_turso as cdni

TZ_ART = timezone(timedelta(hours=-3))


def _aspnet_ms(year: int, month: int, day: int, hour: int = 0) -> str:
    dt = datetime(year, month, day, hour, 0, 0, tzinfo=TZ_ART)
    return f"/Date({int(dt.timestamp() * 1000)})/"


def _payload(
    *,
    bid: int,
    titulo: str,
    subtitulo: str = "",
    bajada: str = "",
    porcentaje: int = 20,
    tipo: int = 1,
    titulo_fecha: str = "Todos los días",
    fecha_hasta: str = "",
    legal: str = "",
    rubros=None,
    oculto: int = 0,
    url_pagina: str | None = None,
) -> dict:
    return {
        "Entity": {
            "Rubros": rubros if rubros is not None else [{"id": 34, "nombre": "Promo Acumulable"}],
            "Beneficio": {
                "id": bid,
                "titulo": titulo,
                "subtitulo": subtitulo,
                "porcentaje": porcentaje,
                "tipo": tipo,
                "titulo_fecha": titulo_fecha,
                "bajada": bajada,
                "legal": legal,
                "fecha_hasta": fecha_hasta,
                "oculto": oculto,
                "urlPagina": url_pagina,
            },
            "Imagenes": [],
            "Condiciones": [],
            "Botones": [],
        }
    }


def _crear_db_promociones() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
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
            tope_reintegro REAL,
            frecuencia_tope TEXT,
            medio_pago TEXT,
            cuotas_sin_interes INTEGER,
            vigencia_detalle TEXT,
            fuente TEXT,
            activa INTEGER,
            ultima_actualizacion TEXT,
            zona_geografica TEXT,
            canal_valido TEXT,
            rail_pago TEXT,
            url_fuente TEXT,
            fecha_fin TEXT,
            estado_auditoria TEXT,
            en_revision INTEGER,
            clave_externa TEXT
        )
        """
    )
    return conn


def _exec_turso_en_sqlite(conn: sqlite3.Connection, stmts: list[dict]) -> None:
    for st in stmts:
        vals = []
        for a in st["args"]:
            if a.get("type") == "null":
                vals.append(None)
            elif a.get("type") == "integer":
                vals.append(int(a["value"]))
            elif a.get("type") == "float":
                vals.append(float(a["value"]))
            else:
                vals.append(a["value"])
        conn.execute(st["sql"], vals)
    conn.commit()


class TestParseoCuentaDNI:
    def test_ajuste_fecha_hasta_exclusiva_00_art(self):
        # 2027-01-01 00:00 ART -> 2026-12-31 inclusivo
        assert cdni.parsear_fecha_fin_cuentadni(_aspnet_ms(2027, 1, 1, 0)) == "2026-12-31"
        # 2027-03-01 00:00 ART -> 2027-02-28 inclusivo
        assert cdni.parsear_fecha_fin_cuentadni(_aspnet_ms(2027, 3, 1, 0)) == "2027-02-28"
        # 2027-02-01 00:00 ART -> 2027-01-31 inclusivo
        assert cdni.parsear_fecha_fin_cuentadni(_aspnet_ms(2027, 2, 1, 0)) == "2027-01-31"
        # Día que NO es 1 del mes se conserva intacto
        assert cdni.parsear_fecha_fin_cuentadni(_aspnet_ms(2026, 12, 31, 0)) == "2026-12-31"

    def test_expansion_rangos_dias(self):
        assert cdni.expandir_dias_cuentadni("Lunes a viernes") == "Lunes, Martes, Miércoles, Jueves, Viernes"
        assert cdni.expandir_dias_cuentadni("Lunes a jueves") == "Lunes, Martes, Miércoles, Jueves"
        assert cdni.expandir_dias_cuentadni("Sábado y domingo") == "Sábado, Domingo"
        assert cdni.expandir_dias_cuentadni("Todos los días") == "Todos los días"

    def test_solo_cuotas_tarjetea_sin_contaminacion_ejemplos_legal(self):
        p = _payload(
            bid=1096,
            titulo="Tarjeteá con Cuenta DNI",
            subtitulo="Todos los días, en comercios adheridos",
            bajada="Adherí tus tarjetas de crédito y pagá, desde la app, mediante QR.",
            porcentaje=3,
            tipo=2,
            titulo_fecha="Todos los días",
            fecha_hasta=_aspnet_ms(2027, 1, 1, 0),
            legal=(
                "PROMOCIÓN VÁLIDA TODOS LOS DÍAS DESDE EL 1 HASTA EL 31 DE DICIEMBRE DE 2026, "
                "EN EL ÁMBITO DE CABA, GRAN BUENOS AIRES Y DE LA PROVINCIA DE BUENOS AIRES. "
                "EJEMPLO: QUIEN REALICE UNA COMPRA DE $30.000 EN 3 CUOTAS..."
            ),
        )
        promo, motivo = cdni.parsear_beneficio_cuentadni("tarjeteaconcuentadni", 1096, p, hoy_iso="2026-12-30")
        assert motivo == "ok"
        assert promo is not None
        assert promo["porcentaje"] == 0
        assert promo["cuotas_sin_interes"] == 3
        assert promo["tope_reintegro"] == 0
        assert promo["frecuencia_tope"] == "Sin tope"
        assert promo["fecha_fin"] == "2026-12-31"
        assert promo["estado_auditoria"] == "Verificada"

    def test_tope_bajada_ignora_diez_dias_habiles_del_legal(self):
        p = _payload(
            bid=1097,
            titulo="Pagá tus viajes con tu QR desde la app",
            subtitulo="Buscá en Cuenta DNI: Pagos viaje con QR",
            bajada="Tope de reintegro: $8.000 por mes y por persona",
            porcentaje=50,
            tipo=1,
            titulo_fecha="Todos los días",
            fecha_hasta=_aspnet_ms(2027, 1, 1, 0),
            legal=(
                "PROMOCIÓN VÁLIDA HASTA EL 31 DE DICIEMBRE DE 2026 EN CABA Y PROVINCIA DE BUENOS AIRES. "
                "EL REINTEGRO SE VERÁ REFLEJADO DENTRO DE LOS 10 DÍAS HÁBILES."
            ),
        )
        promo, motivo = cdni.parsear_beneficio_cuentadni("viajesqr", 1097, p, hoy_iso="2026-12-30")
        assert motivo == "ok"
        assert promo is not None
        assert promo["tope_reintegro"] == 8000
        assert promo["frecuencia_tope"] == "Por mes"
        assert promo["estado_auditoria"] == "Verificada"

    def test_segmento_jovenes_13_17_vs_billetera_virtual_nunca_jubilados(self):
        p_jovenes = _payload(
            bid=1104,
            titulo="Especial Cuenta DNI 13/17: ¡Ahorrá en Comercio de barrio!",
            subtitulo="De lunes a viernes",
            bajada="¡Te devolvemos hasta $9.000 por semana!",
            porcentaje=30,
            tipo=1,
            titulo_fecha="Lunes a viernes",
            fecha_hasta=_aspnet_ms(2027, 1, 1, 0),
            legal="BENEFICIOS EXCLUSIVO PARA PERSONAS USUARIAS DE CUENTA DNI DE 13 A 17 AÑOS DE EDAD.",
        )
        p_general = _payload(
            bid=1081,
            titulo="¡Al super con Cuenta DNI!",
            subtitulo="¡Sin tope de reintegro y con descuento en el momento!",
            bajada="Mínimo de compra de $20.000",
            porcentaje=10,
            tipo=1,
            titulo_fecha="Miércoles",
            fecha_hasta=_aspnet_ms(2026, 12, 31, 0),
            legal="Promoción válida todos los miércoles de diciembre del 2026 en todos los locales del país de Carrefour.",
        )

        pr_jov, _ = cdni.parsear_beneficio_cuentadni("1317cercania", 1104, p_jovenes, hoy_iso="2026-12-30")
        pr_gen, _ = cdni.parsear_beneficio_cuentadni("carrefour", 1081, p_general, hoy_iso="2026-12-30")

        assert pr_jov is not None
        assert pr_jov["segmento"] == "Jóvenes 13 a 17"
        assert pr_jov["segmento"] != "Jubilados y Pensionados"
        assert pr_jov["dias_semana"] == "Lunes, Martes, Miércoles, Jueves, Viernes"
        assert pr_jov["tope_reintegro"] == 9000
        assert pr_jov["frecuencia_tope"] == "Por semana"

        assert pr_gen is not None
        assert pr_gen["segmento"] == "Billetera Virtual"
        assert pr_gen["zona_geografica"] == "Todo el país"
        assert pr_gen["tope_reintegro"] == 0
        assert pr_gen["frecuencia_tope"] == "Sin tope"

    def test_deduplicacion_transicion_mensual_conserva_fecha_mas_lejana(self):
        p_dic = _payload(
            bid=1013,
            titulo="¡Comprá y ahorrá en tu Comercio de Cercanía!",
            subtitulo="De lunes a viernes",
            bajada="Tope de reintegro: $6.000 por semana y por persona",
            porcentaje=20,
            tipo=1,
            titulo_fecha="Lunes a viernes",
            fecha_hasta=_aspnet_ms(2027, 1, 1, 0),
            legal="PROMOCIÓN VÁLIDA DE LUNES A VIERNES DEL MES DE DICIEMBRE DE 2026.",
        )
        p_enefeb = _payload(
            bid=1107,
            titulo="¡Comprá y ahorrá en tu comercio de barrio!",
            subtitulo="De lunes a viernes",
            bajada="Tope de reintegro: $6.000 por semana y por persona",
            porcentaje=20,
            tipo=1,
            titulo_fecha="Lunes a viernes",
            fecha_hasta=_aspnet_ms(2027, 3, 1, 0),
            legal="PROMOCIÓN VÁLIDA DE LUNES A VIERNES DEL MES DE ENERO Y FEBRERO DE 2027.",
        )
        c1, _ = cdni.parsear_beneficio_cuentadni("comerciosdebarrio", 1013, p_dic, hoy_iso="2026-12-30")
        c2, _ = cdni.parsear_beneficio_cuentadni("comerciosdebarrio", 1107, p_enefeb, hoy_iso="2026-12-30")
        assert c1 is not None and c2 is not None

        dedup, n_desc = cdni.deduplicar_transicion_mes([c1, c2])
        assert n_desc == 1
        assert len(dedup) == 1
        assert dedup[0]["clave_externa"] == "cuentadni:1107"
        assert dedup[0]["fecha_fin"] == "2027-02-28"

    def test_extraer_cards_indice_filtra_data_open_0(self):
        html = """
        <div class="callModalCDNI BEN_filterDiv" id="viajesqr-1097" data-open="1"></div>
        <div class="callModalCDNI BEN_filterDiv" id="oculta-9999" data-open="0"></div>
        <div class="callModalCDNI BEN_filterDiv" id="carrefour-1081" data-open="1"></div>
        <div class="callModalCDNI BEN_filterDiv" id="carrefour-1081" data-open="1"></div>
        """
        assert cdni.extraer_cards_indice(html) == [("viajesqr", 1097), ("carrefour", 1081)]


class TestUpsertYGuardrailsSQLite:
    @staticmethod
    def _cand(bid: int, comercio: str, fecha_fin: str = "2027-02-28", pct: int = 20, tope: int = 6000) -> dict:
        return {
            "entidad": "Cuenta DNI",
            "tipo_entidad": "Billetera",
            "segmento": "Billetera Virtual",
            "rubro": "Supermercados",
            "comercio": comercio,
            "dias_semana": "Lunes, Martes",
            "porcentaje": pct,
            "cuotas_sin_interes": 0,
            "tope_reintegro": tope,
            "frecuencia_tope": "Por semana",
            "medio_pago": "Cuenta DNI (QR / Clave DNI)",
            "canal_valido": "QR",
            "rail_pago": "QR",
            "vigencia_detalle": f"{pct}% de ahorro · Tope ${tope:,}".replace(",", ".") + f" por semana · Hasta {fecha_fin}",
            "fecha_fin": fecha_fin,
            "zona_geografica": "CABA, GBA y Prov. de Bs. As.",
            "fuente": cdni.FUENTE_CDNI_JSON,
            "url_fuente": f"{cdni.CDNI_INDEX_URL}#item{bid}",
            "clave_externa": f"cuentadni:{bid}",
            "estado_auditoria": "Verificada",
        }

    def test_upsert_retira_legacy_gemini_y_respeta_en_revision(self):
        conn = _crear_db_promociones()
        # 1) Legacy Gemini normal (activa=1, en_revision=0) -> DEBE desactivarse (>=5 válidas)
        # 2) Legacy Gemini en_revision=1 -> NUNCA se toca
        # 3) Existente cuentadni:1001 vencida (en_revision=0) -> DEBE reactivarse y actualizar Hasta
        # 4) Existente cuentadni:1002 en_revision=1 -> NUNCA se toca (protegida)
        # 5) Existente cuentadni:9999 ya ausente del portal -> DEBE desactivarse
        conn.executemany(
            """
            INSERT INTO promociones (
                entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
                porcentaje, tope_reintegro, frecuencia_tope, vigencia_detalle,
                fuente, activa, zona_geografica, url_fuente, fecha_fin,
                estado_auditoria, en_revision, clave_externa
            ) VALUES (?, 'Billetera', 'Billetera Virtual', 'Supermercados', ?, 'Martes',
                      15, 0, 'Por mes', ?, ?, 1, 'CABA, GBA y Prov. de Bs. As.',
                      'https://www.bancoprovincia.com.ar/cuentadni/contenidos/cdniBeneficios',
                      ?, ?, ?, ?)
            """,
            [
                ("Cuenta DNI", "Legacy Gemini Normal", "Vigente según portal oficial", cdni.FUENTE_LEGACY_GEMINI, "", "Pendiente_verificacion", 0, ""),
                ("Cuenta DNI", "Legacy Gemini Protegida", "Curada", cdni.FUENTE_LEGACY_GEMINI, "", "Pendiente_verificacion", 1, ""),
                ("Cuenta DNI", "Promo Reactivar", "20% · Curada · Hasta 2026-12-31", cdni.FUENTE_CDNI_JSON, "2026-12-31", "Vencida", 0, "cuentadni:1001"),
                ("Cuenta DNI", "Promo En Revision", "No tocar · Hasta 2026-12-31", cdni.FUENTE_CDNI_JSON, "2026-12-31", "Verificada", 1, "cuentadni:1002"),
                ("Cuenta DNI", "Promo Saliente", "10% · Hasta 2026-12-31", cdni.FUENTE_CDNI_JSON, "2026-12-31", "Verificada", 0, "cuentadni:9999"),
            ],
        )
        conn.commit()

        existentes = [dict(r) for r in conn.execute("SELECT * FROM promociones").fetchall()]
        candidatas = [
            self._cand(1001, "Promo Reactivar", fecha_fin="2027-02-28"),
            self._cand(1002, "Promo En Revision", fecha_fin="2027-02-28"),
            self._cand(1003, "Nueva 1"),
            self._cand(1004, "Nueva 2"),
            self._cand(1005, "Nueva 3"),
        ]
        stats = {"cards_indice": 5, "cards_error": 0}
        plan = cdni.planificar_sync(candidatas, existentes, stats=stats)

        assert len(plan["to_insert"]) == 3
        assert len(plan["to_update"]) == 1
        assert len(plan["protected"]) == 1
        assert len(plan["to_deactivate_cdni"]) == 1
        assert len(plan["legacy_a_desactivar"]) == 1

        stmts = cdni.construir_sentencias_turso(plan, now_str="30/12/2026 20:40")
        _exec_turso_en_sqlite(conn, stmts)

        by_com = {r["comercio"]: dict(r) for r in conn.execute("SELECT * FROM promociones").fetchall()}
        assert by_com["Legacy Gemini Normal"]["activa"] == 0
        assert by_com["Legacy Gemini Protegida"]["activa"] == 1
        assert by_com["Promo Reactivar"]["activa"] == 1
        assert by_com["Promo Reactivar"]["estado_auditoria"] == "Verificada"
        assert by_com["Promo Reactivar"]["vigencia_detalle"] == "20% · Curada · Hasta 2027-02-28"
        assert by_com["Promo En Revision"]["fecha_fin"] == "2026-12-31"
        assert by_com["Promo Saliente"]["activa"] == 0
        assert by_com["Nueva 1"]["activa"] == 1
        assert by_com["Nueva 1"]["estado_auditoria"] == "Verificada"

    def test_guardrail_rotacion_impide_desactivar_con_menos_de_3_cards(self):
        existentes = [
            {
                "id": 1,
                "comercio": "Legacy Gemini",
                "clave_externa": "",
                "fuente": cdni.FUENTE_LEGACY_GEMINI,
                "activa": 1,
                "en_revision": 0,
                "estado_auditoria": "Pendiente_verificacion",
            },
            {
                "id": 2,
                "comercio": "Promo Activa CDNI",
                "clave_externa": "cuentadni:1090",
                "fuente": cdni.FUENTE_CDNI_JSON,
                "activa": 1,
                "en_revision": 0,
                "estado_auditoria": "Verificada",
            },
        ]
        candidatas = [self._cand(1076, "Supermercados Día"), self._cand(1107, "Comercios de barrio")]
        plan = cdni.planificar_sync(
            candidatas,
            existentes,
            stats={"cards_indice": 2, "cards_error": 0},
        )
        assert plan["puede_desactivar_cdni"] is False
        assert plan["puede_desactivar_legacy"] is False
        assert plan["to_deactivate_cdni"] == []
        assert plan["legacy_a_desactivar"] == []

        # También bloquea si tasa de error HTTP > 20%
        assert (
            cdni.es_corrida_segura_para_desactivar(
                {"cards_indice": 10, "cards_error": 3},
                n_validas=7,
                para_legacy=True,
            )
            is False
        )
