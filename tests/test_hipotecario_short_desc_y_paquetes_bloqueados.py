"""Tests para detección de Búho One vía short_description en PlayDigital y paquetes bloqueados públicamente."""

from __future__ import annotations

import actualizar_promos_turso as apt
import cobertura_niveles as cob
from scripts import auditoria_diaria as aud


class TestPlayDigitalShortDescriptionSegmento:
    def test_detecta_buho_one_desde_short_description_y_evita_falsos_positivos(self):
        texto_hipo = "\n".join(
            [
                (
                    "- YPF: 15% de reintegro | Tope $8000 | Martes | hasta 2027-02-28 | "
                    "rubro:Combustibles | slug:15-ypf-hipotecario-may26 | "
                    "short_desc:2605-hipotecario-ypf-buho-one-presencial-15off | Banco Banco Hipotecario"
                ),
                (
                    "- Friar: 25% de reintegro | Tope $10000 | Martes | hasta 2027-01-31 | "
                    "rubro:Supermercados | slug:25-hipotecario-friar-dic26 | "
                    "short_desc:2612-hipotecario-cg-friar-presencial-25off | Banco Banco Hipotecario"
                ),
                (
                    "- Tienda Demo: 20% de reintegro | Tope $5000 | Lunes | hasta 2027-01-31 | "
                    "rubro:Otros | slug:20-demo-dic26 | "
                    "short_desc:2612-hipotecario-buhos-demo-20off | Banco Banco Hipotecario"
                ),
            ]
        )
        promos = apt._parsear_playdigital_directo(
            entidad="Banco Hipotecario",
            tipo_entidad="Banco",
            url_fuente="https://www.hipotecario.com.ar/personas/beneficios-personas/",
            texto_web=texto_hipo,
            hoy_iso="2026-12-30",
        )
        por_comercio = {p["comercio"]: p["segmento"] for p in promos}
        assert por_comercio["YPF"] == "Búho One"
        assert por_comercio["Friar"] == "Cartera General"
        # Fronteras seguras: "buhos" no debe matchear "buho"
        assert por_comercio["Tienda Demo"] == "Cartera General"

    def test_short_description_no_pisa_segmento_especifico_ya_resuelto_en_macro(self):
        texto_macro = (
            "- Rugby 4HE: 20% de reintegro | Tope $25000 | Platinum | Jueves | hasta 2027-04-30 | "
            "rubro:Gastronomía | slug:20off-rugby4he-macroplatinum-abr26 | "
            "short_desc:2604-MacroPreferencial-Rugby4HE-Presencial-NFC-20off | Banco Macro"
        )
        promos = apt._parsear_playdigital_directo(
            entidad="Banco Macro",
            tipo_entidad="Banco",
            url_fuente="https://www.macro.com.ar/beneficios",
            texto_web=texto_macro,
            hoy_iso="2026-12-30",
        )
        assert len(promos) == 1
        assert promos[0]["segmento"] == "Platinum"

    def test_matching_por_clave_externa_reutiliza_fila_1199_sin_duplicar(self):
        existentes = [
            {
                "id": 1199,
                "entidad": "Banco Hipotecario",
                "comercio": "YPF",
                "segmento": "Cartera General",
                "porcentaje": 15,
                "cuotas_sin_interes": 0,
                "clave_externa": "playdigital:banco hipotecario:15-ypf-hipotecario-may26",
                "activa": 1,
                "en_revision": 0,
                "estado_auditoria": "Verificada",
            }
        ]
        match = apt._buscar_promo_existente(
            existentes,
            entidad="Banco Hipotecario",
            comercio="YPF",
            clave_externa="playdigital:banco hipotecario:15-ypf-hipotecario-may26",
            segmento="Búho One",
            es_solo_cuotas=False,
        )
        assert match is not None
        assert match["id"] == 1199


class TestAuditoriaPaquetesBloqueadosYSnapshot:
    def _promo_base(
        self,
        pid: int,
        entidad: str,
        segmento: str,
        comercio: str = "Comercio Test",
        tipo_entidad: str = "Banco",
        porcentaje: int = 20,
        tope: int = 10000,
        dias: str = "Lunes",
    ) -> dict:
        return {
            "id": pid,
            "entidad": entidad,
            "tipo_entidad": tipo_entidad,
            "segmento": segmento,
            "rubro": "Supermercados",
            "comercio": comercio,
            "canal_valido": "Presencial",
            "dias_semana": dias,
            "porcentaje": porcentaje,
            "tope_reintegro": tope,
            "frecuencia_tope": "Por mes",
            "cuotas_sin_interes": 0,
            "vigencia_detalle": f"{porcentaje}% de reintegro",
            "fuente": "API",
            "fecha_fin": "2027-03-31",
            "estado_auditoria": "Verificada",
            "en_revision": 0,
            "activa": 1,
            "clave_externa": f"test:{pid}",
        }

    def test_paquetes_bloqueados_personal_pay_informan_sin_alertar_ni_exit_1(self):
        filas = [
            self._promo_base(1, "Personal Pay", "Cartera General", "Super Uno", "Billetera"),
            self._promo_base(2, "Personal Pay", "Nivel 1", "Super Dos", "Billetera"),
            self._promo_base(3, "Banco Hipotecario", "Cartera General", "ChangoMás"),
            self._promo_base(4, "Banco Hipotecario", "Búho One", "YPF"),
            self._promo_base(5, "Mercado Pago", "Billetera Virtual", "Coto", "Billetera"),
            self._promo_base(6, "Mercado Pago", "Billetera Virtual", "Carrefour", "Billetera"),
            self._promo_base(7, "Mercado Pago", "Billetera Virtual", "Mercado Libre", "Billetera"),
            self._promo_base(8, "Mercado Pago", "Billetera Virtual", "Burger King", "Billetera"),
            self._promo_base(9, "Mercado Pago", "Billetera Virtual", "Farmacity", "Billetera"),
        ]
        cfg = {
            "segmentos_esperados": {
                "Personal Pay": ["Cartera General", "Nivel 1", "Nivel 2", "Nivel 3", "Nivel 4"],
                "Banco Hipotecario": ["Cartera General", "Búho One"],
                "Mercado Pago": ["Billetera Virtual"],
            },
            "paquetes_bloqueados_publicamente": {
                "Personal Pay": {
                    "segmentos": ["Nivel 2", "Nivel 3", "Nivel 4"],
                    "motivo": "solo in-app logueado, ausente en __NEXT_DATA__ público",
                }
            },
            "anclas_criticas": [],
        }
        diag = aud.ejecutar_auditoria(
            promos_turso_activas=filas,
            promos_render=filas,
            hoy_iso="2026-12-30",
            mp_min_promos=5,
            cobertura_config=cfg,
        )
        assert diag["ok"] is True
        assert diag["alertas"] == []
        cob_paq = diag["cobertura_niveles"]["cobertura_paquetes"]
        assert cob_paq["paquetes_en_cero"] == []
        assert len(cob_paq["paquetes_bloqueados_en_cero"]) == 1
        assert cob_paq["paquetes_bloqueados_en_cero"][0]["segmentos_bloqueados"] == [
            "Nivel 2",
            "Nivel 3",
            "Nivel 4",
        ]
        txt = aud.formatear_reporte_telegram(diag)
        assert "✅ Auditoría diaria Radar Promos (2026-12-30) · OK" in txt
        assert "ℹ️ Brechas conocidas (bloqueadas públicamente, sin alerta): Personal Pay: Nivel 2, Nivel 3, Nivel 4" in txt

    def test_paquete_no_bloqueado_en_cero_y_entidad_en_cero_siguen_alertando(self):
        # Falta Búho One (NO bloqueado) en Banco Hipotecario, y Brubank en 0
        filas = [
            self._promo_base(1, "Personal Pay", "Cartera General", "Super Uno", "Billetera"),
            self._promo_base(2, "Personal Pay", "Nivel 1", "Super Dos", "Billetera"),
            self._promo_base(3, "Banco Hipotecario", "Cartera General", "ChangoMás"),
            self._promo_base(5, "Mercado Pago", "Billetera Virtual", "Coto", "Billetera"),
            self._promo_base(6, "Mercado Pago", "Billetera Virtual", "Carrefour", "Billetera"),
            self._promo_base(7, "Mercado Pago", "Billetera Virtual", "Mercado Libre", "Billetera"),
            self._promo_base(8, "Mercado Pago", "Billetera Virtual", "Burger King", "Billetera"),
            self._promo_base(9, "Mercado Pago", "Billetera Virtual", "Farmacity", "Billetera"),
        ]
        cfg = {
            "segmentos_esperados": {
                "Personal Pay": ["Cartera General", "Nivel 1", "Nivel 2", "Nivel 3", "Nivel 4"],
                "Banco Hipotecario": ["Cartera General", "Búho One"],
                "Brubank": ["Cartera General"],
                "Mercado Pago": ["Billetera Virtual"],
            },
            "paquetes_bloqueados_publicamente": {
                "Personal Pay": {
                    "segmentos": ["Nivel 2", "Nivel 3", "Nivel 4"],
                    "motivo": "solo in-app logueado",
                }
            },
            "anclas_criticas": [],
        }
        diag = aud.ejecutar_auditoria(
            promos_turso_activas=filas,
            promos_render=filas,
            hoy_iso="2026-12-30",
            mp_min_promos=5,
            cobertura_config=cfg,
        )
        assert diag["ok"] is False
        assert any(a.startswith("entidades_en_cero=") for a in diag["alertas"])
        # Paquetes en 0 pasan a warnings semanales (no bloquean el exit diario por sí solos)
        assert any("Paquetes en 0" in w and "Banco Hipotecario: Búho One" in w for w in diag["warnings_semanales"])
        paq_cero = diag["cobertura_niveles"]["cobertura_paquetes"]["paquetes_en_cero"]
        assert paq_cero == [
            {
                "entidad": "Banco Hipotecario",
                "total_entidad": 1,
                "segmentos_faltantes": ["Búho One"],
            }
        ]

    def test_snapshot_sintetico_de_test_no_dispara_falsos_saltos_nuevos_en_base_real(self):
        # Base con >= 50 promos y un hueco interno conocido en Banco Macro (Nivel 1 y Nivel 3, falta 2)
        filas = [
            self._promo_base(1, "Banco Macro", "Selecta · Nivel 1", "Comercio Hueco", dias="Miércoles"),
            self._promo_base(2, "Banco Macro", "Selecta · Nivel 3", "Comercio Hueco", dias="Miércoles"),
        ] + [
            self._promo_base(100 + i, "Banco Macro", "Cartera General", f"Local {i}")
            for i in range(55)
        ]
        cfg = {"segmentos_esperados": {"Banco Macro": ["Cartera General"]}, "anclas_criticas": []}

        # 1) Snapshot sintético contaminado (solo 2 promos totales) -> baseline inicial, sin alerta falsa
        snap_sintetico = {
            "fecha": "2026-12-30",
            "por_entidad": {"Banco Supervielle": 1, "Cuenta DNI": 1},
            "saltos_nivel_claves": [],
        }
        diag_sint = cob.verificar_cobertura_y_niveles(
            filas, config=cfg, snapshot_anterior=snap_sintetico, evaluar_cobertura_global=True
        )
        assert diag_sint["saltos_baseline_inicial"] is True
        assert diag_sint["saltos_nivel_nuevos"] == []
        assert diag_sint["saltos_conocidos"] == 1

        # 2) Snapshot real (>= 50 promos) con 0 saltos previos -> SÍ alerta el salto genuino nuevo
        snap_real = {
            "fecha": "2026-12-29",
            "por_entidad": {"Banco Macro": 57},
            "saltos_nivel_claves": [],
        }
        diag_real = cob.verificar_cobertura_y_niveles(
            filas, config=cfg, snapshot_anterior=snap_real, evaluar_cobertura_global=True
        )
        assert diag_real["saltos_baseline_inicial"] is False
        assert len(diag_real["saltos_nivel_nuevos"]) == 1
        assert diag_real["ok"] is False
