"""Tests unitarios offline para fixes de vencidas en Ualá, Watchlist Payway y defaults MP en auditoría."""

import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import actualizar_promos_turso as apt  # noqa: E402
import sync_uala_next  # noqa: E402
from scripts import auditoria_diaria as aud  # noqa: E402
from scripts import sync_payway_to_promociones as pw  # noqa: E402


def _crear_db_completa() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE promociones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entidad TEXT, tipo_entidad TEXT, segmento TEXT, rubro TEXT, comercio TEXT,
            dias_semana TEXT, porcentaje INTEGER, tope_reintegro INTEGER,
            frecuencia_tope TEXT, medio_pago TEXT, cuotas_sin_interes INTEGER,
            vigencia_detalle TEXT, fuente TEXT, activa INTEGER,
            ultima_actualizacion TEXT, programa_loyalty TEXT, url_fuente TEXT,
            estado_auditoria TEXT, ultima_verificacion TEXT, fecha_fin TEXT,
            exclusiones_criticas TEXT, clave_externa TEXT,
            zona_geografica TEXT, canal_valido TEXT, rail_pago TEXT,
            url_comercio_oficial TEXT, en_revision INTEGER DEFAULT 0
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE promos_payway (
            id_externo TEXT, comercio TEXT, banco TEXT, segmento TEXT,
            canal_pago TEXT, porcentaje_off REAL, cuotas_sin_interes INTEGER,
            tope_texto TEXT, acumulable TEXT, vigencia_texto TEXT, rubro TEXT,
            zonas_json TEXT, url TEXT, resumen_corto TEXT
        )
        """
    )
    return conn


def _exec_turso_pipeline_sqlite(conn: sqlite3.Connection, stmts):
    resultados = []
    for sql, params in stmts:
        cur = conn.execute(sql, params or ())
        if cur.description:
            cols = [d[0] for d in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
            resultados.append(rows)
        else:
            resultados.append([])
    conn.commit()
    return resultados


def _make_payway_sql_runner(conn: sqlite3.Connection):
    def runner(sql, args=None):
        py_args = []
        for a in args or []:
            t = a.get("type")
            if t == "null":
                py_args.append(None)
            elif t == "integer":
                py_args.append(int(a["value"]))
            elif t == "float":
                py_args.append(float(a["value"]))
            else:
                py_args.append(a.get("value"))
        cur = conn.execute(sql, py_args)
        rows = []
        if cur.description:
            for r in cur.fetchall():
                rows.append([{"type": "null"} if v is None else {"type": "text", "value": str(v)} for v in r])
        conn.commit()
        return {"rows": rows}

    return runner


class TestUalaVencidasYFechaLarga:
    def test_parse_fecha_es_acepta_con_y_sin_preposicion_de(self):
        assert sync_uala_next._parse_fecha_es("Hasta el 31 de julio 2027") == "2027-07-31"
        assert sync_uala_next._parse_fecha_es("31 de diciembre 2026") == "2026-12-31"
        assert sync_uala_next._parse_fecha_es("31 de diciembre de 2026") == "2026-12-31"
        assert apt._extraer_fecha_es_larga("20% de descuento — Hasta el 31 de julio 2027") == "2027-07-31"

    def test_sync_uala_no_reactiva_vencidas_y_actualiza_sportclub_2027(self, monkeypatch):
        conn = _crear_db_completa()
        # 1) #1467 Grimoldi: vencida 2026-12-31 -> debe pasar a activa=0, Vencida
        conn.execute(
            """
            INSERT INTO promociones (
                id, entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
                porcentaje, tope_reintegro, frecuencia_tope, medio_pago, cuotas_sin_interes,
                vigencia_detalle, fuente, activa, fecha_fin, estado_auditoria,
                clave_externa, en_revision
            ) VALUES (
                1467, 'Ualá', 'Billetera', 'Cartera General', 'Indumentaria y Shoppings',
                'Grimoldi', 'Viernes', 25, 80000, 'Por mes', 'Ualá', 0,
                '25% de reintegro — 31 de diciembre de 2026', 'Ualá Next.js', 1,
                '2026-12-31', 'Verificada', 'uala_grimoldi', 0
            )
            """
        )
        # 2) #1475 SportClub: fecha_fin vieja 2026-12-31, pero vigencia dice 31 de julio 2027 -> debe actualizar a 2027-07-31 y seguir activa=1
        conn.execute(
            """
            INSERT INTO promociones (
                id, entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
                porcentaje, tope_reintegro, frecuencia_tope, medio_pago, cuotas_sin_interes,
                vigencia_detalle, fuente, activa, fecha_fin, estado_auditoria,
                clave_externa, en_revision
            ) VALUES (
                1475, 'Ualá', 'Billetera', 'Cartera General', 'Deportes y Calzado',
                'SportClub', 'Todos los días', 20, 0, 'Consultar', 'Ualá', 0,
                '20% de descuento — Hasta el 31 de julio 2027', 'Ualá Next.js', 1,
                '2026-12-31', 'Verificada', 'uala_sportclub', 0
            )
            """
        )
        # 3) #1499 en_revision=1 -> NO tocar aunque esté vencida
        conn.execute(
            """
            INSERT INTO promociones (
                id, entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
                porcentaje, tope_reintegro, frecuencia_tope, medio_pago, cuotas_sin_interes,
                vigencia_detalle, fuente, activa, fecha_fin, estado_auditoria,
                clave_externa, en_revision
            ) VALUES (
                1499, 'Ualá', 'Billetera', 'Cartera General', 'Otros',
                'Protegida', 'Lunes', 10, 0, 'Consultar', 'Ualá', 0,
                '10% de descuento — 31 de diciembre 2026', 'Ualá Next.js', 1,
                '2026-12-31', 'En revisión', 'uala_protegida', 1
            )
            """
        )
        conn.commit()

        monkeypatch.setattr(
            apt,
            "turso_execute_pipeline",
            lambda url, token, stmts: _exec_turso_pipeline_sqlite(conn, stmts),
        )

        promos_in = [
            {
                "clave_externa": "uala_grimoldi",
                "comercio": "Grimoldi",
                "porcentaje": 25,
                "tope_reintegro": 80000,
                "frecuencia_tope": "Por mes",
                "vigencia_detalle": "25% de reintegro — 31 de diciembre de 2026",
                "fecha_fin": "2026-12-31",
                "ultima_actualizacion": "2027-01-01 08:00:00",
            },
            {
                "clave_externa": "uala_sportclub",
                "comercio": "SportClub",
                "porcentaje": 20,
                "tope_reintegro": 0,
                "frecuencia_tope": "Consultar",
                "vigencia_detalle": "20% de descuento — Hasta el 31 de julio 2027",
                "fecha_fin": "2026-12-31",  # vieja / vencida -> debe prevalecer 2027-07-31
                "ultima_actualizacion": "2027-01-01 08:00:00",
            },
            {
                "clave_externa": "uala_nueva_vencida",
                "comercio": "Nueva Vencida",
                "porcentaje": 15,
                "tope_reintegro": 5000,
                "frecuencia_tope": "Por mes",
                "vigencia_detalle": "15% de reintegro — 31 de diciembre 2026",
                "fecha_fin": "",
                "ultima_actualizacion": "2027-01-01 08:00:00",
            },
            {
                "clave_externa": "uala_protegida",
                "comercio": "Protegida",
                "porcentaje": 10,
                "tope_reintegro": 0,
                "frecuencia_tope": "Consultar",
                "vigencia_detalle": "10% de descuento — 31 de diciembre 2026",
                "fecha_fin": "2026-12-31",
                "ultima_actualizacion": "2027-01-01 08:00:00",
            },
        ]

        ins, upd = apt._sync_uala_en_turso(
            "https://fake.turso.io/v2/pipeline",
            "tok",
            promos_in,
            hoy_iso="2027-01-01",
        )
        assert ins == 0
        assert upd == 2  # 1467 marcada vencida + 1475 actualizada a 2027-07-31

        rows = {r["clave_externa"]: dict(r) for r in conn.execute("SELECT * FROM promociones").fetchall()}
        assert rows["uala_grimoldi"]["activa"] == 0
        assert rows["uala_grimoldi"]["estado_auditoria"] == "Vencida"
        assert rows["uala_sportclub"]["activa"] == 1
        assert rows["uala_sportclub"]["fecha_fin"] == "2027-07-31"
        assert rows["uala_sportclub"]["estado_auditoria"] == "Verificada"
        assert "uala_nueva_vencida" not in rows
        assert rows["uala_protegida"]["activa"] == 1
        assert rows["uala_protegida"]["en_revision"] == 1
        conn.close()


class TestPaywaySyncNoZombis:
    def test_payway_update_limpia_fecha_vencida_descarta_expiradas_y_protege_en_revision(self):
        conn = _crear_db_completa()
        # Existentes en promociones con fecha_fin='2026-12-31' vencida
        conn.executemany(
            """
            INSERT INTO promociones (
                id, entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
                porcentaje, tope_reintegro, frecuencia_tope, medio_pago, cuotas_sin_interes,
                vigencia_detalle, fuente, activa, fecha_fin, estado_auditoria,
                clave_externa, en_revision
            ) VALUES (?, 'Banco Galicia', 'Banco', 'General', 'Indumentaria', ?, 'Todos los días',
                      25, 0, '', 'Tarjeta (Payway)', 6, 'Vigencia según comercio',
                      'Watchlist Payway', 0, '2026-12-31', 'Vencida', ?, ?)
            """,
            [
                (1510, "Blue Sheep", "payway:bluesheep1", 0),
                (1511, "Vencida Explicita", "payway:vencida1", 0),
                (1512, "Con Fecha Futura", "payway:futura1", 0),
                (1513, "Protegida Rev", "payway:rev1", 1),
            ],
        )
        # promos_payway en vivo hoy 2027-01-01
        conn.executemany(
            """
            INSERT INTO promos_payway (
                id_externo, comercio, banco, segmento, canal_pago, porcentaje_off,
                cuotas_sin_interes, tope_texto, acumulable, vigencia_texto, rubro,
                zonas_json, url, resumen_corto
            ) VALUES (?, ?, 'Banco Galicia', 'General', 'Payway', 25, 6, '', '', ?, 'Indumentaria',
                      '["NACIONAL"]', 'https://ejemplo.com', 'Banco Galicia: 25% OFF + 6 CSI')
            """,
            [
                ("bluesheep1", "Blue Sheep", None),                        # viva sin fecha -> limpia 2026-12-31 a ''
                ("vencida1", "Vencida Explicita", "Hasta 31/12/2026"),     # vencida explícita -> descartada (queda activa=0)
                ("futura1", "Con Fecha Futura", "Válida hasta 31/03/2027"),  # futura explícita -> actualiza a 2027-03-31
                ("rev1", "Protegida Rev", None),                           # en_revision=1 -> NO se toca
            ],
        )
        conn.commit()

        stats = pw.ejecutar_sync_payway(_make_payway_sql_runner(conn), hoy_iso="2027-01-01")
        assert stats["descartadas"] == 1  # vencida1

        rows = {r["clave_externa"]: dict(r) for r in conn.execute("SELECT * FROM promociones").fetchall()}
        # Blue Sheep viva sin fecha -> reactivada SIN zombi (fecha_fin='')
        assert rows["payway:bluesheep1"]["activa"] == 1
        assert rows["payway:bluesheep1"]["fecha_fin"] == ""
        assert rows["payway:bluesheep1"]["estado_auditoria"] == "Verificada"
        # Con Fecha Futura -> actualiza fecha_fin a 2027-03-31
        assert rows["payway:futura1"]["activa"] == 1
        assert rows["payway:futura1"]["fecha_fin"] == "2027-03-31"
        # Vencida Explicita -> descartada, no se reactiva
        assert rows["payway:vencida1"]["activa"] == 0
        # Protegida en_revision=1 -> intacta
        assert rows["payway:rev1"]["activa"] == 0
        assert rows["payway:rev1"]["fecha_fin"] == "2026-12-31"
        assert rows["payway:rev1"]["en_revision"] == 1
        conn.close()


class TestAuditoriaMpDefaultsActualizados:
    def test_mp_comercios_esperados_usa_marcas_reales_de_infinity_slots(self):
        assert aud.MP_COMERCIOS_ESPERADOS_DEFAULT == (
            "Coto",
            "Carrefour",
            "Mercado Libre",
            "Burger King",
            "Farmacity",
        )
        assert "Supermercados adheridos" not in aud.MP_COMERCIOS_ESPERADOS_DEFAULT
        assert "Mercado Pago" not in aud.MP_COMERCIOS_ESPERADOS_DEFAULT
