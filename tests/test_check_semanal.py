"""Tests unitarios 100% offline para scripts/check_semanal.py."""

from __future__ import annotations

import urllib.error
from pathlib import Path

from scripts import check_semanal as cs


def _promos_sanas(n_promos: int = 1200, n_entidades: int = 18) -> dict:
    entidades = [f"Entidad {i}" for i in range(1, n_entidades + 1)]
    items = [
        {"id": idx, "entidad": entidades[idx % n_entidades]}
        for idx in range(n_promos)
    ]
    return {"total": n_promos, "items": items}


def _mock_get_factory(respuestas: dict):
    def _fake_get(url: str, *, timeout: float):
        for clave, valor in respuestas.items():
            if clave in url:
                if isinstance(valor, Exception):
                    raise valor
                return valor
        raise AssertionError(f"URL no mockeada: {url}")

    return _fake_get


class TestCheckSemanal:
    def test_escenario_sano_completo_exit_0(self, monkeypatch, tmp_path: Path):
        (tmp_path / "santander_sync_2026-12-30.log").write_text(
            "inicio\n[OK] Santander sincronizado: 538 promos\n",
            encoding="utf-8",
        )
        (tmp_path / "mp_sync_2026-12-30.log").write_text(
            "inicio\n[OK] MP sync finalizado\n",
            encoding="utf-8",
        )

        monkeypatch.setattr(
            cs,
            "_http_get_json",
            _mock_get_factory(
                {
                    "/health": (200, 120.0, {"status": "ok"}),
                    "/promos": (200, 450.0, _promos_sanas(3500, 20)),
                    "/combos": (200, 180.0, {"total": 140, "combos": []}),
                    "/json/list": (
                        200,
                        15.0,
                        [
                            {
                                "type": "page",
                                "url": "https://www.mercadopago.com.ar/beneficios",
                                "title": "Beneficios - Mercado Pago",
                            },
                            {
                                "type": "page",
                                "url": "devtools://devtools/bundled/inspector.html",
                                "title": "DevTools",
                            },
                        ],
                    ),
                }
            ),
        )

        rc, lineas, problemas = cs.ejecutar_chequeo(
            logs_dir=tmp_path,
            fallback_mp_log=tmp_path / "no_existe.log",
        )
        salida = "\n".join(lineas)
        assert rc == 0
        assert problemas == []
        assert "[OK] Todo sano, cerrá la terminal." in salida
        assert "santander_sync_2026-12-30.log" in salida
        assert "mp_sync_2026-12-30.log" in salida
        assert "mp_tabs=1" in salida

    def test_cdp_caido_devuelve_exit_1_y_revisar(self, monkeypatch, tmp_path: Path):
        monkeypatch.setattr(
            cs,
            "_http_get_json",
            _mock_get_factory(
                {
                    "/health": (200, 100.0, {"status": "ok"}),
                    "/promos": (200, 300.0, _promos_sanas(2000, 18)),
                    "/combos": (200, 90.0, {"total": 50}),
                    "/json/list": urllib.error.URLError("Connection refused"),
                }
            ),
        )

        rc, lineas, problemas = cs.ejecutar_chequeo(
            logs_dir=tmp_path,
            fallback_mp_log=tmp_path / "no_existe.log",
        )
        salida = "\n".join(lineas)
        assert rc == 1
        assert len(problemas) == 1
        assert "Brave CDP inaccesible" in problemas[0]
        assert "[REVISAR]" in salida

    def test_cdp_pestana_mp_redirigida_a_login_devuelve_exit_1(self, monkeypatch, tmp_path: Path):
        monkeypatch.setattr(
            cs,
            "_http_get_json",
            _mock_get_factory(
                {
                    "/health": (200, 100.0, {"status": "ok"}),
                    "/promos": (200, 300.0, _promos_sanas(2000, 18)),
                    "/combos": (200, 90.0, {"total": 50}),
                    "/json/list": (
                        200,
                        12.0,
                        [
                            {
                                "type": "page",
                                "url": "https://www.mercadopago.com.ar/login?from=beneficios",
                                "title": "Iniciar sesión - Mercado Pago",
                            }
                        ],
                    ),
                }
            ),
        )

        rc, lineas, problemas = cs.ejecutar_chequeo(
            logs_dir=tmp_path,
            fallback_mp_log=tmp_path / "no_existe.log",
        )
        salida = "\n".join(lineas)
        assert rc == 1
        assert any("login" in p.lower() for p in problemas)
        assert "[REVISAR]" in salida

    def test_no_cdp_con_render_sano_devuelve_exit_0(self, monkeypatch, tmp_path: Path):
        fallback_mp = tmp_path / "run_mp_sync.log"
        fallback_mp.write_text("[OK] fallback log\n", encoding="utf-8")

        def _fake_get(url: str, *, timeout: float):
            assert "/json/list" not in url, "No debe consultar CDP con --no-cdp"
            if "/health" in url:
                return (200, 90.0, {"status": "ok"})
            if "/promos" in url:
                return (200, 250.0, _promos_sanas(1800, 17))
            if "/combos" in url:
                return (200, 80.0, {"total": 35})
            raise AssertionError(f"URL inesperada: {url}")

        monkeypatch.setattr(cs, "_http_get_json", _fake_get)

        rc, lineas, problemas = cs.ejecutar_chequeo(
            no_cdp=True,
            logs_dir=tmp_path / "vacio",
            fallback_mp_log=fallback_mp,
        )
        salida = "\n".join(lineas)
        assert rc == 0
        assert problemas == []
        assert "--no-cdp" in salida
        assert "run_mp_sync.log" in salida
        assert "[OK] Todo sano, cerrá la terminal." in salida

    def test_render_promos_caida_critica_o_error_http_devuelve_exit_1(self, monkeypatch, tmp_path: Path):
        # Caso A: caída crítica (< 1000 promos / < 15 entidades)
        monkeypatch.setattr(
            cs,
            "_http_get_json",
            _mock_get_factory(
                {
                    "/health": (200, 100.0, {"status": "ok"}),
                    "/promos": (200, 200.0, _promos_sanas(120, 4)),
                    "/combos": (200, 90.0, {"total": 10}),
                }
            ),
        )
        rc_a, _, probs_a = cs.ejecutar_chequeo(
            no_cdp=True,
            logs_dir=tmp_path,
            fallback_mp_log=tmp_path / "no_existe.log",
        )
        assert rc_a == 1
        assert any("/promos" in p for p in probs_a)

        # Caso B: error HTTP 502 en /promos
        monkeypatch.setattr(
            cs,
            "_http_get_json",
            _mock_get_factory(
                {
                    "/health": (200, 100.0, {"status": "ok"}),
                    "/promos": urllib.error.HTTPError(
                        "https://radar-promociones.onrender.com/promos",
                        502,
                        "Bad Gateway",
                        {},
                        None,
                    ),
                    "/combos": (200, 90.0, {"total": 10}),
                }
            ),
        )
        rc_b, lineas_b, probs_b = cs.ejecutar_chequeo(
            no_cdp=True,
            logs_dir=tmp_path,
            fallback_mp_log=tmp_path / "no_existe.log",
        )
        assert rc_b == 1
        assert any("/promos falló" in p for p in probs_b)
        assert "[REVISAR]" in "\n".join(lineas_b)
