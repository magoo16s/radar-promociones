"""Tests unitarios para extracción y normalización de exclusiones en actualizar_promos_turso y GET /promos."""

import json
import sqlite3
import sys
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import actualizar_promos_turso as apt  # noqa: E402
import api_promos  # noqa: E402

client = TestClient(api_promos.app)

LEYENDA_ESPERADA = (
    "Habitualmente quedan excluidos electrodomésticos, bebidas alcohólicas, "
    "ciertos cortes de carne y leches maternizadas; verificá en legales."
)


def test_extraccion_explicita_todas_las_categorias_canonicas():
    legales = (
        "Promoción válida los miércoles en Carrefour. "
        "Quedan excluidos electrodomésticos, bebidas alcohólicas, cortes de carne, "
        "leches maternizadas, telefonía/tecnología y productos de Precios Cuidados."
    )
    tags = apt.extraer_exclusiones_tags(legales)
    assert tags == [
        "Electrodomésticos",
        "Bebidas alcohólicas",
        "Carnicería",
        "Leches infantiles",
        "Tecnología",
        "Precios Cuidados / Diferenciados",
    ]


def test_extraccion_explicita_desde_descripcion_y_voz_pasiva():
    promo = {
        "entidad": "Banco Galicia",
        "rubro": "Supermercados",
        "comercio": "Coto",
        "porcentaje": 25,
        "descripcion": "Bodega, electro y leches de fórmula quedan excluidos de la promoción.",
        "exclusiones_criticas": "No aplica a productos de Precios Diferenciados.",
    }
    tags, habituales_super, habituales_texto = apt.resolver_exclusiones_promo(promo)
    assert tags == [
        "Electrodomésticos",
        "Bebidas alcohólicas",
        "Leches infantiles",
        "Precios Cuidados / Diferenciados",
    ]
    assert habituales_super is False
    assert habituales_texto == ""


def test_no_inventa_exclusiones_desde_descripciones_positivas_o_boilerplate():
    casos_positivos = [
        "35% de descuento en Carnicerías y Granjas los sábados.",
        "25% y 6 cuotas sin interés en Electrodomésticos y Tecnología.",
        "20% en vinos, bodegas y bebidas seleccionadas. No acumulable con otras promociones.",
        "Verificar topes, tarjetas participantes y vigencia en el portal oficial",
        "Aplica en compras presenciales de productos de Precios Cuidados.",
    ]
    for texto in casos_positivos:
        assert apt.extraer_exclusiones_tags(texto) == [], f"Falso positivo para: {texto!r}"


def test_fallback_exclusiones_habituales_en_supermercados_sin_exclusiones_explicitas():
    promo_super = {
        "entidad": "Banco Macro",
        "rubro": "Supermercados",
        "comercio": "Carrefour",
        "porcentaje": 20,
        "tope_reintegro": 12000,
        "exclusiones_criticas": "Verificar topes, tarjetas participantes y vigencia en el portal oficial",
        "vigencia_detalle": "Miércoles en supermercados adheridos",
        "fecha_fin": "2027-01-31",
    }
    preparada = apt.preparar_promo_para_guardado(promo_super, hoy_iso="2026-12-20")
    assert preparada is not None
    assert preparada["exclusiones_tags"] == []
    assert preparada["exclusiones_habituales_super"] is True
    assert preparada["exclusiones_habituales_texto"] == LEYENDA_ESPERADA


def test_supermercados_con_exclusiones_explicitas_desactiva_habituales():
    promo_super_con_legales = {
        "entidad": "Banco Macro",
        "rubro": "Supermercados",
        "comercio": "Jumbo",
        "porcentaje": 30,
        "tope_reintegro": 20000,
        "legales": "Válido los miércoles. Excluye electrodomésticos y carnicería.",
        "exclusiones_criticas": "Verificar topes en el portal oficial",
        "fecha_fin": "2027-01-31",
    }
    preparada = apt.preparar_promo_para_guardado(promo_super_con_legales, hoy_iso="2026-12-20")
    assert preparada is not None
    assert preparada["exclusiones_tags"] == ["Electrodomésticos", "Carnicería"]
    assert preparada["exclusiones_habituales_super"] is False
    assert preparada["exclusiones_habituales_texto"] == ""


def test_otros_rubros_no_activan_exclusiones_habituales_super():
    for rubro, comercio in (
        ("Combustibles", "YPF"),
        ("Gastronomía", "Mostaza"),
        ("Cine", "Hoyts"),
        ("Farmacias y Perfumerías", "Farmacity"),
        ("Carnicerías y Granjas", "Carnicerías de barrio"),
        ("Electro y Tecnología", "Frávega"),
    ):
        promo = {
            "entidad": "Banco Galicia",
            "rubro": rubro,
            "comercio": comercio,
            "porcentaje": 20,
            "exclusiones_criticas": "Verificar topes, tarjetas participantes y vigencia en el portal oficial",
            "fecha_fin": "2027-01-31",
        }
        preparada = apt.preparar_promo_para_guardado(promo, hoy_iso="2026-12-20")
        assert preparada is not None
        assert preparada["exclusiones_tags"] == []
        assert preparada["exclusiones_habituales_super"] is False
        assert preparada["exclusiones_habituales_texto"] == ""


def test_otros_rubros_si_extraen_tags_cuando_hay_exclusion_explicita():
    promo = {
        "entidad": "BBVA",
        "rubro": "Electro y Tecnología",
        "comercio": "Frávega",
        "porcentaje": 15,
        "exclusiones_criticas": "No incluye celulares ni telefonía.",
        "fecha_fin": "2027-01-31",
    }
    preparada = apt.preparar_promo_para_guardado(promo, hoy_iso="2026-12-20")
    assert preparada is not None
    assert preparada["exclusiones_tags"] == ["Tecnología"]
    assert preparada["exclusiones_habituales_super"] is False
    assert preparada["exclusiones_habituales_texto"] == ""


def test_desdoblar_promos_agrupadas_asigna_exclusiones_segun_rubro_reclasificado():
    promos = [
        {
            "id": 50,
            "entidad": "Banco Macro",
            "rubro": "Otros",
            "comercio": "Carrefour / Coto",
            "porcentaje": 20,
            "exclusiones_criticas": "Verificar topes en el portal oficial",
        },
        {
            "id": 51,
            "entidad": "Banco Macro",
            "rubro": "Cines, Librerías y Ocio",
            "comercio": "Hoyts / Yenny",
            "porcentaje": 50,
            "exclusiones_criticas": "Verificar topes en el portal oficial",
        },
    ]
    res = apt.desdoblar_promos_agrupadas(promos)
    por_comercio = {p["comercio"]: p for p in res}

    assert por_comercio["Carrefour"]["rubro"] == "Supermercados"
    assert por_comercio["Carrefour"]["exclusiones_habituales_super"] is True
    assert por_comercio["Carrefour"]["exclusiones_habituales_texto"] == LEYENDA_ESPERADA
    assert por_comercio["Carrefour"]["exclusiones_tags"] == []

    assert por_comercio["Hoyts"]["rubro"] == "Cine"
    assert por_comercio["Hoyts"]["exclusiones_habituales_super"] is False
    assert por_comercio["Hoyts"]["exclusiones_habituales_texto"] == ""


def test_asegurar_columnas_promociones_turso_agrega_columnas_exclusiones():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("CREATE TABLE promociones (id INTEGER PRIMARY KEY AUTOINCREMENT, entidad TEXT)")

        def fake_query(pipeline_url, auth_token, sql, params=()):
            return [dict(r) for r in conn.execute(sql, params).fetchall()]

        def fake_pipeline(pipeline_url, auth_token, stmts):
            for sql, params in stmts:
                conn.execute(sql, params)
            conn.commit()
            return [[]]

        with (
            patch.object(apt, "turso_query", side_effect=fake_query),
            patch.object(apt, "turso_execute_pipeline", side_effect=fake_pipeline),
        ):
            apt.asegurar_columnas_promociones_turso("https://fake/v2/pipeline", "tok")
            # Idempotente en segunda llamada
            apt.asegurar_columnas_promociones_turso("https://fake/v2/pipeline", "tok")

        cols = {r["name"] for r in conn.execute("PRAGMA table_info(promociones)").fetchall()}
        assert "exclusiones_tags" in cols
        assert "exclusiones_habituales_super" in cols
        assert "exclusiones_habituales_texto" in cols
    finally:
        conn.close()


def test_get_promos_expone_exclusiones_explicitas_habituales_super_y_otros_rubros(monkeypatch):
    filas = [
        {
            "id": 101,
            "entidad": "Banco Galicia",
            "tipo_entidad": "Banco",
            "segmento": "Cartera General",
            "rubro": "Supermercados",
            "comercio": "Carrefour",
            "dias_semana": "Jueves",
            "porcentaje": 25,
            "tope_reintegro": 15000,
            "frecuencia_tope": "Por mes",
            "medio_pago": "QR MODO",
            "cuotas_sin_interes": 0,
            "vigencia_detalle": "Jueves en Carrefour",
            "estado_auditoria": "Verificada",
            "exclusiones_criticas": "Excluye electrodomésticos, bodega y leches maternizadas.",
            "exclusiones_tags": json.dumps(["Electrodomésticos", "Bebidas alcohólicas", "Leches infantiles"], ensure_ascii=False),
            "exclusiones_habituales_super": 0,
            "exclusiones_habituales_texto": "",
        },
        {
            "id": 102,
            "entidad": "Banco Macro",
            "tipo_entidad": "Banco",
            "segmento": "Cartera General",
            "rubro": "Supermercados",
            "comercio": "Coto",
            "dias_semana": "Miércoles",
            "porcentaje": 20,
            "tope_reintegro": 12000,
            "frecuencia_tope": "Por mes",
            "medio_pago": "QR MODO",
            "cuotas_sin_interes": 0,
            "vigencia_detalle": "Miércoles en Coto",
            "estado_auditoria": "Verificada",
            "exclusiones_criticas": "Verificar topes, tarjetas participantes y vigencia en el portal oficial",
            # Sin columnas nuevas cargadas (entorno legacy / fallback)
        },
        {
            "id": 103,
            "entidad": "Banco Nación",
            "tipo_entidad": "Banco",
            "segmento": "Cartera General",
            "rubro": "Combustibles",
            "comercio": "YPF",
            "dias_semana": "Viernes",
            "porcentaje": 25,
            "tope_reintegro": 20000,
            "frecuencia_tope": "Por mes",
            "medio_pago": "BNA+",
            "cuotas_sin_interes": 0,
            "vigencia_detalle": "Viernes en YPF",
            "estado_auditoria": "Verificada",
            "exclusiones_criticas": "Verificar topes en el portal oficial",
        },
    ]
    monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: [dict(r) for r in filas])

    resp = client.get("/promos")
    assert resp.status_code == 200
    por_id = {it["id"]: it for it in resp.json()["items"]}

    # Supermercados con exclusiones explícitas
    assert por_id[101]["exclusiones_tags"] == [
        "Electrodomésticos",
        "Bebidas alcohólicas",
        "Leches infantiles",
    ]
    assert por_id[101]["exclusiones_habituales_super"] is False
    assert por_id[101]["exclusiones_habituales_texto"] is None

    # Supermercados sin exclusiones explícitas -> activa habituales orientativas
    assert por_id[102]["exclusiones_tags"] == []
    assert por_id[102]["exclusiones_habituales_super"] is True
    assert por_id[102]["exclusiones_habituales_texto"] == LEYENDA_ESPERADA

    # Otro rubro (Combustibles) sin exclusiones -> todo vacío/False/None
    assert por_id[103]["exclusiones_tags"] == []
    assert por_id[103]["exclusiones_habituales_super"] is False
    assert por_id[103]["exclusiones_habituales_texto"] is None


def test_get_promos_sqlite_tolerante_sin_columnas_exclusiones(monkeypatch, tmp_path: Path):
    db_file = tmp_path / "legacy_sin_exclusiones.db"
    conn = sqlite3.connect(db_file)
    conn.execute(
        """
        CREATE TABLE promociones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entidad TEXT, tipo_entidad TEXT, segmento TEXT, rubro TEXT, comercio TEXT,
            dias_semana TEXT, porcentaje INTEGER, tope_reintegro INTEGER, frecuencia_tope TEXT,
            medio_pago TEXT, cuotas_sin_interes INTEGER, vigencia_detalle TEXT, fuente TEXT,
            activa INTEGER, ultima_actualizacion TEXT, programa_loyalty TEXT, zona_geografica TEXT,
            estado_acumulable TEXT, detalle_acumulable TEXT, alerta_vencimiento TEXT,
            canal_valido TEXT, rail_pago TEXT, exclusiones_criticas TEXT, demora_acreditacion TEXT,
            url_fuente TEXT, fecha_fin TEXT, estado_auditoria TEXT, reportes_count INTEGER,
            reportes INTEGER, en_revision INTEGER, ultima_verificacion TEXT,
            url_fuente_es_generica INTEGER DEFAULT 0, url_comercio_oficial TEXT DEFAULT ''
        )
        """
    )
    conn.executemany(
        """
        INSERT INTO promociones VALUES (
            ?, ?, 'Banco', 'Cartera General', ?, ?, 'Miércoles', 20, 12000, 'Por mes',
            'QR MODO', 0, 'Miércoles', 'Base Inicial', 1, '2026-12-20', 'Descuento Directo',
            'Todo el país', 'Ver requisitos', '', '', 'Presencial', 'QR MODO', ?, '',
            'https://www.macro.com.ar/beneficios', '2027-01-31', 'Verificada', 0, 0, 0,
            '20/12/2026 15:00', 1, ''
        )
        """,
        [
            (1, "Banco Macro", "Supermercados", "Carrefour", "Verificar topes en portal"),
            (2, "Banco Macro", "Supermercados", "Disco", "Excluye electrodomésticos y carnicería."),
            (3, "Banco Macro", "Combustibles", "YPF", "Verificar topes en portal"),
        ],
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(api_promos, "DB_PATH", str(db_file))
    monkeypatch.setattr(api_promos, "asegurar_columnas_reportes", lambda: None)

    resp = client.get("/promos")
    assert resp.status_code == 200
    por_id = {it["id"]: it for it in resp.json()["items"]}

    assert por_id[1]["exclusiones_tags"] == []
    assert por_id[1]["exclusiones_habituales_super"] is True
    assert por_id[1]["exclusiones_habituales_texto"] == LEYENDA_ESPERADA

    assert por_id[2]["exclusiones_tags"] == ["Electrodomésticos", "Carnicería"]
    assert por_id[2]["exclusiones_habituales_super"] is False
    assert por_id[2]["exclusiones_habituales_texto"] is None

    assert por_id[3]["exclusiones_tags"] == []
    assert por_id[3]["exclusiones_habituales_super"] is False
    assert por_id[3]["exclusiones_habituales_texto"] is None
