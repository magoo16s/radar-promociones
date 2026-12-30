"""Tests unitarios para scripts/sync_naranjax_hub_turso.py (reactivación Vencida, Hasta fecha y en_revision)."""

from __future__ import annotations

import sqlite3

from scripts import sync_naranjax_hub_turso as sync_nx


def _crear_db_nx() -> sqlite3.Connection:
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
            porcentaje INTEGER,
            tope_reintegro INTEGER,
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
            en_revision INTEGER DEFAULT 0,
            clave_externa TEXT
        )
        """
    )
    conn.commit()
    return conn


def _exec_stmts_sqlite(conn: sqlite3.Connection, stmts: list[dict]) -> None:
    for st in stmts:
        args = []
        for a in st.get("args", []):
            t = a.get("type")
            if t == "null":
                args.append(None)
            elif t == "integer":
                args.append(int(a["value"]))
            elif t == "float":
                args.append(float(a["value"]))
            else:
                args.append(a.get("value"))
        conn.execute(st["sql"], args)
    conn.commit()


def _candidata_dexter(**overrides) -> dict:
    base = {
        "entidad": "Naranja X",
        "tipo_entidad": "Billetera",
        "segmento": "Cartera General",
        "rubro": "Indumentaria y Shoppings",
        "comercio": "Dexter",
        "dias_semana": "Consultar",
        "porcentaje": 10,
        "tope_reintegro": 30000,
        "frecuencia_tope": "Por transacción",
        "medio_pago": "Tarjeta Naranja X / App Naranja X",
        "cuotas_sin_interes": 9,
        "vigencia_detalle": "10% off y 9 cuotas cero interés · Tope $30.000 por transacción · Hasta 2027-02-23",
        "fuente": "naranjax_aspects",
        "canal_valido": "Presencial y tienda online oficial",
        "rail_pago": "Tarjeta Naranja X o pago desde la app oficial Naranja X",
        "url_fuente": "https://www.naranjax.com/beneficios",
        "fecha_fin": "2027-02-23",
        "estado_auditoria": "Verificada",
        "clave_externa": "naranjax::a18c03dc-3a6d-419c-956b-b5a63b787b13::ambos",
    }
    base.update(overrides)
    return base


class TestSyncNaranjaXReactivacionYHasta:
    def test_reactiva_desde_vencida_y_actualiza_sufijo_hasta_en_caso_2254(self):
        conn = _crear_db_nx()
        # Estado exacto de #2254 en Turso (zombi: activa=1, Vencida, fecha_fin ya 2027-02-23 pero Hasta 2026-12-29)
        conn.execute(
            """
            INSERT INTO promociones (
                id, entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
                porcentaje, tope_reintegro, frecuencia_tope, medio_pago, cuotas_sin_interes,
                vigencia_detalle, fuente, activa, ultima_actualizacion, canal_valido,
                url_fuente, fecha_fin, estado_auditoria, en_revision, clave_externa
            ) VALUES (
                2254, 'Naranja X', 'Billetera', 'Cartera General', 'Indumentaria y Shoppings',
                'Dexter', 'Lunes, Martes', 10, 30000, 'Por transacción',
                'Tarjeta Naranja X / App Naranja X', 9,
                '10% off y 9 cuotas cero interés · Tope $30.000 por transacción · Hasta 2026-12-29',
                'naranjax_aspects', 1, '30/12/2026 15:24', 'Presencial y tienda online oficial',
                'https://www.naranjax.com/beneficios', '2027-02-23', 'Vencida', 0,
                'naranjax::06620fbb-0374-4f39-b2f9-7d806812e1eb::ambos'
            )
            """
        )
        conn.commit()

        existing = [dict(r) for r in conn.execute("SELECT * FROM promociones").fetchall()]
        to_insert, to_update, protected = sync_nx.planificar_sync([_candidata_dexter()], existing)
        assert len(to_insert) == 0
        assert len(to_update) == 1
        assert len(protected) == 0

        stmts = sync_nx.construir_sentencias_turso(to_insert, to_update, now_str="30/12/2026 16:10")
        _exec_stmts_sqlite(conn, stmts)

        row = dict(conn.execute("SELECT * FROM promociones WHERE id = 2254").fetchone())
        assert row["activa"] == 1
        assert row["estado_auditoria"] == "Verificada"
        assert row["fecha_fin"] == "2027-02-23"
        assert row["vigencia_detalle"] == (
            "10% off y 9 cuotas cero interés · Tope $30.000 por transacción · Hasta 2027-02-23"
        )
        # Conserva dias_semana existente ('Lunes, Martes') cuando la candidata viene con 'Consultar'
        assert row["dias_semana"] == "Lunes, Martes"
        conn.close()

    def test_update_directo_reemplaza_hasta_por_sql_preserva_texto_curado_y_no_pisa_verificada(self):
        conn = _crear_db_nx()
        # Fila 1: vencida con fecha_fin vieja + texto curado que incluye Hasta 2026-12-29
        conn.execute(
            """
            INSERT INTO promociones (
                id, entidad, tipo_entidad, rubro, comercio, dias_semana, porcentaje,
                tope_reintegro, frecuencia_tope, cuotas_sin_interes, vigencia_detalle,
                fuente, activa, canal_valido, url_fuente, fecha_fin, estado_auditoria,
                en_revision, clave_externa
            ) VALUES (
                3001, 'Naranja X', 'Billetera', 'Indumentaria y Shoppings', 'Dexter',
                'Lunes, Martes', 10, 30000, 'Por transacción', 9,
                'Nota curada manual · Hasta 2026-12-29',
                'naranjax_aspects', 0, 'Presencial y tienda online oficial',
                'https://www.naranjax.com/beneficios', '2026-12-29', 'Vencida',
                0, 'naranjax::3001::ambos'
            )
            """
        )
        # Fila 2: ya Verificada con texto curado SIN sufijo Hasta -> no debe pisar texto ni degradar estado
        conn.execute(
            """
            INSERT INTO promociones (
                id, entidad, tipo_entidad, rubro, comercio, dias_semana, porcentaje,
                tope_reintegro, frecuencia_tope, cuotas_sin_interes, vigencia_detalle,
                fuente, activa, canal_valido, url_fuente, fecha_fin, estado_auditoria,
                en_revision, clave_externa
            ) VALUES (
                3002, 'Naranja X', 'Billetera', 'Indumentaria y Shoppings', 'Moov',
                'Lunes, Martes', 10, 30000, 'Por transacción', 9,
                'Texto curado manualmente sin fecha',
                'naranjax_aspects', 1, 'Presencial y tienda online oficial',
                'https://www.naranjax.com/beneficios', '2026-12-29', 'Verificada',
                0, 'naranjax::3002::ambos'
            )
            """
        )
        conn.commit()

        # Llamada directa a construir_sentencias_turso (sin pasar _vigencia_existente)
        stmts = sync_nx.construir_sentencias_turso(
            to_insert=[],
            to_update=[
                (3001, _candidata_dexter(clave_externa="naranjax::3001::ambos")),
                (
                    3002,
                    _candidata_dexter(
                        comercio="Moov",
                        clave_externa="naranjax::3002::ambos",
                        estado_auditoria="Verificada_parcial",
                    ),
                ),
            ],
            now_str="30/12/2026 16:10",
        )
        _exec_stmts_sqlite(conn, stmts)

        r1 = dict(conn.execute("SELECT * FROM promociones WHERE id = 3001").fetchone())
        assert r1["activa"] == 1
        assert r1["estado_auditoria"] == "Verificada"
        assert r1["fecha_fin"] == "2027-02-23"
        assert r1["vigencia_detalle"] == "Nota curada manual · Hasta 2027-02-23"

        r2 = dict(conn.execute("SELECT * FROM promociones WHERE id = 3002").fetchone())
        assert r2["estado_auditoria"] == "Verificada"  # no degradó a Verificada_parcial
        assert r2["vigencia_detalle"] == "Texto curado manualmente sin fecha"  # preservó curado
        assert r2["fecha_fin"] == "2027-02-23"
        conn.close()

    def test_respeta_en_revision_1_en_planificacion_y_sql(self):
        conn = _crear_db_nx()
        conn.execute(
            """
            INSERT INTO promociones (
                id, entidad, tipo_entidad, rubro, comercio, dias_semana, porcentaje,
                tope_reintegro, frecuencia_tope, cuotas_sin_interes, vigencia_detalle,
                fuente, activa, canal_valido, url_fuente, fecha_fin, estado_auditoria,
                en_revision, clave_externa
            ) VALUES (
                3003, 'Naranja X', 'Billetera', 'Indumentaria y Shoppings', 'Dexter',
                'Lunes, Martes', 10, 30000, 'Por transacción', 9,
                'Original en revisión · Hasta 2026-12-29',
                'naranjax_aspects', 0, 'Presencial y tienda online oficial',
                'https://www.naranjax.com/beneficios', '2026-12-29', 'Vencida',
                1, 'naranjax::3003::ambos'
            )
            """
        )
        conn.commit()

        existing = [dict(r) for r in conn.execute("SELECT * FROM promociones").fetchall()]
        cand = _candidata_dexter(clave_externa="naranjax::3003::ambos")

        to_insert, to_update, protected = sync_nx.planificar_sync([cand], existing)
        assert to_insert == []
        assert to_update == []
        assert len(protected) == 1

        # Incluso ejecutando el SQL de UPDATE directamente, WHERE COALESCE(en_revision, 0) = 0 la protege
        stmts = sync_nx.construir_sentencias_turso([], [(3003, cand)], now_str="30/12/2026 16:10")
        _exec_stmts_sqlite(conn, stmts)

        r3 = dict(conn.execute("SELECT * FROM promociones WHERE id = 3003").fetchone())
        assert r3["activa"] == 0
        assert r3["en_revision"] == 1
        assert r3["estado_auditoria"] == "Vencida"
        assert r3["fecha_fin"] == "2026-12-29"
        assert r3["vigencia_detalle"] == "Original en revisión · Hasta 2026-12-29"
        conn.close()

    def test_resolver_vigencia_no_toca_hasta_si_fecha_fin_nueva_es_vacia(self):
        vig, cambio = sync_nx.resolver_vigencia_detalle_update(
            "10% off · Hasta 2026-12-29",
            "10% off",
            "",
        )
        assert vig == "10% off · Hasta 2026-12-29"
        assert cambio is False
