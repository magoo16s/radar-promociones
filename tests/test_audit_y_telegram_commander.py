"""Tests unitarios 100% offline para audit_and_curate_promos.py y telegram_commander.py."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from scripts import audit_and_curate_promos as auditor
from scripts import telegram_commander as tg


def _crear_db_promociones() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE promociones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entidad TEXT,
            rubro TEXT,
            comercio TEXT,
            dias_semana TEXT,
            porcentaje REAL,
            cuotas_sin_interes INTEGER,
            tope_reintegro REAL,
            frecuencia_tope TEXT,
            medio_pago TEXT,
            vigencia_detalle TEXT,
            exclusiones_criticas TEXT,
            exclusiones_habituales_texto TEXT,
            fecha_fin TEXT,
            fuente TEXT,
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


class TestAuditAndCuratePromos:
    def test_seleccion_pendientes_incluye_cero_y_null_excluye_sin_tope_solo_cuotas_y_curadas(self, monkeypatch):
        conn = _crear_db_promociones()
        conn.executemany(
            """
            INSERT INTO promociones (
                entidad, comercio, porcentaje, cuotas_sin_interes, tope_reintegro, frecuencia_tope,
                vigencia_detalle, activa, en_revision, estado_auditoria
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, 'Verificada')
            """,
            [
                ("Mercado Pago", "Promo NULL pendiente", 20, 0, None, "Consultar", "Hasta 2027-01-31", 0),
                ("Mercado Pago", "Promo Cero pendiente", 20, 0, 0, "Consultar en app", "Hasta 2027-01-31", 0),
                ("Banco Macro", "Promo Solo Cuotas", 0, 6, 0, "Consultar", "6 cuotas sin interés", 0),
                ("Cuenta DNI", "Promo Cero Sin Tope", 20, 0, 0, "Sin tope", "20% off · Sin tope", 0),
                ("Banco Macro", "Promo Cero Sin Limite Legal", 20, 0, 0, "Consultar", "Descuento sin límite de reintegro", 0),
                ("Banco Galicia", "Promo Ya Curada", 20, 0, 15000, "Por mes", "Tope $15.000", 0),
                ("Mercado Pago", "Promo En Revision", 20, 0, 0, "Consultar", "Hasta 2027-01-31", 1),
            ],
        )
        conn.commit()
        monkeypatch.setattr(auditor, "turso_exec", lambda stmts, timeout=30: _exec_en_sqlite(conn, stmts))

        rows, stats = auditor.consultar_promos_sin_tope(limit=25)
        comercios = [r["comercio"] for r in rows]
        assert comercios == ["Promo NULL pendiente", "Promo Cero pendiente"]
        assert stats["total_sin_tope_null"] == 1
        assert stats["total_tope_cero_sin_confirmar"] == 1
        assert stats["total_solo_cuotas"] == 1
        assert stats["total_explicito_sin_tope"] == 2
        assert stats["total_en_revision"] == 1

        # /topes también debe excluir 'Promo Solo Cuotas' y mostrar el conteo excluido
        out_topes = tg.cmd_topes(audit_json_path=Path("/nonexistent/audit_last.json"))
        assert "Promo Solo Cuotas" not in out_topes
        assert "Promo Cero pendiente" in out_topes
        assert "solo cuotas excluidas=1" in out_topes

    def test_circuit_breaker_gemini_403_avisa_una_sola_vez_y_registra_proveedor_claude(
        self, monkeypatch, tmp_path: Path, capsys
    ):
        conn = _crear_db_promociones()
        # En el test del circuit-breaker, las 3 promos tienen texto con potencial monto
        # (la 3ra tiene un monto mínimo $5.000 que pasa el pre-filtro pero IA devuelve null)
        conn.executemany(
            """
            INSERT INTO promociones (
                entidad, comercio, porcentaje, cuotas_sin_interes, tope_reintegro, frecuencia_tope,
                vigencia_detalle, activa, en_revision, estado_auditoria
            ) VALUES ('Mercado Pago', ?, 20, 0, 0, 'Consultar', ?, 1, 0, 'Verificada')
            """,
            [
                ("Comercio A", "20% off · Tope $10.000 por semana"),
                ("Comercio B", "20% off · Tope $15.000 por mes"),
                ("Comercio C", "20% off · Compra mínima $5.000"),
            ],
        )
        conn.commit()
        monkeypatch.setattr(auditor, "load_dotenv", lambda *a, **kw: None)
        monkeypatch.setenv("GEMINI_API_KEY", "bad-key")
        monkeypatch.setenv("ANTHROPIC_API_KEY", "good-claude-key")
        monkeypatch.setattr(auditor, "turso_exec", lambda stmts, timeout=30: _exec_en_sqlite(conn, stmts))

        gemini_calls = []
        claude_calls = []

        class _Auth403Error(Exception):
            status_code = 403

        def _fake_gemini(*args, **kwargs):
            gemini_calls.append(1)
            raise _Auth403Error("403 PERMISSION_DENIED: invalid API key")

        def _fake_claude(prompt: str, **kwargs):
            claude_calls.append(1)
            if "$10.000" in prompt:
                return json.dumps({"tope_reintegro": 10000, "frecuencia_tope": "Por semana", "evidencia": "Tope $10.000"})
            if "$15.000" in prompt:
                return json.dumps({"tope_reintegro": 15000, "frecuencia_tope": "Por mes", "evidencia": "Tope $15.000"})
            return json.dumps({"tope_reintegro": None, "frecuencia_tope": None, "evidencia": None})

        monkeypatch.setattr(auditor, "_llamar_gemini_texto", _fake_gemini)
        monkeypatch.setattr(auditor, "_llamar_claude_texto", _fake_claude)

        enviados = []
        monkeypatch.setattr(auditor, "enviar_resumen_telegram", lambda txt: (enviados.append(txt) or True))

        report_file = tmp_path / "audit_last.json"
        rc = auditor.main(["--dry-run", "--limit", "5", "--report-path", str(report_file)])
        assert rc == 0

        # Gemini solo se llamó 1 vez (circuit-breaker), Claude atendió las 3 promos
        assert len(gemini_calls) == 1
        assert len(claude_calls) == 3

        stdout = capsys.readouterr().out
        assert stdout.count("Circuit-breaker IA:") == 1

        reporte = json.loads(report_file.read_text(encoding="utf-8"))
        assert reporte["gemini_circuit_breaker"]["activado"] is True
        assert "403" in reporte["gemini_circuit_breaker"]["motivo"]
        assert reporte["proveedores_usados"] == {"gemini": 0, "claude": 3, "ninguno": 0}
        assert len(reporte["sugerencias"]) == 2
        assert len(reporte["sin_evidencia"]) == 1
        assert all(item["proveedor"] == "claude" for item in reporte["sugerencias"] + reporte["sin_evidencia"])
        assert len(enviados) == 1
        assert "403" in enviados[0]
        assert "claude=3" in enviados[0]

    def test_extraer_tope_con_ia_acepta_monto_explicito_y_rechaza_alucinacion(self, monkeypatch):
        promo_con_tope = {
            "id": 10,
            "entidad": "Mercado Pago",
            "comercio": "Coto",
            "vigencia_detalle": "20% off · Tope de reintegro $12.000 por semana",
        }
        monkeypatch.setattr(
            auditor,
            "llamar_ia_con_fallback",
            lambda *a, **kw: (
                json.dumps({"tope_reintegro": 12000, "frecuencia_tope": "Por semana", "evidencia": "Tope $12.000"}),
                "gemini",
            ),
        )
        res_ok = auditor.extraer_tope_con_ia(promo_con_tope)
        assert res_ok["confiable"] is True
        assert res_ok["tope_reintegro"] == 12000
        assert res_ok["frecuencia_tope"] == "Por semana"
        assert res_ok["proveedor"] == "gemini"

        # Si el LLM inventa un monto que NO aparece en el texto -> guardrail lo descarta
        promo_sin_monto = {
            "id": 11,
            "entidad": "Mercado Pago",
            "comercio": "Carrefour",
            "vigencia_detalle": "15% off los miércoles · Consultar condiciones en la app",
        }
        monkeypatch.setattr(
            auditor,
            "llamar_ia_con_fallback",
            lambda *a, **kw: (
                json.dumps({"tope_reintegro": 8000, "frecuencia_tope": "Por semana", "evidencia": "estimado"}),
                "gemini-3.5-flash-lite",
            ),
        )
        res_halluc = auditor.extraer_tope_con_ia(promo_sin_monto)
        assert res_halluc["confiable"] is False
        assert res_halluc["tope_reintegro"] is None

    def test_apply_actualiza_null_y_cero_sin_pisar_curadas_ni_en_revision(self):
        conn = _crear_db_promociones()
        conn.executemany(
            """
            INSERT INTO promociones (
                entidad, comercio, tope_reintegro, frecuencia_tope, activa, en_revision, estado_auditoria
            ) VALUES (?, ?, ?, ?, 1, ?, 'Verificada')
            """,
            [
                ("Mercado Pago", "Promo NULL visible", None, "Consultar", 0),
                ("Mercado Pago", "Promo Cero visible", 0, "Consultar en app", 0),
                ("Mercado Pago", "Promo NULL en_revision", None, "Consultar", 1),
                ("Mercado Pago", "Promo ya curada", 15000, "Por mes", 0),
            ],
        )
        conn.commit()

        stmts = auditor.construir_sentencias_apply(
            [
                {"id": 1, "tope_reintegro": 10000, "frecuencia_tope": "Por semana"},
                {"id": 2, "tope_reintegro": 8000, "frecuencia_tope": "Por mes"},
                {"id": 3, "tope_reintegro": 10000, "frecuencia_tope": "Por semana"},
                {"id": 4, "tope_reintegro": 5000, "frecuencia_tope": "Por semana"},
            ],
            now_str="31/12/2026 12:55",
        )
        _exec_en_sqlite(conn, stmts)

        rows = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM promociones").fetchall()}
        assert rows[1]["tope_reintegro"] == 10000
        assert rows[1]["frecuencia_tope"] == "Por semana"
        assert rows[2]["tope_reintegro"] == 8000
        assert rows[2]["frecuencia_tope"] == "Por mes"
        assert rows[3]["tope_reintegro"] is None  # en_revision=1 protegida
        assert rows[4]["tope_reintegro"] == 15000  # ya curada > 0 no se pisa

    def test_dry_run_sin_api_keys_no_falla_y_deja_aviso(self, monkeypatch, tmp_path: Path):
        conn = _crear_db_promociones()
        conn.execute(
            """
            INSERT INTO promociones (
                entidad, comercio, porcentaje, tope_reintegro, frecuencia_tope,
                vigencia_detalle, activa, en_revision, estado_auditoria
            ) VALUES ('Mercado Pago', 'Coto', 20, 0, 'Consultar en app', 'Tope $10.000 por semana · Hasta 2027-01-31', 1, 0, 'Verificada')
            """
        )
        conn.commit()
        monkeypatch.setattr(auditor, "load_dotenv", lambda *a, **kw: None)
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        monkeypatch.setattr(auditor, "turso_exec", lambda stmts, timeout=30: _exec_en_sqlite(conn, stmts))

        enviados = []
        monkeypatch.setattr(auditor, "enviar_resumen_telegram", lambda txt: (enviados.append(txt) or True))

        report_file = tmp_path / "audit_last.json"
        rc = auditor.main(["--dry-run", "--limit", "10", "--report-path", str(report_file)])
        assert rc == 0
        data = json.loads(report_file.read_text(encoding="utf-8"))
        assert data["ia_disponible"] is False
        assert "GEMINI_API_KEY" in (data["aviso_ia"] or "")
        assert data["analizadas"] == 1
        assert len(enviados) == 1
        assert "GEMINI_API_KEY" in enviados[0]

    def test_prefiltro_evidencia_textual_y_cupo_limit(self, monkeypatch, tmp_path: Path):
        # 1) Placeholder exacto tipo promo 5144 -> omitida
        ok_bp, _ = auditor.tiene_evidencia_potencial_tope(
            {
                "vigencia_detalle": "25% de ahorro",
                "exclusiones_criticas": "Verificar topes, tarjetas participantes y vigencia en el portal oficial",
            }
        )
        assert ok_bp is False

        # 2) Texto solo con porcentaje, cuotas y fecha -> omitida
        ok_meta, _ = auditor.tiene_evidencia_potencial_tope(
            {"vigencia_detalle": "25% en 6 cuotas hasta el 31/12/2026"}
        )
        assert ok_meta is False

        # 3) Textos con montos reales -> pasan el pre-filtro
        for texto in (
            "Tope $15.000 por mes",
            "hasta 10 mil pesos por semana",
            "devolución máx 8000 por compra",
        ):
            ok_real, _ = auditor.tiene_evidencia_potencial_tope({"vigencia_detalle": texto})
            assert ok_real is True, f"Debía pasar pre-filtro: {texto!r}"

        # 4) Integración en main(): placeholders NO gastan llamadas LLM ni cupo de --limit
        conn = _crear_db_promociones()
        conn.executemany(
            """
            INSERT INTO promociones (
                entidad, comercio, porcentaje, cuotas_sin_interes, tope_reintegro, frecuencia_tope,
                vigencia_detalle, exclusiones_criticas, activa, en_revision, estado_auditoria
            ) VALUES ('Mercado Pago', ?, 20, 0, 0, 'Consultar', ?, ?, 1, 0, 'Verificada')
            """,
            [
                ("Boilerplate 1", "25% de ahorro", "Verificar topes, tarjetas participantes y vigencia en el portal oficial"),
                ("Boilerplate 2", "25% en 6 cuotas hasta el 31/12/2026", ""),
                ("Real 1", "Tope $15.000 por mes", ""),
                ("Real 2", "hasta 10 mil pesos", ""),
                ("Real 3", "devolución máx 8000", ""),
            ],
        )
        conn.commit()
        monkeypatch.setattr(auditor, "load_dotenv", lambda *a, **kw: None)
        monkeypatch.setenv("GEMINI_API_KEY", "dummy-key")
        monkeypatch.setattr(auditor, "turso_exec", lambda stmts, timeout=30: _exec_en_sqlite(conn, stmts))

        llm_calls = []

        def _fake_llm(prompt: str, **kwargs):
            llm_calls.append(prompt)
            return json.dumps({"tope_reintegro": None, "frecuencia_tope": None, "evidencia": None}), "gemini"

        monkeypatch.setattr(auditor, "llamar_ia_con_fallback", _fake_llm)
        monkeypatch.setattr(auditor, "enviar_resumen_telegram", lambda txt: True)

        report_file = tmp_path / "audit_prefiltro.json"
        rc = auditor.main(["--dry-run", "--limit", "2", "--report-path", str(report_file)])
        assert rc == 0
        # 2 boilerplates omitidas; de las 3 reales se analizan exactamente --limit=2
        assert len(llm_calls) == 2
        assert all("Boilerplate" not in p for p in llm_calls)
        rep = json.loads(report_file.read_text(encoding="utf-8"))
        assert rep["omitidas_sin_evidencia_texto"] == 2
        assert rep["analizadas"] == 2
        assert rep["proveedores_usados"]["gemini"] == 2

        # 5) --incluir-sin-texto salta el pre-filtro y evalúa también los boilerplates
        llm_calls.clear()
        report_all = tmp_path / "audit_incluir_sin_texto.json"
        rc_all = auditor.main(["--dry-run", "--limit", "4", "--incluir-sin-texto", "--report-path", str(report_all)])
        assert rc_all == 0
        assert len(llm_calls) == 4
        rep_all = json.loads(report_all.read_text(encoding="utf-8"))
        assert rep_all["incluir_sin_texto"] is True
        assert rep_all["omitidas_sin_evidencia_texto"] == 0
        assert rep_all["analizadas"] == 4

        # 6) /topes NO oculta promos sin texto, solo las marca con [texto] / [sin pista]
        out_topes = tg.cmd_topes(audit_json_path=tmp_path / "no_existe.json")
        assert "Boilerplate 1" in out_topes
        assert "[sin pista]" in out_topes
        assert "[texto]" in out_topes


class TestTelegramCommander:
    def test_rechaza_chat_id_no_autorizado(self):
        class _DummySession:
            def __init__(self):
                self.enviados = []

            def post(self, url, json=None, timeout=None):
                self.enviados.append((url, json))

        sess = _DummySession()
        assert tg.es_chat_autorizado(999999, "123456") is False
        ok = tg.procesar_update(
            {"message": {"chat": {"id": 999999}, "text": "/estado"}},
            allowed_chat_id="123456",
            token="fake",
            session=sess,
        )
        assert ok is False
        assert sess.enviados == []

    def test_cmd_estado_lee_logs_de_tmp_y_render(self, monkeypatch, tmp_path: Path):
        logs_dir = tmp_path / "logs"
        logs_dir.mkdir()
        (logs_dir / "audit_cron.log").write_text("linea audit ok\n", encoding="utf-8")
        (logs_dir / "mp_sync_2026-12-31.log").write_text("mp local ok\n", encoding="utf-8")

        tmp_mp = tmp_path / "run_mp_sync.log"
        tmp_sant = tmp_path / "run_santander_sync.log"
        tmp_lunes = tmp_path / "actualizar_lunes.log"
        tmp_mp.write_text("TMP MP OK\n", encoding="utf-8")
        tmp_sant.write_text("TMP SANTANDER OK\n", encoding="utf-8")
        tmp_lunes.write_text("TMP LUNES OK\n", encoding="utf-8")

        class _FakeResp:
            status_code = 200
            text = '{"status":"ok"}'

        monkeypatch.setattr(tg.requests, "get", lambda *a, **kw: _FakeResp())
        monkeypatch.setattr(
            auditor,
            "consultar_promos_sin_tope",
            lambda limit=None: (
                [
                    {"vigencia_detalle": "Tope $15.000 por mes"},
                    {"vigencia_detalle": "25% de ahorro", "exclusiones_criticas": "Verificar topes, tarjetas participantes y vigencia en el portal oficial"},
                ],
                {
                    "total_activas": 3885,
                    "total_en_revision": 1,
                    "total_sin_tope_null": 0,
                    "total_tope_cero_sin_confirmar": 931,
                    "total_explicito_sin_tope": 428,
                    "total_solo_cuotas": 165,
                    "total_pendientes": 931,
                },
            ),
        )

        out = tg.cmd_estado(
            logs_dir=logs_dir,
            tmp_logs=(tmp_mp, tmp_sant, tmp_lunes),
        )
        assert "HTTP 200" in out
        assert "Activas: 3885" in out
        assert "Tope=0 sin confirmar: 931 ([texto]=1 · [sin pista]=1)" in out
        assert "solo cuotas=165" in out
        assert "TMP MP OK" in out
        assert "TMP SANTANDER OK" in out
        assert "TMP LUNES OK" in out

    def test_cmd_aprobar_permite_cero_y_rechaza_sobrescribir_curada_mayor_a_cero(self, monkeypatch):
        conn = _crear_db_promociones()
        conn.executemany(
            """
            INSERT INTO promociones (
                id, entidad, comercio, tope_reintegro, frecuencia_tope, activa, en_revision, estado_auditoria
            ) VALUES (?, 'Mercado Pago', ?, ?, ?, 1, 0, 'Verificada')
            """,
            [
                (1971, "Carrefour", 0, "Consultar en app"),
                (1972, "Coto", 15000, "Por mes"),
            ],
        )
        conn.commit()
        monkeypatch.setattr(auditor, "turso_exec", lambda stmts, timeout=30: _exec_en_sqlite(conn, stmts))
        monkeypatch.setenv("RENDER_REFRESH_URL", "https://radar-promociones.onrender.com/cache/clear")
        refresh_calls = []
        monkeypatch.setattr(
            auditor,
            "disparar_refresh_render",
            lambda timeout=20.0: (refresh_calls.append(True) or True, "POST caché Render OK (HTTP 200)"),
        )

        # 1) tope_reintegro = 0 -> aprueba y refresca caché
        resp_ok = tg.cmd_aprobar("1971 10000 Por semana")
        assert "ANTES:" in resp_ok
        assert "DESPUÉS:" in resp_ok
        assert "en_revision=0" in resp_ok
        assert "Caché Render" in resp_ok
        assert len(refresh_calls) == 1
        row_1971 = dict(conn.execute("SELECT * FROM promociones WHERE id = 1971").fetchone())
        assert row_1971["tope_reintegro"] == 10000
        assert row_1971["frecuencia_tope"] == "Por semana"
        assert row_1971["en_revision"] == 0

        # 2) tope_reintegro > 0 -> rechaza sobrescritura y muestra valor actual
        resp_block = tg.cmd_aprobar("1972 5000 Por semana")
        assert "ya tiene tope curado" in resp_block
        assert "$15.000" in resp_block
        row_1972 = dict(conn.execute("SELECT * FROM promociones WHERE id = 1972").fetchone())
        assert row_1972["tope_reintegro"] == 15000

    def test_cmd_idea_sin_api_keys_instruye_env_y_restart(self, monkeypatch, tmp_path: Path):
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        ideas_file = tmp_path / "IDEAS.md"

        resp = tg.cmd_idea("Nueva alerta de descuentos", ideas_path=ideas_file)
        assert "GEMINI_API_KEY" in resp
        assert "ANTHROPIC_API_KEY" in resp
        assert "radar-telegram-bot.service" in resp
        assert not ideas_file.exists()

    def test_cmd_idea_con_ia_estructura_y_escribe_ideas_md(self, monkeypatch, tmp_path: Path):
        monkeypatch.setenv("GEMINI_API_KEY", "dummy-key")
        monkeypatch.setattr(
            auditor,
            "llamar_ia_con_fallback",
            lambda *a, **kw: (
                json.dumps(
                    {
                        "titulo": "Alerta de vencimiento de topes",
                        "problema": "Usuarios pierden reintegros al final del mes.",
                        "mvp_tecnico": "Notificación local el día 25 si usó < 50% del tope.",
                        "impacto_db_api_app": "Solo App (AsyncStorage + expo-notifications).",
                    }
                ),
                "gemini-3.5-flash-lite",
            ),
        )
        ideas_file = tmp_path / "IDEAS.md"
        resp = tg.cmd_idea("Avisar antes de fin de mes si queda tope sin usar", ideas_path=ideas_file)
        assert "Alerta de vencimiento de topes" in resp
        contenido = ideas_file.read_text(encoding="utf-8")
        assert "## [" in contenido
        assert "Alerta de vencimiento de topes" in contenido
        assert "Impacto en DB/API/App" in contenido
