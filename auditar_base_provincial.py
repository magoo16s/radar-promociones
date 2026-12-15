import sqlite3

DB_PATH = "promos_bancarias.db"

def auditar():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    # 1. Resumen agrupado por entidad y fuente
    resumen = cur.execute(
        """
        SELECT entidad, fuente, COUNT(*) AS total
        FROM promociones
        WHERE activa = 1
          AND (
            fuente LIKE '%Base%'
            OR fuente LIKE '%Provincial%'
            OR fuente LIKE '%BIND%'
            OR entidad = 'BIND'
          )
        GROUP BY entidad, fuente
        ORDER BY total DESC, entidad ASC
        """
    ).fetchall()

    print("=== RESUMEN DE PROMOS BASE (PROVINCIALES / BIND) ===")
    if not resumen:
        print("No se encontraron promos activas marcadas como Base Provincial / BIND.")
        conn.close()
        return

    for r in resumen:
        print(f" - {r['entidad']:<32} | {r['fuente']:<24} | {r['total']} promos")

    # 2. Detalle priorizado por rubro crítico y mayor descuento
    detalle = cur.execute(
        """
        SELECT
            id, entidad, rubro, comercio, porcentaje, tope_reintegro,
            dias_semana, fuente,
            CASE
                WHEN lower(rubro) LIKE '%super%' OR lower(rubro) LIKE '%combust%' THEN 1
                WHEN lower(rubro) LIKE '%farmac%' OR lower(rubro) LIKE '%gastro%' THEN 2
                ELSE 3
            END AS prioridad
        FROM promociones
        WHERE activa = 1
          AND (
            fuente LIKE '%Base%'
            OR fuente LIKE '%Provincial%'
            OR fuente LIKE '%BIND%'
            OR entidad = 'BIND'
          )
        ORDER BY prioridad ASC, porcentaje DESC, tope_reintegro DESC
        """
    ).fetchall()

    print(f"\n=== PRIORIDAD DE ACTUALIZACIÓN ({len(detalle)} filas) ===")
    print("P1: Supermercados/Combustibles | P2: Farmacias/Gastronomía | P3: Resto\n")

    for d in detalle:
        tope = f"${d['tope_reintegro']:,}".replace(",", ".") if d["tope_reintegro"] else "Sin tope"
        print(
            f"[P{d['prioridad']}] ID {d['id']:<4} | {d['entidad']:<25} | "
            f"{d['rubro']:<15} | {d['comercio']:<20} | "
            f"{d['porcentaje']}% (Tope {tope}) | {d['dias_semana']}"
        )

    conn.close()

if __name__ == "__main__":
    auditar()
