import py_compile

with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

old_sig = """def detectar_combos_del_dia(df_dia):
    if df_dia.empty:
        return []"""

new_sig = """def detectar_combos_del_dia(df_dia, dia_hoy_nombre=None):
    if df_dia.empty:
        return []
    if dia_hoy_nombre:
        df_dia = df_dia[df_dia["dias_semana"].str.contains(rf"\\b{re.escape(dia_hoy_nombre)}\\b", case=False, na=False)]
        if df_dia.empty:
            return []"""

assert old_sig in code, "No se encontró la firma de detectar_combos_del_dia"
code = code.replace(old_sig, new_sig, 1)

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("app_promos.py", doraise=True)
print("✅ Firma de detectar_combos_del_dia corregida y verificada.")
