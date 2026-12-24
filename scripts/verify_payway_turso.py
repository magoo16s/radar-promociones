import json, os, requests

url = os.environ["TURSO_DATABASE_URL"].strip().rstrip("/")
if url.startswith("libsql://"):
    url = "https://" + url[len("libsql://"):]
token = os.environ["TURSO_AUTH_TOKEN"]

resp = requests.post(
    f"{url}/v2/pipeline",
    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    json={
        "requests": [
            {
                "type": "execute",
                "stmt": {
                    "sql": "SELECT comercio, banco, segmento, canal_pago, resumen_corto, zonas_json FROM promos_payway ORDER BY comercio, banco"
                },
            },
            {"type": "close"},
        ]
    },
    timeout=20,
)
resp.raise_for_status()
data = resp.json()
rows = data["results"][0]["response"]["result"]["rows"]
print(f"Total filas en promos_payway: {len(rows)}")
for r in rows:
    vals = [c.get("value") for c in r]
    print(f"  - {vals[0]} | {vals[1]} ({vals[2]}) [{vals[3]}] -> {vals[4]} | zonas={vals[5]}")
