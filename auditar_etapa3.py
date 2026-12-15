import sqlite3
import unicodedata
from collections import defaultdict

def norm(texto: str) -> str:
    if not texto:
        return ""
    s = unicodedata.normalize("NFKD", texto.strip().lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return " ".join(s.split())

conn = sqlite3.connect("promos_bancarias.db")
conn.row_factory = sqlite3.Row
cur = conn.cursor()

rows = cur.execute("SELECT id, entidad, comercio, rubro, porcentaje, tope_reintegro, dias_semana FROM promociones").fetchall()

print("=== 1. Posibles duplicados por (entidad normalizada, comercio normalizado) ===")
grupos = defaultdict(list)
for r in rows:
    grupos[(norm(r["entidad"]), norm(r["comercio"]))].append(dict(r))

dup_count = 0
for (ent_n, com_n), items in sorted(grupos.items()):
    if len(items) > 1:
        dup_count += 1
        print(f"  - [{items[0]['entidad']}] '{com_n}' -> {len(items)} filas: " +
              ", ".join(f"#{x['id']} ('{x['comercio']}', {x['porcentaje']}%)" for x in items))
if dup_count == 0:
    print("  No se encontraron duplicados exactos normalizados.")

print("\n=== 2. Cobertura de rubros por entidad ===")
por_entidad = defaultdict(set)
conteo_entidad = defaultdict(int)
for r in rows:
    por_entidad[r["entidad"]].add(r["rubro"] or "Sin rubro")
    conteo_entidad[r["entidad"]] += 1

for ent, total in sorted(conteo_entidad.items(), key=lambda x: (-x[1], x[0])):
    rubros = ", ".join(sorted(por_entidad[ent]))
    print(f"  - {ent} ({total}): {rubros}")

conn.close()
