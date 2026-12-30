from types import SimpleNamespace

import pytest
import requests

import actualizar_promos_turso as apt


HTML_RAPANUI3 = """
<html><body>
<div class="product-info-main">
  <div class="block-info-detalles">
    <div class="name">Rapanui</div>
    <div class="dias">Sábados y Domingos</div>
    <div class="vigencia"> Del 04/10/2025 al 31/12/2026 </div>
    <div class="grilla-destaque">Exclusivo plan sueldo y jubilados</div>
  </div>
  <div class="container-segmentos">
    <div class="list-benef list-benef4">
      <div class="list-benef-block">
        <div class="list-benef4-price">
          <div class="list-benef-price-text-sueldo">
            <p><span class="misc-clasica">CLASICA</span><span class="misc-plus">PLUS</span></p>
          </div>
          <div class="list-benef-price-percentage">20<span>%</span><br/></div>
        </div>
        <div class="additional-attributes-wrapper table-wrapper">
          <div class="add-att"><div class="col-data" data-th="Tope">Tope: $12500</div></div>
        </div>
      </div>
    </div>
    <div class="list-benef list-benef3">
      <div class="list-benef-block">
        <div class="list-benef3-price">
          <div class="list-benef-price-text-sueldo">
            <p><span class="misc-singular">SINGULAR</span></p>
          </div>
          <div class="list-benef-price-percentage">30<span>%</span><br/></div>
        </div>
        <div class="additional-attributes-wrapper table-wrapper">
          <div class="add-att"><div class="col-data" data-th="Tope">Tope: $20000</div></div>
        </div>
      </div>
    </div>
  </div>
</div>
<table>
  <tr>
    <th class="col label" scope="row">VIGENCIA HASTA</th>
    <td class="col data" data-th="VIGENCIA HASTA">30 dic. 2026</td>
  </tr>
</table>
<div id="TyC">
  <div id="popup-modal">
    Legales Patagonia Clásica Y Plus (Exclusivo Plan Sueldo Y Jubilados)
    "PROMOCIÓN VÁLIDA DESDE EL 04/10/2025 AL 31/12/2026. RECIBIRAN UN 20% DE DESCUENTO. TOPE POR PLAZO DE VIGENCIA $12.500."
    Legales Patagonia Singular (Exclusivo Plan Sueldo Y Jubilados)
    "PROMOCIÓN VÁLIDA DESDE EL 04/10/2025 AL 31/12/2026. RECIBIRAN UN 30% DE DESCUENTO. TOPE POR PLAZO DE VIGENCIA $20.000."
  </div>
</div>
</body></html>
"""

HTML_RAPANUI3_SOLO_LEGALES_Y_VIGENCIA_HASTA = """
<html><body>
<table>
  <tr>
    <th class="col label" scope="row">VIGENCIA HASTA</th>
    <td class="col data" data-th="VIGENCIA HASTA">30 dic. 2026</td>
  </tr>
</table>
<div id="TyC">
  <div id="popup-modal">
    Legales Patagonia Clásica Y Plus (Exclusivo Plan Sueldo Y Jubilados)
    "RECIBIRAN UN 20% DE DESCUENTO. TOPE POR PLAZO DE VIGENCIA $12.500."
    Legales Patagonia Singular (Exclusivo Plan Sueldo Y Jubilados)
    "RECIBIRAN UN 30% DE DESCUENTO. TOPE POR PLAZO DE VIGENCIA $20.000."
  </div>
</div>
</body></html>
"""

HTML_AWADA = """
<html><body>
<div class="product-info-main">
  <div class="block-info-detalles">
    <div class="name">Awada</div>
    <div class="dias">TODOS LOS JUEVES</div>
    <div class="vigencia"> Del 16/04/2026 al 31/12/2026 </div>
  </div>
  <div class="container-segmentos">
    <div class="list-benef list-benef3">
      <div class="list-benef-block">
        <div class="list-benef3-price">
          <div class="list-benef-price-text">
            <p><span class="misc-singular">SINGULAR</span></p>
          </div>
          <div class="list-benef-price-percentage">25<span>%</span><br/></div>
        </div>
        <div class="additional-attributes-wrapper table-wrapper">
          <div class="add-att-cuota"><div class="col-data-cuota">+Hasta 3 cuotas</div></div>
          <div class="add-att"><div class="col-data" data-th="Tope">Tope: $30000</div></div>
        </div>
      </div>
    </div>
  </div>
</div>
<table>
  <tr>
    <th class="col label" scope="row">VIGENCIA HASTA</th>
    <td class="col data" data-th="VIGENCIA HASTA">30 dic. 2026</td>
  </tr>
</table>
<div id="TyC">
  <div id="popup-modal">
    Legales Patagonia Singular
    "PROMOCIÓN VÁLIDA LOS JUEVES DESDE EL 16/04/2026 AL 31/12/2026. RECIBIRÁ UN 25% DE DESCUENTO Y TRES CUOTAS SIN INTERES. TOPE POR PLAZO DE VIGENCIA $30.000."
  </div>
</div>
</body></html>
"""

HTML_LISTADO_PATAGONIA = """
<html><body>
<ul>
  <li class="product-item">
    <a href="https://ahorrosybeneficios.bancopatagonia.com.ar/ahorrosybeneficios/supermercado-todo.html">
      <div class="product-item-name">Supermercado TODO</div>
    </a>
    <div class="dias">Todos los días</div>
    <div class="list-vigencia">DESDE 01/04/2026 AL 31/12/2026</div>
    <div class="list-tope">Sin tope</div>
    <div class="ncuotas">12</div>
    <div class="list-promo-footer">CLASICA 12 cuotas</div>
  </li>
  <li class="product-item">
    <a href="https://ahorrosybeneficios.bancopatagonia.com.ar/ahorrosybeneficios/rapanui3.html">
      <div class="product-item-name">Rapanui</div>
    </a>
    <div class="dias">Sábados y Domingos</div>
    <div class="list-tope">Ver tope</div>
    <div class="list-promo6-price">Exclusivo plan sueldo y jubilados</div>
    <div class="list-promo-footer">CLASICA PLUS 20% SINGULAR 30%</div>
  </li>
  <li class="product-item">
    <a href="https://ahorrosybeneficios.bancopatagonia.com.ar/ahorrosybeneficios/awada.html">
      <div class="product-item-name">Awada</div>
    </a>
    <div class="dias">Jueves</div>
    <div class="list-tope">Ver tope</div>
    <div class="list-promo-footer">SINGULAR 25% +Hasta 3 cuotas</div>
  </li>
  <li class="product-item">
    <a href="https://ahorrosybeneficios.bancopatagonia.com.ar/ahorrosybeneficios/mostaza.html">
      <div class="product-item-name">Mostaza</div>
    </a>
    <div class="dias">Viernes</div>
    <div class="list-tope">Ver tope</div>
    <div class="list-promo-footer">CLASICA 25%</div>
  </li>
</ul>
</body></html>
"""


def test_parsear_ficha_rapanui3_prioriza_tope_por_porcentaje_y_segmento():
    datos_20 = apt._parsear_ficha_patagonia_html(
        HTML_RAPANUI3,
        porcentaje=20,
        segmento="Plan Sueldo / Jubilados",
    )
    assert datos_20["fecha_fin"] == "2026-12-31"
    assert datos_20["tope_reintegro"] == 12500

    datos_30 = apt._parsear_ficha_patagonia_html(
        HTML_RAPANUI3,
        porcentaje=30,
        segmento="Patagonia Singular",
    )
    assert datos_30["fecha_fin"] == "2026-12-31"
    assert datos_30["tope_reintegro"] == 20000


def test_parsear_ficha_vigencia_hasta_mes_es_y_tope_por_plazo_de_vigencia():
    datos_20 = apt._parsear_ficha_patagonia_html(
        HTML_RAPANUI3_SOLO_LEGALES_Y_VIGENCIA_HASTA,
        porcentaje=20,
        segmento="Plan Sueldo / Jubilados",
    )
    assert datos_20["fecha_fin"] == "2026-12-30"
    assert datos_20["tope_reintegro"] == 12500
    assert datos_20["frecuencia_tope"] == "Por vigencia"

    datos_30 = apt._parsear_ficha_patagonia_html(
        HTML_RAPANUI3_SOLO_LEGALES_Y_VIGENCIA_HASTA,
        porcentaje=30,
        segmento="Patagonia Singular",
    )
    assert datos_30["fecha_fin"] == "2026-12-30"
    assert datos_30["tope_reintegro"] == 20000
    assert datos_30["frecuencia_tope"] == "Por vigencia"


def test_parsear_ficha_awada_rango_del_al_y_tope_30000():
    datos = apt._parsear_ficha_patagonia_html(
        HTML_AWADA,
        porcentaje=25,
        segmento="Patagonia Singular",
    )
    assert datos["fecha_fin"] == "2026-12-31"
    assert datos["tope_reintegro"] == 30000


def test_obtener_promos_patagonia_html_enriquece_fichas_y_mantiene_pendiente_si_error_http(monkeypatch):
    llamadas = []

    def fake_get(url, headers=None, timeout=None, allow_redirects=True):
        llamadas.append((url, timeout))
        if url == apt.PATAGONIA_BENEFICIOS_URL:
            return SimpleNamespace(ok=True, status_code=200, text=HTML_LISTADO_PATAGONIA)
        if url.endswith("/rapanui3.html"):
            return SimpleNamespace(ok=True, status_code=200, text=HTML_RAPANUI3)
        if url.endswith("/awada.html"):
            return SimpleNamespace(ok=True, status_code=200, text=HTML_AWADA)
        if url.endswith("/mostaza.html"):
            return SimpleNamespace(ok=False, status_code=503, text="Service Unavailable")
        raise AssertionError(f"URL inesperada: {url}")

    monkeypatch.setattr(apt.requests, "get", fake_get)

    promos, msg = apt.obtener_promos_patagonia_html(hoy_iso="2026-04-20")
    por_comercio = {p["comercio"]: p for p in promos}
    rapanuis = [p for p in promos if p["comercio"] == "Rapanui"]

    # Supermercado TODO ya estaba completo en el listado -> NO se fetchea su ficha
    urls_fetcheadas = [u for u, _ in llamadas]
    assert all("supermercado-todo.html" not in u for u in urls_fetcheadas)
    assert len(llamadas) == 4  # listado + rapanui3 (cacheada para ambos tiers) + awada + mostaza
    assert all(t == apt.PATAGONIA_FICHA_TIMEOUT for u, t in llamadas[1:])

    # Rapanui se desdobla en 2 tiers (20% Plan Sueldo/Jubilados $12500 y 30% Singular $20000)
    assert len(rapanuis) == 2
    rap_por_pct = {p["porcentaje"]: p for p in rapanuis}
    assert rap_por_pct[20]["segmento"] == "Plan Sueldo / Jubilados"
    assert rap_por_pct[20]["tope_reintegro"] == 12500
    assert rap_por_pct[20]["fecha_fin"] == "2026-12-31"
    assert rap_por_pct[20]["estado_auditoria"] == "Verificada"

    assert rap_por_pct[30]["segmento"] == "Patagonia Singular"
    assert rap_por_pct[30]["tope_reintegro"] == 20000
    assert rap_por_pct[30]["fecha_fin"] == "2026-12-31"
    assert rap_por_pct[30]["estado_auditoria"] == "Verificada"

    # Awada toma Del 16/04/2026 al 31/12/2026 y Tope: $30000 y pasa a Verificada
    awa = por_comercio["Awada"]
    assert awa["porcentaje"] == 25
    assert awa["tope_reintegro"] == 30000
    assert awa["fecha_fin"] == "2026-12-31"
    assert awa["estado_auditoria"] == "Verificada"

    # Mostaza devolvió HTTP 503 -> no rompe el pipeline y conserva Pendiente_verificacion
    mos = por_comercio["Mostaza"]
    assert mos["tope_reintegro"] is None
    assert mos["fecha_fin"] == ""
    assert mos["estado_auditoria"] == "Pendiente_verificacion"

    assert "fichas=3" in msg
    assert "enriquecidas=3" in msg
    assert "err=1" in msg


def test_enriquecer_patagonia_respeta_max_fetches_y_maneja_excepcion_de_red(monkeypatch):
    llamadas = []

    def fake_get(url, headers=None, timeout=None, allow_redirects=True):
        llamadas.append(url)
        if url.endswith("/falla.html"):
            raise requests.exceptions.Timeout("timeout simulado")
        return SimpleNamespace(ok=True, status_code=200, text=HTML_AWADA)

    monkeypatch.setattr(apt.requests, "get", fake_get)

    promos = [
        {
            "comercio": "Comercio Falla",
            "porcentaje": 25,
            "segmento": "Patagonia Singular",
            "tope_reintegro": None,
            "frecuencia_tope": "",
            "fecha_fin": "",
            "url_fuente": "https://ahorrosybeneficios.bancopatagonia.com.ar/ahorrosybeneficios/falla.html",
            "estado_auditoria": "Pendiente_verificacion",
            "vigencia_detalle": "",
            "exclusiones_criticas": "Ver tope y condiciones en legales de Banco Patagonia",
        },
        {
            "comercio": "Awada 1",
            "porcentaje": 25,
            "segmento": "Patagonia Singular",
            "tope_reintegro": None,
            "frecuencia_tope": "",
            "fecha_fin": "",
            "url_fuente": "https://ahorrosybeneficios.bancopatagonia.com.ar/ahorrosybeneficios/awada1.html",
            "estado_auditoria": "Pendiente_verificacion",
            "vigencia_detalle": "",
            "exclusiones_criticas": "Ver tope y condiciones en legales de Banco Patagonia",
        },
        {
            "comercio": "Awada 2 (fuera de limite)",
            "porcentaje": 25,
            "segmento": "Patagonia Singular",
            "tope_reintegro": None,
            "frecuencia_tope": "",
            "fecha_fin": "",
            "url_fuente": "https://ahorrosybeneficios.bancopatagonia.com.ar/ahorrosybeneficios/awada2.html",
            "estado_auditoria": "Pendiente_verificacion",
            "vigencia_detalle": "",
            "exclusiones_criticas": "Ver tope y condiciones en legales de Banco Patagonia",
        },
    ]

    fetches, enriquecidas, errores = apt._enriquecer_promos_patagonia_con_fichas(
        promos,
        hoy_iso="2026-04-20",
        max_fetches=2,
        timeout=10.0,
    )

    assert fetches == 2
    assert enriquecidas == 1
    assert errores == 1
    assert len(llamadas) == 2

    # La que falló por Timeout mantiene Pendiente_verificacion
    assert promos[0]["estado_auditoria"] == "Pendiente_verificacion"
    assert promos[0]["tope_reintegro"] is None
    assert promos[0]["fecha_fin"] == ""

    # La segunda se completó y pasó a Verificada
    assert promos[1]["estado_auditoria"] == "Verificada"
    assert promos[1]["tope_reintegro"] == 30000
    assert promos[1]["fecha_fin"] == "2026-12-31"

    # La tercera no se fetcheó por el tope max_fetches=2
    assert promos[2]["estado_auditoria"] == "Pendiente_verificacion"
