import py_compile

with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

# Reparar los 4 f-strings partidos por re.sub en responder_consulta_promos
reemplazos = [
    (
        'f"No encontré promociones activas que combinen exactamente **{desc}** en la base actual.\n\n"',
        'f"No encontré promociones activas que combinen exactamente **{desc}** en la base actual.\\n\\n"'
    ),
    (
        'encabezado_dias = f"📅 **Días disponibles:** {\', \'.join(dias_unicos)}\n\n" if ("cuando" in q or "cuándo" in q or "qué día" in q or "que dia" in q) else ""',
        'encabezado_dias = f"📅 **Días disponibles:** {\', \'.join(dias_unicos)}\\n\\n" if ("cuando" in q or "cuándo" in q or "qué día" in q or "que dia" in q) else ""'
    ),
    (
        'lineas = [f"Encontré **{total}** {\'opción vigente\' if total == 1 else \'opciones vigentes\'}:\n", encabezado_dias]',
        'lineas = [f"Encontré **{total}** {\'opción vigente\' if total == 1 else \'opciones vigentes\'}:\\n", encabezado_dias]'
    ),
    (
        'f"- **{r[\'entidad\']}** ({r[\'segmento\']}): **{pct}{cuotas}** en *{r[\'comercio\']}*\n"',
        'f"- **{r[\'entidad\']}** ({r[\'segmento\']}): **{pct}{cuotas}** en *{r[\'comercio\']}*\\n"'
    ),
    (
        'f"  - **Cuándo:** {r[\'dias_semana\']} · **{tope}** ({r[\'frecuencia_tope\']})\n"',
        'f"  - **Cuándo:** {r[\'dias_semana\']} · **{tope}** ({r[\'frecuencia_tope\']})\\n"'
    ),
    (
        'lineas.append(f"\n*Mostrando las 5 mejores de {total} coincidencias.*")',
        'lineas.append(f"\\n*Mostrando las 5 mejores de {total} coincidencias.*")'
    ),
    (
        'return "\n".join(lineas)',
        'return "\\n".join(lineas)'
    ),
]

for mal, bien in reemplazos:
    code = code.replace(mal, bien)

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("app_promos.py", doraise=True)
print("✅ Sintaxis reparada y verificada con py_compile.")
