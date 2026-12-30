"""Tests unitarios, de caché, GZip y rendimiento para el endpoint GET /combos."""

from __future__ import annotations

import time
from typing import Any

from fastapi.testclient import TestClient

import api_promos


def _promo(
    pid: int,
    *,
    entidad: str,
    rubro: str,
    comercio: str,
    porcentaje: int = 20,
    tope: float = 15000,
    dias_semana: str = "Todos los días",
    estado_auditoria: str = "Verificada",
    en_revision: int = 0,
    estado_acumulable: str = "Acumulable",
    rail_pago: str = "QR MODO",
    medio_pago: str = "Tarjeta",
) -> dict[str, Any]:
    return {
        "id": pid,
        "entidad": entidad,
        "rubro": rubro,
        "comercio": comercio,
        "porcentaje": porcentaje,
        "tope_reintegro": tope,
        "dias_semana": dias_semana,
        "estado_auditoria": estado_auditoria,
        "en_revision": en_revision,
        "estado_acumulable": estado_acumulable,
        "rail_pago": rail_pago,
        "medio_pago": medio_pago,
    }


class TestCombosEndpoint:
    def test_contrato_filtros_rubro_canonico_y_mejor_nivel_multinivel(self, monkeypatch):
        rows = [
            # Banco Macro con 3 niveles en Changomás: debe conservar el mejor (30%)
            _promo(1, entidad="Banco Macro", rubro="Supermercados", comercio="Changomás", porcentaje=10, tope=10000, dias_semana="Miércoles"),
            _promo(2, entidad="Banco Macro", rubro="Supermercados", comercio="Changomás", porcentaje=30, tope=40000, dias_semana="Miércoles"),
            _promo(3, entidad="Banco Macro", rubro="Supermercados", comercio="Changomás", porcentaje=20, tope=20000, dias_semana="Miércoles"),
            # Billetera en el mismo comercio
            _promo(4, entidad="MODO", rubro="Supermercados", comercio="Changomás", porcentaje=25, tope=15000, dias_semana="Miércoles", rail_pago="QR MODO desde app bancaria"),
            # Rubros equivalentes canónicos: Combustible vs Combustibles
            _promo(5, entidad="Banco Galicia", rubro="Combustible", comercio="YPF", porcentaje=15, dias_semana="Lunes"),
            _promo(6, entidad="Mercado Pago", rubro="Combustibles", comercio="YPF", porcentaje=20, dias_semana="Lunes", rail_pago="Mercado Pago"),
            # Filas que DEBEN excluirse: en_revision=1, No acumulable, Vencida, porcentaje=0
            _promo(7, entidad="Banco Macro", rubro="Supermercados", comercio="Changomás", porcentaje=80, en_revision=1, dias_semana="Miércoles"),
            _promo(8, entidad="Banco Nación", rubro="Supermercados", comercio="Changomás", porcentaje=50, estado_acumulable="No acumulable con otras promociones", dias_semana="Miércoles"),
            _promo(9, entidad="Banco Ciudad", rubro="Supermercados", comercio="Changomás", porcentaje=50, estado_auditoria="Pendiente", dias_semana="Miércoles"),
            _promo(10, entidad="BBVA", rubro="Supermercados", comercio="Changomás", porcentaje=0, dias_semana="Miércoles"),
            # Banco + Banco NO forma combo
            _promo(11, entidad="ICBC", rubro="Farmacias y Perfumerías", comercio="Farmacity", porcentaje=30, dias_semana="Viernes"),
            _promo(12, entidad="Banco Santander", rubro="Farmacias y Perfumerías", comercio="Farmacity", porcentaje=25, dias_semana="Viernes"),
        ]
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: rows)

        client = TestClient(api_promos.app)
        resp = client.get("/combos")
        assert resp.status_code == 200
        data = resp.json()

        assert data["total"] == 2
        assert len(data["items"]) == 2

        # Ordenado por porcentaje_combinado DESC: Changomás (30+25=55) antes que YPF (15+20=35)
        primero = data["items"][0]
        assert primero["comercio"] == "Changomás"
        assert primero["rubro"] == "Supermercados"
        assert {primero["entidad_1"], primero["entidad_2"]} == {"Banco Macro", "MODO"}
        assert primero["porcentaje_combinado"] == 55
        assert set(primero.keys()) == {
            "comercio",
            "rubro",
            "entidad_1",
            "porcentaje_1",
            "entidad_2",
            "porcentaje_2",
            "porcentaje_combinado",
            "paso_1",
            "paso_2",
        }

        segundo = data["items"][1]
        assert segundo["comercio"] == "Ypf"
        assert segundo["rubro"] == "Combustibles"
        assert segundo["porcentaje_combinado"] == 35

        # Filtro por día: Miércoles solo devuelve Changomás
        resp_mier = client.get("/combos", params={"dia": "Miércoles"})
        assert resp_mier.status_code == 200
        assert resp_mier.json()["total"] == 1
        assert resp_mier.json()["items"][0]["comercio"] == "Changomás"

        # Verificar que dia sin tilde no colisiona en caché con Miércoles
        resp_sin_tilde = client.get("/combos", params={"dia": "miercoles"})
        assert resp_sin_tilde.status_code == 200
        assert resp_sin_tilde.json()["total"] == 0
        resp_mier_2 = client.get("/combos", params={"dia": "Miércoles"})
        assert resp_mier_2.json()["total"] == 1

    def test_rendimiento_y_deduplicacion_lote_grande_macro_multinivel(self, monkeypatch):
        """
        Simula un catálogo grande (~3.500 promos con ~1.600 filas multi-nivel de Banco Macro
        y ~300 de billeteras) y verifica deduplicación exacta, GZip y latencia < 0.5s en frío.
        """
        rows: list[dict[str, Any]] = []
        pid = 1

        # 1.600 promos de Banco Macro (200 comercios x 8 niveles/segmentos cada uno)
        niveles_pct = [10, 15, 20, 20, 25, 25, 30, 30]
        for idx_com in range(200):
            rubro = "Supermercados" if idx_com < 40 else ("Gastronomía" if idx_com < 140 else "Combustibles")
            comercio = f"Cadena Macro {idx_com}"
            for lvl, pct in enumerate(niveles_pct):
                rows.append(
                    _promo(
                        pid,
                        entidad="Banco Macro",
                        rubro=rubro,
                        comercio=comercio,
                        porcentaje=pct,
                        tope=(lvl + 1) * 10000,
                        dias_semana="Miércoles, Viernes",
                    )
                )
                pid += 1

        # Otros 1.600 registros de distintos bancos (los primeros 100 cubren 20 comercios x 5 bancos)
        bancos = ["Banco Galicia", "BBVA", "ICBC", "Banco Comafi", "Banco Patagonia"]
        for i in range(1600):
            banco = bancos[(i // 20) % len(bancos)] if i < 100 else bancos[i % len(bancos)]
            comercio = f"Cadena Macro {i % 20}" if i < 100 else f"Local Banco {i}"
            rubro = "Supermercados" if i < 100 else "Indumentaria y Shoppings"
            rows.append(
                _promo(
                    pid,
                    entidad=banco,
                    rubro=rubro,
                    comercio=comercio,
                    porcentaje=15 + (i % 3) * 5,
                    dias_semana="Miércoles, Viernes",
                )
            )
            pid += 1

        # 300 promos de billeteras (20 coinciden con Cadena Macro 0..19 en Supermercados)
        billeteras = ["MODO", "Mercado Pago", "Personal Pay", "Naranja X"]
        for i in range(300):
            bill = billeteras[i % len(billeteras)]
            if i < 20:
                comercio = f"Cadena Macro {i}"
                rubro = "Supermercados"
                pct = 25
            else:
                comercio = f"Local Billetera {i}"
                rubro = "Gastronomía"
                pct = 20
            rows.append(
                _promo(
                    pid,
                    entidad=bill,
                    rubro=rubro,
                    comercio=comercio,
                    porcentaje=pct,
                    dias_semana="Miércoles",
                )
            )
            pid += 1

        assert len(rows) == 3500
        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: rows)

        t0 = time.perf_counter()
        res_cold = api_promos.listar_combos(dia=None)
        dt_cold = time.perf_counter() - t0

        t1 = time.perf_counter()
        res_warm = api_promos.listar_combos(dia=None)
        dt_warm = time.perf_counter() - t1

        # En los 20 comercios compartidos: cada comercio tiene 1 billetera x (Macro + 5 bancos) = 6 combos => 120 combos exactos
        # (sin explotar por los 8 niveles de Macro ni por filas repetidas de otros bancos)
        assert res_cold["total"] == 120
        assert len(res_cold["items"]) == 10
        assert res_warm == res_cold
        # Macro debe aportar su mejor nivel (30%), dando 30 + 25 = 55% en el top
        assert res_cold["items"][0]["porcentaje_combinado"] == 55
        assert dt_cold < 0.5, f"/combos en frío demasiado lento: {dt_cold:.3f}s"
        assert dt_warm < 0.05, f"/combos en caliente demasiado lento: {dt_warm:.3f}s"

        # Verificar GZipMiddleware en respuesta HTTP real
        client = TestClient(api_promos.app)
        r_plain = client.get("/combos", headers={"Accept-Encoding": "identity"})
        r_gzip = client.get("/combos", headers={"Accept-Encoding": "gzip"})
        assert r_plain.status_code == 200
        assert r_gzip.status_code == 200
        assert len(r_plain.content) >= 1000
        assert r_gzip.headers.get("content-encoding") == "gzip"
        assert int(r_gzip.headers.get("content-length") or 0) < len(r_plain.content)

    def test_cache_y_invalidacion_con_cache_clear(self, monkeypatch):
        estado = {"rows": [
            _promo(1, entidad="Banco Macro", rubro="Supermercados", comercio="Coto", porcentaje=20),
            _promo(2, entidad="MODO", rubro="Supermercados", comercio="Coto", porcentaje=15),
        ]}
        llamadas_calculo = {"n": 0}
        orig_calcular = api_promos._calcular_combos

        def spy_calcular(rows, dia=None):
            llamadas_calculo["n"] += 1
            return orig_calcular(rows, dia=dia)

        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: estado["rows"])
        monkeypatch.setattr(api_promos, "_calcular_combos", spy_calcular)

        client = TestClient(api_promos.app)
        r1 = client.get("/combos")
        r2 = client.get("/combos")
        assert r1.status_code == 200 and r2.status_code == 200
        assert r1.json()["total"] == 1
        assert llamadas_calculo["n"] == 1  # Segundo request servido desde caché

        # POST /cache/clear debe invalidar el caché de /combos
        rc = client.post("/cache/clear")
        assert rc.status_code == 200
        assert rc.json()["cache_cleared"] is True
        assert rc.json()["combos_cache_cleared"] is True

        r3 = client.get("/combos")
        assert r3.status_code == 200
        assert llamadas_calculo["n"] == 2

    def test_cache_invalida_al_incrementar_version_aunque_reutilice_misma_lista(self, monkeypatch):
        """Valida que /combos usa contador entero monotónico y no depende de id(rows)."""
        lista_reutilizada = [
            _promo(1, entidad="Banco Macro", rubro="Supermercados", comercio="Coto", porcentaje=20),
            _promo(2, entidad="MODO", rubro="Supermercados", comercio="Coto", porcentaje=15),
        ]
        id_original = id(lista_reutilizada)
        llamadas_calculo = {"n": 0}
        orig_calcular = api_promos._calcular_combos

        def spy_calcular(rows, dia=None):
            llamadas_calculo["n"] += 1
            return orig_calcular(rows, dia=dia)

        monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: lista_reutilizada)
        monkeypatch.setattr(api_promos, "_calcular_combos", spy_calcular)

        r1 = api_promos.listar_combos(dia=None)
        assert r1["total"] == 1
        assert llamadas_calculo["n"] == 1

        # Mutamos in-place la MISMA lista (id idéntico) e incrementamos solo la versión de caché
        lista_reutilizada.append(
            _promo(3, entidad="Banco Galicia", rubro="Supermercados", comercio="Coto", porcentaje=25)
        )
        assert id(lista_reutilizada) == id_original

        # Sin incrementar versión -> hit de caché
        r2 = api_promos.listar_combos(dia=None)
        assert r2["total"] == 1
        assert llamadas_calculo["n"] == 1

        # Incrementando versión (simulando recarga/invalidación de /promos sin vaciar _combos_cache)
        with api_promos._cache_lock:
            api_promos._promos_cache_version += 1

        r3 = api_promos.listar_combos(dia=None)
        assert r3["total"] == 2
        assert llamadas_calculo["n"] == 2

        # Y clear_promos_cache también incrementa la versión monotónicamente
        v_antes = api_promos._obtener_promos_cache_version()
        api_promos.clear_promos_cache()
        assert api_promos._obtener_promos_cache_version() == v_antes + 1
