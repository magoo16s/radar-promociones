"""Configuración y fixtures compartidas para la suite de tests unitarios."""

import sys
from pathlib import Path

import pytest
import requests

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import api_promos  # noqa: E402


@pytest.fixture(autouse=True)
def aislar_entorno_y_bloquear_red(monkeypatch):
    """
    Asegura que ningún test haga llamadas reales a Turso, Gemini, Claude,
    Telegram ni portales externos, y limpia cachés en memoria entre tests.
    """
    for env_var in (
        "TURSO_DATABASE_URL",
        "TURSO_AUTH_TOKEN",
        "GEMINI_API_KEY",
        "ANTHROPIC_API_KEY",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
    ):
        monkeypatch.delenv(env_var, raising=False)

    def _bloquear_http(*args, **kwargs):
        raise AssertionError(
            f"Llamada HTTP real bloqueada en test unitario: args={args}, kwargs={kwargs}"
        )

    monkeypatch.setattr(requests.Session, "request", _bloquear_http)

    api_promos.clear_promos_cache()
    api_promos.clear_asistente_cache()
    yield
    api_promos.clear_promos_cache()
    api_promos.clear_asistente_cache()


@pytest.fixture
def promos_sinteticas():
    """Dataset sintético variado de promociones para tests del asistente y simulador."""
    return [
        {
            "id": 1,
            "entidad": "Banco Galicia",
            "tipo_entidad": "Banco",
            "segmento": "Cartera General",
            "rubro": "Supermercados",
            "comercio": "Coto",
            "dias_semana": "Viernes",
            "porcentaje": 30,
            "tope_reintegro": 15000,
            "frecuencia_tope": "Por mes",
            "medio_pago": "QR MODO",
            "rail_pago": "QR MODO",
            "cuotas_sin_interes": 0,
            "vigencia_detalle": "Viernes en Coto",
            "programa_loyalty": "Descuento Directo",
            "estado_auditoria": "Verificada",
            "activa": 1,
        },
        {
            "id": 2,
            "entidad": "Banco Macro",
            "tipo_entidad": "Banco",
            "segmento": "Cartera General",
            "rubro": "Supermercados",
            "comercio": "Carrefour",
            "dias_semana": "Miércoles",
            "porcentaje": 35,
            "tope_reintegro": 20000,
            "frecuencia_tope": "Por mes",
            "medio_pago": "QR MODO",
            "rail_pago": "QR MODO",
            "cuotas_sin_interes": 0,
            "vigencia_detalle": "Miércoles en Carrefour",
            "programa_loyalty": "Descuento Directo",
            "estado_auditoria": "Verificada",
            "activa": 1,
        },
        {
            "id": 3,
            "entidad": "MODO",
            "tipo_entidad": "Billetera",
            "segmento": "Billetera Virtual",
            "rubro": "Supermercados",
            "comercio": "Supermercados Adheridos",
            "dias_semana": "Todos los días",
            "porcentaje": 20,
            "tope_reintegro": 10000,
            "frecuencia_tope": "Por semana",
            "medio_pago": "QR MODO",
            "rail_pago": "QR MODO",
            "cuotas_sin_interes": 0,
            "vigencia_detalle": "Todos los días",
            "programa_loyalty": "Descuento Directo",
            "estado_auditoria": "Verificada",
            "activa": 1,
        },
        {
            "id": 4,
            "entidad": "Banco Nación",
            "tipo_entidad": "Banco",
            "segmento": "Cartera General",
            "rubro": "Combustibles",
            "comercio": "YPF",
            "dias_semana": "Lunes, Martes",
            "porcentaje": 25,
            "tope_reintegro": 12000,
            "frecuencia_tope": "Por mes",
            "medio_pago": "MODO BNA+",
            "rail_pago": "MODO BNA+",
            "cuotas_sin_interes": 0,
            "vigencia_detalle": "Lunes y Martes en YPF",
            "programa_loyalty": "Descuento Directo",
            "estado_auditoria": "Verificada",
            "activa": 1,
        },
        {
            "id": 5,
            "entidad": "Banco Nación",
            "tipo_entidad": "Banco",
            "segmento": "Cartera General",
            "rubro": "Supermercados",
            "comercio": "ChangoMás",
            "dias_semana": "Viernes, Sábado",
            "porcentaje": 25,
            "tope_reintegro": 12500,
            "frecuencia_tope": "Por mes",
            "medio_pago": "MODO BNA+",
            "rail_pago": "MODO BNA+",
            "cuotas_sin_interes": 0,
            "vigencia_detalle": "Viernes y Sábado en ChangoMás",
            "programa_loyalty": "Descuento Directo",
            "estado_auditoria": "Verificada",
            "activa": 1,
        },
        {
            "id": 6,
            "entidad": "Banco Santander",
            "tipo_entidad": "Banco",
            "segmento": "Cartera General",
            "rubro": "Farmacias y Perfumerías",
            "comercio": "Farmacity",
            "dias_semana": "Jueves",
            "porcentaje": 25,
            "tope_reintegro": 8000,
            "frecuencia_tope": "Por mes",
            "medio_pago": "Tarjeta",
            "rail_pago": "Tarjeta",
            "cuotas_sin_interes": 3,
            "vigencia_detalle": "Jueves en Farmacity",
            "programa_loyalty": "Descuento Directo",
            "estado_auditoria": "Verificada",
            "activa": 1,
        },
    ]
