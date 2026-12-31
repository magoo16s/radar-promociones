"""Tests unitarios offline para bloqueo de legacy MODO en paso 3a y scripts/cleanup_modo_legacy.py."""

import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import actualizar_promos_turso as apt  # noqa: E402
from scripts import cleanup_modo_legacy as cln  # noqa: E402


def _crear_db_promociones() -> sqlite3.Connection:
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
            ultima_actualizacion TEXT, ultima_verificacion TEXT,
            zona_geografica TEXT, estado_acumulable TEXT, detalle_acumulable TEXT,
            canal_valido TEXT, rail_pago TEXT, exclusiones_criticas TEXT,
            demora_acreditacion TEXT, url_fuente TEXT, fecha_fin TEXT,
            estado_auditoria TEXT, alerta_vencimiento TEXT, reportes INTEGER DEFAULT 0,
            reportes_count INTEGER DEFAULT 0, fecha_baja TEXT,
            clave_externa TEXT, url_fuente_es_generica INTEGER,
            url_comercio_oficial TEXT, exclusiones_tags TEXT,
            exclusiones_habituales_super INTEGER, exclusiones_habituales_texto TEXT,
            en_revision INTEGER DEFAULT 0
        )
        """
    )
    return conn


def _ejecutar_pipeline_sqlite(conn: sqlite3.Connection, stmts):
    resultados = []
    for sql, params in stmts:
        cur = conn.execute(sql, params or ())
        if cur.description:
            cols = [d[0] for d in cur.description]
            resultados.append([dict(zip(cols, row)) for row in cur.fetchall()])
        else:
            resultados.append([])
    conn.commit()
    return resultados


def _ejecutar_batch_turso_en_sqlite(conn: sqlite3.Connection, stmts):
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


class TestPaso3aBloqueoLegacyModo:
    def test_filtrar_promos_modo_legacy_descarta_modo_sin_clave_y_conserva_bancos(self):
        entrada = [
            {
                "entidad": "MODO",
                "comercio": "Transporte",
                "fuente": "API Pública MODO",
                "clave_externa": "",
                "solo_actualizar_si_no_es_modo": True,
            },
            {
                "entidad": "MODO",
                "comercio": "Coto",
                "fuente": "API Pública MODO",
                "solo_actualizar_si_no_es_modo": True,
            },
            {
                "entidad": "Banco Macro",
                "comercio": "Disco",
                "fuente": "API Pública MODO",
                "clave_externa": "",
                "solo_actualizar_si_no_es_modo": True,
            },
        ]
        conservadas, omitidas = apt._filtrar_promos_modo_legacy_paso_3a(entrada)
        assert omitidas == 2
        assert len(conservadas) == 1
        assert conservadas[0]["entidad"] == "Banco Macro"

    def test_ejecutar_actualizacion_no_reactiva_ni_reinserta_legacy_modo_y_mantiene_paso_3b(self, monkeypatch):
        conn = _crear_db_promociones()
        # 1) Fila legacy MODO ya desactivada (activa=0, clave_externa='') -> NO debe reactivarse
        conn.execute(
            """
            INSERT INTO promociones (
                id, entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
                porcentaje, tope_reintegro, frecuencia_tope, medio_pago, cuotas_sin_interes,
                vigencia_detalle, fuente, activa, fecha_fin, estado_auditoria,
                clave_externa, en_revision
            ) VALUES (
                176, 'MODO', 'Billetera', 'Todos', 'Transporte y Movilidad', 'Transporte',
                'Todos los días', 50, 0, 'Por banco / campaña', 'QR MODO', 0,
                'Sincronizado automáticamente desde MODO', 'API Pública MODO', 0,
                '2027-01-31', 'Depurada', '', 0
            )
            """
        )
        # 2) Fila moderna activa de MODO (paso 3b con modo_slot:*) -> debe seguir actualizando OK
        conn.execute(
            """
            INSERT INTO promociones (
                id, entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
                porcentaje, tope_reintegro, frecuencia_tope, medio_pago, cuotas_sin_interes,
                vigencia_detalle, fuente, activa, fecha_fin, estado_auditoria,
                clave_externa, en_revision
            ) VALUES (
                2346, 'MODO', 'Billetera', 'Billetera Virtual', 'Transporte y Movilidad', 'Transporte',
                'Todos los días', 50, 10000, 'Por mes', 'MODO', 0,
                '50% de reintegro', 'API MODO', 1,
                '2027-01-31', 'Verificada_parcial', 'modo_slot:5b9fb39b-cb95-4073-88f5-ecdd4546483c', 0
            )
            """
        )
        conn.commit()

        # Paso 3a intenta emitir legacy MODO (Transporte + Comercio Nuevo) sin clave_externa
        promos_paso_3a = [
            {
                "entidad": "MODO",
                "tipo_entidad": "Billetera",
                "segmento": "Cartera General",
                "rubro": "Transporte y Movilidad",
                "comercio": "Transporte",
                "porcentaje": 50,
                "tope_reintegro": 0,
                "frecuencia_tope": "Por banco / campaña",
                "dias_semana": "Todos los días",
                "medio_pago": "QR MODO",
                "cuotas_sin_interes": 0,
                "vigencia_detalle": "Sincronizado automáticamente desde MODO",
                "fuente": "API Pública MODO",
                "fecha_fin": "2027-01-31",
                "url_fuente": "https://www.modo.com.ar/promos",
                "solo_actualizar_si_no_es_modo": True,
            },
            {
                "entidad": "MODO",
                "tipo_entidad": "Billetera",
                "segmento": "Cartera General",
                "rubro": "Indumentaria y Shoppings",
                "comercio": "Comercio Legacy Nuevo",
                "porcentaje": 30,
                "tope_reintegro": 0,
                "frecuencia_tope": "Por banco / campaña",
                "dias_semana": "Todos los días",
                "medio_pago": "QR MODO",
                "cuotas_sin_interes": 0,
                "vigencia_detalle": "Sincronizado automáticamente desde MODO",
                "fuente": "API Pública MODO",
                "fecha_fin": "2027-02-28",
                "url_fuente": "https://www.modo.com.ar/promos",
                "solo_actualizar_si_no_es_modo": True,
            },
        ]

        # Paso 3b devuelve API MODO oficial con clave_externa = modo_slot:*
        feed_modo_3b = [
            {
                "nombre": "MODO",
                "entidad": "MODO",
                "tipo_entidad": "Billetera",
                "url": "https://www.modo.com.ar/promos",
            }
        ]
        texto_slots_3b = (
            "- Transporte: 50% de reintegro | card_id:5b9fb39b-cb95-4073-88f5-ecdd4546483c | "
            "slug:transportevqrinterior-nov26 | dias:Todos los días | hasta 2027-02-28\n"
            "- Nuevo Comercio Slot: 20% de reintegro | card_id:11111111-2222-3333-4444-555555555555 | "
            "slug:nuevo-comercio-ene27 | dias:Viernes | hasta 2027-02-28"
        )

        monkeypatch.setattr(apt, "FEEDS_OFICIALES", feed_modo_3b)
        monkeypatch.setattr(apt, "obtener_promos_modo", lambda: (promos_paso_3a, "mock_3a"))
        monkeypatch.setattr(
            apt,
            "consultar_portal_oficial",
            lambda feed: (True, "API MODO slots", texto_slots_3b),
        )
        monkeypatch.setattr(apt, "recolectar_promos_bancos_ola1", lambda hoy_iso="": ([], []))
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

        apt.ejecutar_actualizacion_turso(
            turso_url="libsql://fake.turso.io",
            turso_token="fake-token",
            mediodia=False,
        )

        rows = {
            r["id"]: dict(r)
            for r in conn.execute("SELECT id, comercio, activa, clave_externa, tope_reintegro, fecha_fin FROM promociones").fetchall()
        }
        # #176 legacy sigue desactivada (activa=0)
        assert rows[176]["activa"] == 0
        # Comercio Legacy Nuevo del paso 3a NO se insertó
        assert all(r["comercio"] != "Comercio Legacy Nuevo" for r in rows.values())
        # #2346 paso 3b actualizó fecha_fin preservando tope=10000
        assert rows[2346]["activa"] == 1
        assert rows[2346]["tope_reintegro"] == 10000
        assert rows[2346]["fecha_fin"] == "2027-02-28"
        # Nuevo Comercio Slot del paso 3b sí se insertó con modo_slot:*
        nuevos_slot = [r for r in rows.values() if r["comercio"] == "Nuevo Comercio Slot"]
        assert len(nuevos_slot) == 1
        assert nuevos_slot[0]["clave_externa"] == "modo_slot:11111111-2222-3333-4444-555555555555"
        conn.close()


class TestCleanupModoLegacyScript:
    def test_grupos_y_proteccion_estricta_en_sqlite(self):
        assert len(cln.GRUPO_A_IDS) == 39
        assert len(cln.GRUPO_C_IDS) == 10
        assert 201 not in cln.obtener_ids_objetivo("A")
        assert 201 not in cln.obtener_ids_objetivo("C")
        assert 201 not in cln.obtener_ids_objetivo("A+C")

        conn = _crear_db_promociones()
        filas = [
            # Elegible Grupo A (#176)
            (176, "MODO", "Transporte", 0, "Por banco / campaña", "", 1, 0),
            # Grupo B (#201 ChangoMás, tope=12000) -> protegida
            (201, "MODO", "ChangoMás", 12000, "Por semana", "", 1, 0),
            # Fila con en_revision=1 -> protegida por SQL y Python
            (116, "MODO", "Vea", 0, "Por banco / campaña", "", 1, 1),
            # Fila moderna con modo_slot:* -> protegida por SQL y Python
            (2346, "MODO", "Transporte", 0, "Por mes", "modo_slot:abc", 1, 0),
        ]
        for pid, ent, com, tope, frec, ce, act, en_rev in filas:
            conn.execute(
                """
                INSERT INTO promociones (
                    id, entidad, comercio, tope_reintegro, frecuencia_tope,
                    clave_externa, activa, en_revision, estado_auditoria
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Verificada_parcial')
                """,
                (pid, ent, com, tope, frec, ce, act, en_rev),
            )
        conn.commit()

        # Incluso si forzamos el SQL directo sobre los 4 IDs, solo #176 debe bajar a activa=0
        stmts_forzados = [
            {
                "sql": cln.SQL_UPDATE_DESACTIVAR_MODO_LEGACY,
                "args": [apt._turso_encode_arg("31/12/2026 15:40"), apt._turso_encode_arg(pid)],
            }
            for pid in (176, 201, 116, 2346)
        ]
        # Verificar además el filtro Python
        eleg = cln.construir_sentencias_desactivacion(
            [dict(r) for r in conn.execute("SELECT * FROM promociones").fetchall()],
            now_str="31/12/2026 15:40",
        )
        assert len(eleg) == 1
        assert int(eleg[0]["args"][1]["value"]) == 176

        # Ejecutar todos los forzados en SQLite para probar la barrera SQL
        _ejecutar_batch_turso_en_sqlite(conn, stmts_forzados)
        res = {r["id"]: dict(r) for r in conn.execute("SELECT id, activa, estado_auditoria FROM promociones").fetchall()}
        assert res[176]["activa"] == 0
        assert res[176]["estado_auditoria"] == "Depurada"
        assert res[201]["activa"] == 1
        assert res[116]["activa"] == 1
        assert res[2346]["activa"] == 1
        conn.close()
