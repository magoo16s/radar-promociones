import html
import json
import os
import re
import unicodedata
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple


DEFAULT_PUBLIC_BASE_URL = "https://radar-promociones.onrender.com"
DEFAULT_SUPPORT_EMAIL = "soporte@radardepromociones.com.ar"
PRIVACIDAD_FECHA_ACTUALIZACION = "19 de diciembre de 2026"

DIAS_SEMANA_ES = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
DIAS_SLUGS: List[Tuple[str, str]] = [
    ("lunes", "Lunes"),
    ("martes", "Martes"),
    ("miercoles", "Miércoles"),
    ("jueves", "Jueves"),
    ("viernes", "Viernes"),
    ("sabado", "Sábado"),
    ("domingo", "Domingo"),
]
DIA_SLUG_A_NOMBRE: Dict[str, str] = {slug: nombre for slug, nombre in DIAS_SLUGS}
DIA_NOMBRE_A_SLUG: Dict[str, str] = {nombre: slug for slug, nombre in DIAS_SLUGS}

# Rubros canónicos: (slug_principal, nombre_exacto_en_db, titulo_seo, aliases)
RUBROS_SEO_CONFIG: List[Tuple[str, str, str, Tuple[str, ...]]] = [
    (
        "supermercados",
        "Supermercados",
        "Supermercados",
        ("supermercados", "supermercado", "super", "hipermercados"),
    ),
    (
        "combustibles",
        "Combustibles",
        "Combustibles y Nafta",
        ("combustibles", "combustible", "nafta", "naftas", "estaciones-de-servicio"),
    ),
    (
        "gastronomia",
        "Gastronomía",
        "Gastronomía y Restaurantes",
        ("gastronomia", "restaurantes", "bares", "cafeterias", "delivery"),
    ),
    (
        "farmacias",
        "Farmacias y Perfumerías",
        "Farmacias y Perfumerías",
        ("farmacias", "farmacia", "farmacias-y-perfumerias", "perfumerias", "perfumeria"),
    ),
    (
        "indumentaria",
        "Indumentaria y Shoppings",
        "Indumentaria y Shoppings",
        ("indumentaria", "indumentaria-y-shoppings", "ropa", "shoppings", "shopping"),
    ),
    (
        "electro",
        "Electro y Tecnología",
        "Electro y Tecnología",
        ("electro", "electro-y-tecnologia", "tecnologia", "electrodomesticos"),
    ),
    (
        "deportes",
        "Deportes y Calzado",
        "Deportes y Calzado",
        ("deportes", "deporte", "deportes-y-calzado", "calzado"),
    ),
    (
        "hogar",
        "Hogar y Construcción",
        "Hogar y Construcción",
        ("hogar", "hogar-y-construccion", "construccion", "ferreterias"),
    ),
    (
        "cines-y-ocio",
        "Cines, Librerías y Ocio",
        "Cines, Librerías y Ocio",
        ("cines-y-ocio", "cines-librerias-y-ocio", "cines", "cine", "librerias", "ocio"),
    ),
    (
        "comercios-de-barrio",
        "Comercios de Barrio",
        "Comercios de Barrio",
        ("comercios-de-barrio", "barrio", "almacenes", "verdulerias"),
    ),
    (
        "carnicerias",
        "Carnicerías y Granjas",
        "Carnicerías y Granjas",
        ("carnicerias", "carniceria", "carnicerias-y-granjas", "granjas"),
    ),
    (
        "ferias-y-mercados",
        "Ferias y Mercados",
        "Ferias y Mercados",
        ("ferias-y-mercados", "ferias", "mercados"),
    ),
    (
        "turismo",
        "Turismo",
        "Turismo y Viajes",
        ("turismo", "viajes", "viaje", "vuelos", "hoteles", "pasajes"),
    ),
    (
        "mascotas",
        "Mascotas",
        "Mascotas y Veterinarias",
        ("mascotas", "mascota", "veterinarias", "veterinaria", "petshop", "pet-shop"),
    ),
    (
        "educacion",
        "Educación",
        "Educación",
        ("educacion", "universidad", "facultades", "cursos", "colegios"),
    ),
    (
        "transporte-y-movilidad",
        "Transporte y Movilidad",
        "Transporte y Movilidad",
        ("transporte-y-movilidad", "transporte", "movilidad", "subte", "colectivos", "telepase"),
    ),
]

SITEMAP_RUBROS_PRINCIPALES = [
    "supermercados",
    "combustibles",
    "gastronomia",
    "farmacias",
    "indumentaria",
    "electro",
    "deportes",
    "hogar",
    "cines-y-ocio",
    "comercios-de-barrio",
    "turismo",
    "transporte-y-movilidad",
    "mascotas",
    "educacion",
]


def normalizar_slug(texto: str) -> str:
    """Convierte texto a slug ASCII en minúsculas sin tildes."""
    s = unicodedata.normalize("NFKD", str(texto or ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.lower().strip()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-")


def obtener_base_url(request: Any) -> str:
    """Resuelve la URL pública base para canonical, Open Graph y sitemap."""
    env_url = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if env_url.startswith(("http://", "https://")):
        return env_url

    headers = getattr(request, "headers", None) or {}
    forwarded_host = str(headers.get("x-forwarded-host", "")).split(",")[0].strip()
    host = forwarded_host or str(headers.get("host", "")).strip()
    if not host:
        return DEFAULT_PUBLIC_BASE_URL

    forwarded_proto = str(headers.get("x-forwarded-proto", "")).split(",")[0].strip().lower()
    scheme = forwarded_proto or getattr(getattr(request, "url", None), "scheme", "https") or "https"
    host_lower = host.lower()
    if not host_lower.startswith(("localhost", "127.0.0.1", "testserver")):
        scheme = "https" if scheme not in {"http", "https"} else scheme
    return f"{scheme}://{host}".rstrip("/")


def resolver_rubro_seo(
    rubro_raw: str,
    rubros_disponibles: Optional[List[str]] = None,
) -> Optional[Dict[str, str]]:
    """Resuelve un parámetro de ruta {rubro} normalizando minúsculas, tildes y sinónimos."""
    slug_in = normalizar_slug(rubro_raw)
    if not slug_in:
        return None

    for slug_canon, nombre_db, titulo_seo, aliases in RUBROS_SEO_CONFIG:
        if slug_in == slug_canon or slug_in in aliases or slug_in == normalizar_slug(nombre_db):
            return {
                "slug": slug_canon,
                "nombre_db": nombre_db,
                "titulo": titulo_seo,
            }

    for r_db in rubros_disponibles or []:
        r_clean = str(r_db or "").strip()
        if not r_clean:
            continue
        r_slug = normalizar_slug(r_clean)
        if r_slug == slug_in:
            return {
                "slug": r_slug,
                "nombre_db": r_clean,
                "titulo": r_clean,
            }

    return None


def resolver_dia_seo(dia_raw: str, dia_hoy_art: str) -> Optional[Dict[str, str]]:
    """Resuelve un parámetro de ruta {dia} normalizando minúsculas y tildes."""
    slug_in = normalizar_slug(dia_raw)
    if not slug_in:
        return None

    if slug_in == "hoy":
        return {
            "slug": DIA_NOMBRE_A_SLUG.get(dia_hoy_art, normalizar_slug(dia_hoy_art)),
            "nombre": dia_hoy_art,
            "es_hoy": "1",
        }

    if slug_in in {"todos", "todos-los-dias", "semana"}:
        return {
            "slug": "todos-los-dias",
            "nombre": "Todos los días",
            "es_hoy": "0",
        }

    nombre = DIA_SLUG_A_NOMBRE.get(slug_in)
    if nombre:
        return {
            "slug": slug_in,
            "nombre": nombre,
            "es_hoy": "1" if nombre == dia_hoy_art else "0",
        }

    return None


def _fmt_pesos_ar(valor: float) -> str:
    return f"${int(round(float(valor))):,}".replace(",", ".")


def _fmt_porcentaje(valor: Any) -> str:
    num = float(valor or 0)
    if abs(num - round(num)) < 0.01:
        return f"{int(round(num))}%"
    return f"{num:g}%"


def _esc(texto: Any) -> str:
    return html.escape(str(texto or ""), quote=True)


BASE_CSS = """
  :root {
    --bg: #f6f7f9;
    --surface: #ffffff;
    --surface-subtle: #f8fafc;
    --text: #0f172a;
    --text-secondary: #475569;
    --text-muted: #64748b;
    --border: #e2e8f0;
    --accent: #0f172a;
    --emerald: #059669;
    --emerald-soft: #ecfdf5;
    --emerald-border: #a7f3d0;
    --amber: #b45309;
    --amber-soft: #fffbeb;
    --amber-border: #fde68a;
    --radius-lg: 16px;
    --radius-md: 12px;
    --radius-sm: 8px;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.55;
    -webkit-font-smoothing: antialiased;
  }
  a { color: inherit; }
  .topbar {
    position: sticky;
    top: 0;
    z-index: 20;
    background: rgba(255, 255, 255, 0.92);
    backdrop-filter: blur(10px);
    -webkit-backdrop-filter: blur(10px);
    border-bottom: 1px solid var(--border);
  }
  .topbar-inner {
    max-width: 960px;
    margin: 0 auto;
    padding: 12px 16px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }
  .brand {
    display: inline-flex;
    align-items: center;
    gap: 10px;
    text-decoration: none;
    font-weight: 700;
    font-size: 15px;
    letter-spacing: -0.02em;
  }
  .brand-mark {
    width: 34px;
    height: 34px;
    border-radius: 9px;
    display: block;
    flex-shrink: 0;
  }
  .btn-primary {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    padding: 10px 16px;
    border-radius: 10px;
    background: var(--accent);
    color: #ffffff;
    text-decoration: none;
    font-weight: 600;
    font-size: 14px;
    border: 1px solid var(--accent);
    transition: opacity 0.15s ease, transform 0.15s ease;
    white-space: nowrap;
  }
  .btn-primary:hover { opacity: 0.92; }
  .btn-secondary {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    padding: 8px 13px;
    border-radius: 9px;
    background: var(--surface);
    color: var(--text);
    text-decoration: none;
    font-weight: 600;
    font-size: 13px;
    border: 1px solid var(--border);
  }
  .btn-secondary:hover { background: var(--surface-subtle); }
  .container {
    max-width: 960px;
    margin: 0 auto;
    padding: 24px 16px 48px;
  }
  .hero {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    padding: 24px;
    margin-bottom: 20px;
  }
  .eyebrow {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 4px 10px;
    border-radius: 999px;
    background: var(--emerald-soft);
    color: var(--emerald);
    border: 1px solid var(--emerald-border);
    font-size: 12px;
    font-weight: 600;
    margin-bottom: 12px;
  }
  h1 {
    margin: 0 0 10px;
    font-size: clamp(24px, 4vw, 32px);
    line-height: 1.2;
    letter-spacing: -0.025em;
  }
  .hero-lead {
    margin: 0 0 18px;
    color: var(--text-secondary);
    font-size: 15px;
    max-width: 72ch;
  }
  .hero-actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 10px;
  }
  .stats-row {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    margin-top: 16px;
    padding-top: 16px;
    border-top: 1px solid var(--border);
    font-size: 13px;
    color: var(--text-secondary);
  }
  .stat-pill {
    background: var(--surface-subtle);
    border: 1px solid var(--border);
    border-radius: 999px;
    padding: 5px 11px;
    font-weight: 500;
  }
  .chips-nav {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin: 0 0 20px;
  }
  .chip {
    display: inline-flex;
    align-items: center;
    padding: 7px 12px;
    border-radius: 999px;
    background: var(--surface);
    border: 1px solid var(--border);
    color: var(--text-secondary);
    text-decoration: none;
    font-size: 13px;
    font-weight: 500;
  }
  .chip:hover { border-color: #94a3b8; color: var(--text); }
  .chip.active {
    background: var(--accent);
    color: #ffffff;
    border-color: var(--accent);
  }
  .promo-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(290px, 1fr));
    gap: 14px;
  }
  .promo-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    padding: 18px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .promo-top {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 10px;
  }
  .promo-comercio {
    margin: 0;
    font-size: 17px;
    font-weight: 700;
    line-height: 1.25;
  }
  .promo-entidad {
    margin: 3px 0 0;
    font-size: 13px;
    color: var(--text-secondary);
    font-weight: 500;
  }
  .pct-badge {
    flex-shrink: 0;
    padding: 6px 10px;
    border-radius: 10px;
    background: var(--emerald-soft);
    color: var(--emerald);
    border: 1px solid var(--emerald-border);
    font-weight: 800;
    font-size: 14px;
    white-space: nowrap;
  }
  .badges {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
  .badge {
    display: inline-block;
    font-size: 12px;
    font-weight: 600;
    padding: 3px 8px;
    border-radius: 6px;
    background: var(--surface-subtle);
    border: 1px solid var(--border);
    color: var(--text-secondary);
  }
  .badge-warn {
    background: var(--amber-soft);
    border-color: var(--amber-border);
    color: var(--amber);
  }
  .promo-meta {
    margin: 0;
    padding: 0;
    list-style: none;
    display: flex;
    flex-direction: column;
    gap: 5px;
    font-size: 13px;
    color: var(--text-secondary);
  }
  .promo-meta strong { color: var(--text); }
  .promo-excl {
    font-size: 12px;
    color: var(--amber);
    background: var(--amber-soft);
    border: 1px solid var(--amber-border);
    border-radius: var(--radius-sm);
    padding: 8px 10px;
  }
  .promo-foot {
    margin-top: auto;
    padding-top: 10px;
    border-top: 1px solid var(--border);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    font-size: 12px;
    color: var(--text-muted);
  }
  .promo-link {
    color: #1d4ed8;
    text-decoration: none;
    font-weight: 600;
  }
  .promo-link:hover { text-decoration: underline; }
  .empty-box {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    padding: 28px 20px;
    text-align: center;
  }
  .empty-box h2 { margin: 0 0 8px; font-size: 19px; }
  .empty-box p { margin: 0 0 16px; color: var(--text-secondary); font-size: 14px; }
  .cta-banner {
    margin-top: 28px;
    background: #0f172a;
    color: #ffffff;
    border-radius: var(--radius-lg);
    padding: 22px 24px;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
  }
  .cta-banner h2 { margin: 0 0 4px; font-size: 18px; }
  .cta-banner p { margin: 0; color: #cbd5e1; font-size: 14px; }
  .btn-light {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    padding: 10px 16px;
    border-radius: 10px;
    background: #ffffff;
    color: #0f172a;
    text-decoration: none;
    font-weight: 700;
    font-size: 14px;
    white-space: nowrap;
  }
  .section-box {
    margin-top: 24px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    padding: 20px 24px;
  }
  .section-box h2 {
    margin: 0 0 12px;
    font-size: 18px;
    letter-spacing: -0.015em;
  }
  .prose h2:not(:first-child) {
    margin-top: 24px;
  }
  .prose p, .prose li {
    color: var(--text-secondary);
    font-size: 15px;
  }
  .prose ul {
    padding-left: 20px;
    margin: 8px 0 16px;
  }
  .prose li { margin-bottom: 6px; }
  .site-footer {
    margin-top: 32px;
    padding-top: 18px;
    border-top: 1px solid var(--border);
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    font-size: 13px;
    color: var(--text-muted);
  }
  .footer-links {
    display: flex;
    flex-wrap: wrap;
    gap: 14px;
  }
  .footer-links a {
    text-decoration: none;
    font-weight: 500;
    color: var(--text-secondary);
  }
  .footer-links a:hover { color: var(--text); text-decoration: underline; }
  @media (max-width: 600px) {
    .hero { padding: 18px; }
    .topbar-inner { padding: 10px 14px; }
    .btn-primary { padding: 9px 13px; font-size: 13px; }
  }
"""


def _render_html_shell(
    *,
    title: str,
    description: str,
    canonical_url: str,
    base_url: str,
    body_html: str,
    robots: str = "index, follow",
    json_ld: Optional[dict] = None,
) -> str:
    og_image = f"{base_url}/pwa/icons/icon-512.png"
    ld_tag = ""
    if json_ld:
        ld_safe = json.dumps(json_ld, ensure_ascii=False).replace("</", "<\\/")
        ld_tag = f'\n  <script type="application/ld+json">{ld_safe}</script>'

    return f"""<!DOCTYPE html>
<html lang="es-AR">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{_esc(title)}</title>
  <meta name="description" content="{_esc(description)}" />
  <meta name="robots" content="{_esc(robots)}" />
  <meta name="theme-color" content="#0c1425" />
  <meta name="apple-mobile-web-app-capable" content="yes" />
  <meta name="apple-mobile-web-app-title" content="Radar Promos" />
  <link rel="canonical" href="{_esc(canonical_url)}" />
  <link rel="manifest" href="/manifest.json" />
  <link rel="icon" type="image/png" sizes="48x48" href="/pwa/icons/favicon.png" />
  <link rel="icon" type="image/png" sizes="192x192" href="/pwa/icons/icon-192.png" />
  <link rel="apple-touch-icon" sizes="180x180" href="/pwa/icons/apple-touch-icon.png" />
  <meta property="og:title" content="{_esc(title)}" />
  <meta property="og:description" content="{_esc(description)}" />
  <meta property="og:type" content="website" />
  <meta property="og:url" content="{_esc(canonical_url)}" />
  <meta property="og:image" content="{_esc(og_image)}" />
  <meta property="og:locale" content="es_AR" />
  <meta property="og:site_name" content="Radar de Promociones" />
  <meta name="twitter:card" content="summary" />
  <meta name="twitter:title" content="{_esc(title)}" />
  <meta name="twitter:description" content="{_esc(description)}" />
  <meta name="twitter:image" content="{_esc(og_image)}" />{ld_tag}
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet" />
  <style>{BASE_CSS}</style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <a class="brand" href="/">
        <img class="brand-mark" src="/pwa/icons/icon-192.png" alt="Radar de Promociones" width="34" height="34" />
        <span>Radar de Promociones</span>
      </a>
      <a class="btn-primary" href="/">Abrir Radar interactivo</a>
    </div>
  </header>

  <main class="container">
    {body_html}
    <footer class="site-footer">
      <span>Radar de Promociones · Descuentos bancarios y billeteras en Argentina</span>
      <nav class="footer-links" aria-label="Enlaces públicos">
        <a href="/">Radar interactivo</a>
        <a href="/descuentos-nafta-hoy">Descuentos en nafta hoy</a>
        <a href="/promos-supermercados-hoy">Promos supermercados hoy</a>
        <a href="/privacidad">Política de Privacidad</a>
      </nav>
    </footer>
  </main>
</body>
</html>"""


def _render_promo_card(
    item: dict,
    resolver_url_fuente_fn: Callable[[str, Any], str],
    formatear_verificacion_fn: Callable[[Any, Any], str],
) -> str:
    comercio = str(item.get("comercio") or "Comercios adheridos").strip()
    entidad = str(item.get("entidad") or "Entidad adherida").strip()
    segmento = str(item.get("segmento") or "").strip()
    seg_txt = f" · {segmento}" if segmento and segmento.lower() != "cartera general" else ""
    porcentaje = float(item.get("porcentaje") or 0)
    pct_txt = f"{_fmt_porcentaje(porcentaje)} OFF" if porcentaje > 0 else "Beneficio especial"
    tope = float(item.get("tope_reintegro") or 0)
    frecuencia = str(item.get("frecuencia_tope") or "").strip()
    if tope > 0:
        tope_txt = f"{_fmt_pesos_ar(tope)}" + (f" ({frecuencia})" if frecuencia else "")
    else:
        tope_txt = "Sin tope fijo"

    gasto_optimo_badge = ""
    if tope > 0 and porcentaje > 0:
        gasto_optimo = round(tope / (porcentaje / 100.0))
        gasto_optimo_badge = f'<span class="badge">Tope óptimo hasta {_esc(_fmt_pesos_ar(gasto_optimo))}</span>'

    cuotas = int(item.get("cuotas_sin_interes") or 0)
    cuotas_badge = f'<span class="badge">{cuotas} cuotas s/i</span>' if cuotas > 0 else ""

    en_revision = bool(
        int(item.get("en_revision") or 0) == 1
        or str(item.get("estado_auditoria") or "") == "En revisión"
    )
    revision_badge = '<span class="badge badge-warn">En revisión comunitaria</span>' if en_revision else ""

    programa = str(item.get("programa_loyalty") or "").strip()
    programa_badge = (
        f'<span class="badge">{_esc(programa)}</span>'
        if programa and programa != "Descuento Directo"
        else ""
    )

    dias = str(item.get("dias_semana") or "Todos los días").strip()
    medio = str(item.get("rail_pago") or item.get("medio_pago") or "Según condiciones").strip()
    zona = str(item.get("zona_geografica") or "").strip()
    exclusiones = str(item.get("exclusiones_criticas") or "").strip()
    verificacion = formatear_verificacion_fn(
        item.get("ultima_verificacion"),
        item.get("ultima_actualizacion"),
    )
    url_fuente = resolver_url_fuente_fn(entidad, item.get("url_fuente"))
    if not str(url_fuente).startswith(("http://", "https://")):
        url_fuente = "https://www.modo.com.ar/promos"

    badges_html = "".join(b for b in [gasto_optimo_badge, cuotas_badge, programa_badge, revision_badge] if b)
    excl_html = f'<div class="promo-excl"><strong>A tener en cuenta:</strong> {_esc(exclusiones)}</div>' if exclusiones else ""
    zona_li = f"<li><strong>Alcance:</strong> {_esc(zona)}</li>" if zona else ""
    verif_txt = f"Verificado: {_esc(verificacion)}" if verificacion else "Promo vigente"

    return f"""
      <article class="promo-card">
        <div class="promo-top">
          <div>
            <h2 class="promo-comercio">{_esc(comercio)}</h2>
            <p class="promo-entidad">{_esc(entidad)}{_esc(seg_txt)}</p>
          </div>
          <span class="pct-badge">{_esc(pct_txt)}</span>
        </div>
        {f'<div class="badges">{badges_html}</div>' if badges_html else ''}
        <ul class="promo-meta">
          <li><strong>Tope de reintegro:</strong> {_esc(tope_txt)}</li>
          <li><strong>Días vigentes:</strong> {_esc(dias)}</li>
          <li><strong>Cómo pagar:</strong> {_esc(medio)}</li>
          {zona_li}
        </ul>
        {excl_html}
        <div class="promo-foot">
          <span>{verif_txt}</span>
          <a class="promo-link" href="{_esc(url_fuente)}" target="_blank" rel="noopener noreferrer">Bases oficiales</a>
        </div>
      </article>"""


def render_pagina_promos_seo(
    *,
    titulo_h1: str,
    title_tag: str,
    meta_description: str,
    eyebrow: str,
    subtitulo: str,
    canonical_path: str,
    base_url: str,
    rubro_slug: str,
    rubro_titulo: str,
    dia_nombre: str,
    dia_slug: str,
    fecha_art_str: str,
    promos: List[dict],
    resolver_url_fuente_fn: Callable[[str, Any], str],
    formatear_verificacion_fn: Callable[[Any, Any], str],
) -> str:
    canonical_url = f"{base_url}{canonical_path}"

    max_pct = max((float(p.get("porcentaje") or 0) for p in promos), default=0.0)
    entidades_unicas = sorted({str(p.get("entidad") or "").strip() for p in promos if p.get("entidad")})
    top_entidades = ", ".join(entidades_unicas[:5])

    chips_dias = []
    for d_slug, d_nom in DIAS_SLUGS:
        active_cls = " active" if d_slug == dia_slug else ""
        chips_dias.append(
            f'<a class="chip{active_cls}" href="/promos/{_esc(rubro_slug)}/{_esc(d_slug)}">{_esc(d_nom)}</a>'
        )
    chips_dias_html = "".join(chips_dias)

    chips_rubros = []
    for r_slug, _, r_tit, _ in RUBROS_SEO_CONFIG[:8]:
        active_cls = " active" if r_slug == rubro_slug else ""
        target_dia = dia_slug if dia_slug in DIA_SLUG_A_NOMBRE else "miercoles"
        chips_rubros.append(
            f'<a class="chip{active_cls}" href="/promos/{_esc(r_slug)}/{_esc(target_dia)}">{_esc(r_tit)}</a>'
        )
    chips_rubros_html = "".join(chips_rubros)

    if promos:
        cards_html = "\n".join(
            _render_promo_card(p, resolver_url_fuente_fn, formatear_verificacion_fn)
            for p in promos
        )
        contenido_promos = f'<section class="promo-grid" aria-label="Promociones vigentes">{cards_html}</section>'
    else:
        contenido_promos = f"""
        <section class="empty-box">
          <h2>No encontramos promociones activas para {_esc(rubro_titulo)} en {_esc(dia_nombre)}</h2>
          <p>Podés revisar otros días de la semana arriba o abrir el Radar interactivo para explorar todos los rubros y bancos vigentes.</p>
          <a class="btn-primary" href="/">Abrir Radar interactivo</a>
        </section>"""

    stats_pills = [
        f'<span class="stat-pill"><strong>{len(promos)}</strong> promociones vigentes</span>',
        f'<span class="stat-pill">Día: <strong>{_esc(dia_nombre)}</strong></span>',
        f'<span class="stat-pill">Actualizado (ART): <strong>{_esc(fecha_art_str)}</strong></span>',
    ]
    if max_pct > 0:
        stats_pills.append(f'<span class="stat-pill">Hasta <strong>{_esc(_fmt_porcentaje(max_pct))} OFF</strong></span>')
    if top_entidades:
        stats_pills.append(f'<span class="stat-pill">Entidades: {_esc(top_entidades)}</span>')

    json_ld = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": title_tag,
        "description": meta_description,
        "url": canonical_url,
        "inLanguage": "es-AR",
        "mainEntity": {
            "@type": "ItemList",
            "numberOfItems": len(promos),
            "itemListElement": [
                {
                    "@type": "ListItem",
                    "position": idx + 1,
                    "name": f"{p.get('entidad', '')} en {p.get('comercio', '')} ({_fmt_porcentaje(p.get('porcentaje', 0))} OFF)",
                }
                for idx, p in enumerate(promos[:15])
            ],
        },
    }

    body_html = f"""
    <section class="hero">
      <span class="eyebrow">{_esc(eyebrow)}</span>
      <h1>{_esc(titulo_h1)}</h1>
      <p class="hero-lead">{_esc(subtitulo)}</p>
      <div class="hero-actions">
        <a class="btn-primary" href="/">Abrir Radar interactivo</a>
        <a class="btn-secondary" href="/descuentos-nafta-hoy">Ver nafta hoy</a>
        <a class="btn-secondary" href="/promos-supermercados-hoy">Ver supermercados hoy</a>
      </div>
      <div class="stats-row">{"".join(stats_pills)}</div>
    </section>

    <nav class="chips-nav" aria-label="Elegir día para {_esc(rubro_titulo)}">
      {chips_dias_html}
    </nav>

    {contenido_promos}

    <section class="cta-banner">
      <div>
        <h2>¿Querés filtrar por tus bancos y simular cuánto ahorrás?</h2>
        <p>En el Radar interactivo elegís tus tarjetas y billeteras, calculás el reintegro exacto y consultás al asistente.</p>
      </div>
      <a class="btn-light" href="/">Abrir Radar interactivo</a>
    </section>

    <section class="section-box">
      <h2>Explorar otros rubros</h2>
      <nav class="chips-nav" aria-label="Otros rubros" style="margin-bottom:0;">
        {chips_rubros_html}
      </nav>
    </section>
    """

    return _render_html_shell(
        title=title_tag,
        description=meta_description,
        canonical_url=canonical_url,
        base_url=base_url,
        body_html=body_html,
        json_ld=json_ld,
    )


def render_pagina_404_seo(base_url: str, path_solicitado: str) -> str:
    canonical_url = f"{base_url}/"
    body_html = f"""
    <section class="empty-box">
      <h1>No encontramos la ruta solicitada</h1>
      <p>La combinación <code>{_esc(path_solicitado)}</code> no corresponde a un rubro o día válido en Radar de Promociones.</p>
      <div class="hero-actions" style="justify-content:center;">
        <a class="btn-primary" href="/">Abrir Radar interactivo</a>
        <a class="btn-secondary" href="/descuentos-nafta-hoy">Descuentos en nafta hoy</a>
        <a class="btn-secondary" href="/promos-supermercados-hoy">Promos supermercados hoy</a>
      </div>
    </section>
    """
    return _render_html_shell(
        title="Página no encontrada — Radar de Promociones",
        description="Consultá todas las promociones bancarias y billeteras vigentes en Radar de Promociones.",
        canonical_url=canonical_url,
        base_url=base_url,
        body_html=body_html,
        robots="noindex, follow",
    )


def render_pagina_privacidad(base_url: str) -> str:
    support_email = os.getenv("SUPPORT_EMAIL", DEFAULT_SUPPORT_EMAIL).strip() or DEFAULT_SUPPORT_EMAIL
    canonical_url = f"{base_url}/privacidad"
    title = "Política de Privacidad — Radar de Promociones"
    description = (
        "Conocé la política de privacidad y aviso legal de Radar de Promociones: agregador independiente sin registro "
        "ni credenciales bancarias, propiedad de marcas, enlaces externos oficiales y uso futuro de publicidad o referidos."
    )

    body_html = f"""
    <article class="hero prose">
      <span class="eyebrow">Última actualización: {_esc(PRIVACIDAD_FECHA_ACTUALIZACION)}</span>
      <h1>Política de Privacidad</h1>
      <p class="hero-lead">
        En <strong>Radar de Promociones</strong> respetamos tu privacidad y buscamos ser totalmente transparentes
        sobre cómo funciona el servicio. En esta página te explicamos qué datos se utilizan (y cuáles
        <strong>nunca</strong> recopilamos) cuando usás nuestra web o aplicación instalable (PWA), así como nuestra
        independencia respecto de bancos y comercios, la titularidad de las marcas, los enlaces externos y el posible
        uso futuro de publicidad o enlaces de referidos.
      </p>
      <div class="hero-actions">
        <a class="btn-primary" href="/">Abrir Radar interactivo</a>
      </div>
    </article>

    <section class="section-box prose">
      <h2>1. Agregador independiente y titularidad de marcas</h2>
      <p>
        <strong>Radar de Promociones</strong> es un agregador informativo independiente de promociones, descuentos y
        beneficios disponibles en Argentina. <strong>No estamos afiliados, asociados, patrocinados ni respaldados por
        ninguno de los bancos, entidades financieras, emisores de tarjetas, billeteras virtuales, programas de
        beneficios ni comercios mencionados</strong> en el sitio o en la aplicación.
      </p>
      <p>
        Todos los nombres comerciales, marcas registradas, logotipos, signos distintivos y denominaciones de bancos,
        billeteras virtuales, tarjetas y comercios que aparecen en la plataforma <strong>pertenecen exclusivamente a
        sus respectivos titulares</strong> y se muestran únicamente con fines informativos y de referencia para
        identificar cada beneficio. La vigencia, el alcance, los topes y las condiciones de cada promoción dependen
        exclusivamente de la entidad emisora o del comercio correspondiente.
      </p>

      <h2>2. Sin registro ni credenciales bancarias</h2>
      <p>
        Radar de Promociones es un servicio de consulta informativa. <strong>No solicitamos creación de cuenta,
        registro de usuario, DNI, correo electrónico ni contraseñas.</strong>
      </p>
      <p>
        <strong>Nunca te pediremos credenciales bancarias</strong>, números de tarjetas de crédito o débito, códigos de
        seguridad (CVV), CBU/CVU, claves de home banking ni acceso a tus billeteras virtuales.
      </p>

      <h2>3. Datos guardados localmente en tu dispositivo</h2>
      <p>
        Para que no tengas que volver a configurar tus preferencias en cada visita, la selección de
        <strong>Mis Bancos y billeteras</strong> y el <strong>control local de topes</strong> se almacenan
        exclusivamente en el almacenamiento local de tu propio navegador o dispositivo (<code>localStorage</code>).
      </p>
      <ul>
        <li>Esa configuración permanece en tu dispositivo y no se vincula a ninguna identidad personal.</li>
        <li>Podés modificarla o borrarla en cualquier momento desde la app o limpiando los datos del sitio en tu navegador.</li>
      </ul>

      <h2>4. Eventos anónimos de uso y reportes técnicos de errores</h2>
      <p>
        Con el único objetivo de mantener actualizada la base de promociones, detectar caídas y mejorar el servicio,
        registramos únicamente información agregada y técnica <strong>sin datos personales</strong>:
      </p>
      <ul>
        <li><strong>Eventos anónimos de uso:</strong> bancos, billeteras y rubros consultados o consultas realizadas al asistente, sin asociarlos a personas identificables.</li>
        <li><strong>Reportes técnicos de errores:</strong> mensajes de error y contexto técnico (origen del fallo y fecha/hora) para corregir desperfectos en la aplicación o el servidor.</li>
        <li><strong>Reportes comunitarios de promociones:</strong> cuando avisás que una promoción venció o cambió sus condiciones, solo se guarda el identificador de la promoción y el motivo indicado.</li>
      </ul>
      <p>
        No vendemos ni alquilamos datos personales a terceros.
      </p>

      <h2>5. Enlaces externos a bases y legales oficiales</h2>
      <p>
        Las fichas de promociones incluyen enlaces directos hacia <strong>sitios web externos</strong> correspondientes
        a los portales, bases, términos y condiciones y textos legales oficiales de bancos, billeteras virtuales,
        programas de beneficios y comercios, para que puedas verificar las condiciones vigentes directamente en la
        fuente original.
      </p>
      <p>
        Dichos enlaces te redirigen a plataformas de terceros completamente ajenas a <strong>Radar de Promociones</strong>.
        No controlamos ni asumimos responsabilidad por el contenido, la disponibilidad, las modificaciones ni las
        prácticas de privacidad de esos sitios externos; al acceder a ellos, rigen los términos, condiciones y
        políticas de privacidad propios de cada entidad.
      </p>

      <h2>6. Publicidad y enlaces de referidos (uso futuro)</h2>
      <p>
        Con el objetivo de sostener y seguir mejorando la plataforma de forma gratuita, <strong>Radar de Promociones</strong>
        podrá incorporar en el futuro espacios publicitarios (propios o mediante redes publicitarias de terceros) y/o
        <strong>enlaces de referidos o afiliados</strong> hacia productos, servicios, plataformas o comercios externos.
      </p>
      <ul>
        <li>Estos anuncios o enlaces de referidos podrían generar una compensación económica para el mantenimiento del proyecto, <strong>sin costo adicional para vos</strong> y sin comprometer el carácter informativo e independiente de la app.</li>
        <li>En caso de habilitarse proveedores externos de publicidad o programas de afiliados, esos terceros podrían utilizar cookies, identificadores de dispositivo o tecnologías similares —sujetas a sus propias políticas de privacidad— para medir clics, atribuir referencias o mostrar anuncios.</li>
        <li>Cuando corresponda, los contenidos patrocinados o enlaces de referidos serán identificados con claridad y esta Política de Privacidad será actualizada para informar los proveedores utilizados y las opciones disponibles para el usuario.</li>
      </ul>

      <h2>7. Cambios en esta política</h2>
      <p>
        Podemos actualizar esta Política de Privacidad cuando incorporemos nuevas funcionalidades, integraciones o
        mejoras al servicio. Siempre publicaremos la versión vigente en esta misma página indicando la fecha de
        última actualización.
      </p>

      <h2>8. Contacto y soporte</h2>
      <p>
        Si tenés dudas sobre esta Política de Privacidad, sos titular de una marca y querés solicitar una corrección o
        remoción, o deseás reportar un inconveniente o sugerir mejoras, podés escribirnos a nuestro correo de soporte:
      </p>
      <p>
        <strong>Correo de soporte:</strong>
        <a class="promo-link" href="mailto:{_esc(support_email)}">{_esc(support_email)}</a>
      </p>
    </section>
    """

    return _render_html_shell(
        title=title,
        description=description,
        canonical_url=canonical_url,
        base_url=base_url,
        body_html=body_html,
    )


def generar_robots_txt(base_url: str) -> str:
    return "\n".join([
        "User-agent: *",
        "Allow: /",
        "Allow: /descuentos-nafta-hoy",
        "Allow: /promos-supermercados-hoy",
        "Allow: /promos/",
        "Allow: /privacidad",
        "Disallow: /docs",
        "Disallow: /redoc",
        "Disallow: /openapi.json",
        "Disallow: /metricas",
        "Disallow: /cache",
        "Disallow: /errores",
        "Disallow: /asistente",
        "Disallow: /health",
        "",
        f"Sitemap: {base_url}/sitemap.xml",
        "",
    ])


def generar_sitemap_xml(base_url: str, fecha_iso: str) -> str:
    urls: List[Tuple[str, str, str]] = [
        ("/", "daily", "1.0"),
        ("/descuentos-nafta-hoy", "daily", "0.9"),
        ("/promos-supermercados-hoy", "daily", "0.9"),
        ("/privacidad", "monthly", "0.4"),
    ]
    for rubro_slug in SITEMAP_RUBROS_PRINCIPALES:
        for dia_slug, _ in DIAS_SLUGS:
            urls.append((f"/promos/{rubro_slug}/{dia_slug}", "weekly", "0.7"))

    bloques = []
    for path, changefreq, priority in urls:
        loc = f"{base_url}{path}"
        bloques.append(
            "  <url>\n"
            f"    <loc>{_esc(loc)}</loc>\n"
            f"    <lastmod>{_esc(fecha_iso)}</lastmod>\n"
            f"    <changefreq>{changefreq}</changefreq>\n"
            f"    <priority>{priority}</priority>\n"
            "  </url>"
        )

    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(bloques)
        + "\n</urlset>\n"
    )
