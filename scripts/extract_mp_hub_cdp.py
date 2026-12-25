import json
import re
import time
from datetime import date
from pathlib import Path
from playwright.sync_api import sync_playwright

CDP_URL = "http://localhost:9222"
OUT_CANDIDATAS = Path("data/mp_hub_candidatas.json")
OUT_RAW = Path("/tmp/mp_infinity_latest.json")

DIAS_MAP = {1: "Lun", 2: "Mar", 3: "Mié", 4: "Jue", 5: "Vie", 6: "Sáb", 7: "Dom"}
CATEGORIAS_PRIORIDAD = {"Súper", "Salud", "Combustible", "Viajes", "Restaurantes", "Educación"}
MARCAS_EXCLUIDAS = {"combustible", "super", "súper", "promocion", "promoción"}


def parse_pct(title: str):
    m = re.search(r"(\d+)\s*%", title or "")
    return int(m.group(1)) if m else None


def format_dias(days):
    if not days:
        return "Consultar"
    ds = sorted(set(int(d) for d in days if str(d).isdigit()))
    if ds == [1, 2, 3, 4, 5, 6, 7]:
        return "Todos los días"
    return ", ".join(DIAS_MAP.get(d, str(d)) for d in ds)


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def main():
    hoy = date.today().isoformat()
    seen = {}

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(CDP_URL)
        page = next(
            (pg for pg in browser.contexts[0].pages if "mercadopago.com" in (pg.url or "").lower()),
            None,
        )
        if not page:
            raise RuntimeError("No se encontró ninguna pestaña de mercadopago.com en Brave CDP")

        page_num = 1
        cursor = 0
        while True:
            url = f"/benefits-center/api/hub/infinity-slots?listPage={page_num}&availableCursor={cursor}"
            payload = page.evaluate("""async (u) => {
                const r = await fetch(u, { credentials: "include" });
                return { status: r.status, body: await r.text() };
            }""", url)
            if payload["status"] != 200:
                print(f"Corte en page={page_num} status={payload['status']}")
                break
            data = json.loads(payload["body"])
            items = data.get("items") or []
            if not items:
                break
            for it in items:
                d = it.get("data") or {}
                pid = d.get("id")
                if not pid or pid in seen:
                    continue
                pres = it.get("presentation") or {}
                thumb = ((pres.get("resources") or {}).get("thumbnail") or {}).get("url")
                seen[pid] = {
                    "id": pid,
                    "brand": (d.get("brand") or {}).get("name"),
                    "title": pres.get("title"),
                    "category": d.get("category"),
                    "store": d.get("store"),
                    "status": d.get("status"),
                    "startDate": d.get("startDate"),
                    "endDate": d.get("endDate"),
                    "availableDays": d.get("availableDays"),
                    "logo": thumb,
                }
            pag = data.get("pagination") or {}
            if page_num % 30 == 0 or not pag.get("hasNextPage"):
                print(f"page={page_num:3d}/{pag.get('totalPages')} | total={len(seen)}")
            if not pag.get("hasNextPage"):
                break
            cursor = pag.get("nextCursor", cursor + 10)
            page_num += 1
            time.sleep(0.15)

    raw_rows = list(seen.values())
    OUT_RAW.write_text(json.dumps(raw_rows, ensure_ascii=False, indent=2), encoding="utf-8")

    dedup = {}
    for r in raw_rows:
        if r.get("status") != "active":
            continue
        end = str(r.get("endDate") or "")[:10]
        if not end or end <= hoy:
            continue
        pct = parse_pct(str(r.get("title") or ""))
        if pct is None or pct < 5 or pct > 80:
            continue
        cat = r.get("category") or "Otros"
        if cat not in CATEGORIAS_PRIORIDAD:
            continue
        brand = (r.get("brand") or "").strip()
        if not brand or brand.lower() in MARCAS_EXCLUIDAS:
            continue
        canal = r.get("store") or "consultar"

        keep = (
            cat in {"Súper", "Combustible", "Viajes", "Educación"}
            or (cat == "Salud" and (canal == "online" or pct >= 20))
            or (cat == "Restaurantes" and pct >= 25)
        )
        if not keep:
            continue

        key = (norm(brand), pct, canal)
        if key not in dedup:
            dedup[key] = {
                "entidad": "Mercado Pago",
                "tipo_entidad": "Billetera",
                "comercio": brand,
                "categoria": cat,
                "descuento_pct": pct,
                "titulo": f"{pct}% OFF en {brand}",
                "canal": canal,
                "dias": format_dias(r.get("availableDays")),
                "fecha_inicio": str(r.get("startDate") or "")[:10],
                "fecha_fin": end,
                "origen": "mp_infinity_slots",
                "mp_id": r.get("id"),
                "logo": r.get("logo"),
            }

    limpias = list(dedup.values())
    OUT_CANDIDATAS.parent.mkdir(parents=True, exist_ok=True)
    OUT_CANDIDATAS.write_text(json.dumps(limpias, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nRaw: {len(raw_rows)} | Candidatas limpias (> {hoy}): {len(limpias)} -> {OUT_CANDIDATAS}")


if __name__ == "__main__":
    main()
