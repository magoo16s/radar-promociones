"""Tests unitarios offline para scripts/sanitizar_invariantes.py usando SQLite :memory:."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, List, Sequence

from scripts import sanitizar_invariantes as san


def _crear_db_memoria() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE promociones (
            id INTEGER PRIMARY KEY,
            entidad TEXT,
            comercio TEXT,
            tope_reintegro INTEGER,
            fecha_fin TEXT,
            activa INTEGER,
            en_revision INTEGER,
            estado_auditoria TEXT,
            ultima_actualizacion TEXT
        )
        """
    )
    conn.commit()
    return conn


def _runner_sqlite(conn: sqlite3.Connection):
    def _run(sql: str, params: Sequence[Any] = ()) -> List[dict]:
        cur = conn.cursor()
        cur.execute(sql, tuple(params))
        rows = [dict(r) for r in cur.fetchall()] if cur.description else []
        conn.commit()
        return rows

    return _run


class TestSanitizarInvariantes:
    def test_expira_vencidas_preserva_en_revision_y_fechas_especiales_y_es_idempotente(self):
        conn = _crear_db_memoria()
        conn.executemany(
            """
            INSERT INTO promociones
            (id, entidad, comercio, tope_reintegro, fecha_fin, activa, en_revision, estado_auditoria, ultima_actualizacion)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                # 1: vencida real con en_revision=0 -> DEBE expirar
                (1, "Ualá", "YPF", 5000, "2026-12-31", 1, 0, "Verificada", "2026-12-30"),
                # 2: vencida real pero con en_revision=1 -> NO se toca nunca
                (2, "Banco Macro", "YPF", 10000, "2026-12-20", 1, 1, "Verificada", "2026-12-20"),
                # 3: fecha_fin = '' (Watchlist Payway vigente sin fecha fija) -> NO se toca
                (3, "Banco Galicia", "Blue Sheep", 0, "", 1, 0, "Verificada", "2027-01-01"),
                # 4: fecha_fin = NULL y tope_reintegro = NULL -> NO se toca, se reporta tope_null
                (4, "Banco Nación", "Paula", None, None, 1, 0, "Verificada", "2027-01-01"),
                # 5: fecha_fin no-ISO -> NO se toca, se reporta en diagnostico
                (5, "Banco Ciudad", "Rara", 5000, "31/12/2026", 1, 0, "Verificada", "2027-01-01"),
                # 6: fecha_fin con forma ISO pero calendario imposible -> NO se expira, va a fecha_fin_no_iso
                (6, "Banco Ciudad", "Imposible", 5000, "2026-02-30", 1, 0, "Verificada", "2027-01-01"),
                # 7: vence HOY (2027-01-01) -> sigue vigente todo el día, NO expira
                (7, "Mercado Pago", "Coto", 15000, "2027-01-01", 1, 0, "Verificada", "01/01/2027 04:15"),
                # 8: ya inactiva vencida -> no entra en conteos
                (8, "Ualá", "Vieja", 0, "2026-11-30", 0, 0, "Vencida", "2026-12-01"),
            ],
        )
        conn.commit()
        runner = _runner_sqlite(conn)

        # 1) Dry-run: reporta #1 a expirar pero NO muta la DB
        res_dry = san.sanitizar_invariantes(runner, hoy_iso="2027-01-01", apply=False)
        assert res_dry["modo"] == "dry-run"
        assert res_dry["a_expirar"] == 1
        assert res_dry["expiradas"] == 0
        assert res_dry["ids_a_expirar"] == [1]
        assert conn.execute("SELECT activa FROM promociones WHERE id = 1").fetchone()[0] == 1

        # 2) Apply: expira únicamente #1
        res_app = san.sanitizar_invariantes(runner, hoy_iso="2027-01-01", apply=True)
        assert res_app["modo"] == "apply"
        assert res_app["a_expirar"] == 1
        assert res_app["expiradas"] == 1
        assert res_app["ids_expirados"] == [1]

        filas = {
            r["id"]: dict(r)
            for r in conn.execute("SELECT * FROM promociones ORDER BY id").fetchall()
        }
        assert filas[1]["activa"] == 0
        assert filas[1]["estado_auditoria"] == "Vencida"
        # Intactas:
        assert filas[2]["activa"] == 1 and filas[2]["en_revision"] == 1
        assert filas[3]["activa"] == 1 and filas[3]["fecha_fin"] == ""
        assert filas[4]["activa"] == 1 and filas[4]["fecha_fin"] is None
        assert filas[5]["activa"] == 1 and filas[5]["fecha_fin"] == "31/12/2026"
        assert filas[6]["activa"] == 1 and filas[6]["fecha_fin"] == "2026-02-30"
        assert filas[7]["activa"] == 1 and filas[7]["fecha_fin"] == "2027-01-01"

        # Diagnóstico post-apply:
        diag = res_app["diagnostico"]
        assert diag["en_revision_activas"] == 1
        assert diag["en_revision_vencidas"] == 1
        assert diag["tope_reintegro_null"] == 1
        assert diag["fecha_fin_vacia"] == 2  # id 3 ('') y id 4 (NULL)
        assert diag["fecha_fin_no_iso"] == 2  # id 5 ('31/12/2026') y id 6 ('2026-02-30')

        # 3) Idempotencia: segunda corrida apply devuelve 0 cambios
        res_app2 = san.sanitizar_invariantes(runner, hoy_iso="2027-01-01", apply=True)
        assert res_app2["a_expirar"] == 0
        assert res_app2["expiradas"] == 0
        conn.close()

    def test_usa_tz_art_cerca_de_medianoche_utc(self):
        """
        A las 01:30 UTC del 2027-01-02 todavía son las 22:30 ART del 2027-01-01.
        Una promo con fecha_fin='2027-01-01' NO debe expirar todavía.
        """
        conn = _crear_db_memoria()
        conn.executemany(
            """
            INSERT INTO promociones
            (id, entidad, comercio, tope_reintegro, fecha_fin, activa, en_revision, estado_auditoria, ultima_actualizacion)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (10, "Banco Galicia", "Coto", 10000, "2027-01-01", 1, 0, "Verificada", "2027-01-01"),
                (11, "Banco Galicia", "Disco", 10000, "2026-12-31", 1, 0, "Verificada", "2026-12-31"),
            ],
        )
        conn.commit()
        runner = _runner_sqlite(conn)

        utc_madrugada = datetime(2027, 1, 2, 1, 30, 0, tzinfo=timezone.utc)
        res = san.sanitizar_invariantes(runner, now_art=utc_madrugada, apply=True)
        assert res["hoy_art"] == "2027-01-01"
        assert res["ids_expirados"] == [11]
        assert conn.execute("SELECT activa FROM promociones WHERE id = 10").fetchone()[0] == 1
        assert conn.execute("SELECT activa FROM promociones WHERE id = 11").fetchone()[0] == 0
        conn.close()

    def test_cli_refresh_if_changed_solo_cuando_hay_expiradas_en_apply(self, monkeypatch, capsys):
        conn = _crear_db_memoria()
        conn.execute(
            """
            INSERT INTO promociones
            (id, entidad, comercio, tope_reintegro, fecha_fin, activa, en_revision, estado_auditoria, ultima_actualizacion)
            VALUES (50, 'Ualá', 'Vencida', 0, '2026-12-31', 1, 0, 'Verificada', '2026-12-30')
            """
        )
        conn.commit()
        runner = _runner_sqlite(conn)

        refresh_calls = []
        monkeypatch.setenv("TURSO_DATABASE_URL", "libsql://fake.turso.io")
        monkeypatch.setenv("TURSO_AUTH_TOKEN", "fake-tok")
        monkeypatch.setattr(san, "_hacer_turso_runner", lambda u, t: runner)
        monkeypatch.setattr(
            san,
            "disparar_refresh_render",
            lambda timeout=45.0: refresh_calls.append(timeout) or (True, "POST caché Render OK (HTTP 200)"),
        )

        # Dry-run con --refresh-if-changed -> NO dispara refresh
        rc0 = san.main(["--dry-run", "--refresh-if-changed", "--hoy", "2027-01-01", "--json"])
        assert rc0 == 0
        data0 = json.loads(capsys.readouterr().out)
        assert data0["refresh_render"] == "skipped_dry_run"
        assert refresh_calls == []

        # Apply con 1 expirada -> SÍ dispara refresh
        rc1 = san.main(["--apply", "--refresh-if-changed", "--hoy", "2027-01-01", "--json"])
        assert rc1 == 0
        data1 = json.loads(capsys.readouterr().out)
        assert data1["expiradas"] == 1
        assert data1["refresh_render"].startswith("ok:")
        assert len(refresh_calls) == 1

        # Segunda corrida apply (0 expiradas) -> NO vuelve a disparar refresh
        rc2 = san.main(["--apply", "--refresh-if-changed", "--hoy", "2027-01-01", "--json"])
        assert rc2 == 0
        data2 = json.loads(capsys.readouterr().out)
        assert data2["expiradas"] == 0
        assert data2["refresh_render"] == "skipped_no_changes"
        assert len(refresh_calls) == 1
        conn.close()
