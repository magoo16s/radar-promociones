import base64, os

def _slugify(nombre: str) -> str:
    return nombre.lower().replace(" ", "_").replace("ó", "o").replace("á", "a").replace("é", "e").replace("í", "i").replace("ú", "u")

_CACHE_URIS = {}

def _cargar_uri(entidad: str) -> str:
    if entidad in _CACHE_URIS:
        return _CACHE_URIS[entidad]
    ruta = f"logos/{_slugify(entidad)}.png"
    if os.path.exists(ruta):
        with open(ruta, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("utf-8")
        uri = f"data:image/png;base64,{b64}"
    else:
        inicial = (entidad[:2] if entidad else "BK").upper()
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><rect width="24" height="24" rx="5" fill="#1E293B"/><text x="12" y="15.5" font-family="Arial,sans-serif" font-weight="800" font-size="9" fill="#FFFFFF" text-anchor="middle">{inicial}</text></svg>'
        uri = f"data:image/svg+xml;base64,{base64.b64encode(svg.encode('utf-8')).decode('utf-8')}"
    _CACHE_URIS[entidad] = uri
    return uri

def obtener_logo_html(entidad: str, size: int = 18) -> str:
    uri = _cargar_uri(entidad)
    pad = 2 if size <= 24 else 4
    radio = 5 if size <= 24 else 9
    return (
        f'<span style="display:inline-flex; align-items:center; justify-content:center; '
        f'width:{size}px; height:{size}px; background:#FFFFFF; border-radius:{radio}px; '
        f'padding:{pad}px; flex-shrink:0; box-shadow:0 1px 3px rgba(0,0,0,0.35);">'
        f'<img src="{uri}" style="width:100%; height:100%; object-fit:contain; display:block;" alt="{entidad}"/>'
        f'</span>'
    )
