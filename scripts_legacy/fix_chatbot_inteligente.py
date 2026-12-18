import re
import py_compile

with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

# 1. Ocultar "Press Enter to submit form" en CSS
css_hide_instructions = """    div[data-testid="InputInstructions"] {{
        display: none !important;
    }}
"""
if 'InputInstructions' not in code:
    code = code.replace("    div[data-testid=\"stPopoverBody\"] {{", css_hide_instructions + "    div[data-testid=\"stPopoverBody\"] {{", 1)

# 2. Reemplazar responder_consulta_promos por un motor estricto con filtros AND, sinónimos de producto (carne, nafta, etc.) y respuesta directa
nuevo_motor_chat = '''def responder_consulta_promos(pregunta, df_base, dia_hoy_nombre):
    q = pregunta.lower().strip()
    df_res = df_base.copy()

    # A. Detectar Entidad / Banco / Billetera (filtro estricto AND)
    mapa_entidades = {
        "macro": "Banco Macro",
        "galicia": "Banco Galicia",
        "santander": "Banco Santander",
        "bbva": "BBVA",
        "francés": "BBVA",
        "frances": "BBVA",
        "provincia": "Banco Provincia",
        "bapro": "Banco Provincia",
        "cuenta dni": "Cuenta DNI",
        "ciudad": "Banco Ciudad",
        "nación": "Banco Nación",
        "nacion": "Banco Nación",
        "bna": "Banco Nación",
        "icbc": "ICBC",
        "supervielle": "Banco Supervielle",
        "patagonia": "Banco Patagonia",
        "hipotecario": "Banco Hipotecario",
        "credicoop": "Banco Credicoop",
        "comafi": "Banco Comafi",
        "mercado pago": "Mercado Pago",
        "mercadopago": "Mercado Pago",
        "modo": "MODO",
        "personal pay": "Personal Pay",
        "naranja": "Naranja X",
        "ualá": "Ualá",
        "uala": "Ualá",
        "buepp": "Buepp",
    }
    entidades_detectadas = []
    for clave, nombre_oficial in mapa_entidades.items():
        if clave in q and nombre_oficial not in entidades_detectadas:
            entidades_detectadas.append(nombre_oficial)

    if entidades_detectadas:
        # Si mencionó "modo" junto a un banco, filtrar por el banco y exigir MODO en medio_pago
        if "MODO" in entidades_detectadas and len(entidades_detectadas) > 1:
            bancos_solo = [e for e in entidades_detectadas if e != "MODO"]
            df_res = df_res[
                (df_res["entidad"].isin(bancos_solo)) &
                (df_res["medio_pago"].str.contains("MODO", case=False, na=False))
            ]
        else:
            df_res = df_res[df_res["entidad"].isin(entidades_detectadas)]

    # B. Detectar Comercio específico (filtro estricto AND)
    comercios_clave = [
        "coto", "carrefour", "jumbo", "disco", "vea", "día", "dia", "changomâs", "changomas",
        "toledo", "cooperativa obrera", "ypf", "shell", "axion", "puma",
        "farmacity", "simplicity", "pedidosya", "rappi", "hoyts", "cinemark", "cinépolis",
        "yenny", "el ateneo", "zara", "adidas", "nike", "dexter", "stock center"
    ]
    comercios_detectados = [c for c in comercios_clave if re.search(rf"\\b{re.escape(c)}\\b", q)]
    if comercios_detectados:
        patron_com = "|".join(re.escape(c) for c in comercios_detectados)
        df_res = df_res[df_res["comercio"].str.contains(patron_com, case=False, na=False)]

    # C. Detectar Rubro o Producto cotidiano (ej. carne, asado, nafta, remedios)
    if not comercios_detectados:
        if any(w in q for w in ["carne", "carnicería", "carniceria", "asado", "pollo", "granja", "pescadería"]):
            df_res = df_res[df_res["rubro"].str.contains("Carnicerías|Supermercados", case=False, na=False)]
        elif any(w in q for w in ["súper", "super", "supermercado", "changuito", "almacén"]):
            df_res = df_res[df_res["rubro"].str.contains("Supermercados", case=False, na=False)]
        elif any(w in q for w in ["nafta", "combustible", "gasoil", "infinia", "v-power", "estación"]):
            df_res = df_res[df_res["rubro"].str.contains("Combustibles", case=False, na=False)]
        elif any(w in q for w in ["farmacia", "remedio", "medicamento", "perfumería"]):
            df_res = df_res[df_res["rubro"].str.contains("Farmacias", case=False, na=False)]
        elif any(w in q for w in ["restaurante", "comer", "café", "cafetería", "delivery", "gastronomía"]):
            df_res = df_res[df_res["rubro"].str.contains("Gastronomía", case=False, na=False)]
        elif any(w in q for w in ["ropa", "indumentaria", "shopping", "zapatillas", "calzado"]):
            df_res = df_res[df_res["rubro"].str.contains("Indumentaria|Deportes", case=False, na=False)]

    # D. Detectar Segmento (Jubilados / Black / Selecta)
    if any(w in q for w in ["jubilado", "jubilados", "anses", "ips", "pensión", "pensionado"]):
        df_res = df_res[df_res["segmento"].str.contains("Jubilad|ANSES|IPS|Pension", case=False, na=False)]

    # E. Detectar Acumulables
    if any(w in q for w in ["acumulable", "combinable", "sumar", "doble"]):
        df_res = df_res[df_res["estado_acumulable"].str.startswith("Acumulable", na=False)]

    # F. Detectar Día de la semana (si pregunta "hoy" o un día puntual)
    dias_map = ["lunes", "martes", "miércoles", "miercoles", "jueves", "viernes", "sábado", "sabado", "domingo"]
    dia_buscado = None
    if "hoy" in q:
        dia_buscado = dia_hoy_nombre
    else:
        for d in dias_map:
            if d in q:
                dia_buscado = d.replace("miercoles", "miércoles").replace("sabado", "sábado").capitalize()
                break

    if dia_buscado:
        df_res = df_res[df_res["dias_semana"].str.contains(f"{dia_buscado}|Todos los días", case=False, na=False)]

    # Si no hubo coincidencias exactas con todos los filtros juntos, dar respuesta honesta y sugerir alternativa
    if df_res.empty:
        filtros_txt = []
        if entidades_detectadas:
            filtros_txt.append(", ".join(entidades_detectadas))
        if comercios_detectados:
            filtros_txt.append(", ".join(c.capitalize() for c in comercios_detectados))
        if dia_buscado:
            filtros_txt.append(f"los días {dia_buscado}")
        desc = " + ".join(filtros_txt) if filtros_txt else "esa búsqueda"
        return (
            f"No encontré promociones activas que combinen exactamente **{desc}** en la base actual.\\n\\n"
            f"💡 *Tip:* Probá consultar sin especificar el comercio (ej. *'¿Qué tengo con Banco Macro en súper?'*) o revisá **Cuenta DNI** los sábados para carnicerías."
        )

    df_res = df_res.sort_values(by=["porcentaje", "tope_reintegro"], ascending=[False, False])
    total = len(df_res)

    # Resumir días clave si preguntó "cuándo"
    dias_unicos = []
    for d_str in df_res["dias_semana"].dropna():
        for parte in str(d_str).split(","):
            p_clean = parte.strip()
            if p_clean and p_clean not in dias_unicos:
                dias_unicos.append(p_clean)

    encabezado_dias = f"📅 **Días disponibles:** {', '.join(dias_unicos)}\\n\\n" if ("cuando" in q or "cuándo" in q or "qué día" in q or "que dia" in q) else ""

    lineas = [f"Encontré **{total}** {'opción vigente' if total == 1 else 'opciones vigentes'}:\\n", encabezado_dias]
    for _, r in df_res.head(5).iterrows():
        pct = f"{int(r['porcentaje'])}% OFF" if r["porcentaje"] > 0 else "Beneficio"
        cuotas = f" + {int(r['cuotas_sin_interes'])} cuotas s/int" if r.get("cuotas_sin_interes", 0) > 0 else ""
        tope = f"Tope ${int(r['tope_reintegro']):,}".replace(",", ".") if r["tope_reintegro"] > 0 else "Sin tope"
        lineas.append(
            f"- **{r['entidad']}** ({r['segmento']}): **{pct}{cuotas}** en *{r['comercio']}*\\n"
            f"  - **Cuándo:** {r['dias_semana']} · **{tope}** ({r['frecuencia_tope']})\\n"
            f"  - **Cómo pagar:** {r['medio_pago']} ({r['estado_acumulable']})"
        )

    if total > 5:
        lineas.append(f"\\n*Mostrando las 5 mejores de {total} coincidencias.*")

    return "\\n".join(lineas)
'''

# Reemplazar la función responder_consulta_promos existente
pattern_func = re.compile(r"def responder_consulta_promos\(.*?\n(?=# =|def |if __name__|with st\.)", re.S)
assert pattern_func.search(code), "No se encontró responder_consulta_promos en app_promos.py"
code = pattern_func.sub(nuevo_motor_chat + "\n\n", code, count=1)

# 3. Corregir el HTML indentado del encabezado del popover para que no se muestre código crudo
old_popover_header = '''    st.markdown(f"""
    <div style="display:flex; align-items:center; gap:10px; padding-bottom:8px; margin-bottom:8px; border-bottom:1px solid {BORDER_CARD};">
        {svg_comic_bubble}
        <div>
            <div style="font-weight:700; font-size:0.95rem; color:{TEXT_PRIMARY};">Asistente · Paseo de Beneficios</div>
            <div style="font-size:0.74rem; color:{TEXT_SECONDARY};">Consultá en palabras simples</div>
        </div>
    </div>
    """, unsafe_allow_html=True)'''

new_popover_header = '''    st.markdown(
        f'<div style="display:flex; align-items:center; gap:10px; padding-bottom:8px; margin-bottom:8px; border-bottom:1px solid {BORDER_CARD};">'
        f'{svg_comic_bubble}'
        f'<div>'
        f'<div style="font-weight:700; font-size:0.95rem; color:{TEXT_PRIMARY};">Asistente · Paseo de Beneficios</div>'
        f'<div style="font-size:0.74rem; color:{TEXT_SECONDARY};">Consultá en palabras simples</div>'
        f'</div>'
        f'</div>',
        unsafe_allow_html=True
    )'''

assert old_popover_header in code, "No se encontró el encabezado del popover"
code = code.replace(old_popover_header, new_popover_header, 1)

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("app_promos.py", doraise=True)
print("✅ Chatbot corregido (filtros AND, encabezado limpio y sin leyenda 'Press Enter to submit form').")
