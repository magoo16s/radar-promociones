"""Tests unitarios para calcular_ahorro y calcular_division_optima."""

import pytest

import api_promos


def _promo(
    pid,
    entidad,
    porcentaje,
    tope,
    comercio="Coto",
    rubro="Supermercados",
    dias="Viernes",
    medio_pago="QR MODO",
    segmento="Cartera General",
):
    return {
        "id": pid,
        "entidad": entidad,
        "segmento": segmento,
        "comercio": comercio,
        "rubro": rubro,
        "dias_semana": dias,
        "porcentaje": porcentaje,
        "tope_reintegro": tope,
        "medio_pago": medio_pago,
        "rail_pago": medio_pago,
    }


class TestCalcularAhorro:
    def test_con_tope_superando_gasto_optimo(self):
        # 30% con tope $15.000 -> gasto óptimo = $50.000. Con $80.000 se topea en $15.000.
        ahorro, neto = api_promos.calcular_ahorro(porcentaje=30, tope=15000, monto=80000)
        assert ahorro == 15000.0
        assert neto == 65000.0

    def test_con_tope_monto_menor_al_gasto_optimo(self):
        # 30% con tope $15.000 -> gasto óptimo = $50.000. Con $20.000 ahorra $6.000 (sin llegar al tope).
        ahorro, neto = api_promos.calcular_ahorro(porcentaje=30, tope=15000, monto=20000)
        assert ahorro == 6000.0
        assert neto == 14000.0

    def test_con_tope_monto_exacto_al_gasto_optimo(self):
        ahorro, neto = api_promos.calcular_ahorro(porcentaje=25, tope=10000, monto=40000)
        assert ahorro == 10000.0
        assert neto == 30000.0

    def test_sin_tope(self):
        # tope == 0 significa sin tope fijo
        ahorro, neto = api_promos.calcular_ahorro(porcentaje=25, tope=0, monto=200000)
        assert ahorro == 50000.0
        assert neto == 150000.0

    @pytest.mark.parametrize(
        "porcentaje,tope,monto,esperado",
        [
            (0, 10000, 50000, (0.0, 50000.0)),
            (25, 10000, 0, (0.0, 0.0)),
            (25, 10000, -1000, (0.0, -1000.0)),
            (100, 0, 12345.67, (12345.67, 0.0)),
            (15, 5000, 3333.33, (500.0, 2833.33)),
        ],
    )
    def test_casos_borde(self, porcentaje, tope, monto, esperado):
        assert api_promos.calcular_ahorro(porcentaje, tope, monto) == esperado


class TestCalcularDivisionOptima:
    def test_entradas_vacias_o_invalidas(self):
        res_sin_promos = api_promos.calcular_division_optima(50000, [])
        assert res_sin_promos["conviene_dividir"] is False
        assert res_sin_promos["cantidad_pagos"] == 0
        assert res_sin_promos["pagos"] == []
        assert res_sin_promos["ahorro_total_dividido"] == 0.0

        res_monto_cero = api_promos.calcular_division_optima(
            0, [_promo(1, "Banco Galicia", 30, 15000)]
        )
        assert res_monto_cero["cantidad_pagos"] == 0
        assert res_monto_cero["conviene_dividir"] is False

        res_pct_cero = api_promos.calcular_division_optima(
            50000, [_promo(1, "Banco Galicia", 0, 15000)]
        )
        assert res_pct_cero["cantidad_pagos"] == 0

    def test_con_tope_divide_optimamente_en_varios_medios(self):
        promos = [
            _promo(1, "Banco Galicia", 30, 15000, comercio="Coto"),       # gasto óptimo 50.000
            _promo(2, "Banco Macro", 25, 10000, comercio="Coto"),         # gasto óptimo 40.000
            _promo(3, "MODO", 20, 5000, comercio="Supermercados Adheridos"),  # gasto óptimo 25.000
        ]

        res = api_promos.calcular_division_optima(100000, promos)

        assert res["conviene_dividir"] is True
        assert res["cantidad_pagos"] == 3
        assert res["ahorro_un_solo_medio"] == 15000.0
        assert res["neto_un_solo_medio"] == 85000.0
        assert res["ahorro_total_dividido"] == 27000.0
        assert res["neto_total_dividido"] == 73000.0
        assert res["ahorro_extra"] == 12000.0
        assert res["saldo_sin_descuento"] == 0.0

        p1, p2, p3 = res["pagos"]
        assert (p1["entidad"], p1["monto_a_pagar"], p1["reintegro"], p1["alcanza_tope"]) == (
            "Banco Galicia", 50000.0, 15000.0, True
        )
        assert (p2["entidad"], p2["monto_a_pagar"], p2["reintegro"], p2["alcanza_tope"]) == (
            "Banco Macro", 40000.0, 10000.0, True
        )
        assert (p3["entidad"], p3["monto_a_pagar"], p3["reintegro"], p3["alcanza_tope"]) == (
            "MODO", 10000.0, 2000.0, False
        )
        assert p3["excedente_sin_reintegro"] == 0.0
        assert "Dividiendo el pago en 3 medios compatibles" in res["resumen_texto"]

    def test_con_tope_monto_excede_todos_los_topes_registra_excedente(self):
        promos = [
            _promo(1, "Banco Galicia", 30, 15000, comercio="Coto"),  # gasto óptimo 50.000
            _promo(2, "Banco Macro", 20, 10000, comercio="Coto"),    # gasto óptimo 50.000
        ]

        res = api_promos.calcular_division_optima(130000, promos)

        assert res["conviene_dividir"] is True
        assert res["cantidad_pagos"] == 2
        assert res["ahorro_total_dividido"] == 25000.0
        assert res["neto_total_dividido"] == 105000.0
        assert res["saldo_sin_descuento"] == 30000.0

        p1, p2 = res["pagos"]
        assert p1["monto_a_pagar"] == 50000.0
        assert p1["excedente_sin_reintegro"] == 0.0
        assert p2["monto_a_pagar"] == 80000.0
        assert p2["reintegro"] == 10000.0
        assert p2["alcanza_tope"] is True
        assert p2["excedente_sin_reintegro"] == 30000.0

    def test_sin_tope_en_mejor_promo_no_divide(self):
        promos = [
            _promo(1, "Banco Galicia", 30, 0, comercio="Coto"),      # sin tope
            _promo(2, "Banco Macro", 25, 10000, comercio="Coto"),
        ]

        res = api_promos.calcular_division_optima(150000, promos)

        assert res["conviene_dividir"] is False
        assert res["cantidad_pagos"] == 1
        assert res["ahorro_total_dividido"] == 45000.0
        assert res["ahorro_un_solo_medio"] == 45000.0
        assert res["neto_total_dividido"] == 105000.0
        assert res["ahorro_extra"] == 0.0
        assert res["saldo_sin_descuento"] == 0.0

        p1 = res["pagos"][0]
        assert p1["entidad"] == "Banco Galicia"
        assert p1["gasto_optimo"] is None
        assert p1["alcanza_tope"] is False
        assert p1["excedente_sin_reintegro"] == 0.0
        assert "Sin tope fijo" in res["resumen_texto"]

    def test_promo_con_tope_mas_promo_sin_tope_divide_y_cubre_todo(self):
        promos = [
            _promo(1, "Banco Galicia", 30, 12000, comercio="Coto"),  # gasto óptimo 40.000
            _promo(2, "MODO", 20, 0, comercio="Supermercados Adheridos"),  # sin tope
        ]

        res = api_promos.calcular_division_optima(100000, promos)

        # Dividiendo: 40.000 en Galicia (12.000) + 60.000 en MODO (12.000) = 24.000
        # Un solo medio: MODO 20% sin tope sobre 100.000 = 20.000
        assert res["conviene_dividir"] is True
        assert res["cantidad_pagos"] == 2
        assert res["ahorro_total_dividido"] == 24000.0
        assert res["ahorro_un_solo_medio"] == 20000.0
        assert res["ahorro_extra"] == 4000.0
        assert res["saldo_sin_descuento"] == 0.0

        p1, p2 = res["pagos"]
        assert p1["monto_a_pagar"] == 40000.0
        assert p1["alcanza_tope"] is True
        assert p2["monto_a_pagar"] == 60000.0
        assert p2["gasto_optimo"] is None
        assert p2["alcanza_tope"] is False
        assert p2["excedente_sin_reintegro"] == 0.0

    def test_monto_menor_al_gasto_optimo_no_divide(self):
        promos = [
            _promo(1, "Banco Galicia", 30, 15000, comercio="Coto"),  # gasto óptimo 50.000
            _promo(2, "Banco Macro", 25, 10000, comercio="Coto"),    # gasto óptimo 40.000
        ]

        res = api_promos.calcular_division_optima(30000, promos)

        assert res["conviene_dividir"] is False
        assert res["cantidad_pagos"] == 1
        assert res["ahorro_total_dividido"] == 9000.0
        assert res["ahorro_un_solo_medio"] == 9000.0
        assert res["neto_total_dividido"] == 21000.0
        assert res["ahorro_extra"] == 0.0
        assert res["saldo_sin_descuento"] == 0.0

        p1 = res["pagos"][0]
        assert p1["entidad"] == "Banco Galicia"
        assert p1["gasto_optimo"] == 50000.0
        assert p1["monto_a_pagar"] == 30000.0
        assert p1["reintegro"] == 9000.0
        assert p1["alcanza_tope"] is False
        assert p1["excedente_sin_reintegro"] == 0.0
        assert "No conviene dividir el pago" in res["resumen_texto"]
        assert "no supera el gasto óptimo" in res["resumen_texto"]

    def test_no_combina_misma_entidad_ni_comercios_incompatibles(self):
        promos = [
            _promo(1, "Banco Galicia", 30, 15000, comercio="Coto"),
            _promo(2, "Banco Galicia", 25, 10000, comercio="Coto"),      # misma entidad
            _promo(3, "Banco Macro", 25, 10000, comercio="Carrefour"),   # comercio incompatible
        ]

        res = api_promos.calcular_division_optima(100000, promos)

        assert res["conviene_dividir"] is False
        assert res["cantidad_pagos"] == 1
        assert res["pagos"][0]["entidad"] == "Banco Galicia"
        assert res["pagos"][0]["reintegro"] == 15000.0
        assert res["pagos"][0]["excedente_sin_reintegro"] == 50000.0

    def test_respeta_limite_max_pagos(self):
        promos = [
            _promo(1, "Banco Galicia", 35, 7000, comercio="Coto"),   # gasto óptimo 20.000
            _promo(2, "Banco Macro", 30, 6000, comercio="Coto"),     # gasto óptimo 20.000
            _promo(3, "Banco Nación", 25, 5000, comercio="Coto"),    # gasto óptimo 20.000
            _promo(4, "MODO", 20, 4000, comercio="Coto"),            # gasto óptimo 20.000
        ]

        res = api_promos.calcular_division_optima(80000, promos, max_pagos=2)

        assert res["conviene_dividir"] is True
        assert res["cantidad_pagos"] == 2
        assert [p["entidad"] for p in res["pagos"]] == ["Banco Galicia", "Banco Macro"]
        assert res["ahorro_total_dividido"] == 13000.0
        assert res["saldo_sin_descuento"] == 40000.0
