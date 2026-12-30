"""Tests unitarios para filtro de día, parámetro q en /promos y detección de entidades en /asistente."""

from datetime import datetime

import pytest

import api_promos


def _promo(
    pid: int,
    entidad: str,
    comercio: str,
    rubro: str,
    dias_semana: str = "Todos los días",
    porcentaje: float = 20.0,
    tope: int = 10000,
    zona: str = "Todo el país",
    medio_pago: str = "Tarjeta",
    estado_auditoria: str = "Verificada",
):
    return {
        "id": pid,
        "entidad": entidad,
        "tipo_entidad": "Banco" if entidad.startswith("Banco") else "Billetera",
        "segmento": "Cartera General",
        "rubro": rubro,
        "comercio": comercio,
        "dias_semana": dias_semana,
        "porcentaje": porcentaje,
        "tope_reintegro": tope,
        "frecuencia_tope": "Por mes",
        "medio_pago": medio_pago,
        "cuotas_sin_interes": 0,
        "vigencia_detalle": "Vigente",
        "fuente": "Test",
        "activa": 1,
        "ultima_actualizacion": "2026-12-30",
        "programa_loyalty": "Descuento Directo",
        "zona_geografica": zona,
        "estado_acumulable": "Acumulable",
        "detalle_acumulable": "",
        "alerta_vencimiento": "",
        "canal_valido": "Presencial",
        "rail_pago": medio_pago,
        "exclusiones_criticas": "",
        "demora_acreditacion": "",
        "url_fuente": "",
        "fecha_fin": "2027-03-31",
        "estado_auditoria": estado_auditoria,
        "reportes": 0,
        "en_revision": 0,
        "ultima_verificacion": "30/12/2026 09:00",
        "url_fuente_es_generica": 0,
        "url_comercio_oficial": "",
    }


@pytest.fixture
def promos_busqueda():
    return [
        _promo(1, "Banco Macro", "YPF", "Combustibles", dias_semana="Miércoles", porcentaje=30, tope=15000),
        _promo(2, "MODO", "YPF", "Combustibles", dias_semana="Todos los días", porcentaje=20, tope=10000),
        _promo(3, "Banco Supervielle", "Shell", "Combustibles", dias_semana="Consultar", porcentaje=25, tope=12000),
        _promo(4, "Banco Galicia", "Carrefour", "Supermercados", dias_semana="Jueves", porcentaje=25, tope=20000),
        _promo(5, "Banco Ciudad", "Coto", "Supermercados", dias_semana="Lunes a Viernes", porcentaje=25, tope=30000, zona="CABA y GBA"),
        _promo(6, "Banco Nación", "Farmacity", "Farmacias y Perfumerías", dias_semana="Todos los días", porcentaje=20, tope=10000),
        _promo(7, "Banco Supervielle", "Pedidos Ya Market", "Supermercados", dias_semana="Viernes", porcentaje=30, tope=30000),
        _promo(8, "Mercado Pago", "Restaurantes", "Gastronomía", dias_semana="Todos los días", porcentaje=35, tope=8000, medio_pago="Dinero en cuenta / QR"),
        _promo(9, "MODO", "Mercado Municipal", "Ferias y Mercados", dias_semana="Todos los días", porcentaje=25, tope=10000),
        _promo(10, "Cuenta DNI", "Carnicerías adheridas", "Carnicerías y Granjas", dias_semana="Sábado", porcentaje=35, tope=6000),
        _promo(11, "Ualá", "Cabify", "Transporte", dias_semana="Todos los días", porcentaje=30, tope=5000),
        _promo(12, "Naranja X", "Vea", "Supermercados", dias_semana="Martes", porcentaje=20, tope=12000),
    ]


class TestCoincideDiaPromo:
    @pytest.mark.parametrize(
        "dias_semana,dia_buscado,esperado",
        [
            ("Miércoles", "Miércoles", 2),
            ("Miércoles", "Miercoles", 2),
            ("Sábado, Domingo", "sabado", 2),
            ("Todos los días", "Miércoles", 1),
            ("Consultar", "Miércoles", 1),
            ("Lunes a Viernes", "Miércoles", 2),
            ("Lunes a Viernes", "Domingo", 0),
            ("Fines de semana", "Domingo", 2),
            ("Fines de semana", "Martes", 0),
            ("Jueves", "Miércoles", 0),
            ("Jueves", "Todos los días", 2),
        ],
    )
    def test_coincide_dia_promo_casos(self, dias_semana, dia_buscado, esperado):
        assert api_promos._coincide_dia_promo(dias_semana, dia_buscado) == esperado


class TestListarPromocionesDiaYBusqueda:
    def _llamar(self, **kwargs):
        defaults = dict(
            entidades=None,
            rubro=None,
            dia=None,
            zona=None,
            q=None,
            solo_verificadas=False,
            excluir_pendientes=False,
            monto_simulador=0.0,
        )
        defaults.update(kwargs)
        return api_promos.listar_promociones(**defaults)

    def test_dia_incluye_todos_los_dias_consultar_y_tolera_sin_tilde(self, monkeypatch, promos_busqueda):
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: promos_busqueda)

        res_tilde = self._llamar(dia="Miércoles")
        res_sin_tilde = self._llamar(dia="Miercoles")
        ids_tilde = {it["id"] for it in res_tilde["items"]}
        ids_sin_tilde = {it["id"] for it in res_sin_tilde["items"]}

        assert ids_tilde == ids_sin_tilde
        # Incluye Miércoles exacto (1), Todos los días (2, 6, 8, 9, 11), Consultar (3) y Lunes a Viernes (5)
        assert {1, 2, 3, 5, 6, 8, 9, 11}.issubset(ids_tilde)
        # Excluye Jueves (4), Viernes (7), Sábado (10) y Martes (12)
        assert {4, 7, 10, 12}.isdisjoint(ids_tilde)

    @pytest.mark.parametrize(
        "query,expected_ids",
        [
            ("coto", {5}),
            ("carrefur", {4}),
            ("ypf", {1, 2}),
            ("shell", {3}),
            ("farmacity", {6}),
            ("farmasia", {6}),
            ("pedidosya", {7}),
            ("macro", {1}),
            ("galicia", {4}),
            ("mercado pago", {8}),
            ("cuenta dni", {10}),
            ("uala", {11}),
            ("naranja x", {12}),
            ("nafta", {1, 2, 3}),
            ("combustible", {1, 2, 3}),
            ("super", {4, 5, 7, 12}),
        ],
    )
    def test_q_comercios_typos_entidades_y_rubros(self, monkeypatch, promos_busqueda, query, expected_ids):
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: promos_busqueda)
        res = self._llamar(q=query)
        ids = {it["id"] for it in res["items"]}
        assert ids == expected_ids

    def test_filtros_combinados_rubro_dia_zona_y_q(self, monkeypatch, promos_busqueda):
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: promos_busqueda)

        res = self._llamar(rubro="Supermercados", dia="Miercoles", zona="CABA y GBA", q="coto")
        assert [it["id"] for it in res["items"]] == [5]

        res_comb = self._llamar(rubro="combustible", dia="Miércoles", zona="Todo el país", q="ypf")
        assert {it["id"] for it in res_comb["items"]} == {1, 2}


class TestAsistenteEntidadesCompuestas:
    def test_mercado_pago_no_se_confunde_con_ferias_y_mercados(self, monkeypatch, promos_busqueda):
        class _FakeDT(datetime):
            @classmethod
            def now(cls, tz=None):
                dt = datetime(2026, 12, 30, 10, 0, 0)
                return dt if tz is None else dt.replace(tzinfo=tz)

        monkeypatch.setattr(api_promos, "datetime", _FakeDT)
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: promos_busqueda)

        items, filtros = api_promos.consultar_promos_para_asistente(pregunta="mercado pago")
        assert filtros["nivel_match"] == 1
        assert [it["id"] for it in items] == [8]
        assert all(it["entidad"] == "Mercado Pago" for it in items)

    def test_cuenta_dni_no_devuelve_mercado_pago_como_nivel1(self, monkeypatch, promos_busqueda):
        class _FakeDT(datetime):
            @classmethod
            def now(cls, tz=None):
                dt = datetime(2026, 12, 30, 10, 0, 0)
                return dt if tz is None else dt.replace(tzinfo=tz)

        monkeypatch.setattr(api_promos, "datetime", _FakeDT)
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: promos_busqueda)

        items, filtros = api_promos.consultar_promos_para_asistente(pregunta="cuenta dni")
        assert filtros["nivel_match"] == 1
        assert [it["id"] for it in items] == [10]

        # Si Cuenta DNI no tiene promos verificadas, NO debe devolver Mercado Pago como nivel 1
        sin_cdni = [p for p in promos_busqueda if p["entidad"] != "Cuenta DNI"]
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: sin_cdni)
        items_fb, filtros_fb = api_promos.consultar_promos_para_asistente(pregunta="cuenta dni")
        assert filtros_fb["nivel_match"] != 1
        assert len(items_fb) <= 3
