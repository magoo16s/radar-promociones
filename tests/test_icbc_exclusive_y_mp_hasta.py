"""Tests unitarios para ICBC Exclusive Banking en slugs PlayDigital y sincronización de Hasta en sync_mp_hub_turso."""

from __future__ import annotations

import json
import sqlite3

import actualizar_promos_turso as apt
from scripts import sync_mp_hub_turso as sync_mp


class TestIcbcExclusiveBankingPlayDigital:
    def test_detecta_exclusive_banking_en_slugs_icbc_sin_falsos_positivos(self):
        texto_icbc = "\n".join(
            [
                "- Hemingway: 30% de reintegro | Tope $30000 | Jueves | Hasta 2027-03-31 | rubro:Gastronomía | slug:2612-icbc-hemingway-exclusive-30off | Banco ICBC",
                "- Gastronomía: 30% de reintegro | Tope $30000 | Viernes | Hasta 2027-03-31 | rubro:Gastronomía | slug:2612-icbc-gastronomia-exclusive-30off | Banco ICBC",
                "- Coto: 20% de reintegro | Tope $15000 | Lunes | Hasta 2027-03-31 | rubro:Supermercados | slug:2612-icbc-coto-exclusivo-online-20off | Banco ICBC",
            ]
        )
        promos_icbc = apt._parsear_playdigital_directo(
            entidad="ICBC",
            tipo_entidad="Banco",
            url_fuente="https://www.beneficios.icbc.com.ar/",
            texto_web=texto_icbc,
            hoy_iso="2026-12-30",
        )
        por_comercio = {p["comercio"]: p["segmento"] for p in promos_icbc}
        assert por_comercio["Hemingway"] == "Exclusive Banking"
        assert por_comercio["Gastronomía"] == "Exclusive Banking"
        # 'exclusivo' (canal/promo) NO debe disparar Exclusive Banking
        assert por_comercio["Coto"] == "Cartera General"

        # Caso negativo: otra entidad con 'exclusive' o 'exclusivo' en el slug NO cae en Exclusive Banking
        texto_otra = "\n".join(
            [
                "- Restaurante Sur: 25% de reintegro | Tope $20000 | Viernes | Hasta 2027-03-31 | rubro:Gastronomía | slug:2612-comafi-restaurante-exclusive-25off | Banco Comafi",
                "- Tienda Norte: 15% de reintegro | Tope $10000 | Lunes | Hasta 2027-03-31 | rubro:Otros | slug:2612-galicia-exclusivo-online-15off | Banco Galicia",
            ]
        )
        promos_comafi = apt._parsear_playdigital_directo(
            entidad="Banco Comafi",
            tipo_entidad="Banco",
            url_fuente="https://www.comafi.com.ar/beneficios-unico.aspx",
            texto_web=texto_otra,
            hoy_iso="2026-12-30",
        )
        assert all(p["segmento"] == "Cartera General" for p in promos_comafi)

    def test_matching_y_promocion_de_cartera_general_a_exclusive_banking_por_clave_externa(self):
        existentes = [
            {
                "id": 4096,
                "entidad": "ICBC",
                "comercio": "Hemingway",
                "segmento": "Cartera General",
                "porcentaje": 30,
                "cuotas_sin_interes": 0,
                "clave_externa": "playdigital:icbc:2612-icbc-hemingway-exclusive-30off",
                "activa": 1,
                "en_revision": 0,
                "estado_auditoria": "Verificada",
            }
        ]
        # Misma clave_externa matchea la fila #4096 aunque el segmento entrante sea Exclusive Banking
        match = apt._buscar_promo_existente(
            existentes,
            entidad="ICBC",
            comercio="Hemingway",
            clave_externa="playdigital:icbc:2612-icbc-hemingway-exclusive-30off",
            segmento="Exclusive Banking",
            es_solo_cuotas=False,
        )
        assert match is not None
        assert match["id"] == 4096


class TestSyncMpHubHastaVigencia:
    def test_sync_mp_hub_actualiza_hasta_preserva_curados_y_respeta_en_revision(self, monkeypatch, tmp_path):
        candidatas = [
            # 1) Texto simple "Hasta 2027-01-01" con fecha_fin ya adelantada en DB (como las 18 filas)
            {
                "comercio": "Coto",
                "categoria": "Súper",
                "descuento_pct": 20,
                "canal": "in-store",
                "dias": "Vie",
                "fecha_fin": "2027-06-28",
                "mp_id": "coto-uuid",
            },
            # 2) Texto curado adicional alrededor de "Hasta 2027-01-01" + tope/frecuencia curados
            {
                "comercio": "Carrefour",
                "categoria": "Súper",
                "descuento_pct": 15,
                "canal": "in-store",
                "dias": "Jue",
                "fecha_fin": "2027-02-01",
                "mp_id": "carrefour-uuid",
            },
            # 3) vigencia_detalle vacía -> debe completarse con "Hasta 2027-03-01"
            {
                "comercio": "Farmacity",
                "categoria": "Salud",
                "descuento_pct": 10,
                "canal": "online",
                "dias": "Todos los días",
                "fecha_fin": "2027-03-01",
                "mp_id": "farmacity-uuid",
            },
            # 4) vigencia_detalle curada SIN patrón "Hasta YYYY-MM-DD" -> NO pisar
            {
                "comercio": "Burger King",
                "categoria": "Restaurantes",
                "descuento_pct": 30,
                "canal": "in-store",
                "dias": "Mar",
                "fecha_fin": "2027-04-01",
                "mp_id": "bk-uuid",
            },
            # 5) fecha_fin entrante vacío -> NO modificar vigencia_detalle
            {
                "comercio": "Maxiconsumo",
                "categoria": "Súper",
                "descuento_pct": 5,
                "canal": "in-store",
                "dias": "Todos los días",
                "fecha_fin": "",
                "mp_id": "maxi-uuid",
            },
            # 6) en_revision = 1 -> protegida por completo
            {
                "comercio": "Protegido MP",
                "categoria": "Súper",
                "descuento_pct": 25,
                "canal": "in-store",
                "dias": "Lun",
                "fecha_fin": "2027-05-01",
                "mp_id": "rev-uuid",
            },
        ]
        cand_file = tmp_path / "mp_hub_candidatas.json"
        cand_file.write_text(json.dumps(candidatas), encoding="utf-8")
        monkeypatch.setattr(sync_mp, "CANDIDATAS_PATH", cand_file)

        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            CREATE TABLE promociones (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entidad TEXT, tipo_entidad TEXT, segmento TEXT, rubro TEXT, comercio TEXT,
                dias_semana TEXT, porcentaje INTEGER, tope_reintegro INTEGER, frecuencia_tope TEXT,
                medio_pago TEXT, cuotas_sin_interes INTEGER, vigencia_detalle TEXT,
                fuente TEXT, activa INTEGER, ultima_actualizacion TEXT, zona_geografica TEXT,
                canal_valido TEXT, rail_pago TEXT, url_fuente TEXT, fecha_fin TEXT,
                en_revision INTEGER, clave_externa TEXT
            )
            """
        )
        filas_iniciales = [
            (1970, "Coto", 20, 0, "Consultar en app", "Hasta 2027-02-01", "Solo presencial en local", "2027-06-28", 0, "mp_hub:coto-uuid"),
            (1974, "Carrefour", 15, 12000, "Por semana", "Solo QR MP · Tope $12.000 · Hasta 2027-01-01", "Solo presencial en local", "2027-01-01", 0, "mp_hub:carrefour-uuid"),
            (1975, "Farmacity", 10, 5000, "Por mes", "", "Solo online", "2027-01-01", 0, "mp_hub:farmacity-uuid"),
            (1976, "Burger King", 30, 8000, "Por transacción", "Nota curada manual de enrich_mp_topes sin fecha ISO", "Solo presencial en local", "2027-01-01", 0, "mp_hub:bk-uuid"),
            (1980, "Maxiconsumo", 5, 0, "Consultar en app", "Hasta 2027-01-01", "Solo presencial en local", "2027-01-01", 0, "mp_hub:maxi-uuid"),
            (1999, "Protegido MP", 25, 15000, "Por mes", "Curada en revisión · Hasta 2027-01-01", "Solo presencial en local", "2027-01-01", 1, "mp_hub:rev-uuid"),
        ]
        conn.executemany(
            """
            INSERT INTO promociones (
                id, entidad, tipo_entidad, rubro, comercio, dias_semana, porcentaje,
                tope_reintegro, frecuencia_tope, vigencia_detalle, fuente, activa,
                canal_valido, fecha_fin, en_revision, clave_externa
            ) VALUES (?, 'Mercado Pago', 'Billetera', 'Supermercados', ?, 'Lunes', ?, ?, ?, ?, 'mp_infinity_slots', 1, ?, ?, ?, ?)
            """,
            filas_iniciales,
        )
        conn.commit()

        def fake_turso_exec(statements):
            results = []
            for st in statements:
                args = [
                    None if a.get("type") == "null" else (int(a["value"]) if a.get("type") == "integer" else a.get("value"))
                    for a in st.get("args", [])
                ]
                cur = conn.execute(st["sql"], args)
                cols = [d[0] for d in cur.description] if cur.description else []
                rows = [dict(r) for r in cur.fetchall()] if cur.description else []
                results.append({"cols": cols, "rows": rows})
            conn.commit()
            return results

        monkeypatch.setattr(sync_mp, "_turso_exec", fake_turso_exec)
        monkeypatch.setattr("sys.argv", ["sync_mp_hub_turso.py", "--apply"])
        sync_mp.main()

        rows = {
            r["id"]: dict(r)
            for r in conn.execute("SELECT * FROM promociones ORDER BY id").fetchall()
        }

        # 1) Coto: sincronizó Hasta 2027-02-01 -> Hasta 2027-06-28
        assert rows[1970]["vigencia_detalle"] == "Hasta 2027-06-28"
        assert rows[1970]["fecha_fin"] == "2027-06-28"

        # 2) Carrefour: actualizó solo la fecha preservando texto y tope/frecuencia curados
        assert rows[1974]["vigencia_detalle"] == "Solo QR MP · Tope $12.000 · Hasta 2027-02-01"
        assert rows[1974]["tope_reintegro"] == 12000
        assert rows[1974]["frecuencia_tope"] == "Por semana"
        assert rows[1974]["fecha_fin"] == "2027-02-01"

        # 3) Farmacity: vacía -> completada con Hasta 2027-03-01, tope/frecuencia intactos
        assert rows[1975]["vigencia_detalle"] == "Hasta 2027-03-01"
        assert rows[1975]["tope_reintegro"] == 5000
        assert rows[1975]["frecuencia_tope"] == "Por mes"

        # 4) Burger King: texto curado sin Hasta YYYY-MM-DD -> intacto
        assert rows[1976]["vigencia_detalle"] == "Nota curada manual de enrich_mp_topes sin fecha ISO"
        assert rows[1976]["tope_reintegro"] == 8000
        assert rows[1976]["fecha_fin"] == "2027-04-01"

        # 5) Maxiconsumo: fecha_fin entrante vacío -> sin cambios
        assert rows[1980]["vigencia_detalle"] == "Hasta 2027-01-01"
        assert rows[1980]["fecha_fin"] == "2027-01-01"

        # 6) en_revision = 1 -> completamente intocada
        assert rows[1999]["en_revision"] == 1
        assert rows[1999]["vigencia_detalle"] == "Curada en revisión · Hasta 2027-01-01"
        assert rows[1999]["fecha_fin"] == "2027-01-01"
        assert rows[1999]["tope_reintegro"] == 15000
        conn.close()
