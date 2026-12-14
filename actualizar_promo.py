import sqlite3
import sys

DB_PATH = "promos_bancarias.db"

def pedir_valor(etiqueta: str, actual):
    nuevo = input(f"{etiqueta} [{actual}]: ").strip()
    return actual if nuevo == "" else nuevo

def actualizar():
    promo_id = sys.argv[1] if len(sys.argv) > 1 else input("ID de la promo a actualizar: ").strip()
    if not promo_id.isdigit():
        print("ID inválido.")
        return

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    fila = cur.execute(
        """
        SELECT id, entidad, comercio, rubro, porcentaje, tope_reintegro,
               frecuencia_tope, dias_semana, vigencia_detalle, fuente
        FROM promociones
        WHERE id = ?
        """,
        (int(promo_id),),
    ).fetchone()

    if not fila:
        print(f"No se encontró ninguna promo con ID {promo_id}.")
        conn.close()
        return

    print(f"\n=== EDITANDO ID {fila['id']}: {fila['entidad']} · {fila['comercio']} ({fila['rubro']}) ===")
    print("(Apretá Enter para dejar el valor actual sin cambios)\n")

    porcentaje = int(pedir_valor("Porcentaje (%)", fila["porcentaje"]))
    tope = int(pedir_valor("Tope de reintegro ($)", fila["tope_reintegro"]))
    frecuencia = pedir_valor("Frecuencia del tope", fila["frecuencia_tope"])
    dias = pedir_valor("Días de la semana", fila["dias_semana"])
    vigencia = pedir_valor("Vigencia detalle", fila["vigencia_detalle"])
    fuente_default = "Verificada Manual" if "Base" in (fila["fuente"] or "") else fila["fuente"]
    fuente = pedir_valor("Fuente verificada", fuente_default)

    print("\n--- Resumen de cambios ---")
    print(f"Porcentaje: {porcentaje}% | Tope: ${tope} ({frecuencia})")
    print(f"Días: {dias} | Vigencia: {vigencia}")
    print(f"Fuente: {fuente}")

    confirmar = input("\n¿Guardar cambios en promos_bancarias.db? (s/N): ").strip().lower()
    if confirmar != "s":
        print("Operación cancelada.")
        conn.close()
        return

    cur.execute(
        """
        UPDATE promociones
        SET porcentaje = ?, tope_reintegro = ?, frecuencia_tope = ?,
            dias_semana = ?, vigencia_detalle = ?, fuente = ?, activa = 1
        WHERE id = ?
        """,
        (porcentaje, tope, frecuencia, dias, vigencia, fuente, int(promo_id)),
    )
    conn.commit()
    conn.close()
    print(f"\n✅ Promo ID {promo_id} actualizada correctamente.")

if __name__ == "__main__":
    actualizar()
