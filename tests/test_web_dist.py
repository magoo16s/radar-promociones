"""Tests de integración para servir el export web de Expo (web_dist/) en FastAPI."""

from pathlib import Path

from fastapi.testclient import TestClient

import api_promos

ROOT_DIR = Path(__file__).resolve().parent.parent
WEB_DIST_DIR = ROOT_DIR / "web_dist"
ORIGIN_PROD = "https://radar-promociones.onrender.com"

client = TestClient(api_promos.app)


def test_raiz_sirve_index_de_web_dist():
    res_get = client.get("/")
    assert res_get.status_code == 200
    assert "text/html" in res_get.headers.get("content-type", "")
    assert "no-cache" in res_get.headers.get("cache-control", "")
    assert "/_expo/static/js/web/" in res_get.text
    assert res_get.text == (WEB_DIST_DIR / "index.html").read_text(encoding="utf-8")

    res_head = client.head("/")
    assert res_head.status_code == 200


def test_favicon_responde_correctamente():
    res_get = client.get("/favicon.ico")
    assert res_get.status_code == 200
    assert res_get.headers.get("content-type", "").startswith("image/")
    assert res_get.content == (WEB_DIST_DIR / "favicon.ico").read_bytes()

    res_head = client.head("/favicon.ico")
    assert res_head.status_code == 200


def test_archivos_estaticos_expo_js_y_fuentes_vector_icons():
    js_files = list((WEB_DIST_DIR / "_expo" / "static" / "js" / "web").glob("*.js"))
    assert js_files, "Debe existir al menos un bundle JS en web_dist/_expo/static/js/web/"
    js_rel = js_files[0].relative_to(WEB_DIST_DIR).as_posix()

    res_js = client.get(f"/{js_rel}")
    assert res_js.status_code == 200
    assert "javascript" in res_js.headers.get("content-type", "").lower()
    assert len(res_js.content) > 1000

    ttf_files = list((WEB_DIST_DIR / "assets").rglob("*.ttf"))
    assert ttf_files, "Deben existir fuentes .ttf de @expo/vector-icons en web_dist/assets/"
    ttf_rel = ttf_files[0].relative_to(WEB_DIST_DIR).as_posix()

    res_ttf = client.get(f"/{ttf_rel}")
    assert res_ttf.status_code == 200
    assert len(res_ttf.content) > 1000


def test_cors_no_bloquea_propio_origen():
    res_simple = client.get("/health", headers={"Origin": ORIGIN_PROD})
    assert res_simple.status_code == 200
    assert res_simple.headers.get("access-control-allow-origin") == ORIGIN_PROD
    assert res_simple.headers.get("access-control-allow-credentials") == "true"

    res_preflight = client.options(
        "/asistente",
        headers={
            "Origin": ORIGIN_PROD,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert res_preflight.status_code == 200
    assert res_preflight.headers.get("access-control-allow-origin") == ORIGIN_PROD
    assert "POST" in res_preflight.headers.get("access-control-allow-methods", "")


def test_rutas_api_privacidad_y_seo_siguen_funcionando(monkeypatch, promos_sinteticas):
    monkeypatch.setattr(api_promos, "get_promos_vigentes", lambda: list(promos_sinteticas))

    res_health = client.get("/health")
    assert res_health.status_code == 200

    res_promos = client.get("/promos")
    assert res_promos.status_code == 200
    data_promos = res_promos.json()
    assert data_promos["total"] == len(promos_sinteticas)
    assert len(data_promos["items"]) == len(promos_sinteticas)

    res_priv = client.get("/privacidad")
    assert res_priv.status_code == 200
    assert "Política de Privacidad" in res_priv.text

    res_robots = client.get("/robots.txt")
    assert res_robots.status_code == 200
    assert "Sitemap:" in res_robots.text

    res_sitemap = client.get("/sitemap.xml")
    assert res_sitemap.status_code == 200
    assert "/privacidad" in res_sitemap.text

    res_nafta = client.get("/descuentos-nafta-hoy")
    assert res_nafta.status_code == 200

    res_super = client.get("/promos-supermercados-hoy")
    assert res_super.status_code == 200

    res_seo_dia = client.get("/promos/supermercados/miercoles")
    assert res_seo_dia.status_code == 200

    res_pwa = client.get("/app")
    assert res_pwa.status_code == 200
