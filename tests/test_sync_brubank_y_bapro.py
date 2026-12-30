import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import actualizar_promos_turso as apt  # noqa: E402
import api_promos as ap  # noqa: E402
from cobertura_niveles import cargar_config_cobertura, verificar_cobertura_y_niveles  # noqa: E402
from scripts import auditoria_diaria as aud  # noqa: E402
from scripts import sync_bapro_turso as bapro  # noqa: E402
from scripts import sync_brubank_turso as brubank  # noqa: E402


# ---------------------------------------------------------------------------
# Helpers SQLite (esquema compatible con Turso `promociones`)
# ---------------------------------------------------------------------------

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
            en_revision INTEGER DEFAULT 0,
            clave_externa TEXT
        )
        """
    )
    return conn


def _ejecutar_stmts_en_sqlite(conn: sqlite3.Connection, stmts: list[dict]) -> None:
    for st in stmts:
        args = [apt._turso_decode_value(a) for a in st.get("args", [])]
        conn.execute(st["sql"], args)
    conn.commit()


# ---------------------------------------------------------------------------
# Fixtures HTML recortadas (100% offline)
# ---------------------------------------------------------------------------

HTML_BRUBANK_FIXTURE = """
<html><body>
  <h1 id="Ultra">Plan Ultra</h1>
  <div class="special-card-carousel card-promo-dark">
    <h4><strong class="titulo-cuotas">Hasta 12 cuotas sin interés</strong><br/>Aerolíneas Arg</h4>
    <p>Todos los días<br/><a href="http://help.brubank.com/es/articles/13066960-cuotas-aerolineas">Ir a promo ›</a></p>
  </div>
  <div class="card-promo-wrapper">
    <h4><strong class="titulo-cuotas">30% de descuento</strong><br/>Burger King</h4>
    <p>Tope $6.000 por mes<br/>Todos los días<br/><a href="https://help.brubank.com/es/articles/12996234-burger-ultra">Ir a promo ›</a></p>
  </div>
  <div class="card-promo-wrapper">
    <h4><strong class="titulo-cuotas">15% de descuento</strong><br/>Promo Vencida</h4>
    <p>Tope $3.000 por mes<br/>Viernes<br/><a href="https://help.brubank.com/es/articles/9990001-promo-vencida">Ir a promo ›</a></p>
  </div>
  <div class="promos-uruguay">
    <h4><strong class="titulo-cuotas">20% off</strong><br/>Punta del Este</h4>
    <p>Todos los días<br/><a href="https://help.brubank.com/es/articles/19255930-promos-en-uruguay">Ir a promo ›</a></p>
  </div>

  <h1 id="Plus">Plan Plus</h1>
  <div class="card-promo-wrapper-purple">
    <h4><strong class="titulo-cuotas">30% de descuento</strong><br/>Lucciano’s</h4>
    <p>Tope $4.000 por semana<br/>Todos los días<br/><a href="https://help.brubank.com/es/articles/16765764-luccianos-plus">Ir a promo ›</a></p>
  </div>
  <div class="card-promo-wrapper-purple">
    <h4><strong class="titulo-cuotas">Sin beneficio numérico</strong><br/>Comercio Sin Dato</h4>
    <p>Todos los días<br/><a href="https://help.brubank.com/es/articles/9990002-sin-ben">Ir a promo ›</a></p>
  </div>

  <h1 id="One">Plan One</h1>
  <div class="card-promo-wrapper-white">
    <h4><strong class="titulo-cuotas">20% de descuento</strong><br/>LPQ</h4>
    <p>Tope $4.000 por semana<br/>Miércoles<br/><a href="https://help.brubank.com/es/articles/9010565-lpq-one">Ir a promo ›</a></p>
  </div>
  <div class="card-promo-wrapper-white">
    <h4><strong class="titulo-cuotas">20% de descuento</strong><br/>LPQ</h4>
    <p>Tope $4.000 por semana<br/>Miércoles<br/><a href="https://help.brubank.com/es/articles/9010565-lpq-one">Ir a promo ›</a></p>
  </div>
  <div class="card-promo-wrapper-white">
    <h4><strong class="titulo-cuotas">50% de descuento</strong><br/>Club Newman</h4>
    <p>Todos los días<br/><a href="https://help.brubank.com/es/articles/12733013-newman">Ir a promo ›</a></p>
  </div>
  <div class="card-promo-wrapper-white">
    <h4><strong class="titulo-cuotas">10% de descuento</strong><br/>Selma</h4>
    <p>Viernes<br/><a href="https://help.brubank.com/es/articles/9787406-selma">Ir a promo ›</a></p>
  </div>
  <div class="card-promo-wrapper-white">
    <h4><strong class="titulo-cuotas">Hasta 9 cuotas sin interés</strong><br/>Atrapalo</h4>
    <p>Todos los días<br/><a href="https://help.brubank.com/es/articles/15565564-atrapalo">Ir a promo ›</a></p>
  </div>
</body></html>
"""

LEGALES_BRUBANK_FIXTURE = {
    "https://help.brubank.com/es/articles/13066960-cuotas-aerolineas": (
        "Clientes Brubank. Promoción de 3, 6 y 12 cuotas sin interés. "
        "Válida desde el 5 de octubre a el 31 de marzo de 2027 con Tarjeta Visa Crédito Brubank."
    ),
    "https://help.brubank.com/es/articles/12996234-burger-ultra": (
        "Clientes Brubank suscriptos a Plan Ultra. Válida hasta el 31 de enero de 2027. "
        "Reintegro 30% con tope máximo de $6.000 por mes pagando con Tarjeta de Débito Visa Brubank."
    ),
    "https://help.brubank.com/es/articles/9990001-promo-vencida": (
        "Clientes Brubank suscriptos a Plan Ultra. Válida hasta el 15 de diciembre de 2026."
    ),
    "https://help.brubank.com/es/articles/19255930-promos-en-uruguay": (
        "Aplicación geográfica únicamente dentro del territorio de la República Oriental del Uruguay. "
        "Válida hasta el 31 de marzo de 2027."
    ),
    "https://help.brubank.com/es/articles/16765764-luccianos-plus": (
        "Clientes Brubank que tengan activo el producto Plan Plus. "
        "Válida desde el 01 de diciembre al 31 de diciembre inclusive. "
        "Tope de reintegro de $4.000 por semana con Tarjeta de Débito o Crédito Brubank."
    ),
    "https://help.brubank.com/es/articles/9010565-lpq-one": (
        "Clientes Brubank. Válida hasta el 31 de enero de 2027. "
        "20% de reintegro los miércoles, tope $4.000 por semana con Tarjeta Visa Débito."
    ),
    "https://help.brubank.com/es/articles/12733013-newman": (
        "Clientes Brubank. Vigente hasta el 31 de diciembre de 2027 inclusive. "
        "El monto a reintegrar corresponde al 50% sin un tope máximo con Tarjeta de Débito y Crédito Brubank."
    ),
    "https://help.brubank.com/es/articles/9787406-selma": (
        "Para Clientes Brubank. Válida los días viernes hasta el 31 de enero de 2027 inclusive. "
        "Descuento del 10% en farmacias Selma con Tarjeta Visa Débito o Crédito."
    ),
    "https://help.brubank.com/es/articles/15565564-atrapalo": (
        "Clientes Brubank. Promoción de 2 a 9 cuotas sin interés. "
        "Válida desde el 5 de octubre y el 31 de marzo 2027 con Tarjeta Visa Crédito Brubank."
    ),
}

HTML_BAPRO_INDICE = """
<html><body>
  <a href="/mvc/banca-personal/delivery">Delivery</a>
  <a href="/mvc/banca-personal/shows_en_mardel">Shows</a>
  <a href="/web/electro">Electro</a>
  <a href="/cuentadni/contenidos/cdniBeneficios/">Cuenta DNI Beneficios</a>
  <a href="https://www.provinciacompras.com.ar/">Provincia Compras</a>
  <a href="https://www.mastercard.com.ar/promo">Mastercard externa</a>
  <a href="https://www.visa.com.ar/promo">Visa externa</a>
  <a href="/cdn/get/bases.pdf">PDF</a>
  <a href="/mvc/banca-personal/delivery/">Delivery duplicado</a>
</body></html>
"""

HTML_BAPRO_DELIVERY = """
<html><body>
  <div>Banco de la Provincia de Buenos Aires</div>
  <div>Todos los domingos</div>
  <div>Del 1 de enero al 31 de marzo</div>
  <div>Tarjetas de crédito Mastercard</div>
  <div>25%</div><div>de ahorro</div>
  <div>Tope de reintegro</div><div>$</div><span>Pesos</span><div>6.000 por transacción.</div>
  <div>Tarjetas de crédito Visa</div>
  <div>20%</div><div>de ahorro</div>
  <div>Tope de reintegro</div><div>$</div><span>Pesos</span><div>5.000 por transacción</div>
  <div>(*) CFTNA 0,00%</div>
  <p>PROMOCIÓN VÁLIDA LOS DÍAS DOMINGO DEL 1 DE ENERO AL 31 DE MARZO DE 2027, EN EL ÁMBITO DE CABA,
  GRAN BUENOS AIRES Y DE LA PROVINCIA DE BUENOS AIRES. BENEFICIO DE 25% PARA TARJETAS DE CRÉDITO MASTERCARD
  Y 20% PARA TARJETAS DE CRÉDITO VISA EMITIDAS POR BANCO PROVINCIA, DIGITALIZADAS EN CUENTA DNI.</p>
</body></html>
"""

HTML_BAPRO_SHOWS = """
<html><body>
  <div>Todos los días</div><div>Hasta</div><div>12</div><div>cuotas sin interés (*)</div><div>(1)</div>
  <div>Con tus tarjetas de crédito Visa y/o Mastercard.</div>
  <div>Todos los días</div><div>Tarjetas de crédito Mastercard</div><div>Hasta</div><div>9</div><div>cuotas sin interés</div><div>(*)(2)</div>
  <div>Tarjetas de crédito Visa</div><div>Hasta</div><div>6</div><div>cuotas sin interés</div><div>(*)(3)</div>
  <div>(*) CFTNA: 0,00%</div>
  <p>(1) PROMOCIÓN VÁLIDA TODOS LOS DÍAS DESDE EL 23 DE SEPTIEMBRE HASTA EL 31 DE DICIEMBRE DE 2026
  PARA COMPRAS REALIZADAS CON LAS TARJETAS DE CRÉDITO VISA Y/O MASTERCARD EMITIDAS POR EL BANCO PROVINCIA.</p>
</body></html>
"""

HTML_BAPRO_INDUMENTARIA = """
<html><body>
  <div>Todos los viernes y sábados</div><div>10%</div><div>de ahorro y</div><div>4 y 6</div><div>cuotas sin interés (*)</div><div>(1)</div>
  <div>Sin tope de reintegro</div><div>Con tus tarjetas de crédito Visa y/o Mastercard.</div>
  <div>Todos los días</div><div>4, 6 y 12</div><div>cuotas sin interés (*)</div><div>(2)</div>
  <div>Con tus tarjetas de crédito Visa y/o Mastercard.</div>
  <div>Solo</div><div>12</div><div>cuotas fijas (**)</div>
  <div>Con tus tarjetas de crédito Visa y/o Mastercard.</div>
  <div>(*) CFTNA: 0,00%</div>
  <p>(1) PROMOCIÓN VÁLIDA DESDE EL 1 DE SEPTIEMBRE HASTA EL 31 DE DICIEMBRE DE 2026 CON TARJETAS DE CRÉDITO VISA Y/O MASTERCARD.</p>
</body></html>
"""

HTML_BAPRO_GASTRONOMIA_PREMIUM = """
<html><body>
  <div>Todos los jueves y viernes</div>
  <div>Desde el 16 de julio hasta el 31 de diciembre de 2026</div>
  <div>20%</div><div>de ahorro</div><div>En Gastronomía</div>
  <div>Exclusivo para paquetes Logros y Solidez y paquetes Evolución y Experiencia</div>
  <div>Tope de reintegro:</div><div>$</div><span>Pesos</span><div>20.000 por transacción.</div>
  <p>PROMOCIÓN VÁLIDA TODOS LOS JUEVES Y VIERNES DESDE EL 16 DE JULIO HASTA EL 31 DE DICIEMBRE DE 2026.
  BENEFICIO PARA TARJETAS DE CRÉDITO VISA SIGNATURE Y MASTERCARD BLACK (PAQUETES LOGROS Y SOLIDEZ)
  Y VISA Y MASTERCARD PLATINUM (PAQUETES EVOLUCIÓN Y EXPERIENCIA) DIGITALIZADAS EN CUENTA DNI.</p>
</body></html>
"""

HTML_BAPRO_LIBRERIAS = """
<html><body>
  <div>Todos los días</div><div>Hasta</div><div>6</div><div>cuotas sin interés (*)</div>
  <div>En librerías adheridas con tus tarjetas de crédito Visa y/o Mastercard.</div>
  <div>(*) CFTNA: 0,00%</div>
  <p>PROMOCIÓN VÁLIDA TODOS LOS DÍAS HASTA EL 31 DE DICIEMBRE DE 2026 CON TARJETAS DE CRÉDITO VISA Y/O MASTERCARD DEL BANCO PROVINCIA.</p>
</body></html>
"""

HTML_BAPRO_SOLO_CDNI = """
<html><body>
  <div>Todos los sábados</div><div>35%</div><div>de ahorro en carnicerías</div>
  <div>Exclusivo con Cuenta DNI</div><div>Tope de reintegro</div><div>$</div><span>Pesos</span><div>6.000 por semana.</div>
  <p>PROMOCIÓN VÁLIDA TODOS LOS SÁBADOS HASTA EL 31 DE DICIEMBRE DE 2026 EXCLUSIVAMENTE PAGANDO CON DINERO EN CUENTA
  A TRAVÉS DE LA APLICACIÓN CUENTA DNI EN CARNICERÍAS ADHERIDAS.</p>
</body></html>
"""

HTML_BAPRO_VENCIDA = """
<html><body>
  <div>Todos los miércoles</div><div>20%</div><div>de ahorro</div>
  <div>Con tus tarjetas de crédito Visa y/o Mastercard.</div>
  <div>(*) CFTNA: 0,00%</div>
  <p>PROMOCIÓN VÁLIDA HASTA EL 15 DE DICIEMBRE DE 2026 CON TARJETAS DE CRÉDITO VISA Y/O MASTERCARD DEL BANCO PROVINCIA.</p>
</body></html>
"""


# ---------------------------------------------------------------------------
# Tests Brubank (100% offline)
# ---------------------------------------------------------------------------

def test_brubank_parseo_completo_filtros_y_claves():
    candidatas, stats = brubank.parsear_brubank(
        HTML_BRUBANK_FIXTURE,
        hoy_iso="2026-12-30",
        legales_por_url=LEGALES_BRUBANK_FIXTURE,
    )

    assert stats["cards_crudas"] == 11
    assert stats["descartadas_fuera_argentina"] == 1
    assert stats["descartadas_vencidas"] == 1
    assert stats["descartadas_sin_comercio_o_beneficio"] == 1
    assert stats["duplicadas_clave"] == 1
    assert stats["descartadas_guardrail"] == 0
    assert stats["validas"] == 7

    por_clave = {p["clave_externa"]: p for p in candidatas}
    assert all(p["rubro"] in apt.RUBROS_VALIDOS for p in candidatas)
    assert all(p["clave_externa"].startswith("brubank:") for p in candidatas)

    # Cuotas sin interés + fecha "a el 31 de marzo de 2027" + alias "Aerolíneas Arg"
    ar = por_clave["brubank:13066960:aerolineas-argentinas:plan-ultra"]
    assert ar["comercio"] == "Aerolíneas Argentinas"
    assert ar["rubro"] == "Turismo"
    assert ar["segmento"] == "Plan Ultra"
    assert ar["porcentaje"] == 0
    assert ar["cuotas_sin_interes"] == 12
    assert ar["tope_reintegro"] == 0
    assert ar["frecuencia_tope"] == "Sin tope"
    assert ar["fecha_fin"] == "2027-03-31"

    # Descuento con tope mensual Plan Ultra
    bk = por_clave["brubank:12996234:burger-king:plan-ultra"]
    assert bk["porcentaje"] == 30
    assert bk["tope_reintegro"] == 6000
    assert bk["frecuencia_tope"] == "Por mes"
    assert bk["fecha_fin"] == "2027-01-31"

    # Fecha sin año en bases -> NO inventa fecha_fin
    luc = por_clave["brubank:16765764:lucciano-s:plan-plus"]
    assert luc["segmento"] == "Plan Plus"
    assert luc["tope_reintegro"] == 4000
    assert luc["frecuencia_tope"] == "Por semana"
    assert luc["fecha_fin"] == ""

    # Alias LPQ -> Le Pain Quotidien + deduplicación (sección #One sin plan pago -> Cartera General)
    lpq = por_clave["brubank:9010565:le-pain-quotidien:cartera-general"]
    assert lpq["comercio"] == "Le Pain Quotidien"
    assert lpq["rubro"] == "Gastronomía"
    assert lpq["segmento"] == "Cartera General"
    assert lpq["dias_semana"] == "Miércoles"
    assert lpq["zona_geografica"] == "Todo el país"

    # "sin un tope máximo" -> Sin tope
    newman = por_clave["brubank:12733013:club-newman:cartera-general"]
    assert newman["tope_reintegro"] == 0
    assert newman["frecuencia_tope"] == "Sin tope"
    assert newman["fecha_fin"] == "2027-12-31"

    # Sin mención de tope -> NO inventa monto (0 / Consultar)
    selma = por_clave["brubank:9787406:selma:cartera-general"]
    assert selma["tope_reintegro"] == 0
    assert selma["frecuencia_tope"] == "Consultar"

    # Fecha "y el 31 de marzo 2027" sin "de"
    atrapalo = por_clave["brubank:15565564:atrapalo:cartera-general"]
    assert atrapalo["comercio"] == "Atrápalo"
    assert atrapalo["rubro"] == "Turismo"
    assert atrapalo["cuotas_sin_interes"] == 9
    assert atrapalo["fecha_fin"] == "2027-03-31"

    # Validación directa contra auditoria_diaria (0 alertas)
    filas_aud = [dict(p, id=i, activa=1, en_revision=0) for i, p in enumerate(candidatas, start=1)]
    assert aud.detectar_topes_sospechosos(filas_aud) == []
    assert aud.detectar_discrepancias_porcentaje(filas_aud) == []
    cfg = cargar_config_cobertura()
    cob = verificar_cobertura_y_niveles(
        filas_aud,
        config={**cfg, "segmentos_esperados": {"Brubank": cfg["segmentos_esperados"]["Brubank"]}, "anclas_criticas": []},
    )
    assert cob["saltos_nivel"] == []
    assert cob["cobertura_paquetes"]["entidades_en_cero"] == []
    assert cob["cobertura_paquetes"]["paquetes_en_cero"] == []


# ---------------------------------------------------------------------------
# Tests Banco Provincia (100% offline)
# ---------------------------------------------------------------------------

def test_bapro_indice_excluye_cuentadni_y_externos():
    urls = bapro.extraer_urls_fichas_indice(HTML_BAPRO_INDICE)
    assert urls == [
        "https://www.bancoprovincia.com.ar/mvc/banca-personal/delivery",
        "https://www.bancoprovincia.com.ar/mvc/banca-personal/shows_en_mardel",
        "https://www.bancoprovincia.com.ar/web/electro",
    ]


def test_bapro_regla_exclusiva_cuenta_dni():
    assert bapro.es_promo_exclusiva_cuenta_dni(
        "https://www.bancoprovincia.com.ar/cuentadni/contenidos/cdniBeneficios/",
        "Beneficios",
    )
    assert bapro.es_promo_exclusiva_cuenta_dni(
        "https://www.bancoprovincia.com.ar/mvc/web/carnicerias",
        "35% de ahorro exclusivo con Cuenta DNI en carnicerías",
    )
    # Tarjetas de crédito digitalizadas en Cuenta DNI NO se excluyen
    assert not bapro.es_promo_exclusiva_cuenta_dni(
        "https://www.bancoprovincia.com.ar/mvc/web/delivery",
        "Tarjetas de crédito Visa y Mastercard emitidas por Banco Provincia, digitalizadas en Cuenta DNI.",
    )


def test_bapro_parseo_delivery_shows_indumentaria_premium_y_descartes():
    # 1) Delivery: Mastercard 25% ($6.000) y Visa 20% ($5.000), Domingo
    promos_del, mot_del = bapro.parsear_ficha_bapro(
        "https://www.bancoprovincia.com.ar/mvc/web/delivery",
        HTML_BAPRO_DELIVERY,
        hoy_iso="2026-12-30",
    )
    assert mot_del == ""
    by_del = {p["clave_externa"]: p for p in promos_del}
    assert set(by_del.keys()) == {"bapro:delivery:mastercard", "bapro:delivery:visa"}
    assert by_del["bapro:delivery:mastercard"]["porcentaje"] == 25
    assert by_del["bapro:delivery:mastercard"]["tope_reintegro"] == 6000
    assert by_del["bapro:delivery:mastercard"]["frecuencia_tope"] == "Por transacción"
    assert by_del["bapro:delivery:mastercard"]["dias_semana"] == "Domingo"
    assert by_del["bapro:delivery:mastercard"]["fecha_fin"] == "2027-03-31"
    assert by_del["bapro:delivery:visa"]["porcentaje"] == 20
    assert by_del["bapro:delivery:visa"]["tope_reintegro"] == 5000
    assert by_del["bapro:delivery:visa"]["dias_semana"] == "Domingo"
    assert by_del["bapro:delivery:visa"]["zona_geografica"] == "Todo el país"

    # 2) Shows en Mar del Plata: bloque general 12c + Mastercard 9c + Visa 6c sin contaminación + zona Mar del Plata
    promos_shows, mot_shows = bapro.parsear_ficha_bapro(
        "https://www.bancoprovincia.com.ar/mvc/web/shows_en_mardel",
        HTML_BAPRO_SHOWS,
        hoy_iso="2026-12-30",
    )
    assert mot_shows == ""
    by_shows = {p["clave_externa"]: p for p in promos_shows}
    assert by_shows["bapro:shows_en_mardel:b1"]["cuotas_sin_interes"] == 12
    assert by_shows["bapro:shows_en_mardel:mastercard"]["cuotas_sin_interes"] == 9
    assert by_shows["bapro:shows_en_mardel:visa"]["cuotas_sin_interes"] == 6
    for p_sh in promos_shows:
        assert p_sh["zona_geografica"] == "Mar del Plata"
        assert ap.coincide_zona_jerarquica("Costa Atlántica", p_sh["zona_geografica"], p_sh["comercio"])
        assert ap.coincide_zona_jerarquica("Mar del Plata", p_sh["zona_geografica"], p_sh["comercio"])

    # 2b) Librerías adheridas -> rubro unificado "Cines, Librerías y Ocio"
    promos_lib, mot_lib = bapro.parsear_ficha_bapro(
        "https://www.bancoprovincia.com.ar/mvc/web/beneficios_librerias",
        HTML_BAPRO_LIBRERIAS,
        hoy_iso="2026-12-30",
    )
    assert mot_lib == ""
    assert len(promos_lib) == 1
    assert promos_lib[0]["clave_externa"] == "bapro:beneficios_librerias:b1"
    assert promos_lib[0]["rubro"] == "Cines, Librerías y Ocio"
    assert promos_lib[0]["zona_geografica"] == "Todo el país"

    # 3) Indumentaria: conserva (1) y (2) y descarta "Solo 12 cuotas fijas (**)"
    promos_ind, mot_ind = bapro.parsear_ficha_bapro(
        "https://www.bancoprovincia.com.ar/mvc/web/marcas_indumentaria",
        HTML_BAPRO_INDUMENTARIA,
        hoy_iso="2026-12-30",
    )
    assert mot_ind == ""
    assert len(promos_ind) == 2
    assert promos_ind[0]["porcentaje"] == 10
    assert promos_ind[0]["cuotas_sin_interes"] == 6
    assert promos_ind[0]["dias_semana"] == "Viernes, Sábado"
    assert promos_ind[1]["porcentaje"] == 0
    assert promos_ind[1]["cuotas_sin_interes"] == 12

    # 4) Especial gastronomía: segmento premium + tope 20.000
    promos_gas, mot_gas = bapro.parsear_ficha_bapro(
        "https://www.bancoprovincia.com.ar/mvc/web/especial_gastronomia",
        HTML_BAPRO_GASTRONOMIA_PREMIUM,
        hoy_iso="2026-12-30",
    )
    assert mot_gas == ""
    assert len(promos_gas) == 1
    assert promos_gas[0]["segmento"] == "Black / Signature / Platinum"
    assert promos_gas[0]["tope_reintegro"] == 20000
    assert promos_gas[0]["dias_semana"] == "Jueves, Viernes"

    # 5) Descartes: exclusiva Cuenta DNI, vencida e índice vacía
    promos_cdni, mot_cdni = bapro.parsear_ficha_bapro(
        "https://www.bancoprovincia.com.ar/mvc/web/carnicerias",
        HTML_BAPRO_SOLO_CDNI,
        hoy_iso="2026-12-30",
    )
    assert promos_cdni == [] and mot_cdni == "exclusiva_cuenta_dni"

    promos_venc, mot_venc = bapro.parsear_ficha_bapro(
        "https://www.bancoprovincia.com.ar/mvc/web/vieja",
        HTML_BAPRO_VENCIDA,
        hoy_iso="2026-12-30",
    )
    assert promos_venc == [] and mot_venc == "vencida"

    promos_vacia, mot_vacia = bapro.parsear_ficha_bapro(
        "https://www.bancoprovincia.com.ar/mvc/web/adelantate_verano",
        "<html><body><div>Adelantate al verano</div></body></html>",
        hoy_iso="2026-12-30",
    )
    assert promos_vacia == [] and mot_vacia == "ficha_indice_o_vacia"

    # 6) Anti-colisión con Cuenta DNI
    activas_cdni = [
        {"id": 210, "comercio": "Carnicerías y Granjas", "porcentaje": 35, "dias_semana": "Sábado", "clave_externa": ""},
        {"id": 211, "comercio": "Delivery adheridos", "porcentaje": 25, "dias_semana": "Domingo", "clave_externa": ""},
    ]
    assert bapro.detectar_colisiones_cuenta_dni(promos_shows + promos_gas, activas_cdni) == []
    col = bapro.detectar_colisiones_cuenta_dni(promos_del, activas_cdni)
    assert len(col) == 1
    assert col[0]["motivo"] == "firma_identica_cuenta_dni"
    assert col[0]["cuenta_dni_id"] == 211

    # 7) Validación directa contra auditoria_diaria (0 alertas)
    filas_aud = [
        dict(p, id=i, activa=1, en_revision=0)
        for i, p in enumerate(promos_del + promos_shows + promos_lib + promos_ind + promos_gas, start=1)
    ]
    assert aud.detectar_topes_sospechosos(filas_aud) == []
    assert aud.detectar_discrepancias_porcentaje(filas_aud) == []
    cfg = cargar_config_cobertura()
    cob = verificar_cobertura_y_niveles(
        filas_aud,
        config={**cfg, "segmentos_esperados": {"Banco Provincia": cfg["segmentos_esperados"]["Banco Provincia"]}, "anclas_criticas": []},
    )
    assert cob["saltos_nivel"] == []
    assert cob["cobertura_paquetes"]["entidades_en_cero"] == []
    assert cob["cobertura_paquetes"]["paquetes_en_cero"] == []


# ---------------------------------------------------------------------------
# Tests planificación + SQLite real (ambos conectores)
# ---------------------------------------------------------------------------

def test_upsert_sqlite_brubank_y_bapro_sin_duplicados_y_respeta_en_revision():
    for modulo, entidad, clave_1, clave_2 in (
        (brubank, "Brubank", "brubank:12996234:burger-king:plan-ultra", "brubank:13066960:aerolineas:plan-ultra"),
        (bapro, "Banco Provincia", "bapro:delivery:mastercard", "bapro:decathlon:b1"),
    ):
        conn = _crear_db_promociones()
        # Fila 1: vencida pero modificable (en_revision=0), con tope curado y vigencia con Hasta viejo
        conn.execute(
            """
            INSERT INTO promociones (
                entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
                porcentaje, tope_reintegro, frecuencia_tope, medio_pago,
                cuotas_sin_interes, vigencia_detalle, fuente, activa,
                ultima_actualizacion, zona_geografica, canal_valido, rail_pago,
                url_fuente, fecha_fin, estado_auditoria, en_revision, clave_externa
            ) VALUES (
                ?, 'Banco', 'Cartera General', 'Gastronomía', 'Comercio Uno', 'Viernes',
                20, 9999, 'Por mes', 'Tarjeta',
                0, 'Nota curada · Hasta 2026-12-20', 'Portal', 0,
                '20/12/2026 10:00', 'Todo el país', 'Presencial', 'Tarjeta',
                'https://ejemplo.test/1', '2026-12-20', 'Vencida', 0, ?
            )
            """,
            (entidad, clave_1),
        )
        # Fila 2: protegida con en_revision = 1 (NO debe tocarse jamás)
        conn.execute(
            """
            INSERT INTO promociones (
                entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
                porcentaje, tope_reintegro, frecuencia_tope, medio_pago,
                cuotas_sin_interes, vigencia_detalle, fuente, activa,
                ultima_actualizacion, zona_geografica, canal_valido, rail_pago,
                url_fuente, fecha_fin, estado_auditoria, en_revision, clave_externa
            ) VALUES (
                ?, 'Banco', 'Cartera General', 'Turismo', 'Comercio Protegido', 'Lunes',
                10, 5000, 'Por mes', 'Tarjeta',
                0, 'Curado manual intocable', 'Portal', 1,
                '20/12/2026 10:00', 'Todo el país', 'Presencial', 'Tarjeta',
                'https://ejemplo.test/2', '2026-12-20', 'Verificada', 1, ?
            )
            """,
            (entidad, clave_2),
        )
        conn.commit()

        candidatas = [
            {
                "entidad": entidad,
                "tipo_entidad": "Banco",
                "segmento": "Plan Ultra" if entidad == "Brubank" else "Cartera General",
                "rubro": "Gastronomía",
                "comercio": "Comercio Uno",
                "dias_semana": "Todos los días",
                "porcentaje": 25,
                "tope_reintegro": 6000,
                "frecuencia_tope": "Por transacción",
                "medio_pago": "Tarjeta Crédito",
                "cuotas_sin_interes": 0,
                "vigencia_detalle": "25% · Tope $6.000 · Hasta 2027-03-31",
                "fuente": "Portal",
                "canal_valido": "Presencial",
                "rail_pago": "Tarjeta Crédito",
                "url_fuente": "https://ejemplo.test/1",
                "fecha_fin": "2027-03-31",
                "estado_auditoria": "Verificada",
                "clave_externa": clave_1,
            },
            {
                "entidad": entidad,
                "tipo_entidad": "Banco",
                "segmento": "Cartera General",
                "rubro": "Turismo",
                "comercio": "Comercio Protegido",
                "dias_semana": "Todos los días",
                "porcentaje": 50,
                "tope_reintegro": 12000,
                "frecuencia_tope": "Por mes",
                "medio_pago": "Tarjeta Crédito",
                "cuotas_sin_interes": 12,
                "vigencia_detalle": "Nuevo texto que no debe pisar",
                "fuente": "Portal",
                "canal_valido": "Presencial",
                "rail_pago": "Tarjeta Crédito",
                "url_fuente": "https://ejemplo.test/2",
                "fecha_fin": "2027-06-30",
                "estado_auditoria": "Verificada",
                "clave_externa": clave_2,
            },
            {
                "entidad": entidad,
                "tipo_entidad": "Banco",
                "segmento": "Cartera General",
                "rubro": "Deportes y Calzado",
                "comercio": "Comercio Nuevo",
                "dias_semana": "Todos los días",
                "porcentaje": 0,
                "tope_reintegro": 0,
                "frecuencia_tope": "Sin tope",
                "medio_pago": "Tarjeta Crédito",
                "cuotas_sin_interes": 6,
                "vigencia_detalle": "6 cuotas sin interés · Hasta 2027-03-31",
                "fuente": "Portal",
                "zona_geografica": "Mar del Plata",
                "canal_valido": "Presencial",
                "rail_pago": "Tarjeta Crédito",
                "url_fuente": "https://ejemplo.test/3",
                "fecha_fin": "2027-03-31",
                "estado_auditoria": "Verificada",
                "clave_externa": f"{clave_1}:nuevo",
            },
        ]

        existentes = [dict(r) for r in conn.execute("SELECT * FROM promociones").fetchall()]
        to_insert, to_update, protected = modulo.planificar_sync(candidatas, existentes)
        assert len(to_insert) == 1
        assert len(to_update) == 1
        assert len(protected) == 1

        stmts = modulo.construir_sentencias_turso(to_insert, to_update, now_str="30/12/2026 18:30")
        _ejecutar_stmts_en_sqlite(conn, stmts)

        filas = {r["clave_externa"]: dict(r) for r in conn.execute("SELECT * FROM promociones").fetchall()}
        assert len(filas) == 3

        # Fila 1: reactivada desde Vencida, preserva tope/frecuencia/dias curados y actualiza solo Hasta YYYY-MM-DD
        f1 = filas[clave_1]
        assert f1["activa"] == 1
        assert f1["estado_auditoria"] == "Verificada"
        assert f1["fecha_fin"] == "2027-03-31"
        assert f1["vigencia_detalle"] == "Nota curada · Hasta 2027-03-31"
        assert f1["tope_reintegro"] == 9999
        assert f1["frecuencia_tope"] == "Por mes"
        assert f1["dias_semana"] == "Viernes"
        assert filas[f"{clave_1}:nuevo"]["zona_geografica"] == "Mar del Plata"

        # Fila 2 (en_revision=1): intacta incluso si se fuerza SQL UPDATE directo contra su id
        stmts_forzado = modulo.construir_sentencias_turso([], [(2, candidatas[1])], now_str="30/12/2026 18:31")
        _ejecutar_stmts_en_sqlite(conn, stmts_forzado)
        f2 = dict(conn.execute("SELECT * FROM promociones WHERE id = 2").fetchone())
        assert f2["porcentaje"] == 10
        assert f2["vigencia_detalle"] == "Curado manual intocable"
        assert f2["fecha_fin"] == "2026-12-20"

        # Segunda corrida idéntica: 0 INSERT (no duplica), 2 UPDATE, 1 protegida
        existentes_2 = [dict(r) for r in conn.execute("SELECT * FROM promociones").fetchall()]
        to_insert_2, to_update_2, protected_2 = modulo.planificar_sync(candidatas, existentes_2)
        assert len(to_insert_2) == 0
        assert len(to_update_2) == 2
        assert len(protected_2) == 1
        conn.close()
