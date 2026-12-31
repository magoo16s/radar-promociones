"""Tests unitarios 100% offline para scripts/enrich_galicia_modo_topes.py."""

from __future__ import annotations

import json
import sqlite3

from scripts import enrich_galicia_modo_topes as enr


def _crear_db_promociones() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE promociones (
            id INTEGER PRIMARY KEY,
            entidad TEXT,
            comercio TEXT,
            porcentaje REAL,
            cuotas_sin_interes INTEGER,
            tope_reintegro REAL,
            frecuencia_tope TEXT,
            vigencia_detalle TEXT,
            exclusiones_criticas TEXT,
            exclusiones_habituales_texto TEXT,
            url_fuente TEXT,
            clave_externa TEXT,
            activa INTEGER,
            en_revision INTEGER,
            estado_auditoria TEXT,
            ultima_actualizacion TEXT
        )
        """
    )
    return conn


def _exec_en_sqlite(conn: sqlite3.Connection, stmts: list[dict]) -> list[dict]:
    out = []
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
        cur = conn.execute(st["sql"], vals)
        rows = [dict(r) for r in cur.fetchall()] if cur.description else []
        out.append({"rows": rows, "affected_row_count": cur.rowcount if cur.rowcount >= 0 else 0})
    conn.commit()
    return out


class TestGaliciaDetalle:
    def test_galicia_caso_normal_mensual(self):
        promo = {
            "id": 5143,
            "entidad": "Banco Galicia",
            "comercio": "Rest Yacht Club",
            "tope_reintegro": 0,
            "frecuencia_tope": "Por mes",
            "vigencia_detalle": "25% de ahorro",
            "exclusiones_criticas": "Verificar topes, tarjetas participantes y vigencia en el portal oficial",
        }
        payload = {
            "data": {
                "financiero": {"topeReintegro": 15000, "tipoTope": "Cliente", "compra": {"minimo": None}},
                "vigencia": {"periodicidad": "Mensual"},
                "leyendas": {
                    "tope": "Tope de reintegro: $15.000 por cliente por mes.",
                    "legales": "Promoción válida todos los viernes. Tope de reintegro $15.000 por mes.",
                },
                "condiciones": {"oneShot": False},
            }
        }
        res = enr.parsear_detalle_galicia(promo, payload)
        assert res["estado"] == "con_tope_extraido"
        assert res["discrepancia_frecuencia"] is False
        assert res["cambios"]["tope_reintegro"] == 15000
        assert res["cambios"]["frecuencia_tope"] == "Por mes"
        assert "$15.000" in res["cambios"]["exclusiones_criticas"]

    def test_galicia_conflicto_frecuencia_tipo_5144(self):
        promo = {
            "id": 5144,
            "entidad": "Banco Galicia",
            "comercio": "Combustible",
            "tope_reintegro": 0,
            "frecuencia_tope": "Por mes",
            "vigencia_detalle": "25% de ahorro · Eminent",
            "exclusiones_criticas": "Verificar topes, tarjetas participantes y vigencia en el portal oficial",
        }
        payload = {
            "data": {
                "financiero": {"topeReintegro": 22000, "tipoTope": "Cliente", "compra": {"minimo": None}},
                "vigencia": {"periodicidad": "Mensual"},
                "leyendas": {
                    "tope": "Tope de reintegro: $22.000 por cliente por mes.",
                    "legales": "CARTERA DE CONSUMO. Tope de reintegro $22.000 en total mientras dure la promoción.",
                },
                "condiciones": {"oneShot": True},
            }
        }
        res = enr.parsear_detalle_galicia(promo, payload)
        assert res["estado"] == "con_tope_extraido"
        assert res["discrepancia_frecuencia"] is True
        assert res["cambios"]["tope_reintegro"] == 22000
        assert res["cambios"]["frecuencia_tope"] == "Por vigencia"
        assert "CONFLICTO_FRECUENCIA" in res["evidencia"]
        excl = res["cambios"]["exclusiones_criticas"]
        assert excl.startswith("Tope de reintegro: $22.000 por vigencia (BFF informó mensual; prevalece legal).")
        assert "por cliente por mes" not in excl.lower()
        assert "mientras dure la promoción" in excl.lower()

    def test_galicia_sin_tope_confirmado_y_anomalo_descartado(self):
        promo = {
            "id": 5100,
            "entidad": "Banco Galicia",
            "comercio": "Farmacity",
            "tope_reintegro": 0,
            "frecuencia_tope": "Por mes",
            "vigencia_detalle": "25% de ahorro",
            "exclusiones_criticas": "Texto curado manualmente que NO debe pisarse",
        }
        payload_st = {
            "data": {
                "financiero": {"topeReintegro": 0, "tipoTope": "Cliente"},
                "vigencia": {"periodicidad": "Mensual"},
                "leyendas": {"tope": "Sin tope de reintegro.", "legales": "Promoción sin tope de reintegro."},
                "condiciones": {"oneShot": False},
            }
        }
        res_st = enr.parsear_detalle_galicia(promo, payload_st)
        assert res_st["estado"] == "sin_tope_confirmado"
        assert res_st["cambios"]["tope_reintegro"] == 0
        assert res_st["cambios"]["frecuencia_tope"] == "Sin tope"
        assert "Sin tope" in res_st["cambios"]["vigencia_detalle"]
        assert "exclusiones_criticas" not in res_st["cambios"]  # curado protegido

        payload_anom = {
            "data": {
                "financiero": {"topeReintegro": 9999999, "tipoTope": "Cliente"},
                "vigencia": {"periodicidad": "Mensual"},
                "leyendas": {"tope": "", "legales": ""},
                "condiciones": {},
            }
        }
        res_anom = enr.parsear_detalle_galicia(promo, payload_anom)
        assert res_anom["estado"] == "anomalo_descartado"
        assert res_anom["cambios"] is None

    def test_galicia_en_total_por_mes_no_es_conflicto_vigencia(self):
        promo = {
            "id": 2425,
            "entidad": "Banco Galicia",
            "comercio": "Farma Plus Online",
            "tope_reintegro": 0,
            "frecuencia_tope": "Por mes",
            "vigencia_detalle": "25% de ahorro · Eminent",
            "exclusiones_criticas": "Verificar topes, tarjetas participantes y vigencia en el portal oficial",
        }
        payload = {
            "data": {
                "financiero": {"topeReintegro": 25000, "tipoTope": "Cliente", "compra": {"minimo": None}},
                "vigencia": {"periodicidad": "Mensual"},
                "leyendas": {
                    "tope": "Tope de reintegro: $25.000 por cliente por mes. Incluye compras con tarjetas adicionales.",
                    "legales": "CARTERA DE CONSUMO. $25.000 en total por mes, incluye compras de adicionales.",
                },
                "condiciones": {"oneShot": False},
            }
        }
        res = enr.parsear_detalle_galicia(promo, payload)
        assert res["estado"] == "con_tope_extraido"
        assert res["discrepancia_frecuencia"] is False
        assert res["cambios"]["tope_reintegro"] == 25000
        assert res["cambios"]["frecuencia_tope"] == "Por mes"

    def test_apply_protege_en_revision_y_tope_mayor_a_cero_en_sqlite(self):
        conn = _crear_db_promociones()
        conn.executemany(
            """
            INSERT INTO promociones (
                id, entidad, comercio, porcentaje, cuotas_sin_interes, tope_reintegro,
                frecuencia_tope, vigencia_detalle, exclusiones_criticas, clave_externa,
                activa, en_revision, estado_auditoria
            ) VALUES (?, 'Banco Galicia', ?, 25, 0, ?, 'Por mes', '25% off',
                      'Verificar topes, tarjetas participantes y vigencia en el portal oficial',
                      ?, 1, ?, 'Verificada')
            """,
            [
                (1, "Promo Editable Cero", 0, "clave_orig_1", 0),
                (2, "Promo En Revision", 0, "clave_orig_2", 1),
                (3, "Promo Ya Curada", 12000, "clave_orig_3", 0),
            ],
        )
        conn.commit()

        stmts = enr.construir_sentencias_apply(
            [
                {"id": 1, "despues": {"tope_reintegro": 22000, "frecuencia_tope": "Por vigencia"}},
                {"id": 2, "despues": {"tope_reintegro": 22000, "frecuencia_tope": "Por mes"}},
                {"id": 3, "despues": {"tope_reintegro": 5000, "frecuencia_tope": "Por mes"}},
            ],
            now_str="31/12/2026 14:00",
        )
        _exec_en_sqlite(conn, stmts)

        rows = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM promociones").fetchall()}
        assert rows[1]["tope_reintegro"] == 22000
        assert rows[1]["frecuencia_tope"] == "Por vigencia"
        assert rows[1]["clave_externa"] == "clave_orig_1"
        assert rows[1]["en_revision"] == 0
        assert rows[2]["tope_reintegro"] == 0  # en_revision=1 protegida
        assert rows[3]["tope_reintegro"] == 12000  # tope > 0 protegida


class TestModoRSC:
    @staticmethod
    def _wrap_rsc(inner: str) -> str:
        encoded = json.dumps(inner)[1:-1]
        return f'<html><script>self.__next_f.push([1,"{encoded}"])</script></html>'

    def test_modo_rsc_cap_amount_period_y_boilerplate(self):
        promo = {
            "id": 4338,
            "entidad": "MODO",
            "comercio": "ChangoMás",
            "tope_reintegro": 0,
            "frecuencia_tope": "Por mes",
            "vigencia_detalle": "20% de reintegro",
            "exclusiones_criticas": "Verificar comercios adheridos, topes y vigencias en app MODO",
        }
        inner = (
            '{"min_amount":75000,"cap_transaction":0,"cap_amount_period":25000,'
            '"cap_period":"month","cap_type":"bank","refund_caps":{"offer_caps":[]}}'
            ' con un tope de reintegro de hasta $25.000 (veinticinco mil pesos) por banco, por mes.'
        )
        res = enr.parsear_rsc_modo(promo, self._wrap_rsc(inner), slug="changomas-noviembre26")
        assert res["estado"] == "con_tope_extraido"
        assert res["cambios"]["tope_reintegro"] == 25000
        assert res["cambios"]["frecuencia_tope"] == "Por mes"
        assert "$25.000" in res["cambios"]["exclusiones_criticas"]
        assert "por banco" in res["cambios"]["exclusiones_criticas"]
        assert "$75.000" in res["cambios"]["exclusiones_criticas"]

    def test_modo_rsc_fallback_cap_transaction_y_proteccion_curada(self):
        promo = {
            "id": 4339,
            "entidad": "MODO",
            "comercio": "Farmacity",
            "tope_reintegro": 0,
            "frecuencia_tope": "Por mes",
            "vigencia_detalle": "20% de reintegro",
            "exclusiones_criticas": "Condición manual ya curada",
        }
        inner = '{"min_amount":0,"cap_transaction":8000,"cap_amount_period":0,"cap_period":"","cap_type":"account"}'
        res = enr.parsear_rsc_modo(promo, self._wrap_rsc(inner), slug="farmacity-test")
        assert res["estado"] == "con_tope_extraido"
        assert res["cambios"]["tope_reintegro"] == 8000
        assert res["cambios"]["frecuencia_tope"] == "Por compra"
        assert "exclusiones_criticas" not in res["cambios"]  # no pisa texto curado

    def test_modo_rsc_sin_tope_confirmado(self):
        promo = {
            "id": 4340,
            "entidad": "MODO",
            "comercio": "Coto",
            "tope_reintegro": 0,
            "frecuencia_tope": "Por mes",
            "vigencia_detalle": "20% de reintegro",
            "exclusiones_criticas": "",
        }
        inner = (
            '{"min_amount":0,"cap_transaction":0,"cap_amount_period":0,"cap_period":"","cap_type":""}'
            ' pago realizado en los Comercios Adheridos, sin tope de reintegro.'
        )
        res = enr.parsear_rsc_modo(promo, self._wrap_rsc(inner), slug="coto-noviembre26")
        assert res["estado"] == "sin_tope_confirmado"
        assert res["cambios"]["tope_reintegro"] == 0
        assert res["cambios"]["frecuencia_tope"] == "Sin tope"
        assert "Sin tope" in res["cambios"]["vigencia_detalle"]
        assert res["cambios"]["exclusiones_criticas"].startswith("Sin tope de reintegro. ")

    def test_modo_extracto_legal_respeta_limites_de_palabra(self):
        rsc = (
            '{"legal":"El beneficio otorga un 20% (veinte por ciento) de reintegro sobre el monto total '
            'bruto del pago realizado en los Comercios Adheridos, sin tope de reintegro (la Bonificación). '
            'La Promoción no aplica en los casos en los que se detecte cualquier actividad fraudulenta."}'
        )
        frag = enr._extraer_legal_tope_modo(rsc)
        assert frag.startswith("El beneficio") or frag.startswith("de reintegro") or not frag.startswith("ento)")
        assert not frag.startswith("s (")
        assert "sin tope de reintegro" in frag.lower()

    def test_modo_sin_slug_y_http_404_no_explotan(self, monkeypatch):
        promos = [
            {
                "id": 10,
                "entidad": "MODO",
                "comercio": "Sin Slug",
                "porcentaje": 20,
                "tope_reintegro": 0,
                "frecuencia_tope": "Por mes",
                "vigencia_detalle": "20% de reintegro",
                "exclusiones_criticas": "",
                "clave_externa": "modo_slot:desconocido",
            },
            {
                "id": 11,
                "entidad": "MODO",
                "comercio": "Con 404",
                "porcentaje": 20,
                "tope_reintegro": 0,
                "frecuencia_tope": "Por mes",
                "vigencia_detalle": "20% de reintegro",
                "exclusiones_criticas": "",
                "clave_externa": "modo_slot:cid-404",
            },
        ]

        class _Resp404:
            ok = False
            status_code = 404
            text = "Not Found"

        monkeypatch.setattr(enr, "_http_get_con_reintento", lambda *a, **kw: _Resp404())
        resumen, cambios, sin_cambio = enr.procesar_promos(
            promos,
            workers=2,
            mapa_slugs_modo={"cid-404": "slug-que-da-404"},
        )
        assert cambios == []
        assert len(sin_cambio) == 2
        assert resumen["MODO"]["sin_slug"] == 1
        assert resumen["MODO"]["errores_http"] == 1
