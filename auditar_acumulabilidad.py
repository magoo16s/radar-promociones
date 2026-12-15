import sqlite3
import pandas as pd

conn = sqlite3.connect("promos_bancarias.db")
df = pd.read_sql_query("SELECT id, entidad, comercio, rubro, segmento, medio_pago, porcentaje, tope_reintegro, cuotas_sin_interes, vigencia_detalle FROM promociones", conn)
conn.close()

def clasificar_acumulabilidad(row):
    txt = f"{row['entidad']} {row['comercio']} {row['medio_pago']} {row['vigencia_detalle']}".lower()

    # 1. Reglas explícitas de NO acumulabilidad
    if "no acumulable" in txt or "no se acumula" in txt or "excluye otras promociones" in txt:
        return "No acumulable", "La letra chica excluye explícitamente otras promociones."

    # 2. Reglas explícitas de ACUMULABILIDAD (MODO + Banco, App YPF, Fidelidad)
    if "acumulable" in txt:
        return "Acumulable", "Confirmado en condiciones: se suma con otro beneficio activo."

    if "modo" in txt and any(b in txt for b in ["macro", "galicia", "santander", "bbva", "icbc", "ciudad", "provincia", "nación", "nacion", "supervielle", "patagonia", "hipotecario", "credicoop"]):
        return "Acumulable (Banco + MODO)", "Si pagás con QR MODO usando tu tarjeta del banco, podés sumar reintegro bancario + extra MODO cuando ambos están vigentes."

    if "app ypf" in txt or "shell box" in txt or "axion" in txt or "superclub" in txt or "serviclub" in txt:
        return "Acumulable con App del comercio", "El descuento del banco/billetera se suma al beneficio o canje de puntos de la app de la estación."

    # 3. Riesgo de anulación por billetera (PSP)
    if any(b in txt for b in ["macro", "galicia", "santander", "bbva", "icbc", "ciudad", "provincia", "nación", "nacion"]) and "mercado pago" not in txt and "modo" not in txt:
        return "No acumulable con billeteras", "Pagá directo con la tarjeta o app del banco (no uses QR de Mercado Pago u otras billeteras porque anula el reintegro)."

    return "Condicional / Según comercio", "El banco reintegra sobre el ticket pagado; verificá en caja si el local excluye productos ya rebajados."

res = df.apply(clasificar_acumulabilidad, axis=1)
df["estado_acumulable"] = [r[0] for r in res]
df["detalle_acumulable"] = [r[1] for r in res]

print("=== RESUMEN DE AUDITORÍA DE ACUMULABILIDAD ===")
print(df["estado_acumulable"].value_counts().to_string())
print("\n=== MUESTRA DE CASOS DETECTADOS ===")
for estado, grupo in df.groupby("estado_acumulable"):
    print(f"\n--- {estado} ({len(grupo)} promos) ---")
    for _, r in grupo.head(4).iterrows():
        print(f"  [{r['entidad']}] {r['comercio']} | Pago: {r['medio_pago']} | Detalle: {r['vigencia_detalle']}")
