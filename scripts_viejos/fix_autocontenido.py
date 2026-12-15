with open("app_promos.py", "r") as f:
    code = f.read()

motor_embebido = '''import re

def _seleccionar_contexto_relevante(pregunta: str, df_all, dia_hoy: str):
    q = pregunta.lower()
    df = df_all.copy()
    dias_es = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]

    dia_objetivo = None
    for d in dias_es:
        d_sin_tilde = d.lower().replace("é", "e").replace("á", "a")
        if d.lower() in q or d_sin_tilde in q:
            dia_objetivo = d
            break
    if not dia_objetivo and any(w in q for w in ["hoy", "ahora", "este dia", "este día"]):
        dia_objetivo = dia_hoy

    if dia_objetivo:
        df_dia = df[df["dias_semana"].str.contains(dia_objetivo, case=False, na=False)]
        if not df_dia.empty:
            df = df_dia

    stop = {
        "tengo", "donde", "dónde", "como", "cómo", "cual", "cuál", "cuales", "cuáles",
        "para", "conviene", "descuento", "descuentos", "promo", "promos", "promocion",
        "promociones", "tarjeta", "tarjetas", "banco", "bancos", "comprar", "pagar", "quiero"
    }
    palabras = [w for w in re.findall(r"[a-záéíóúñ0-9]+", q) if len(w) >= 4 and w not in stop]

    if palabras:
        mask = False
        for p in palabras:
            m_col = (
                df["entidad"].str.lower().str.contains(p, na=False) |
                df["rubro"].str.lower().str.contains(p, na=False) |
                df["comercio"].str.lower().str.contains(p, na=False) |
                df["segmento"].str.lower().str.contains(p, na=False) |
                df["medio_pago"].str.lower().str.contains(p, na=False) |
                df["vigencia_detalle"].str.lower().str.contains(p, na=False)
            )
            mask = mask | m_col
        df_match = df[mask]
        if not df_match.empty:
            df = df_match

    df = df.sort_values(by=["porcentaje", "cuotas_sin_interes", "tope_reintegro"], ascending=[False, False, False]).head(35)
    return df, dia_objetivo

def _respuesta_local_fallback(df_sub, dia_objetivo: str) -> str:
    if df_sub.empty:
        return (
            "No encontré promociones exactas con esos términos en la base actual. "
            "Probá indicándome el nombre de tu banco (*Macro*, *Galicia*, *Provincia*, *Nación*, *Mercado Pago*) "
            "o el rubro (*supermercados*, *farmacias*, *nafta*, *electro*, *ropa*)."
        )
    encabezado = f"Encontré **{len(df_sub)} opciones** vigentes"
    if dia_objetivo:
        encabezado += f" para el **{dia_objetivo}**"
    encabezado += ":\\n\\n"
    lineas = []
    for _, r in df_sub.head(8).iterrows():
        tope_txt = f"tope **${int(r['tope_reintegro']):,}** ({r['frecuencia_tope']})".replace(",", ".") if r["tope_reintegro"] > 0 else "sin tope informado"
        cuotas_txt = f" + **{int(r['cuotas_sin_interes'])} cuotas s/int**" if r["cuotas_sin_interes"] > 0 else ""
        lineas.append(
            f"• **{r['entidad']}** ({r['segmento']}): **{int(r['porcentaje'])}% OFF**{cuotas_txt} en **{r['comercio']}** "
            f"({r['rubro']}) — Días: *{r['dias_semana']}* — Medio: {r['medio_pago']} ({tope_txt})."
        )
    return encabezado + "\\n".join(lineas)

def responder_consulta_promos(pregunta: str, df_all, dia_hoy: str) -> str:
    df_sub, dia_objetivo = _seleccionar_contexto_relevante(pregunta, df_all, dia_hoy)
    api_key = ""
    try:
        api_key = st.secrets.get("ANTHROPIC_API_KEY", "")
    except Exception:
        pass
    if not api_key:
        api_key = os.environ.get("ANTHROPIC_API_KEY", "")

    if not api_key or df_sub.empty:
        return _respuesta_local_fallback(df_sub, dia_objetivo)

    registros = []
    for _, r in df_sub.iterrows():
        registros.append(
            f"- Entidad: {r['entidad']} | Segmento: {r['segmento']} | Rubro: {r['rubro']} | "
            f"Comercios: {r['comercio']} | Días: {r['dias_semana']} | Descuento: {int(r['porcentaje'])}% | "
            f"Tope: ${int(r['tope_reintegro'])} ({r['frecuencia_tope']}) | Cuotas s/int: {int(r['cuotas_sin_interes'])} | "
            f"Medio pago: {r['medio_pago']} | Detalle: {r['vigencia_detalle']}"
        )
    contexto_bd = "\\n".join(registros)

    prompt_sistema = (
        f"Sos un asistente amable y claro del 'Radar Central de Beneficios y Descuentos' de Argentina. Hoy es {dia_hoy}. "
        f"Ayudá al usuario a elegir qué descuento o cuotas le conviene usar basándote EXCLUSIVAMENTE en los datos provistos. "
        f"Usá viñetas cortas y resaltá en **negrita** Banco/Billetera, % o cuotas, comercios y medio de pago."
    )
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key)
        resp = client.messages.create(
            model="claude-3-5-haiku-latest",
            max_tokens=750,
            temperature=0.2,
            system=prompt_sistema,
            messages=[{"role": "user", "content": f"Pregunta: \\"{pregunta}\\"\\n\\nPromociones vigentes:\\n{contexto_bd}"}],
        )
        return resp.content[0].text
    except Exception:
        return _respuesta_local_fallback(df_sub, dia_objetivo)
'''

code = code.replace("from chatbot_promos import responder_consulta_promos", motor_embebido)

with open("app_promos.py", "w") as f:
    f.write(code)
print("✅ Motor del asistente embebido directamente en app_promos.py.")
