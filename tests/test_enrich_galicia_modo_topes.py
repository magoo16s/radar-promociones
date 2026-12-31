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


class TestProteccionUpsertYNetPrecheck:
    def test_update_principal_no_pisa_frecuencia_especifica_con_default_por_mes(self):
        import inspect
        import re
        import actualizar_promos_turso as apt

        src = inspect.getsource(apt.ejecutar_actualizacion_turso)
        m_sql = re.search(
            r'"""(\s*UPDATE promociones\s+SET porcentaje = \?.*?WHERE id = \? AND COALESCE\(en_revision, 0\) = 0\s*)"""',
            src,
            flags=re.DOTALL,
        )
        assert m_sql is not None, "No se encontró el SQL UPDATE principal en ejecutar_actualizacion_turso"
        sql_update = m_sql.group(1)

        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            CREATE TABLE promociones (
                id INTEGER PRIMARY KEY,
                entidad TEXT, segmento TEXT, rubro TEXT, comercio TEXT,
                dias_semana TEXT, porcentaje INTEGER, tope_reintegro INTEGER,
                frecuencia_tope TEXT, zona_geografica TEXT, vigencia_detalle TEXT,
                fecha_fin TEXT, ultima_actualizacion TEXT, ultima_verificacion TEXT,
                url_fuente TEXT, fuente TEXT, clave_externa TEXT,
                url_fuente_es_generica INTEGER, url_comercio_oficial TEXT,
                exclusiones_tags TEXT, exclusiones_habituales_super INTEGER,
                exclusiones_habituales_texto TEXT, estado_auditoria TEXT,
                activa INTEGER, en_revision INTEGER
            )
            """
        )
        filas_iniciales = [
            (1, "Por vigencia", 22000, 0),
            (2, "Por semana", 6000, 0),
            (3, "Por día", 7000, 0),
            (4, "Por compra", 5000, 0),
            (5, "Sin tope", 0, 0),
            (6, "Por vigencia", 22000, 1),  # en_revision=1 protegida
        ]
        for pid, frec, tope, en_rev in filas_iniciales:
            conn.execute(
                """
                INSERT INTO promociones (
                    id, entidad, segmento, rubro, comercio, dias_semana, porcentaje,
                    tope_reintegro, frecuencia_tope, zona_geografica, vigencia_detalle,
                    fecha_fin, ultima_actualizacion, ultima_verificacion, url_fuente,
                    fuente, clave_externa, url_fuente_es_generica, url_comercio_oficial,
                    exclusiones_tags, exclusiones_habituales_super,
                    exclusiones_habituales_texto, estado_auditoria, activa, en_revision
                ) VALUES (
                    ?, 'Banco Galicia', 'Eminent', 'Combustibles', 'Combustible',
                    'Domingo', 25, ?, ?, 'Todo el país', '25% de ahorro', '2027-01-31',
                    '2026-12-31', '31/12/2026 10:00', 'https://beneficios.galicia.ar/detalle/199209',
                    'API Galicia', '', 0, '', '', 0, '', 'Verificada', 1, ?
                )
                """,
                (pid, tope, frec, en_rev),
            )
        conn.commit()

        # Simular UPDATE con listado que trae tope_reintegro > 0 y frecuencia default 'Por mes'
        for pid in (1, 2, 3, 4, 5, 6):
            conn.execute(
                sql_update,
                (
                    25,           # porcentaje
                    "Por mes",    # tope CASE sin tope
                    22000,        # tope > 0
                    22000,        # THEN tope
                    0,            # tope_existente_anomalo
                    "Por mes",    # frec CASE sin tope
                    22000,        # frec WHEN ? > 0
                    "Por mes",    # AND TRIM(?) != ''
                    "Por mes",    # LOWER(TRIM(?)) != 'por mes'
                    "Por mes",    # THEN ?
                    "Por mes",    # WHEN ... AND TRIM(?) != ''
                    "Por mes",    # THEN ?
                    "Domingo", "Domingo",
                    "Eminent", "Eminent",
                    "Combustibles", "Combustibles",
                    "Todo el país", "Todo el país",
                    "25% de ahorro",
                    "2027-01-31",
                    "2026-12-31",
                    "31/12/2026 14:00",
                    "https://beneficios.galicia.ar/detalle/199209",
                    "API Galicia", "API Galicia", "API Galicia", "API Galicia",
                    "", "",
                    0,
                    "", "",
                    "", 0, "",
                    "Verificada",
                    pid,
                ),
            )
        conn.commit()

        rows = {r["id"]: dict(r) for r in conn.execute("SELECT id, tope_reintegro, frecuencia_tope, en_revision FROM promociones").fetchall()}
        assert rows[1]["frecuencia_tope"] == "Por vigencia"
        assert rows[2]["frecuencia_tope"] == "Por semana"
        assert rows[3]["frecuencia_tope"] == "Por día"
        assert rows[4]["frecuencia_tope"] == "Por compra"
        # Si antes era 'Sin tope' (0) y ahora llega tope > 0, pasa coherentemente a 'Por mes'
        assert rows[5]["tope_reintegro"] == 22000
        assert rows[5]["frecuencia_tope"] == "Por mes"
        # Fila en_revision=1 queda intacta
        assert rows[6]["frecuencia_tope"] == "Por vigencia"
        assert rows[6]["en_revision"] == 1
        conn.close()

    def test_boilerplate_entrante_no_pisa_exclusiones_criticas_enriquecidas_para_tags(self):
        import actualizar_promos_turso as apt

        curada = (
            "Tope de reintegro: $25.000 por cliente por mes. "
            "No incluye bebidas alcohólicas ni electrodomésticos."
        )
        for bp in (
            "Verificar topes, tarjetas participantes y vigencia en el portal oficial",
            "Verificar comercios adheridos, topes y vigencias en app MODO",
            "Verificar comercios adheridos y tope por banco en app MODO",
        ):
            elegida = apt._elegir_exclusiones_criticas_para_update(curada, bp)
            assert elegida == curada
            tags, hab_super, _ = apt.resolver_exclusiones_promo(
                {"rubro": "Supermercados", "exclusiones_criticas": elegida, "vigencia_detalle": "25% off"}
            )
            assert "Bebidas alcohólicas" in tags
            assert "Electrodomésticos" in tags
            assert hab_super is False

        # Si entra texto real (no boilerplate), sí se adopta el nuevo
        nueva_real = "No incluye carnicería."
        assert apt._elegir_exclusiones_criticas_para_update(curada, nueva_real) == nueva_real

    def test_net_precheck_shell_reintento_y_agotamiento_offline(self, tmp_path):
        import os
        import subprocess

        state_file = tmp_path / "calls.txt"
        mock_cmd = tmp_path / "mock_net.sh"
        mock_cmd.write_text(
            f"""#!/usr/bin/env bash
count=0
[[ -f "{state_file}" ]] && count="$(cat "{state_file}")"
count=$((count + 1))
echo "$count" > "{state_file}"
if [[ "$count" -lt 2 ]]; then
  exit 1
fi
exit 0
""",
            encoding="utf-8",
        )
        mock_cmd.chmod(0o755)

        env = os.environ.copy()
        env.update(
            {
                "NET_CHECK_MAX_ATTEMPTS": "3",
                "NET_CHECK_DELAY_SECONDS": "0",
                "NET_CHECK_CMD": str(mock_cmd),
            }
        )
        # Caso 1: falla intento 1 y recupera en intento 2 -> exit 0
        p_ok = subprocess.run(
            ["bash", "-c", 'source scripts/_net_helpers.sh && esperar_conectividad_dns "ejemplo.test"'],
            cwd=str(enr.ROOT_DIR),
            env=env,
            capture_output=True,
            text=True,
        )
        assert p_ok.returncode == 0
        assert "Intento 1/3 sin DNS/red" in p_ok.stdout
        assert "Conectividad DNS/HTTPS OK" in p_ok.stdout

        # Caso 2: falla siempre -> exit 1 rápido
        fail_cmd = tmp_path / "mock_fail.sh"
        fail_cmd.write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
        fail_cmd.chmod(0o755)
        env["NET_CHECK_CMD"] = str(fail_cmd)
        env["NET_CHECK_MAX_ATTEMPTS"] = "2"
        p_fail = subprocess.run(
            ["bash", "-c", 'source scripts/_net_helpers.sh && esperar_conectividad_dns "caido.test"'],
            cwd=str(enr.ROOT_DIR),
            env=env,
            capture_output=True,
            text=True,
        )
        assert p_fail.returncode == 1
        assert "ERROR [NET]: sin resolución DNS o conectividad HTTPS hacia caido.test tras 2 intentos." in p_fail.stderr
