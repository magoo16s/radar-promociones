"""Tests unitarios para consultar_promos_para_asistente y detección de filtros."""

from datetime import datetime

from fastapi.testclient import TestClient
import pytest

import api_promos


def _fijar_datetime(monkeypatch, dt_fijo: datetime):
    """Congela api_promos.datetime.now() a una fecha/día determinístico."""

    class _FakeDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return dt_fijo if tz is None else dt_fijo.replace(tzinfo=tz)

    monkeypatch.setattr(api_promos, "datetime", _FakeDateTime)


class TestDeteccionPregunta:
    def test_detectar_dia_explicito_sin_y_con_tilde(self):
        assert api_promos.detectar_dia_en_pregunta(api_promos.normalizar_texto("promos para viernes")) == "Viernes"
        assert api_promos.detectar_dia_en_pregunta(api_promos.normalizar_texto("qué hay el miércoles?")) == "Miércoles"
        assert api_promos.detectar_dia_en_pregunta(api_promos.normalizar_texto("descuentos sabado")) == "Sábado"

    def test_detectar_hoy_y_manana(self, monkeypatch):
        # 2026-12-18 es Viernes (weekday() == 4)
        _fijar_datetime(monkeypatch, datetime(2026, 12, 18, 10, 0, 0))
        assert api_promos.detectar_dia_en_pregunta("que promos hay hoy en supermercados") == "Viernes"
        assert api_promos.detectar_dia_en_pregunta("que conviene manana") == "Sábado"

    def test_detectar_pregunta_toda_la_semana(self):
        assert api_promos.detectar_dia_en_pregunta("que dias conviene comprar en coto") == ""
        assert api_promos.detectar_dia_en_pregunta("cuando conviene cargar nafta") == ""
        assert api_promos.detectar_dia_en_pregunta("promos en supermercados") is None

    @pytest.mark.parametrize(
        "pregunta,esperado",
        [
            ("Quiero gastar $50.000 en Coto", 50000.0),
            ("Voy a gastar 40 mil pesos", 40000.0),
            ("Tengo 25 lucas para el super", 25000.0),
            ("Compra de 110.000 en supermercados", 110000.0),
            ("Gasto 150000 en el super", 150000.0),
            ("Promos del 30% en 2026", None),
            ("Mejores descuentos en Coto", None),
        ],
    )
    def test_detectar_monto_en_pregunta(self, pregunta, esperado):
        assert api_promos.detectar_monto_en_pregunta(pregunta) == esperado


class TestConsultarPromosParaAsistente:
    def test_pregunta_con_hoy_devuelve_solo_promos_de_hoy_o_todos_los_dias(
        self, monkeypatch, promos_sinteticas
    ):
        # Fijamos hoy como Viernes (2026-12-18)
        _fijar_datetime(monkeypatch, datetime(2026, 12, 18, 11, 30, 0))
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: promos_sinteticas)

        items, filtros = api_promos.consultar_promos_para_asistente(
            pregunta="Qué promos de supermercados hay hoy?"
        )

        assert filtros["dia"] == "Viernes"
        assert filtros["dia_hoy"] == "Viernes"
        assert len(items) > 0
        for item in items:
            dias_norm = api_promos.normalizar_texto(item["dias_semana"])
            assert "viernes" in dias_norm or "todos los dias" in dias_norm
            assert item["aplica_dia_referencia"] is True

        # Carrefour (Miércoles), YPF (Lunes, Martes) y Farmacity (Jueves) NO deben aparecer
        ids_devueltos = {it["id"] for it in items}
        assert ids_devueltos == {1, 3, 5}

    def test_pregunta_con_viernes_devuelve_solo_viernes_o_todos_los_dias(
        self, monkeypatch, promos_sinteticas
    ):
        # Aunque hoy sea Lunes (2026-12-14), la pregunta pide explícitamente "viernes"
        _fijar_datetime(monkeypatch, datetime(2026, 12, 14, 9, 0, 0))
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: promos_sinteticas)

        items, filtros = api_promos.consultar_promos_para_asistente(
            pregunta="Qué descuentos tengo el viernes en supermercados?"
        )

        assert filtros["dia"] == "Viernes"
        assert filtros["dia_hoy"] == "Lunes"
        assert len(items) > 0
        for item in items:
            dias_norm = api_promos.normalizar_texto(item["dias_semana"])
            assert "viernes" in dias_norm or "todos los dias" in dias_norm

        assert {it["id"] for it in items} == {1, 3, 5}

    def test_parametro_dia_explicito_filtra_estrictamente(
        self, monkeypatch, promos_sinteticas
    ):
        _fijar_datetime(monkeypatch, datetime(2026, 12, 14, 9, 0, 0))
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: promos_sinteticas)

        items, filtros = api_promos.consultar_promos_para_asistente(
            pregunta="Descuentos en supermercados",
            dia="Miércoles",
        )

        assert filtros["dia"] == "Miércoles"
        # Solo Carrefour (Miércoles) y MODO (Todos los días)
        assert {it["id"] for it in items} == {2, 3}
        assert all(it["aplica_dia_referencia"] for it in items)

    def test_pregunta_sin_dia_explicito_cubre_toda_la_semana(
        self, monkeypatch, promos_sinteticas
    ):
        _fijar_datetime(monkeypatch, datetime(2026, 12, 18, 10, 0, 0))  # Viernes
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: promos_sinteticas)

        items, filtros = api_promos.consultar_promos_para_asistente(
            pregunta="Qué días conviene comprar en supermercados?"
        )

        # Incluye promos de otros días como Miércoles (id=2) además de Viernes y Todos los días
        ids_devueltos = {it["id"] for it in items}
        assert 2 in ids_devueltos
        assert {1, 3, 5}.issubset(ids_devueltos)
        # Carrefour (Miércoles) no aplica el Viernes
        carrefour = next(it for it in items if it["id"] == 2)
        assert carrefour["aplica_dia_referencia"] is False

    def test_respeta_filtro_de_bancos_con_normalizacion(
        self, monkeypatch, promos_sinteticas
    ):
        _fijar_datetime(monkeypatch, datetime(2026, 12, 18, 10, 0, 0))  # Viernes
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: promos_sinteticas)

        items, filtros = api_promos.consultar_promos_para_asistente(
            pregunta="Promos de supermercados el viernes",
            bancos=["banco nacion", "MODO"],
        )

        assert filtros["bancos"] == ["banco nacion", "MODO"]
        entidades = {it["entidad"] for it in items}
        assert entidades == {"Banco Nación", "MODO"}
        assert "Banco Galicia" not in entidades
        assert {it["id"] for it in items} == {3, 5}

    def test_filtro_bancos_sin_coincidencias_devuelve_vacio(
        self, monkeypatch, promos_sinteticas
    ):
        _fijar_datetime(monkeypatch, datetime(2026, 12, 18, 10, 0, 0))
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: promos_sinteticas)

        items, filtros = api_promos.consultar_promos_para_asistente(
            pregunta="Promos hoy en supermercados",
            bancos=["Banco Inexistente"],
        )

        # No hay promos para el banco pedido -> cae a fallback cross-bank (nivel 2)
        assert filtros["total_disponibles"] == 0
        assert filtros["nivel_match"] == 2
        assert 1 <= len(items) <= 3
        assert all(it["entidad"] != "Banco Inexistente" for it in items)
        assert "Banco Inexistente" in (filtros.get("fallback_nota") or "")

    def test_respeta_filtro_de_monto_parametro_y_calcula_ahorro_y_division(
        self, monkeypatch, promos_sinteticas
    ):
        _fijar_datetime(monkeypatch, datetime(2026, 12, 18, 10, 0, 0))  # Viernes
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: promos_sinteticas)

        items, filtros = api_promos.consultar_promos_para_asistente(
            pregunta="Qué conviene hoy en supermercados?",
            bancos=["Banco Galicia", "MODO"],
            monto=80000.0,
        )

        assert filtros["monto"] == 80000.0
        assert {it["id"] for it in items} == {1, 3}

        galicia = next(it for it in items if it["id"] == 1)
        modo = next(it for it in items if it["id"] == 3)
        # Galicia: 30% de 80000 = 24000 -> topeado en 15000
        assert galicia["ahorro_simulado"] == 15000.0
        assert galicia["neto_simulado"] == 65000.0
        # MODO: 20% de 80000 = 16000 -> topeado en 10000
        assert modo["ahorro_simulado"] == 10000.0
        assert modo["neto_simulado"] == 70000.0

        # División óptima: 50000 en Galicia (15000) + 30000 en MODO (6000) = 21000 ahorro total
        div = filtros["division_optima"]
        assert div is not None
        assert div["dia_aplicado"] == "Viernes"
        assert div["conviene_dividir"] is True
        assert div["cantidad_pagos"] == 2
        assert div["ahorro_total_dividido"] == 21000.0
        assert div["ahorro_un_solo_medio"] == 15000.0
        assert div["ahorro_extra"] == 6000.0

    def test_monto_en_pregunta_prioriza_sobre_parametro_monto(
        self, monkeypatch, promos_sinteticas
    ):
        _fijar_datetime(monkeypatch, datetime(2026, 12, 18, 10, 0, 0))  # Viernes
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: promos_sinteticas)

        items, filtros = api_promos.consultar_promos_para_asistente(
            pregunta="Voy a gastar $20.000 hoy en Coto",
            bancos=["Banco Galicia"],
            monto=90000.0,
        )

        assert filtros["monto"] == 20000.0
        assert len(items) == 1
        assert items[0]["id"] == 1
        # 30% de 20000 = 6000 (no alcanza tope de 15000)
        assert items[0]["ahorro_simulado"] == 6000.0
        assert items[0]["neto_simulado"] == 14000.0
        assert filtros["division_optima"]["conviene_dividir"] is False

    def test_sin_monto_no_calcula_ahorro_ni_division(
        self, monkeypatch, promos_sinteticas
    ):
        _fijar_datetime(monkeypatch, datetime(2026, 12, 18, 10, 0, 0))
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: promos_sinteticas)

        items, filtros = api_promos.consultar_promos_para_asistente(
            pregunta="Promos hoy en supermercados",
            bancos=["Banco Galicia", "MODO"],
            monto=None,
        )

        assert filtros["monto"] is None
        assert filtros["division_optima"] is None
        assert len(items) == 2
        for it in items:
            assert it["ahorro_simulado"] == 0.0
            assert it["neto_simulado"] == 0.0


class TestStopwordsYTelemetriaAsistente:
    @staticmethod
    def _catalogo_pruebas():
        return [
            {
                "id": 101,
                "entidad": "Banco Macro",
                "tipo_entidad": "Banco",
                "segmento": "Cartera General",
                "rubro": "Supermercados",
                "comercio": "Menor Coste (Pinamar)",
                "dias_semana": "Todos los días",
                "porcentaje": 20.0,
                "tope_reintegro": 15000.0,
                "frecuencia_tope": "Por mes",
                "medio_pago": "MODO",
                "cuotas_sin_interes": 0,
                "vigencia_detalle": "20% off en Pinamar · Hasta 2027-02-28",
                "fecha_fin": "2027-02-28",
                "zona_geografica": "Pinamar",
                "estado_auditoria": "Verificada",
                "en_revision": 0,
            },
            {
                "id": 102,
                "entidad": "Banco Galicia",
                "tipo_entidad": "Banco",
                "segmento": "Cartera General",
                "rubro": "Gastronomía",
                "comercio": "Costa Esmeralda Club House",
                "dias_semana": "Todos los días",
                "porcentaje": 25.0,
                "tope_reintegro": 20000.0,
                "frecuencia_tope": "Por mes",
                "medio_pago": "Tarjeta de Crédito",
                "cuotas_sin_interes": 0,
                "vigencia_detalle": "25% off en Costa Atlántica · Hasta 2027-02-28",
                "fecha_fin": "2027-02-28",
                "zona_geografica": "Costa Atlántica",
                "estado_auditoria": "Verificada",
                "en_revision": 0,
            },
            {
                "id": 103,
                "entidad": "Banco Santander",
                "tipo_entidad": "Banco",
                "segmento": "Cartera General",
                "rubro": "Supermercados",
                "comercio": "Coto",
                "dias_semana": "Todos los días",
                "porcentaje": 25.0,
                "tope_reintegro": 20000.0,
                "frecuencia_tope": "Por semana",
                "medio_pago": "Tarjeta de Débito",
                "cuotas_sin_interes": 0,
                "vigencia_detalle": "25% off en Coto · Hasta 2027-02-28",
                "fecha_fin": "2027-02-28",
                "zona_geografica": "Todo el país",
                "estado_auditoria": "Verificada",
                "en_revision": 0,
            },
            {
                "id": 104,
                "entidad": "Banco Nación",
                "tipo_entidad": "Banco",
                "segmento": "Cartera General",
                "rubro": "Farmacias y Perfumerías",
                "comercio": "Farmacias Especial",
                "dias_semana": "Todos los días",
                "porcentaje": 30.0,
                "tope_reintegro": 10000.0,
                "frecuencia_tope": "Por mes",
                "medio_pago": "MODO",
                "cuotas_sin_interes": 0,
                "vigencia_detalle": "30% off · Hasta 2027-02-28",
                "fecha_fin": "2027-02-28",
                "zona_geografica": "Todo el país",
                "estado_auditoria": "Verificada",
                "en_revision": 0,
            },
            {
                "id": 105,
                "entidad": "Banco Ciudad",
                "tipo_entidad": "Banco",
                "segmento": "Cartera General",
                "rubro": "Electro y Tecnología",
                "comercio": "Compra Gamer",
                "dias_semana": "Todos los días",
                "porcentaje": 20.0,
                "tope_reintegro": 15000.0,
                "frecuencia_tope": "Por mes",
                "medio_pago": "Tarjeta de Crédito",
                "cuotas_sin_interes": 6,
                "vigencia_detalle": "20% off · Hasta 2027-02-28",
                "fecha_fin": "2027-02-28",
                "zona_geografica": "CABA y GBA",
                "estado_auditoria": "Verificada",
                "en_revision": 0,
            },
            {
                "id": 106,
                "entidad": "Banco Galicia",
                "tipo_entidad": "Banco",
                "segmento": "Cartera General",
                "rubro": "Farmacias y Perfumerías",
                "comercio": "Farma Plus Online",
                "dias_semana": "Todos los días",
                "porcentaje": 25.0,
                "tope_reintegro": 12000.0,
                "frecuencia_tope": "Por mes",
                "medio_pago": "MODO",
                "cuotas_sin_interes": 0,
                "vigencia_detalle": "25% off en farmacias · Hasta 2027-02-28",
                "fecha_fin": "2027-02-28",
                "zona_geografica": "Todo el país",
                "estado_auditoria": "Verificada",
                "en_revision": 0,
            },
        ]

    def test_costa_atlantica_con_vigentes_resuelve_nivel1_y_no_loguea_fallida(self, monkeypatch):
        _fijar_datetime(monkeypatch, datetime(2026, 12, 30, 12, 0, 0))
        catalogo = self._catalogo_pruebas()
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: catalogo)
        monkeypatch.setattr(api_promos, "_cargar_promos_payway_fallback", lambda monto_efectivo=None: [])
        monkeypatch.setattr(api_promos, "_registrar_metrica_asistente", lambda **kwargs: None)
        monkeypatch.setattr(
            api_promos,
            "llamar_proveedor_ia_con_timeout",
            lambda *a, **kw: ("En Costa Atlántica tenés promos en Pinamar y Costa Esmeralda.", "mock"),
        )
        llamadas_fallidas = []
        monkeypatch.setattr(
            api_promos,
            "_registrar_busqueda_fallida_no_bloqueante",
            lambda **kwargs: llamadas_fallidas.append(kwargs),
        )
        api_promos._asistente_cache.clear()

        pregunta = "¿Qué promociones hay vigentes en Costa Atlántica?"
        items, filtros = api_promos.consultar_promos_para_asistente(pregunta=pregunta)

        assert filtros["tokens_comercio_q"] == []
        assert filtros["zona"] == "Costa Atlántica"
        assert filtros["nivel_match"] == 1
        assert filtros["matches_exactos"] == 2
        assert {it["id"] for it in items} == {101, 102}

        client = TestClient(api_promos.app)
        resp = client.post("/asistente", json={"pregunta": pregunta})
        assert resp.status_code == 200
        body = resp.json()
        assert body["nivel_match"] == 1
        assert len(body["promos"]) == 2
        assert llamadas_fallidas == []

    def test_consulta_larga_coto_filtra_stopwords_y_evita_falsos_positivos_fuzzy(self, monkeypatch):
        _fijar_datetime(monkeypatch, datetime(2026, 12, 30, 12, 0, 0))
        catalogo = self._catalogo_pruebas()
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: catalogo)
        monkeypatch.setattr(api_promos, "_cargar_promos_payway_fallback", lambda monto_efectivo=None: [])

        pregunta = "me podrías decir una compra de 75.000 pesos en el coto comprando lo esencial?"
        items, filtros = api_promos.consultar_promos_para_asistente(pregunta=pregunta)

        assert filtros["tokens_comercio_q"] == ["coto"]
        assert filtros["monto"] == 75000.0
        assert filtros["nivel_match"] == 1
        assert filtros["matches_exactos"] == 1
        comercios = {it["comercio"] for it in items}
        assert "Coto" in comercios
        assert "Farmacias Especial" not in comercios
        assert "Compra Gamer" not in comercios

    def test_cache_hit_en_asistente_no_duplica_busqueda_fallida(self, monkeypatch):
        _fijar_datetime(monkeypatch, datetime(2026, 12, 30, 12, 0, 0))
        catalogo = self._catalogo_pruebas()
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: catalogo)
        monkeypatch.setattr(api_promos, "_cargar_promos_payway_fallback", lambda monto_efectivo=None: [])
        monkeypatch.setattr(api_promos, "_registrar_metrica_asistente", lambda **kwargs: None)
        monkeypatch.setattr(
            api_promos,
            "llamar_proveedor_ia_con_timeout",
            lambda *a, **kw: ("No encontramos esa tienda, pero te muestro alternativas.", "mock"),
        )
        llamadas_fallidas = []
        monkeypatch.setattr(
            api_promos,
            "_registrar_busqueda_fallida_no_bloqueante",
            lambda **kwargs: llamadas_fallidas.append(kwargs),
        )
        api_promos._asistente_cache.clear()

        client = TestClient(api_promos.app)
        payload = {"pregunta": "Tienda Fantasma XYZ"}

        r1 = client.post("/asistente", json=payload)
        assert r1.status_code == 200
        assert r1.json()["cached"] is False
        assert r1.json()["nivel_match"] == 3
        assert len(llamadas_fallidas) == 1

        r2 = client.post("/asistente", json=payload)
        assert r2.status_code == 200
        assert r2.json()["cached"] is True
        assert r2.json()["nivel_match"] == 3
        assert len(llamadas_fallidas) == 1

    @pytest.mark.parametrize(
        "pregunta,bancos",
        [
            ("promos en farmacia", ["Banco Galicia"]),
            ("promos en farmasia", ["Galica"]),
        ],
    )
    def test_regresion_farmacia_y_farmasia_galica_resuelven_nivel1(self, monkeypatch, pregunta, bancos):
        _fijar_datetime(monkeypatch, datetime(2026, 12, 30, 12, 0, 0))
        catalogo = self._catalogo_pruebas()
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: catalogo)
        monkeypatch.setattr(api_promos, "_cargar_promos_payway_fallback", lambda monto_efectivo=None: [])

        items, filtros = api_promos.consultar_promos_para_asistente(pregunta=pregunta, bancos=bancos)

        assert filtros["tokens_comercio_q"] == []
        assert filtros["nivel_match"] == 1
        assert filtros["matches_exactos"] == 1
        assert [it["id"] for it in items] == [106]
