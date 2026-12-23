"""Tests unitarios para la lógica de validación y reporte de scripts/auditoria_diaria.py."""

import json
import re
from unittest.mock import MagicMock

import pytest

from scripts import auditoria_diaria as aud


def _promo(
    pid: int,
    entidad: str = "Banco Galicia",
    tipo_entidad: str = "Banco",
    comercio: str = "Coto",
    porcentaje: float = 25,
    tope_reintegro: int = 15000,
    cuotas_sin_interes: int = 0,
    dias_semana: str = "Viernes",
    vigencia_detalle: str = "25% de descuento los viernes",
    fecha_fin: str = "2027-01-31",
    estado_auditoria: str = "Verificada",
    en_revision: int = 0,
    activa: int = 1,
    clave_externa: str = "",
) -> dict:
    return {
        "id": pid,
        "entidad": entidad,
        "tipo_entidad": tipo_entidad,
        "segmento": "Cartera General",
        "rubro": "Supermercados",
        "comercio": comercio,
        "dias_semana": dias_semana,
        "porcentaje": porcentaje,
        "tope_reintegro": tope_reintegro,
        "frecuencia_tope": "Por mes",
        "cuotas_sin_interes": cuotas_sin_interes,
        "vigencia_detalle": vigencia_detalle,
        "fuente": "API Oficial",
        "fecha_fin": fecha_fin,
        "estado_auditoria": estado_auditoria,
        "en_revision": en_revision,
        "activa": activa,
        "clave_externa": clave_externa,
    }


def _dataset_mp_sano() -> list[dict]:
    """Conjunto realista de Mercado Pago incluyendo comercios con % y cuotas por separado."""
    return [
        _promo(
            1447,
            entidad="Mercado Pago",
            tipo_entidad="Billetera",
            comercio="Mercado Libre",
            porcentaje=0,
            tope_reintegro=0,
            cuotas_sin_interes=0,
            dias_semana="Todos los días",
            vigencia_detalle="$ 10.000 OFF",
            fecha_fin="2026-12-25",
        ),
        _promo(
            1448,
            entidad="Mercado Pago",
            tipo_entidad="Billetera",
            comercio="Burger King",
            porcentaje=40,
            tope_reintegro=0,
            dias_semana="Mar, Jue",
            vigencia_detalle="40% OFF",
            fecha_fin="2027-03-31",
        ),
        _promo(
            1451,
            entidad="Mercado Pago",
            tipo_entidad="Billetera",
            comercio="Mercado Libre",
            porcentaje=40,
            tope_reintegro=0,
            cuotas_sin_interes=18,
            dias_semana="Todos los días",
            vigencia_detalle="Hasta 40% OFF y 18 cuotas sin interés",
            fecha_fin="2026-12-26",
        ),
        _promo(
            1452,
            entidad="Mercado Pago",
            tipo_entidad="Billetera",
            comercio="Farmacity",
            porcentaje=0,
            tope_reintegro=0,
            cuotas_sin_interes=3,
            dias_semana="Todos los días",
            vigencia_detalle="3 cuotas sin interés",
            fecha_fin="2027-01-01",
        ),
        _promo(
            1463,
            entidad="Mercado Pago",
            tipo_entidad="Billetera",
            comercio="Plataforma 10",
            porcentaje=25,
            tope_reintegro=0,
            cuotas_sin_interes=0,
            dias_semana="Todos los días",
            vigencia_detalle="25% OFF",
            fecha_fin="2026-12-31",
        ),
        _promo(
            1464,
            entidad="Mercado Pago",
            tipo_entidad="Billetera",
            comercio="Plataforma 10",
            porcentaje=0,
            tope_reintegro=0,
            cuotas_sin_interes=3,
            dias_semana="Todos los días",
            vigencia_detalle="3 cuotas sin interés",
            fecha_fin="2026-12-26",
        ),
        _promo(
            1483,
            entidad="Mercado Pago",
            tipo_entidad="Billetera",
            comercio="Mercado Pago",
            porcentaje=20,
            tope_reintegro=10000,
            dias_semana="Martes",
            vigencia_detalle="Martes",
            fecha_fin="2026-12-31",
        ),
        _promo(
            1485,
            entidad="Mercado Pago",
            tipo_entidad="Billetera",
            comercio="Supermercados adheridos",
            porcentaje=25,
            tope_reintegro=15000,
            dias_semana="Miércoles",
            vigencia_detalle="Miércoles de cada semana",
            fecha_fin="2026-12-31",
        ),
    ]


class TestSoloLecturaSQLYHttp:
    def test_sql_turso_es_estrictamente_select(self):
        sql = aud.SQL_SELECT_ACTIVAS_TURSO.strip()
        assert sql.upper().startswith("SELECT")
        assert not re.search(
            r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|REPLACE|CREATE|PRAGMA)\b",
            sql,
            flags=re.IGNORECASE,
        )

    def test_consultar_promos_render_soporta_lista_y_dict(self, monkeypatch):
        resp_list = MagicMock()
        resp_list.json.return_value = [{"id": 1}, {"id": 2}]
        resp_list.raise_for_status.return_value = None
        monkeypatch.setattr(aud.requests, "get", lambda *a, **k: resp_list)
        assert len(aud.consultar_promos_render("https://fake.onrender.com")) == 2

        resp_dict = MagicMock()
        resp_dict.json.return_value = {"items": [{"id": 10}]}
        resp_dict.raise_for_status.return_value = None
        monkeypatch.setattr(aud.requests, "get", lambda *a, **k: resp_dict)
        assert aud.consultar_promos_render("https://fake.onrender.com") == [{"id": 10}]


class TestParidadTursoRender:
    def test_paridad_exacta_ok(self):
        turso = [_promo(1), _promo(2)]
        render = [{"id": 1}, {"id": 2}]
        res = aud.verificar_paridad_turso_render(turso, render)
        assert res["ok"] is True
        assert res["total_activas_turso"] == 2
        assert res["total_visibles_turso"] == 2
        assert res["total_render"] == 2
        assert res["diff_activas"] == 0
        assert res["faltan_en_render"] == []
        assert res["sobran_en_render"] == []

    def test_detecta_desfase_duplicados_y_en_revision(self):
        turso = [
            _promo(1),
            _promo(2),
            _promo(3, en_revision=1),
        ]
        # Render omite id=2, trae id=99 sobrante y duplica id=1
        render = [{"id": 1}, {"id": 1}, {"id": 99}]
        res = aud.verificar_paridad_turso_render(turso, render)
        assert res["ok"] is False
        assert res["total_activas_turso"] == 3
        assert res["total_visibles_turso"] == 2
        assert res["en_revision_turso"] == 1
        assert res["duplicados_render"] == 1
        assert res["faltan_en_render"] == [2]
        assert res["sobran_en_render"] == [99]


class TestVencidasActivas:
    def test_detecta_solo_fecha_fin_anterior_a_hoy_con_activa_1(self):
        filas = [
            _promo(10, comercio="Vencida ayer", fecha_fin="2026-12-22", activa=1),
            _promo(11, comercio="Vence hoy", fecha_fin="2026-12-23", activa=1),
            _promo(12, comercio="Vigente futura", fecha_fin="2027-01-15", activa=1),
            _promo(13, comercio="Sin fecha", fecha_fin="", activa=1),
            _promo(14, comercio="Fecha invalida", fecha_fin="2026-02-30", activa=1),
            _promo(15, comercio="Vencida inactiva", fecha_fin="2026-11-01", activa=0),
        ]
        hallazgos = aud.detectar_vencidas_activas(filas, hoy_iso="2026-12-23")
        assert [h["id"] for h in hallazgos] == [10]
        assert hallazgos[0]["fecha_fin"] == "2026-12-22"

    def test_hoy_iso_invalido_lanza_error(self):
        with pytest.raises(ValueError):
            aud.detectar_vencidas_activas([], hoy_iso="23/12/2026")


class TestConteoEntidadYTipo:
    def test_cuenta_por_tipo_y_entidad_infiriendo_tipo_faltante(self):
        filas = [
            _promo(1, entidad="Banco Galicia", tipo_entidad="Banco"),
            _promo(2, entidad="Banco Galicia", tipo_entidad="Banco"),
            _promo(3, entidad="MODO", tipo_entidad=""),
            _promo(4, entidad="Mercado Pago", tipo_entidad="Billetera"),
        ]
        res = aud.contar_por_entidad_y_tipo(filas)
        assert res["total"] == 4
        assert res["por_tipo"]["Banco"] == 2
        assert res["por_tipo"]["Billetera"] == 2
        assert res["entidades_unicas_por_tipo"] == {"Banco": 1, "Billetera": 2}
        assert res["detalle"][0] == {
            "tipo_entidad": "Banco",
            "entidad": "Banco Galicia",
            "total": 2,
        }


class TestMercadoPago:
    def test_mp_sano_no_marca_falsos_duplicados_en_comercio_con_pct_y_cuotas(self):
        filas = _dataset_mp_sano()
        res = aud.verificar_mercado_pago(
            filas,
            min_esperadas=8,
            comercios_esperados=(
                "Supermercados adheridos",
                "Mercado Pago",
                "Mercado Libre",
                "Burger King",
                "Farmacity",
            ),
        )
        assert res["ok"] is True
        assert res["total"] == 8
        assert res["bajo_minimo"] is False
        assert res["faltantes_esperados"] == []
        assert res["duplicados"] == []

    def test_mp_detecta_bajo_minimo_faltantes_y_duplicados_reales(self):
        filas = _dataset_mp_sano()
        # Sacamos Burger King y agregamos duplicados reales (por firma y por clave_externa)
        filas = [f for f in filas if f["comercio"] != "Burger King"]
        filas.append(
            _promo(
                2001,
                entidad="Mercado Pago",
                tipo_entidad="Billetera",
                comercio="Supermercados adheridos",
                porcentaje=25,
                tope_reintegro=15000,
                dias_semana="Miércoles",
                vigencia_detalle="Miércoles en supermercados",
            )
        )
        filas[0]["clave_externa"] = "mp_ml_10000"
        filas.append(
            _promo(
                2002,
                entidad="Mercado Pago",
                tipo_entidad="Billetera",
                comercio="Mercado Libre",
                porcentaje=0,
                tope_reintegro=0,
                cuotas_sin_interes=0,
                dias_semana="Todos los días",
                vigencia_detalle="Otra descripción",
                clave_externa="mp_ml_10000",
            )
        )
        res = aud.verificar_mercado_pago(
            filas,
            min_esperadas=15,
            comercios_esperados=("Supermercados adheridos", "Burger King"),
        )
        assert res["ok"] is False
        assert res["bajo_minimo"] is True
        assert res["faltantes_esperados"] == ["Burger King"]
        assert len(res["duplicados"]) == 2
        criterios = {d["criterio"] for d in res["duplicados"]}
        assert criterios == {"clave_externa", "comercio_beneficio"}


class TestTopesSospechososYDiscrepanciasPct:
    def test_detecta_topes_anomalos_sin_tope_contradictorio_y_desfase_vigencia(self):
        filas = [
            _promo(1291, entidad="Banco Comafi", comercio="El Tunel", porcentaje=25, tope_reintegro=2026, vigencia_detalle="25% de reintegro"),
            _promo(1471, entidad="Ualá", tipo_entidad="Billetera", comercio="Rappi Pro", porcentaje=90, tope_reintegro=3, vigencia_detalle="90% de descuento — Vigente"),
            _promo(
                1400,
                entidad="Banco Ciudad",
                comercio="Navidad en Shoppings",
                porcentaje=30,
                tope_reintegro=10000,
                vigencia_detalle="¡Navidad en shoppings! -30% de descuento. Tope: $30.000 por cliente.",
            ),
            _promo(1500, entidad="Banco Macro", comercio="Yenny", porcentaje=10, tope_reintegro=5000, vigencia_detalle="10% reintegro · Sin tope"),
            _promo(1501, entidad="Personal Pay", tipo_entidad="Billetera", comercio="Recargas Personal", porcentaje=20, tope_reintegro=2000, vigencia_detalle="Compra Online Exclusivo"),
            _promo(1502, entidad="Banco Ciudad", comercio="Combustible", porcentaje=20, tope_reintegro=15000, vigencia_detalle="20% en combustible. Tope: $15.000 por mes."),
        ]
        hallazgos = aud.detectar_topes_sospechosos(filas)
        por_id = {h["id"]: h["motivo"] for h in hallazgos}
        assert set(por_id.keys()) == {1291, 1471, 1400, 1500}
        assert por_id[1291] == "tope_parece_anio:2026"
        assert por_id[1471] == "tope_muy_bajo:3"
        assert por_id[1400] == "tope_difiere_de_vigencia:10000_vs_30000"
        assert por_id[1500] == "tope_positivo_con_texto_sin_tope"

    def test_detecta_discrepancias_porcentaje_e_ignora_2x1_y_cuotas(self):
        filas = [
            _promo(581, entidad="Banco Supervielle", comercio="Supermercados Día", porcentaje=30, vigencia_detalle="20% de ahorro los viernes y sábados en Dia"),
            _promo(332, entidad="Banco Macro", comercio="Farmacias del Puente", porcentaje=25, vigencia_detalle="15% de reintegro"),
            _promo(592, entidad="Banco Supervielle", comercio="Mercado Municipal", porcentaje=20, vigencia_detalle="20% de ahorro los martes en Mercado Municipal"),
            _promo(700, entidad="Banco Ciudad", comercio="Cinemark", porcentaje=50, vigencia_detalle="2x1 en entradas y 10% en combos"),
            _promo(701, entidad="Banco Ciudad", comercio="Tienda Ciudad", porcentaje=0, cuotas_sin_interes=18, vigencia_detalle="Hasta 18 cuotas sin interés (TNA 0%)"),
            _promo(1379, entidad="Banco Patagonia", comercio="Carrefour", porcentaje=20, vigencia_detalle="CLASICA 20 % PLUS 25 % SINGULAR 35 %"),
        ]
        hallazgos = aud.detectar_discrepancias_porcentaje(filas)
        por_id = {h["id"]: h["motivo"] for h in hallazgos}
        assert set(por_id.keys()) == {332, 581}
        assert por_id[581] == "pct_no_coincide_vigencia:30_vs_20"
        assert por_id[332] == "pct_no_coincide_vigencia:25_vs_15"


class TestOrquestadorReporteTelegramYCli:
    def test_reporte_telegram_ok_y_con_alertas_corto_y_legible(self):
        base = _dataset_mp_sano() + [
            _promo(100, entidad="Banco Galicia", comercio="Coto", porcentaje=25, tope_reintegro=15000, vigencia_detalle="25% en Coto"),
        ]
        res_ok = aud.ejecutar_auditoria(
            promos_turso_activas=base,
            promos_render=base,
            hoy_iso="2026-12-23",
            mp_min_promos=8,
        )
        assert res_ok["ok"] is True
        txt_ok = aud.formatear_reporte_telegram(res_ok)
        assert txt_ok.startswith("✅ Auditoría diaria Radar Promos (2026-12-23) · OK")
        assert "Turso vs Render: 9 activas (visibles 9) vs 9 Render (Δ +0)" in txt_ok
        assert "Vencidas con activa=1: 0" in txt_ok
        assert "Mercado Pago: 8 activas" in txt_ok
        assert "Topes sospechosos: 0" in txt_ok
        assert "Discrepancias % vs vigencia: 0" in txt_ok
        assert len(txt_ok) < 2000

        # Escenario con múltiples alertas y truncado de muestras
        turso_alerta = base + [
            _promo(901, entidad="Banco Comafi", comercio="El Tunel", porcentaje=25, tope_reintegro=2027, vigencia_detalle="25% de reintegro", fecha_fin="2026-12-20"),
            _promo(902, entidad="Banco Supervielle", comercio="Supermercados Día", porcentaje=30, tope_reintegro=20000, vigencia_detalle="20% de ahorro los viernes y sábados en Dia", fecha_fin="2026-12-21"),
            _promo(903, entidad="Banco Macro", comercio="Coto", porcentaje=20, tope_reintegro=2026, vigencia_detalle="20% de ahorro", fecha_fin="2026-12-19"),
        ]
        res_alerta = aud.ejecutar_auditoria(
            promos_turso_activas=turso_alerta,
            promos_render=base,  # faltan 901, 902, 903 en Render
            hoy_iso="2026-12-23",
            mp_min_promos=10,
        )
        assert res_alerta["ok"] is False
        txt_alerta = aud.formatear_reporte_telegram(res_alerta, max_muestra=2)
        assert txt_alerta.startswith("⚠️ Auditoría diaria Radar Promos (2026-12-23) · 5 alerta(s)")
        assert "+1 más" in txt_alerta
        assert "tope_parece_anio:2027" in txt_alerta
        assert "pct_no_coincide_vigencia:30_vs_20" in txt_alerta
        assert len(txt_alerta) < 4096

    def test_cli_main_solo_lectura_exit_codes_y_json(self, monkeypatch, capsys):
        base = _dataset_mp_sano()
        monkeypatch.setenv("TURSO_DATABASE_URL", "libsql://fake.turso.io")
        monkeypatch.setenv("TURSO_AUTH_TOKEN", "fake-token")
        monkeypatch.setattr(aud, "consultar_activas_turso", lambda url, tok: base)
        monkeypatch.setattr(aud, "consultar_promos_render", lambda base_url: base)

        rc_ok = aud.main(["--hoy", "2026-12-23", "--mp-min-promos", "8"])
        assert rc_ok == 0
        out_ok = capsys.readouterr().out
        assert "✅ Auditoría diaria Radar Promos (2026-12-23) · OK" in out_ok

        rc_json = aud.main(["--hoy", "2026-12-23", "--mp-min-promos", "20", "--json"])
        assert rc_json == 1
        payload = json.loads(capsys.readouterr().out)
        assert payload["ok"] is False
        assert payload["mercado_pago"]["bajo_minimo"] is True
