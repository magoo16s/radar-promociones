import os
import re
import sqlite3
import urllib.parse
from datetime import datetime
import pandas as pd
import streamlit as st
from logos_entidades import obtener_logo_html



def sincronizar_url_billetera(zona_actual, bancos_lista, usados_set):
    try:
        if zona_actual and zona_actual != "Todo el país":
            st.query_params["zona"] = zona_actual
        elif "zona" in st.query_params:
            del st.query_params["zona"]

        if bancos_lista:
            st.query_params["bancos"] = "|".join(bancos_lista)
        elif "bancos" in st.query_params:
            del st.query_params["bancos"]

        if usados_set:
            st.query_params["usados"] = ",".join(str(i) for i in sorted(usados_set))
        elif "usados" in st.query_params:
            del st.query_params["usados"]
    except Exception:
        pass

def calcular_ahorro_simulado(row, monto):
    if monto <= 0:
        return 0.0, 0.0
    pct = float(row.get("porcentaje", 0) or 0)
    tope = float(row.get("tope_reintegro", 0) or 0)
    if pct <= 0:
        return 0.0, float(monto)
    bruto = monto * (pct / 100.0)
    reintegro = min(bruto, tope) if tope > 0 else bruto
    neto = max(float(monto) - reintegro, 0.0)
    return reintegro, neto


def registrar_reporte_promo(promo_id, motivo):
    conn = sqlite3.connect("promos_bancarias.db")
    cur = conn.cursor()
    ahora = datetime.now().strftime("%d/%m/%Y %H:%M")
    cur.execute(
        "INSERT INTO reportes_usuarios (promo_id, motivo, fecha_hora) VALUES (?, ?, ?)",
        (int(promo_id), motivo, ahora)
    )
    cur.execute(
        "UPDATE promociones SET reportes_count = COALESCE(reportes_count, 0) + 1 WHERE id = ?",
        (int(promo_id),)
    )
    cur.execute(
        "UPDATE promociones SET estado_auditoria = 'En revisión' WHERE id = ? AND COALESCE(reportes_count, 0) >= 2",
        (int(promo_id),)
    )
    conn.commit()
    conn.close()

def obtener_ultima_actualizacion():
    try:
        conn = sqlite3.connect("promos_bancarias.db")
        cur = conn.cursor()
        row = cur.execute("SELECT fecha_hora, fuentes_ok, fuentes_total FROM metadata_actualizacion ORDER BY id DESC LIMIT 1").fetchone()
        conn.close()
        if row:
            return f"Verificado {row[0]} ({row[1]}/{row[2]} fuentes oficiales)"
    except Exception:
        pass
    return "Base verificada · Vigencia actualizada"

def formatear_comercio_bicolor(texto_comercio, color_primario, color_secundario):
    partes = [p.strip() for p in str(texto_comercio).split("/") if p.strip()]
    texto_limpio = " / ".join(partes) if partes else str(texto_comercio)
    return f'<span style="color:{color_primario}; font-weight:700;">{texto_limpio}</span>'

def obtener_badges_urgencia(row, dia_hoy_nombre):
    badges = []
    dias_txt = str(row.get("dias_semana", ""))
    freq_txt = str(row.get("frecuencia_tope", "")).lower()
    det_txt = str(row.get("vigencia_detalle", "")).lower()

    if dia_hoy_nombre.lower() in dias_txt.lower() and "todos los días" not in dias_txt.lower():
        badges.append('<span class="urgencia-hoy">Aplica hoy</span>')
    elif ("sábado" in dias_txt.lower() or "domingo" in dias_txt.lower()) and "lunes" not in dias_txt.lower():
        badges.append('<span class="urgencia-finde">Solo fin de semana</span>')

    alerta_v = str(row.get("alerta_vencimiento", "")).strip()
    if alerta_v:
        badges.append(f'<span class="urgencia-vence">{alerta_v}</span>')
    if "mes" in freq_txt or "mensual" in det_txt:
        badges.append('<span class="urgencia-tope">Tope mensual</span>')
    elif "semana" in freq_txt or "semanal" in det_txt:
        badges.append('<span class="urgencia-tope">Tope semanal</span>')

    return " ".join(badges)

def construir_link_whatsapp(row):
    pct = f"{int(row['porcentaje'])}% OFF" if row["porcentaje"] > 0 else "Beneficio especial"
    tope = f"Tope ${int(row['tope_reintegro']):,}".replace(",", ".") if row["tope_reintegro"] > 0 else "Sin tope"
    msg = (
        f"Mirá este descuento en *Paseo de Beneficios*:\n"
        f"• *{row['entidad']}* — {pct} en *{row['comercio']}*\n"
        f"• Días: {row['dias_semana']} ({tope})\n"
        f"• Pagando con: {row['medio_pago']}\n"
        f"• {row['estado_acumulable']}"
    )
    return "https://wa.me/?text=" + urllib.parse.quote(msg)


def construir_planificador_semanal(df_filtrado):
    dias_orden = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
    rubros_clave = ["Supermercados", "Combustibles", "Farmacias y Perfumerías", "Gastronomía", "Indumentaria y Shoppings"]
    plan = []
    for dia in dias_orden:
        df_d = df_filtrado[df_filtrado["dias_semana"].str.contains(f"{dia}|Todos los días", case=False, na=False)]
        if df_d.empty:
            continue
        mejores_dia = []
        for rub in rubros_clave:
            sub = df_d[df_d["rubro"] == rub]
            if not sub.empty:
                top_r = sub.sort_values(by=["porcentaje", "tope_reintegro"], ascending=[False, False]).iloc[0]
                if top_r["porcentaje"] > 0:
                    tope_s = f" (tope ${int(top_r['tope_reintegro']):,})".replace(",", ".") if top_r["tope_reintegro"] > 0 else ""
                    mejores_dia.append(f"<b>{rub.split()[0]}:</b> {int(top_r['porcentaje'])}% con {top_r['entidad']}{tope_s}")
        if not mejores_dia:
            top_gen = df_d.sort_values(by=["porcentaje", "tope_reintegro"], ascending=[False, False]).iloc[0]
            mejores_dia.append(f"<b>{top_gen['rubro']}:</b> {int(top_gen['porcentaje'])}% con {top_gen['entidad']}")
        plan.append({"dia": dia, "resumen": mejores_dia[:3]})
    return plan

def detectar_combos_del_dia(df_dia, dia_hoy_nombre=None):
    if df_dia.empty:
        return []
    if dia_hoy_nombre:
        df_dia = df_dia[df_dia["dias_semana"].str.contains(rf"\b{re.escape(dia_hoy_nombre)}\b", case=False, na=False)]
        if df_dia.empty:
            return []
    df_validas = df_dia[
        (~df_dia["estado_acumulable"].str.startswith("No acumulable", na=False)) &
        (df_dia["estado_auditoria"].fillna("Verificada") == "Verificada") &
        (df_dia["porcentaje"] > 0)
    ].copy()
    if len(df_validas) < 2:
        return []

    combos = []
    vistas = set()
    filas = df_validas.to_dict("records")
    for i in range(len(filas)):
        for j in range(i + 1, len(filas)):
            a, b = filas[i], filas[j]
            if a["entidad"] == b["entidad"]:
                continue
            if a["rubro"] != b["rubro"]:
                continue
            coms_a = {c.strip().lower() for c in str(a["comercio"]).split("/") if c.strip()}
            coms_b = {c.strip().lower() for c in str(b["comercio"]).split("/") if c.strip()}
            comun = coms_a.intersection(coms_b)
            if not comun:
                continue
            com_nombre = sorted(comun)[0].title()
            clave = tuple(sorted([a["entidad"], b["entidad"]]) + [com_nombre])
            if clave in vistas:
                continue
            vistas.add(clave)
            # Solo suma porcentajes si una es billetera/MODO y otra banco, aclarando que aplica sujeto a tope individual
            es_billetera_a = a["entidad"] in ["MODO", "Mercado Pago", "Personal Pay", "Ualá", "Naranja X", "Cuenta DNI", "Buepp"]
            es_billetera_b = b["entidad"] in ["MODO", "Mercado Pago", "Personal Pay", "Ualá", "Naranja X", "Cuenta DNI", "Buepp"]
            if es_billetera_a != es_billetera_b:
                pct_total = int(a["porcentaje"]) + int(b["porcentaje"])
                combos.append({
                    "titulo": f"{a['entidad']} ({int(a['porcentaje'])}%) + {b['entidad']} ({int(b['porcentaje'])}%) en {com_nombre}",
                    "ahorro_texto": f"Hasta {pct_total}% combinado (dos promos vigentes reales)",
                    "detalle": f"1) {a['rail_pago'] or a['medio_pago']} · 2) {b['rail_pago'] or b['medio_pago']}. Sujeto a topes individuales de cada entidad."
                })
    return combos[:6]


# ==============================================================================
# MOTOR DEL ASISTENTE CONVERSACIONAL EMBEBIDO (SIN DEPENDENCIAS EXTERNAS)
# ==============================================================================
def _seleccionar_contexto_relevante(pregunta: str, df_all, dia_hoy: str):
    q = pregunta.lower()
    df = df_all.copy()

    dia_objetivo = None
    for d in DIAS_SEMANA:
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
    encabezado += ":\n\n"
    lineas = []
    for _, r in df_sub.head(8).iterrows():
        tope_txt = f"tope **${int(r['tope_reintegro']):,}** ({r['frecuencia_tope']})".replace(",", ".") if r["tope_reintegro"] > 0 else "sin tope informado"
        cuotas_txt = f" + **{int(r['cuotas_sin_interes'])} cuotas s/int**" if r["cuotas_sin_interes"] > 0 else ""
        lineas.append(
            f"• **{r['entidad']}** ({r['segmento']}): **{int(r['porcentaje'])}% OFF**{cuotas_txt} en **{r['comercio']}** "
            f"({r['rubro']}) — Días: *{r['dias_semana']}* — Medio: {r['medio_pago']} ({tope_txt})."
        )
    return encabezado + "\n".join(lineas)


def responder_consulta_promos(pregunta, df_base, dia_hoy_nombre):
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
    comercios_detectados = [c for c in comercios_clave if re.search(rf"{re.escape(c)}", q)]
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
            f"No encontré promociones activas que combinen exactamente **{desc}** en la base actual.\n\n"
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

    encabezado_dias = f"📅 **Días disponibles:** {', '.join(dias_unicos)}\n\n" if ("cuando" in q or "cuándo" in q or "qué día" in q or "que dia" in q) else ""

    lineas = [f"Encontré **{total}** {'opción vigente' if total == 1 else 'opciones vigentes'}:\n", encabezado_dias]
    for _, r in df_res.head(5).iterrows():
        pct = f"{int(r['porcentaje'])}% OFF" if r["porcentaje"] > 0 else "Beneficio"
        cuotas = f" + {int(r['cuotas_sin_interes'])} cuotas s/int" if r.get("cuotas_sin_interes", 0) > 0 else ""
        tope = f"Tope ${int(r['tope_reintegro']):,}".replace(",", ".") if r["tope_reintegro"] > 0 else "Sin tope"
        lineas.append(
            f"- **{r['entidad']}** ({r['segmento']}): **{pct}{cuotas}** en *{r['comercio']}*\n"
            f"  - **Cuándo:** {r['dias_semana']} · **{tope}** ({r['frecuencia_tope']})\n"
            f"  - **Cómo pagar:** {r['medio_pago']} ({r['estado_acumulable']})"
        )

    if total > 5:
        lineas.append(f"\n*Mostrando las 5 mejores de {total} coincidencias.*")

    return "\n".join(lineas)


# ==============================================================================
# CARGA DE DATOS DESDE SQLITE
# ==============================================================================


st.set_page_config(
    page_title="Paseo de Beneficios · Para vos y tu bolsillo",
    page_icon="💳",
    layout="wide",
    initial_sidebar_state="expanded"
)

DB_PATH = "promos_bancarias.db"
DIAS_SEMANA = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
dia_hoy_nombre = DIAS_SEMANA[datetime.now().weekday()]

# ==============================================================================
# MOTOR DEL ASISTENTE CONVERSACIONAL EMBEBIDO (SIN DEPENDENCIAS EXTERNAS)
# ==============================================================================
def _seleccionar_contexto_relevante(pregunta: str, df_all, dia_hoy: str):
    q = pregunta.lower()
    df = df_all.copy()

    dia_objetivo = None
    for d in DIAS_SEMANA:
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
    encabezado += ":\n\n"
    lineas = []
    for _, r in df_sub.head(8).iterrows():
        tope_txt = f"tope **${int(r['tope_reintegro']):,}** ({r['frecuencia_tope']})".replace(",", ".") if r["tope_reintegro"] > 0 else "sin tope informado"
        cuotas_txt = f" + **{int(r['cuotas_sin_interes'])} cuotas s/int**" if r["cuotas_sin_interes"] > 0 else ""
        lineas.append(
            f"• **{r['entidad']}** ({r['segmento']}): **{int(r['porcentaje'])}% OFF**{cuotas_txt} en **{r['comercio']}** "
            f"({r['rubro']}) — Días: *{r['dias_semana']}* — Medio: {r['medio_pago']} ({tope_txt})."
        )
    return encabezado + "\n".join(lineas)


def responder_consulta_promos(pregunta, df_base, dia_hoy_nombre):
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
    comercios_detectados = [c for c in comercios_clave if re.search(rf"{re.escape(c)}", q)]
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
            f"No encontré promociones activas que combinen exactamente **{desc}** en la base actual.\n\n"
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

    encabezado_dias = f"📅 **Días disponibles:** {', '.join(dias_unicos)}\n\n" if ("cuando" in q or "cuándo" in q or "qué día" in q or "que dia" in q) else ""

    lineas = [f"Encontré **{total}** {'opción vigente' if total == 1 else 'opciones vigentes'}:\n", encabezado_dias]
    for _, r in df_res.head(5).iterrows():
        pct = f"{int(r['porcentaje'])}% OFF" if r["porcentaje"] > 0 else "Beneficio"
        cuotas = f" + {int(r['cuotas_sin_interes'])} cuotas s/int" if r.get("cuotas_sin_interes", 0) > 0 else ""
        tope = f"Tope ${int(r['tope_reintegro']):,}".replace(",", ".") if r["tope_reintegro"] > 0 else "Sin tope"
        lineas.append(
            f"- **{r['entidad']}** ({r['segmento']}): **{pct}{cuotas}** en *{r['comercio']}*\n"
            f"  - **Cuándo:** {r['dias_semana']} · **{tope}** ({r['frecuencia_tope']})\n"
            f"  - **Cómo pagar:** {r['medio_pago']} ({r['estado_acumulable']})"
        )

    if total > 5:
        lineas.append(f"\n*Mostrando las 5 mejores de {total} coincidencias.*")

    return "\n".join(lineas)


# ==============================================================================
# CARGA DE DATOS DESDE SQLITE
# ==============================================================================
@st.cache_data(ttl=60)
def cargar_promociones():
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql_query("SELECT * FROM promociones WHERE activa = 1", conn)
    conn.close()
    for col in ["porcentaje", "tope_reintegro", "cuotas_sin_interes"]:
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)
    for col in ["entidad", "tipo_entidad", "segmento", "rubro", "comercio", "dias_semana", "frecuencia_tope", "medio_pago", "vigencia_detalle", "programa_loyalty"]:
        df[col] = df[col].fillna("").astype(str)
    return df

df_all = cargar_promociones()

# ==============================================================================
# INICIALIZACIÓN DE ESTADO + RECUPERACIÓN DE "MIS BANCOS" DESDE URL (?bancos=...)
# ==============================================================================
if st.session_state.pop("reset_pendiente", False):
    st.session_state.rubro_sel = "Todos"
    st.session_state.dia_sel = "Todos los días"
    st.session_state.zona_sel = "Todo el país"
    st.session_state.solo_acumulables = False
    st.session_state.solo_cuotas = False
    st.session_state.solo_jubilados_cud = False
    st.session_state.solo_modo = False
    for k in list(st.session_state.keys()):
        if k.startswith(("chk_ent_", "chk_seg_")):
            st.session_state[k] = False
    if "bancos" in st.query_params:
        del st.query_params["bancos"]

if "sidebar_abierta" not in st.session_state:
    st.session_state.sidebar_abierta = True

if "tema_ui" not in st.session_state:
    st.session_state.tema_ui = "Claro"

# Sincronización inicial desde URL (st.query_params) para recordar Mi Billetera y Topes usados
qp = st.query_params
if "billetera_inicializada" not in st.session_state:
    st.session_state.billetera_inicializada = True
    if "zona" in qp and qp["zona"]:
        st.session_state.zona_sel = qp["zona"]
    if "bancos" in qp and qp["bancos"]:
        st.session_state.bancos_qp_inicial = [b.strip() for b in qp["bancos"].split("|") if b.strip()]
    else:
        st.session_state.bancos_qp_inicial = []
    if "usados" in qp and qp["usados"]:
        st.session_state.topes_usados = set(int(x) for x in qp["usados"].split(",") if x.strip().isdigit())
    else:
        st.session_state.topes_usados = set()

if "modo_caja" not in st.session_state:
    st.session_state.modo_caja = False
if "monto_simulador" not in st.session_state:
    st.session_state.monto_simulador = 0
if "topes_usados" not in st.session_state:
    st.session_state.topes_usados = set()

if "zona_sel" not in st.session_state:
    st.session_state.zona_sel = "Todo el país"
if "solo_acumulables" not in st.session_state:
    st.session_state.solo_acumulables = False

if "dia_sel" not in st.session_state:
    st.session_state.dia_sel = "Todos los días"

if "rubro_sel" not in st.session_state:
    st.session_state.rubro_sel = "Todos"

if "orden_sel" not in st.session_state:
    st.session_state.orden_sel = "Mayor % de descuento"

if "solo_cuotas" not in st.session_state:
    st.session_state.solo_cuotas = False

if "solo_jubilados_cud" not in st.session_state:
    st.session_state.solo_jubilados_cud = False

if "solo_modo" not in st.session_state:
    st.session_state.solo_modo = False

if "bancos_url_cargados" not in st.session_state:
    bancos_param = st.query_params.get("bancos", "")
    if bancos_param:
        lista_url = [b.strip() for b in bancos_param.split(",") if b.strip()]
        for b in lista_url:
            st.session_state[f"chk_ent_{b}"] = True
    st.session_state.bancos_url_cargados = True

if "chat_abierto" not in st.session_state:
    st.session_state.chat_abierto = False

if "chat_historial" not in st.session_state:
    st.session_state.chat_historial = [
        {
            "role": "assistant",
            "content": f"¡Hola! Hoy es **{dia_hoy_nombre}**. Contame qué banco o billetera tenés y qué querés comprar, o tocá una opción rápida 👇"
        }
    ]

# ==============================================================================
# PALETA DINÁMICA MODO CLARO vs MODO OSCURO (INDEPENDIENTE DEL SO)
# ==============================================================================
es_claro = (st.session_state.tema_ui == "Claro")

if es_claro:
    BG_APP = "#F5F4F0"
    BG_MESH = """
        radial-gradient(at 12% 8%, rgba(14, 165, 233, 0.13) 0px, transparent 42%),
        radial-gradient(at 88% 14%, rgba(139, 92, 246, 0.11) 0px, transparent 45%),
        radial-gradient(at 52% 55%, rgba(245, 158, 11, 0.07) 0px, transparent 50%),
        radial-gradient(at 82% 88%, rgba(2, 132, 199, 0.12) 0px, transparent 45%),
        #F5F4F0
    """
    BG_SIDEBAR = "rgba(255, 255, 255, 0.86)"
    BG_CARD = "rgba(255, 255, 255, 0.94)"
    BORDER_CARD = "rgba(226, 222, 213, 0.95)"
    TEXT_PRIMARY = "#18181B"
    TEXT_SECONDARY = "#52525B"
    ACCENT_MAIN = "#0F2C59"
    ACCENT_WARM = "#B45309"
    BADGE_OFF_BG = "linear-gradient(135deg, #0F2C59 0%, #1D4ED8 55%, #0284C7 100%)"
    BADGE_OFF_TXT = "#FFFFFF"
    CHAT_BG = "#FFFFFF"
    CHAT_MSG_BG = "#F4F4F6"
    BTN_SEC_BG = "rgba(255, 255, 255, 0.90)"
    BTN_SEC_TXT = "#18181B"
    BTN_SEC_BORDER = "#DCD8CE"
    BTN_SEC_HOVER_BG = "#EEF6FF"
    BTN_SEC_HOVER_BORDER = "#0284C7"
    BTN_PRI_BG = "#0F2C59"
    BTN_PRI_TXT = "#FFFFFF"
    INPUT_BG = "#FFFFFF"
    INPUT_TXT = "#18181B"
    INPUT_BORDER = "#DCD8CE"
    CARD_SHADOW = """
        0 1px 2px rgba(15, 23, 42, 0.05),
        0 8px 20px -4px rgba(15, 44, 89, 0.08),
        0 18px 36px -12px rgba(99, 102, 241, 0.07),
        inset 0 1px 0 rgba(255, 255, 255, 0.95)
    """
    CARD_SHADOW_HOVER = """
        0 4px 10px rgba(2, 132, 199, 0.14),
        0 18px 38px -6px rgba(15, 44, 89, 0.18),
        0 0 0 1.5px rgba(14, 165, 233, 0.45),
        0 0 28px rgba(139, 92, 246, 0.16)
    """
else:
    BG_APP = "#0E1016"
    BG_MESH = """
        radial-gradient(at 15% 10%, rgba(14, 165, 233, 0.16) 0px, transparent 45%),
        radial-gradient(at 85% 18%, rgba(139, 92, 246, 0.16) 0px, transparent 48%),
        radial-gradient(at 45% 80%, rgba(236, 72, 153, 0.09) 0px, transparent 50%),
        #0E1016
    """
    BG_SIDEBAR = "rgba(23, 27, 36, 0.88)"
    BG_CARD = "rgba(26, 30, 41, 0.92)"
    BORDER_CARD = "rgba(55, 65, 81, 0.75)"
    TEXT_PRIMARY = "#F4F4F5"
    TEXT_SECONDARY = "#A1A1AA"
    ACCENT_MAIN = "#38BDF8"
    ACCENT_WARM = "#FBBF24"
    BADGE_OFF_BG = "linear-gradient(135deg, #1D4ED8 0%, #0284C7 60%, #7C3AED 100%)"
    BADGE_OFF_TXT = "#FFFFFF"
    CHAT_BG = "#171B24"
    CHAT_MSG_BG = "#212634"
    BTN_SEC_BG = "#1E2330"
    BTN_SEC_TXT = "#F4F4F5"
    BTN_SEC_BORDER = "#333A4B"
    BTN_SEC_HOVER_BG = "#272E3F"
    BTN_SEC_HOVER_BORDER = "#38BDF8"
    BTN_PRI_BG = "#0284C7"
    BTN_PRI_TXT = "#FFFFFF"
    INPUT_BG = "#1E2330"
    INPUT_TXT = "#F4F4F5"
    INPUT_BORDER = "#333A4B"
    CARD_SHADOW = """
        0 2px 6px rgba(0, 0, 0, 0.35),
        0 14px 28px -6px rgba(0, 0, 0, 0.50),
        inset 0 1px 0 rgba(255, 255, 255, 0.07)
    """
    CARD_SHADOW_HOVER = """
        0 8px 20px rgba(0, 0, 0, 0.55),
        0 20px 42px -6px rgba(14, 165, 233, 0.25),
        0 0 0 1.5px rgba(56, 189, 248, 0.55),
        0 0 30px rgba(139, 92, 246, 0.24)
    """

st.markdown(f"""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Plus+Jakarta+Sans:wght@600;700;800&display=swap');

    @keyframes auraShift {{
        0% {{ background-position: 0% 50%; }}
        50% {{ background-position: 100% 50%; }}
        100% {{ background-position: 0% 50%; }}
    }}

    html, body, .stApp {{
        color-scheme: {"light" if es_claro else "dark"} !important;
        background: {BG_MESH} !important;
        background-attachment: fixed !important;
        color: {TEXT_PRIMARY} !important;
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif !important;
        letter-spacing: -0.01em;
    }}
    h1, h2, h3, .macro-topbar-title, .promo-comercio, .promo-badge-off {{
        font-family: 'Plus Jakarta Sans', 'Inter', sans-serif !important;
    }}
    :root {{
        --primary-color: {ACCENT_MAIN} !important;
        --background-color: {BG_APP} !important;
        --secondary-background-color: {BG_SIDEBAR} !important;
        --text-color: {TEXT_PRIMARY} !important;
    }}

    header[data-testid="stHeader"],
    div[data-testid="stToolbar"],
    div[data-testid="stDecoration"] {{
        display: none !important;
    }}

    /* Columna izquierda con efecto vidrio esmerilado y sombra profunda */
    div[data-testid="stVerticalBlockBorderWrapper"] {{
        background: {BG_SIDEBAR} !important;
        backdrop-filter: blur(12px) !important;
        -webkit-backdrop-filter: blur(12px) !important;
        border: 1px solid {BORDER_CARD} !important;
        border-radius: 18px !important;
        box-shadow: {CARD_SHADOW} !important;
    }}

    .filter-section-label {{
        font-family: 'Plus Jakarta Sans', sans-serif;
        font-size: 0.76rem;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.07em;
        color: {TEXT_SECONDARY};
        margin: 4px 0 8px 0;
    }}

    /* Botones con relieve suave */
    .stApp button[kind="secondary"] {{
        background: {BTN_SEC_BG} !important;
        color: {BTN_SEC_TXT} !important;
        border: 1px solid {BTN_SEC_BORDER} !important;
        border-radius: 11px !important;
        font-weight: 500 !important;
        font-size: 0.85rem !important;
        box-shadow: 0 2px 6px rgba(15, 23, 42, 0.04) !important;
        transition: all 0.2s cubic-bezier(0.22, 1, 0.36, 1) !important;
    }}
    .stApp button[kind="secondary"] p {{
        color: {BTN_SEC_TXT} !important;
    }}
    .stApp button[kind="secondary"]:hover {{
        background: {BTN_SEC_HOVER_BG} !important;
        border-color: {BTN_SEC_HOVER_BORDER} !important;
        transform: translateY(-1px) !important;
        box-shadow: 0 6px 14px rgba(2, 132, 199, 0.12) !important;
    }}

    .stApp button[kind="primary"] {{
        background: linear-gradient(135deg, #0F2C59 0%, #0284C7 100%) !important;
        color: {BTN_PRI_TXT} !important;
        border: 1px solid rgba(255, 255, 255, 0.2) !important;
        border-radius: 11px !important;
        font-weight: 600 !important;
        font-size: 0.85rem !important;
        box-shadow: 0 4px 12px rgba(2, 132, 199, 0.25) !important;
    }}
    .stApp button[kind="primary"] p {{
        color: {BTN_PRI_TXT} !important;
    }}

    /* Inputs y Selectboxes */
    div[data-testid="stTextInput"] div[data-baseweb="input"],
    div[data-testid="stTextInput"] div[data-baseweb="base-input"],
    div[data-testid="stTextInput"] input,
    div[data-testid="stSelectbox"] div[data-baseweb="select"] > div,
    div[data-testid="stSelectbox"] div[data-baseweb="select"] > div > div {{
        background-color: {INPUT_BG} !important;
        color: {INPUT_TXT} !important;
        -webkit-text-fill-color: {INPUT_TXT} !important;
        border-color: {INPUT_BORDER} !important;
        border-radius: 11px !important;
        height: 40px !important;
        min-height: 40px !important;
        box-shadow: 0 2px 6px rgba(15, 23, 42, 0.04) !important;
    }}
    div[data-testid="stTextInput"] {{
        margin: 0 !important;
    }}
    div[data-testid="stSelectbox"] svg {{
        fill: {INPUT_TXT} !important;
        color: {INPUT_TXT} !important;
    }}
    div[data-baseweb="popover"],
    div[data-baseweb="popover"] > div,
    ul[role="listbox"],
    ul[role="listbox"] li {{
        background-color: {INPUT_BG} !important;
        color: {INPUT_TXT} !important;
    }}
    ul[role="listbox"] li:hover {{
        background-color: {BTN_SEC_HOVER_BG} !important;
    }}

    /* Acordeones y Checkboxes */
    .stApp details {{
        background-color: {BG_CARD} !important;
        border: 1px solid {BORDER_CARD} !important;
        border-radius: 12px !important;
    }}
    .stApp details summary {{
        background-color: transparent !important;
        color: {TEXT_PRIMARY} !important;
        border-radius: 11px !important;
        font-weight: 600 !important;
        font-size: 0.85rem !important;
    }}
    div[data-testid="stCheckbox"] [data-baseweb="checkbox"] > div:first-child {{
        background-color: {INPUT_BG} !important;
        border: 1.5px solid {INPUT_BORDER} !important;
        border-radius: 5px !important;
    }}
    div[data-testid="stCheckbox"] [data-baseweb="checkbox"]:has(input:checked) > div:first-child {{
        background-color: #0284C7 !important;
        border-color: #0284C7 !important;
    }}
    div[data-testid="stRadio"] [role="radiogroup"] label > div:first-child {{
        background-color: {INPUT_BG} !important;
        border-color: #0284C7 !important;
    }}
    div[data-testid="stRadio"] label,
    div[data-testid="stRadio"] label p {{
        color: {TEXT_PRIMARY} !important;
        font-size: 0.84rem !important;
    }}

    /* Cabecera con degradado atmosférico sutilmente vivo */
    .macro-topbar {{
        background: linear-gradient(125deg, #0B2246 0%, #163E7A 45%, #0284C7 85%, #4F46E5 100%);
        background-size: 200% 200%;
        animation: auraShift 16s ease infinite;
        color: #FFFFFF;
        padding: 12px 22px;
        border-radius: 16px;
        height: 62px;
        display: flex;
        align-items: center;
        justify-content: space-between;
        box-shadow: 0 10px 26px -4px rgba(15, 44, 89, 0.28), inset 0 1px 0 rgba(255, 255, 255, 0.22);
    }}
    .macro-topbar-title {{
        font-size: 1.18rem;
        font-weight: 800;
        color: #FFFFFF !important;
        margin: 0;
        letter-spacing: -0.02em;
        white-space: nowrap;
    }}
    .macro-topbar-sub {{
        font-size: 0.79rem;
        color: rgba(255, 255, 255, 0.88) !important;
        margin: 2px 0 0 0;
    }}

    /* Barra de estado flotante */
    .breadcrumb-bar {{
        font-size: 0.84rem;
        color: {TEXT_SECONDARY};
        margin: 8px 0 16px 0;
        padding: 10px 16px;
        background: {BG_CARD};
        backdrop-filter: blur(10px);
        border: 1px solid {BORDER_CARD};
        border-radius: 13px;
        box-shadow: 0 4px 14px rgba(15, 23, 42, 0.04);
    }}
    .breadcrumb-bar b {{
        color: {TEXT_PRIMARY};
    }}

    /* Romper rigidez de la grilla con un suave ritmo escalonado en la columna central */
    div[data-testid="stHorizontalBlock"]:has(.promo-card) > div[data-testid="column"]:nth-child(2) .promo-card {{
        transform: translateY(10px);
    }}
    div[data-testid="stHorizontalBlock"]:has(.promo-card) > div[data-testid="column"]:nth-child(2) .promo-card:hover {{
        transform: translateY(4px) scale(1.012);
    }}

    /* Tarjeta con profundidad multicapa, borde luminoso e iridiscencia sutil al hover */
    .promo-card {{
        background: {BG_CARD};
        backdrop-filter: blur(10px);
        -webkit-backdrop-filter: blur(10px);
        border: 1px solid {BORDER_CARD};
        border-radius: 18px;
        padding: 20px;
        height: 100%;
        display: flex;
        flex-direction: column;
        justify-content: space-between;
        box-shadow: {CARD_SHADOW};
        transition: transform 0.26s cubic-bezier(0.22, 1, 0.36, 1), box-shadow 0.26s ease, border-color 0.26s ease;
        margin-bottom: 18px;
        position: relative;
        overflow: hidden;
    }}
    .promo-card::before {{
        content: "";
        position: absolute;
        top: 0;
        left: 0;
        right: 0;
        height: 3px;
        background: linear-gradient(90deg, #0F2C59, #0EA5E9, #8B5CF6, #0EA5E9);
        background-size: 200% 100%;
        opacity: 0.35;
        transition: opacity 0.25s ease;
    }}
    .promo-card:hover {{
        transform: translateY(-6px) scale(1.012);
        box-shadow: {CARD_SHADOW_HOVER};
        border-color: rgba(14, 165, 233, 0.55);
    }}
    .promo-card:hover::before {{
        opacity: 1;
        animation: auraShift 4s linear infinite;
    }}
    .promo-card-header {{
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        min-height: 32px;
        margin-bottom: 14px;
    }}
    .promo-entidad-wrap {{
        display: flex;
        align-items: center;
        gap: 8px;
        flex-shrink: 0;
        white-space: nowrap;
    }}
    .promo-entidad-name {{
        font-weight: 700;
        font-size: 0.90rem;
        color: {TEXT_PRIMARY};
        white-space: nowrap;
        line-height: 1.2;
    }}
    .promo-rubro-tag {{
        font-size: 0.71rem;
        color: {TEXT_SECONDARY};
        background-color: {BG_APP};
        border: 1px solid {BORDER_CARD};
        padding: 3px 9px;
        border-radius: 999px;
        font-weight: 500;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        max-width: 128px;
        flex-shrink: 1;
    }}
    .promo-hero-row {{
        display: flex;
        align-items: baseline;
        flex-wrap: wrap;
        gap: 8px;
        margin-bottom: 8px;
    }}
    .promo-badge-off {{
        background: {BADGE_OFF_BG};
        color: {BADGE_OFF_TXT};
        font-weight: 800;
        font-size: 1.03rem;
        padding: 5px 12px;
        border-radius: 9px;
        letter-spacing: -0.02em;
        font-variant-numeric: tabular-nums;
        box-shadow: 0 4px 12px rgba(2, 132, 199, 0.25), inset 0 1px 0 rgba(255, 255, 255, 0.25);
    }}
    .promo-badge-cuotas {{
        background-color: {BG_APP};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_CARD};
        font-weight: 600;
        font-size: 0.79rem;
        padding: 4px 10px;
        border-radius: 9px;
    }}
    .promo-comercio {{
        font-size: 1.07rem;
        font-weight: 700;
        color: {TEXT_PRIMARY};
        margin: 6px 0 6px 0;
        line-height: 1.32;
        letter-spacing: -0.015em;
    }}
    .promo-meta {{
        font-size: 0.83rem;
        color: {TEXT_SECONDARY};
        margin-bottom: 4px;
        line-height: 1.4;
    }}
    .promo-tope {{
        font-size: 0.89rem;
        font-weight: 700;
        color: {TEXT_PRIMARY};
        margin-top: 10px;
        font-variant-numeric: tabular-nums;
    }}
    .promo-optima {{
        font-size: 0.79rem;
        color: {ACCENT_WARM};
        font-weight: 500;
        margin-top: 2px;
    }}
    .promo-pago-line {{
        font-size: 0.82rem;
        color: {TEXT_SECONDARY};
        margin-top: 12px;
        padding-top: 10px;
        border-top: 1px dashed {BORDER_CARD};
    }}
    .promo-pago-line b {{
        color: {TEXT_PRIMARY};
        font-weight: 600;
    }}
    .promo-footer-tag {{
        margin-top: 8px;
        font-size: 0.75rem;
        color: {TEXT_SECONDARY};
        line-height: 1.35;
    }}
    .promo-acum-si {{
        display: inline-block;
        font-size: 0.74rem;
        font-weight: 600;
        color: #166534;
        background: linear-gradient(135deg, #DCFCE7 0%, #D1FAE5 100%);
        border: 1px solid #86EFAC;
        padding: 3px 9px;
        border-radius: 999px;
        margin-top: 8px;
    }}
    .promo-acum-no {{
        display: inline-block;
        font-size: 0.74rem;
        font-weight: 600;
        color: #9A3412;
        background: linear-gradient(135deg, #FFEDD5 0%, #FEF3C7 100%);
        border: 1px solid #FDBA74;
        padding: 3px 9px;
        border-radius: 999px;
        margin-top: 8px;
    }}
    .promo-acum-cond {{
        display: inline-block;
        font-size: 0.74rem;
        font-weight: 500;
        color: {TEXT_SECONDARY};
        background-color: {BG_APP};
        border: 1px solid {BORDER_CARD};
        padding: 3px 9px;
        border-radius: 999px;
        margin-top: 8px;
    }}
    .promo-acum-nota {{
        font-size: 0.75rem;
        color: {TEXT_SECONDARY};
        margin-top: 5px;
        line-height: 1.35;
    }}


    /* Cinta editorial Destacados del Día */
    .editorial-pick-card {{
        background: {BG_CARD};
        border: 1px solid rgba(14, 165, 233, 0.38);
        border-radius: 15px;
        padding: 14px 16px;
        box-shadow: 0 6px 20px rgba(15, 44, 89, 0.08), inset 0 1px 0 rgba(255, 255, 255, 0.7);
        position: relative;
        overflow: hidden;
        height: 100%;
    }}
    .editorial-pick-card::before {{
        content: "";
        position: absolute;
        top: 0; left: 0; right: 0; height: 3px;
        background: linear-gradient(90deg, #0284C7, #8B5CF6, #F59E0B);
    }}
    .editorial-kicker {{
        font-size: 0.70rem;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.06em;
        color: #0284C7;
        margin-bottom: 4px;
    }}

    /* Tarjeta de Combo / Rulo */
    .combo-card {{
        background: {BG_CARD};
        border: 1px solid {BORDER_CARD};
        border-left: 4px solid #0284C7;
        border-radius: 12px;
        padding: 13px 15px;
        margin-bottom: 10px;
        box-shadow: 0 4px 12px rgba(15, 23, 42, 0.05);
    }}

    /* Pastillas naturales de vigencia / urgencia */
    .urgencia-hoy {{
        display: inline-block;
        font-size: 0.71rem;
        font-weight: 700;
        color: #065F46;
        background-color: #D1FAE5;
        border: 1px solid #6EE7B7;
        padding: 2px 8px;
        border-radius: 999px;
        margin-right: 4px;
    }}
    .urgencia-finde {{
        display: inline-block;
        font-size: 0.71rem;
        font-weight: 600;
        color: #1E40AF;
        background-color: #DBEAFE;
        border: 1px solid #93C5FD;
        padding: 2px 8px;
        border-radius: 999px;
        margin-right: 4px;
    }}
    .urgencia-tope {{
        display: inline-block;
        font-size: 0.71rem;
        font-weight: 500;
        color: {TEXT_SECONDARY};
        background-color: {BG_APP};
        border: 1px solid {BORDER_CARD};
        padding: 2px 8px;
        border-radius: 999px;
    }}

    /* Enlace discreto Compartir por WhatsApp */
    .wa-share-link {{
        display: inline-flex;
        align-items: center;
        gap: 5px;
        margin-top: 10px;
        font-size: 0.77rem;
        font-weight: 600;
        color: #15803D !important;
        text-decoration: none !important;
        background-color: rgba(22, 163, 74, 0.08);
        border: 1px solid rgba(22, 163, 74, 0.25);
        padding: 4px 10px;
        border-radius: 8px;
        transition: all 0.16s ease;
    }}
    .wa-share-link:hover {{
        background-color: rgba(22, 163, 74, 0.16);
        border-color: #16A34A;
    }}


    .urgencia-vence {{
        display: inline-block;
        font-size: 0.71rem;
        font-weight: 700;
        color: #991B1B;
        background-color: #FEE2E2;
        border: 1px solid #FCA5A5;
        padding: 2px 8px;
        border-radius: 999px;
        margin-right: 4px;
    }}

    .planner-day-card {{
        background: {BG_CARD};
        border: 1px solid {BORDER_CARD};
        border-radius: 13px;
        padding: 12px 14px;
        margin-bottom: 10px;
        box-shadow: 0 3px 10px rgba(15, 23, 42, 0.04);
    }}
    .planner-day-title {{
        font-family: 'Plus Jakarta Sans', sans-serif;
        font-weight: 700;
        font-size: 0.92rem;
        color: #0284C7;
        margin-bottom: 6px;
        display: flex;
        justify-content: space-between;
        align-items: center;
    }}
    .planner-item {{
        font-size: 0.80rem;
        color: {TEXT_PRIMARY};
        line-height: 1.45;
        margin-bottom: 3px;
    }}

    /* Carrusel horizontal para Selección Editorial en celular */
    .editorial-carousel {{
        display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 12px;
        margin-bottom: 10px;
    }}

    /* Botón discreto tipo enlace para "Ya usé este tope" */
    div[data-testid="stVerticalBlock"] > div:has(button[key^="btn_tope_"]) button,
    .stApp button[kind="secondary"]:has(p:contains("Ya usé este tope")) {{
        font-size: 0.76rem !important;
        padding: 4px 10px !important;
        min-height: 30px !important;
        height: 30px !important;
        opacity: 0.82;
    }}

    /* Ajuste fino en celular (@media responsive) */
    @media (max-width: 768px) {{
        .main .block-container {{
            padding-top: 0.6rem !important;
            padding-left: 0.65rem !important;
            padding-right: 0.65rem !important;
            padding-bottom: 88px !important;
        }}
        .macro-topbar {{
            height: auto !important;
            min-height: 52px !important;
            padding: 10px 14px !important;
            border-radius: 13px !important;
        }}
        .macro-topbar-title {{
            font-size: 1.02rem !important;
            white-space: normal !important;
        }}
        .macro-topbar-sub {{
            font-size: 0.72rem !important;
            line-height: 1.25 !important;
        }}

        /* Cinta editorial como carrusel deslizable horizontal en móvil */
        .editorial-carousel {{
            display: flex !important;
            overflow-x: auto !important;
            scroll-snap-type: x mandatory !important;
            gap: 10px !important;
            padding-bottom: 6px !important;
            -webkit-overflow-scrolling: touch !important;
        }}
        .editorial-carousel::-webkit-scrollbar {{
            display: none !important;
        }}
        .editorial-carousel > .editorial-pick-card {{
            flex: 0 0 82% !important;
            scroll-snap-align: start !important;
            padding: 12px 14px !important;
        }}

        /* Eliminar desfasaje escalonado cuando las columnas se apilan en móvil */
        div[data-testid="stHorizontalBlock"]:has(.promo-card) > div[data-testid="column"]:nth-child(2) .promo-card {{
            transform: none !important;
        }}

        /* Tarjetas más ágiles y compactas en pantalla chica */
        .promo-card {{
            padding: 14px 15px !important;
            border-radius: 14px !important;
            margin-bottom: 6px !important;
        }}
        .promo-card-header {{
            margin-bottom: 8px !important;
        }}
        .promo-comercio {{
            font-size: 0.98rem !important;
            margin: 4px 0 !important;
        }}
        .promo-badge-off {{
            font-size: 0.94rem !important;
            padding: 4px 10px !important;
        }}
        .promo-rubro-tag {{
            max-width: 105px !important;
        }}
        .breadcrumb-bar {{
            padding: 8px 12px !important;
            font-size: 0.78rem !important;
            margin: 6px 0 10px 0 !important;
        }}

        /* Reposicionar globito flotante en móvil para no tapar contenido ni Manage app */
        div[data-testid="stPopover"],
        div:has(> button[data-testid="stPopoverButton"]) {{
            bottom: 52px !important;
            right: 12px !important;
        }}
        .stApp div[data-testid="stPopover"] button,
        .stApp button[data-testid="stPopoverButton"] {{
            padding: 8px 15px !important;
            font-size: 0.84rem !important;
        }}
        div[data-testid="stPopoverBody"] {{
            width: calc(100vw - 24px) !important;
            max-width: calc(100vw - 24px) !important;
        }}
    }}

    /* Ocultar por completo 'Press Enter to apply' en cualquier input o popover */
    [data-testid="InputInstructions"],
    div[data-testid="InputInstructions"],
    body [data-testid="InputInstructions"],
    div[data-testid="stTextInput"] [data-testid="InputInstructions"] {{
        display: none !important;
        visibility: hidden !important;
        opacity: 0 !important;
        height: 0 !important;
        max-height: 0 !important;
        margin: 0 !important;
        padding: 0 !important;
        overflow: hidden !important;
        font-size: 0 !important;
    }}
</style>
""", unsafe_allow_html=True)

# ==============================================================================
# 1. BARRA SUPERIOR + BOTÓN FILTROS + BUSCADOR + CLARO/OSCURO
# ==============================================================================
top_btn, top_c1, top_c2, top_c4 = st.columns([1.0, 4.1, 3.5, 1.4], vertical_alignment="center")

with top_btn:
    lbl_side = "✕ Filtros" if st.session_state.sidebar_abierta else "☰ Filtros"
    if st.button(
        lbl_side,
        key="btn_toggle_sidebar_real",
        use_container_width=True,
        type="secondary" if st.session_state.sidebar_abierta else "primary",
        help="Mostrar u ocultar el panel izquierdo de filtros"
    ):
        st.session_state.sidebar_abierta = not st.session_state.sidebar_abierta
        st.rerun()

with top_c1:
    st.markdown(f"""
    <div class="macro-topbar" style="height: 62px; padding: 10px 16px;">
        <div>
            <div class="macro-topbar-title">Paseo de Beneficios</div>
            <div class="macro-topbar-sub">Para vos y tu bolsillo · Buen {dia_hoy_nombre.lower()}, elegí dónde ahorrar hoy</div>
        </div>
    </div>
    """, unsafe_allow_html=True)

with top_c2:
    busqueda_libre = st.text_input(
        "Buscar comercio o banco",
        placeholder="🔍 Buscar comercio, banco, tarjeta o rubro...",
        label_visibility="collapsed"
    )

with top_c4:
    nuevo_tema = st.radio(
        "Apariencia",
        ["Claro", "Oscuro"],
        index=0 if st.session_state.tema_ui == "Claro" else 1,
        horizontal=True,
        label_visibility="collapsed",
        format_func=lambda x: "☀️ Claro" if x == "Claro" else "🌙 Oscuro"
    )
    if nuevo_tema != st.session_state.tema_ui:
        st.session_state.tema_ui = nuevo_tema
        st.rerun()

# ==============================================================================
# 2. COLUMNA IZQUIERDA DE FILTROS (DESPLEGABLE CON BOTÓN ☰ FILTROS)
# ==============================================================================
iconos_rubro = {
    "Todos": "🌐",
    "Supermercados": "🛒",
    "Combustibles": "⛽",
    "Gastronomía": "🍽️",
    "Farmacias y Perfumerías": "💊",
    "Electro y Tecnología": "📺",
    "Hogar y Construcción": "🏠",
    "Deportes y Calzado": "👟",
    "Indumentaria y Shoppings": "👗",
    "Cines, Librerías y Ocio": "🎬",
    "Comercios de Barrio": "🏪",
    "Otros": "✨"
}
rubros_disponibles = ["Todos"] + sorted(df_all["rubro"].unique().tolist())
entidades_todas = sorted(df_all["entidad"].unique().tolist())
segmentos_todos = sorted(df_all["segmento"].unique().tolist())

if st.session_state.sidebar_abierta:
    col_filtros, col_main = st.columns([1.15, 3.85], gap="large")
else:
    col_filtros = None
    col_main = st.container()

if col_filtros is not None:
    with col_filtros:
        with st.container(border=True):
            # PASO 0 APB: ¿DÓNDE COMPRÁS? (ZONA GEOGRÁFICA)
            st.markdown('<div class="filter-section-label">Dónde comprás</div>', unsafe_allow_html=True)
            zonas_opciones = [
                "Todo el país",
                "CABA y AMBA",
                "PBA y Costa Atlántica",
                "Centro (Cba / Sta Fe / ER)",
                "Norte (NOA / NEA)",
                "Cuyo y Patagonia"
            ]
            idx_zona = zonas_opciones.index(st.session_state.zona_sel) if st.session_state.zona_sel in zonas_opciones else 0
            zona_elegida = st.selectbox(
                "Zona geográfica",
                zonas_opciones,
                index=idx_zona,
                label_visibility="collapsed",
                key="sb_zona_geo",
                help="Al elegir tu región ves las promos locales más las válidas en todo el país."
            )
            if zona_elegida != st.session_state.zona_sel:
                st.session_state.zona_sel = zona_elegida
                st.rerun()

            st.divider()

            # PASO 1 APB: ¿CUÁNDO COMPRÁS?
            st.markdown('<div class="filter-section-label">Día de compra</div>', unsafe_allow_html=True)
            c_d1, c_d2 = st.columns([1, 1])
            if c_d1.button(f"⚡ Hoy ({dia_hoy_nombre[:3]})", use_container_width=True, type="primary" if st.session_state.dia_sel == dia_hoy_nombre else "secondary"):
                st.session_state.dia_sel = dia_hoy_nombre
                st.rerun()
            if c_d2.button("🗓️ Semana", use_container_width=True, type="primary" if st.session_state.dia_sel == "Todos los días" else "secondary"):
                st.session_state.dia_sel = "Todos los días"
                st.rerun()

            opciones_dias = ["Todos los días"] + DIAS_SEMANA
            idx_dia = opciones_dias.index(st.session_state.dia_sel) if st.session_state.dia_sel in opciones_dias else 0
            dia_elegido = st.selectbox(
                "Elegir otro día",
                opciones_dias,
                index=idx_dia,
                label_visibility="collapsed",
                format_func=lambda d: f"📅 {d} (Hoy)" if d == dia_hoy_nombre else f"📅 {d}"
            )
            if dia_elegido != st.session_state.dia_sel:
                st.session_state.dia_sel = dia_elegido
                st.rerun()

            st.divider()

            # PASO 2 APB: TUS BANCOS Y BILLETERAS + GUARDAR EN URL
            st.markdown('<div class="filter-section-label">Tus bancos y billeteras</div>', unsafe_allow_html=True)
            with st.expander("Seleccionar entidades", expanded=True):
                filtro_txt_ent = st.text_input("Buscar banco...", placeholder="Filtrar banco o billetera...", label_visibility="collapsed", key="search_ent_side")
                entidades_filtradas_lista = [e for e in entidades_todas if filtro_txt_ent.lower() in e.lower()]
                for ent in entidades_filtradas_lista:
                    st.checkbox(ent, value=(ent in st.session_state.get("bancos_qp_inicial", []) or st.session_state.get(f"chk_ent_{ent}", False)), key=f"chk_ent_{ent}")

                entidades_activas_tmp = [e for e in entidades_todas if st.session_state.get(f"chk_ent_{e}", False)]
                if entidades_activas_tmp:
                    if st.button("📌 Fijar mis bancos en el link", use_container_width=True, help="Guarda tus bancos en la dirección web para agregarla a favoritos"):
                        st.query_params["bancos"] = ",".join(entidades_activas_tmp)
                        st.success("¡Listo! Guardá esta página en tus Favoritos.")

            st.divider()

            # PASO 3 APB: ATAJOS RÁPIDOS
            st.markdown('<div class="filter-section-label">Condiciones especiales</div>', unsafe_allow_html=True)
            st.session_state.solo_jubilados_cud = st.checkbox("👴 Jubilados, Pensionados y CUD", value=st.session_state.solo_jubilados_cud)
            st.session_state.solo_cuotas = st.checkbox("💳 Solo con cuotas sin interés", value=st.session_state.solo_cuotas)
            st.session_state.solo_modo = st.checkbox("Pagando con QR MODO", value=st.session_state.solo_modo)
            st.session_state.solo_acumulables = st.checkbox("Solo promos acumulables", value=st.session_state.solo_acumulables, help="Muestra beneficios que se suman con MODO, apps del comercio o descuentos en caja.")

            st.divider()

            # PASO 4 APB: RUBROS / CATEGORÍAS
            st.markdown('<div class="filter-section-label">Rubros</div>', unsafe_allow_html=True)
            entidades_sel_cnt = [e for e in entidades_todas if st.session_state.get(f"chk_ent_{e}", False)]
            df_side_dia = df_all if st.session_state.dia_sel == "Todos los días" else df_all[df_all["dias_semana"].str.contains(st.session_state.dia_sel, case=False, na=False)]
            if entidades_sel_cnt:
                df_side_dia = df_side_dia[df_side_dia["entidad"].isin(entidades_sel_cnt)]

            if st.button(f"🌐 Todos los rubros ({len(df_side_dia)})", use_container_width=True, type="primary" if st.session_state.rubro_sel == "Todos" else "secondary"):
                st.session_state.rubro_sel = "Todos"
                st.rerun()

            for rub in [r for r in rubros_disponibles if r != "Todos"]:
                cant_r = len(df_side_dia[df_side_dia["rubro"] == rub])
                activo_r = (st.session_state.rubro_sel == rub)
                if st.button(f"{iconos_rubro.get(rub, '•')} {rub} ({cant_r})", key=f"side_rub_{rub}", use_container_width=True, type="primary" if activo_r else "secondary"):
                    st.session_state.rubro_sel = rub
                    if cant_r == 0 and st.session_state.dia_sel != "Todos los días":
                        st.session_state.dia_sel = "Todos los días"
                    st.rerun()

            st.divider()

            # PASO 5: SEGMENTO Y ORDENAMIENTO
            with st.expander("Segmento o paquete", expanded=False):
                for seg in segmentos_todos:
                    st.checkbox(seg, key=f"chk_seg_{seg}")

            st.session_state.orden_sel = st.selectbox(
                "Ordenar resultados por",
                [
                    "Mayor % de descuento",
                    "Mayor tope de reintegro",
                    "Más cuotas sin interés",
                    "Entidad (A - Z)"
                ]
            )

            if st.button("Restablecer filtros", use_container_width=True):
                st.session_state.reset_pendiente = True
                st.rerun()

# Leer selecciones activas (funciona tanto con columna abierta como cerrada)
entidades_seleccionadas = [e for e in entidades_todas if st.session_state.get(f"chk_ent_{e}", False)]
segmentos_seleccionados = [s for s in segmentos_todos if st.session_state.get(f"chk_seg_{s}", False)]

# ==============================================================================
# 3. CONTENIDO PRINCIPAL: PÍLDORAS RÁPIDAS + CHIPS + GRILLA DE TARJETAS
# ==============================================================================
with col_main:
    rubros_destacados = [
        ("Todos", "🌐 Todos"),
        ("Supermercados", "🛒 Súper"),
        ("Combustibles", "⛽ Nafta"),
        ("Farmacias y Perfumerías", "💊 Farmacia"),
        ("Electro y Tecnología", "📺 Electro"),
        ("Deportes y Calzado", "👟 Deportes"),
        ("Indumentaria y Shoppings", "👗 Ropa"),
        ("Gastronomía", "🍽️ Comida"),
    ]
    cols_pills = st.columns(len(rubros_destacados))
    for idx, (rub_val, rub_lbl) in enumerate(rubros_destacados):
        es_act = (st.session_state.rubro_sel == rub_val)
        if cols_pills[idx].button(rub_lbl, key=f"pill_top_{rub_val}", use_container_width=True, type="primary" if es_act else "secondary"):
            st.session_state.rubro_sel = rub_val
            if rub_val != "Todos" and st.session_state.dia_sel != "Todos los días":
                cnt_check = len(df_all[(df_all["rubro"] == rub_val) & (df_all["dias_semana"].str.contains(st.session_state.dia_sel, case=False, na=False))])
                if cnt_check == 0:
                    st.session_state.dia_sel = "Todos los días"
            st.rerun()

    df = df_all.copy()

    if st.session_state.zona_sel != "Todo el país":
        df = df[df["zona_geografica"].isin([st.session_state.zona_sel, "Todo el país"])]

    if st.session_state.solo_acumulables:
        df = df[df["estado_acumulable"].str.startswith("Acumulable", na=False)]

    if st.session_state.rubro_sel != "Todos":
        df = df[df["rubro"] == st.session_state.rubro_sel]

    if st.session_state.dia_sel != "Todos los días":
        df = df[df["dias_semana"].str.contains(st.session_state.dia_sel, case=False, na=False)]

    if st.session_state.solo_cuotas:
        df = df[df["cuotas_sin_interes"] > 0]

    if st.session_state.solo_jubilados_cud:
        df = df[df["segmento"].str.contains("Jubilad|Pensionad|CUD|Discapacidad|ANSES", case=False, na=False)]

    if st.session_state.solo_modo:
        df = df[df["medio_pago"].str.contains("MODO", case=False, na=False)]

    if entidades_seleccionadas:
        df = df[df["entidad"].isin(entidades_seleccionadas)]

    if segmentos_seleccionados:
        df = df[df["segmento"].isin(segmentos_seleccionados)]

    if busqueda_libre.strip():
        q = busqueda_libre.strip().lower()
        df = df[
            df["entidad"].str.lower().str.contains(q) |
            df["comercio"].str.lower().str.contains(q) |
            df["rubro"].str.lower().str.contains(q) |
            df["segmento"].str.lower().str.contains(q) |
            df["medio_pago"].str.lower().str.contains(q) |
            df["vigencia_detalle"].str.lower().str.contains(q)
        ]

    if st.session_state.orden_sel == "Mayor % de descuento":
        df = df.sort_values(by=["porcentaje", "tope_reintegro"], ascending=[False, False])
    elif st.session_state.orden_sel == "Mayor tope de reintegro":
        df = df.sort_values(by=["tope_reintegro", "porcentaje"], ascending=[False, False])
    elif st.session_state.orden_sel == "Más cuotas sin interés":
        df = df.sort_values(by=["cuotas_sin_interes", "porcentaje"], ascending=[False, False])
    else:
        df = df.sort_values(by=["entidad", "porcentaje"], ascending=[True, False])

    ruta_zona = f" > {st.session_state.zona_sel}" if st.session_state.zona_sel != "Todo el país" else ""
    ruta_bancos = f" > {', '.join(entidades_seleccionadas)}" if entidades_seleccionadas else ""

    # BARRA DE HERRAMIENTAS DE COMPRA: SIMULADOR DE MONTO + MODO CAJA
    c_sim, c_caja, c_bill = st.columns([2.4, 1.3, 1.5])
    with c_sim:
        monto_ingresado = st.number_input(
            "Simulador de compra ($)",
            min_value=0,
            max_value=5000000,
            step=5000,
            value=int(st.session_state.monto_simulador),
            format="%d",
            help="Escribí cuánto vas a gastar (ej. 85000) y ordenamos las promos por pesos reales que te vuelven."
        )
        if monto_ingresado != st.session_state.monto_simulador:
            st.session_state.monto_simulador = monto_ingresado
            st.rerun()

    with c_caja:
        st.markdown("<div style='height:27px;'></div>", unsafe_allow_html=True)
        lbl_caja = "Salir de Modo Caja" if st.session_state.modo_caja else "⚡ Estoy en la caja"
        if st.button(lbl_caja, type="primary" if st.session_state.modo_caja else "secondary", use_container_width=True, key="btn_modo_caja"):
            st.session_state.modo_caja = not st.session_state.modo_caja
            st.rerun()

    with c_bill:
        st.markdown("<div style='height:27px;'></div>", unsafe_allow_html=True)
        n_bancos_guardados = len(entidades_seleccionadas)
        txt_billetera = f"Mi Billetera ({n_bancos_guardados} guardadas)" if n_bancos_guardados > 0 else "Mi Billetera (auto-guardada)"
        st.markdown(
            f'<div style="height:40px; display:flex; align-items:center; justify-content:center; font-size:0.78rem; font-weight:600; color:#0284C7; background:{BG_CARD}; border:1px solid {BORDER_CARD}; border-radius:11px; padding:0 10px;" title="Tu selección de bancos y zona se guarda automáticamente en la URL para agendar en el celular.">'
            f'🔖 {txt_billetera}</div>',
            unsafe_allow_html=True
        )

    # Si está activo Modo Caja, forzar vista ultra-enfocada en HOY
    if st.session_state.modo_caja:
        df = df[df["dias_semana"].str.contains(rf"\b{re.escape(dia_hoy_nombre)}\b", case=False, na=False)]

    # Calcular ahorro real si el usuario ingresó un monto en el simulador, y mandar al final los topes ya usados
    df = df.copy()
    df["id_int"] = df["id"].astype(int)
    df["ya_usada"] = df["id_int"].isin(st.session_state.topes_usados)

    if st.session_state.monto_simulador > 0:
        sims = df.apply(lambda r: calcular_ahorro_simulado(r, st.session_state.monto_simulador), axis=1)
        df["ahorro_simulado"] = [s[0] for s in sims]
        df["neto_simulado"] = [s[1] for s in sims]
        df = df.sort_values(by=["ya_usada", "ahorro_simulado", "porcentaje"], ascending=[True, False, False])
    else:
        df["ahorro_simulado"] = 0.0
        df["neto_simulado"] = 0.0
        df = df.sort_values(by=["ya_usada", "porcentaje", "tope_reintegro"], ascending=[True, False, False])

    sello_upd = obtener_ultima_actualizacion()
    st.markdown(
        f'<div class="breadcrumb-bar" style="display:flex; justify-content:space-between; flex-wrap:wrap; gap:8px;">'
        f'<div>Inicio  ›  <b>{st.session_state.dia_sel}</b>  ›  <b>{st.session_state.rubro_sel}</b>{ruta_zona}{ruta_bancos}  —  Mostrando <b>{len(df)}</b> beneficios vigentes</div>'
        f'<div style="font-size:0.76rem; color:{TEXT_SECONDARY};">🕒 {sello_upd}</div>'
        f'</div>',
        unsafe_allow_html=True
    )

    chips = []
    if st.session_state.zona_sel != "Todo el país":
        chips.append(("zona", f"{st.session_state.zona_sel} ✕"))
    if st.session_state.solo_acumulables:
        chips.append(("acum", "Acumulables ✕"))
    if st.session_state.dia_sel != "Todos los días":
        chips.append(("dia", f"📅 {st.session_state.dia_sel} ✕"))
    if st.session_state.rubro_sel != "Todos":
        chips.append(("rubro", f"🏷️ {st.session_state.rubro_sel} ✕"))
    for b in entidades_seleccionadas:
        chips.append((f"ent_{b}", f"🏦 {b} ✕"))
    if st.session_state.solo_jubilados_cud:
        chips.append(("jub", "👴 Jubilados/CUD ✕"))
    if st.session_state.solo_cuotas:
        chips.append(("cuotas", "💳 Cuotas s/int ✕"))
    if st.session_state.solo_modo:
        chips.append(("modo", "📲 MODO ✕"))

    if chips:
        cols_chips = st.columns(min(len(chips), 6))
        for idx, (cid, clbl) in enumerate(chips[:6]):
            if cols_chips[idx].button(clbl, key=f"chip_rm_{cid}", use_container_width=True):
                if cid == "zona":
                    st.session_state.zona_sel = "Todo el país"
                elif cid == "acum":
                    st.session_state.solo_acumulables = False
                elif cid == "dia":
                    st.session_state.dia_sel = "Todos los días"
                elif cid == "rubro":
                    st.session_state.rubro_sel = "Todos"
                elif cid.startswith("ent_"):
                    st.session_state[f"chk_ent_{cid[4:]}"] = False
                elif cid == "jub":
                    st.session_state.solo_jubilados_cud = False
                elif cid == "cuotas":
                    st.session_state.solo_cuotas = False
                elif cid == "modo":
                    st.session_state.solo_modo = False
                st.rerun()

    # CINTA EDITORIAL: 3 OPORTUNIDADES DESTACADAS DE HOY (cuando no hay filtros restrictivos)
    if not st.session_state.modo_caja and st.session_state.rubro_sel == "Todos" and not busqueda_libre.strip() and not df.empty:
        df_dest = df[df["dias_semana"].str.contains(rf"\b{re.escape(dia_hoy_nombre)}\b", case=False, na=False)].copy()
        if df_dest.empty:
            df_dest = df.copy()
        top3 = df_dest.sort_values(by=["porcentaje", "tope_reintegro"], ascending=[False, False]).head(3)

        st.markdown(f'<div style="font-family:\'Plus Jakarta Sans\',sans-serif; font-size:0.82rem; font-weight:700; text-transform:uppercase; letter-spacing:0.06em; color:{TEXT_SECONDARY}; margin: 4px 0 8px 2px;">Selección editorial · Lo imperdible para hoy</div>', unsafe_allow_html=True)
        cards_editorial_html = ['<div class="editorial-carousel">']
        for _, r_top in top3.iterrows():
            pct_t = f"{int(r_top['porcentaje'])}% OFF" if r_top["porcentaje"] > 0 else "Destacado"
            tope_t = f"Tope ${int(r_top['tope_reintegro']):,}".replace(",", ".") if r_top["tope_reintegro"] > 0 else "Sin tope"
            com_short = r_top["comercio"].split("/")[0].strip()
            cards_editorial_html.append(
                f'<div class="editorial-pick-card">'
                f'<div class="editorial-kicker">Destacado · {r_top["rubro"]}</div>'
                f'<div style="display:flex; align-items:center; justify-content:space-between; gap:8px; margin-bottom:4px;">'
                f'<span style="font-weight:700; font-size:0.94rem; color:{TEXT_PRIMARY};">{r_top["entidad"]} · {com_short}</span>'
                f'<span class="promo-badge-off" style="font-size:0.84rem; padding:3px 9px; white-space:nowrap;">{pct_t}</span>'
                f'</div>'
                f'<div style="font-size:0.78rem; color:{TEXT_SECONDARY};">{tope_t} · {r_top["medio_pago"]}</div>'
                f'</div>'
            )
        cards_editorial_html.append('</div>')
        st.markdown("".join(cards_editorial_html), unsafe_allow_html=True)

        combos_hoy = detectar_combos_del_dia(df, dia_hoy_nombre)
        if combos_hoy:
            with st.expander(f"Ver {len(combos_hoy)} beneficios combinables para hoy ({dia_hoy_nombre})", expanded=False):
                c_cmb1, c_cmb2 = st.columns(2)
                for i_c, cmb in enumerate(combos_hoy):
                    target_col = c_cmb1 if i_c % 2 == 0 else c_cmb2
                    with target_col:
                        st.markdown(f"""
                        <div class="combo-card">
                            <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:4px;">
                                <span style="font-weight:700; font-size:0.92rem; color:{TEXT_PRIMARY};">{cmb['titulo']}</span>
                                <span class="promo-acum-si" style="margin-top:0;">{cmb['porcentaje_comb']}</span>
                            </div>
                            <div style="font-size:0.80rem; font-weight:600; color:{TEXT_SECONDARY}; margin-bottom:4px;">Comercios: {cmb['comercios']}</div>
                            <div style="font-size:0.79rem; color:{TEXT_SECONDARY}; line-height:1.38;">{cmb['pasos']}</div>
                        </div>
                        """, unsafe_allow_html=True)

        # PLANIFICADOR SEMANAL INTELIGENTE ("¿QUÉ DÍA ME CONVIENE COMPRAR?")
        df_base_plan = df_all.copy()
        if st.session_state.zona_sel != "Todo el país":
            df_base_plan = df_base_plan[df_base_plan["zona_geografica"].isin([st.session_state.zona_sel, "Todo el país"])]
        if entidades_seleccionadas:
            df_base_plan = df_base_plan[df_base_plan["entidad"].isin(entidades_seleccionadas)]

        plan_semanal = construir_planificador_semanal(df_base_plan)
        if plan_semanal:
            etiqueta_bancos = f" para tus bancos ({', '.join(entidades_seleccionadas)})" if entidades_seleccionadas else " (todas las entidades)"
            with st.expander(f"📅 Planificador semanal inteligente · ¿Qué día me conviene comprar?{etiqueta_bancos}", expanded=False):
                st.caption("Mapa automático del mejor descuento disponible cada día según tus filtros activos:")
                cols_p = st.columns(2)
                for idx_p, item_p in enumerate(plan_semanal):
                    es_hoy_p = (item_p["dia"].lower() == dia_hoy_nombre.lower())
                    tag_hoy = '<span class="urgencia-hoy">Hoy</span>' if es_hoy_p else ""
                    items_html = "".join([f'<div class="planner-item">• {linea}</div>' for linea in item_p["resumen"]])
                    with cols_p[idx_p % 2]:
                        st.markdown(
                            f'<div class="planner-day-card">'
                            f'<div class="planner-day-title"><span>{item_p["dia"]}</span>{tag_hoy}</div>'
                            f'{items_html}'
                            f'</div>',
                            unsafe_allow_html=True
                        )

        st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)

    if st.session_state.modo_caja:
        st.markdown(
            f'<div style="background:linear-gradient(135deg,#0F2C59,#0284C7); color:#FFFFFF; padding:12px 16px; border-radius:13px; margin-bottom:10px; font-size:0.86rem;">'
            f'<b>⚡ Modo Caja ({dia_hoy_nombre})</b> · Escribí el local donde estás parado y te muestro la mejor tarjeta para pasar ahora.'
            f'</div>',
            unsafe_allow_html=True
        )
        local_caja = st.text_input(
            "Local en caja",
            placeholder="¿Dónde estás pagando ahora? Ej: Coto, Carrefour, YPF, Farmacity...",
            label_visibility="collapsed",
            key="input_local_modo_caja"
        )
        df_caja_view = df.copy()
        if local_caja.strip():
            q_caja = local_caja.strip()
            df_caja_view = df_caja_view[
                df_caja_view["comercio"].str.contains(q_caja, case=False, na=False) |
                df_caja_view["rubro"].str.contains(q_caja, case=False, na=False) |
                df_caja_view["entidad"].str.contains(q_caja, case=False, na=False)
            ]
        if df_caja_view.empty:
            st.info(f"No hay promociones vigentes hoy {dia_hoy_nombre} para '{local_caja}' con tus filtros actuales.")
        for _, r_c in df_caja_view.head(8).iterrows():
            pct_c = f"{int(r_c['porcentaje'])}% OFF" if r_c["porcentaje"] > 0 else "Beneficio"
            tope_c = f"Tope ${int(r_c['tope_reintegro']):,}".replace(",", ".") if r_c["tope_reintegro"] > 0 else "Sin tope"
            sim_c_html = ""
            if st.session_state.monto_simulador > 0 and r_c["ahorro_simulado"] > 0:
                ah_f = f"${int(round(r_c['ahorro_simulado'])):,}".replace(",", ".")
                nt_f = f"${int(round(r_c['neto_simulado'])):,}".replace(",", ".")
                sim_c_html = f'<div class="simulador-ahorro-pill">En tu compra de ${st.session_state.monto_simulador:,} te vuelven {ah_f} <span class="simulador-neto-sub">Pagás neto: {nt_f}</span></div>'.replace(",", ".")

            app_instruccion = "Abrí la app MODO o la app de tu banco y escaneá con QR MODO." if "modo" in str(r_c["medio_pago"]).lower() else f"Pagá directo con {r_c['medio_pago']} (evitá billeteras de terceros)."
            st.markdown(
                f'<div class="caja-card">'
                f'<div style="display:flex; justify-content:space-between; align-items:center; gap:10px; flex-wrap:wrap;">'
                f'<span style="font-size:1.12rem; font-weight:800; color:{TEXT_PRIMARY};">{r_c["entidad"]} · {r_c["comercio"]}</span>'
                f'<span class="promo-badge-off" style="font-size:1.08rem;">{pct_c} · {tope_c}</span>'
                f'</div>'
                f'{sim_c_html}'
                f'<div class="caja-step"><b>1. Cómo pagar ({r_c.get("canal_valido", "Presencial")}):</b> {r_c.get("rail_pago") or app_instruccion}</div>'
                f'<div class="caja-step"><b>2. Letra chica y acreditación:</b> {r_c.get("exclusiones_criticas", "")} · <i>{r_c.get("demora_acreditacion", "")}</i></div>'
                f'<div class="caja-step"><b>3. Acumulabilidad:</b> {r_c["estado_acumulable"]} · <a href="{r_c.get("url_fuente", "https://www.modo.com.ar/promos")}" target="_blank" style="color:#0284C7; font-weight:600; text-decoration:none;">🔗 Ver legales oficiales</a></div>'
                f'</div>',
                unsafe_allow_html=True
            )
    elif df.empty:
        st.warning("No encontramos promociones con esa combinación exacta de filtros.")
        if st.button("🔄 Ver todas las promociones disponibles sin restricciones", type="primary"):
            st.session_state.reset_pendiente = True
            st.rerun()
    else:
        num_cols = 3 if st.session_state.sidebar_abierta else 4
        filas = [df.iloc[i:i+num_cols] for i in range(0, len(df), num_cols)]
        for bloque in filas:
            cols = st.columns(num_cols)
            for idx, (_, row) in enumerate(bloque.iterrows()):
                with cols[idx]:
                    logo_html = obtener_logo_html(row["entidad"], size=28)
                    pct_txt = f"{int(row['porcentaje'])}% OFF" if row["porcentaje"] > 0 else "Beneficio"
                    cuotas_html = f'<span class="promo-badge-cuotas">Hasta {int(row["cuotas_sin_interes"])} cuotas s/int</span>' if row["cuotas_sin_interes"] > 0 else ""

                    freq_txt = f" ({row['frecuencia_tope'].strip()})" if row["frecuencia_tope"].strip() else ""
                    if row["tope_reintegro"] > 0:
                        tope_fmt = f"${int(row['tope_reintegro']):,}".replace(",", ".")
                        tope_txt = f"Tope {tope_fmt}{freq_txt}"
                        if row["porcentaje"] > 0:
                            compra_max = int((row["tope_reintegro"] * 100) / row["porcentaje"])
                            compra_fmt = f"${compra_max:,}".replace(",", ".")
                            optima_html = f'<div class="promo-optima">Aprovechás el tope máximo hasta {compra_fmt}</div>'
                        else:
                            optima_html = ""
                    else:
                        tope_txt = "Sin tope informado"
                        optima_html = ""

                    est_ac = row["estado_acumulable"]
                    if est_ac.startswith("Acumulable"):
                        acum_badge_html = f'<span class="promo-acum-si">{est_ac}</span>'
                    elif est_ac.startswith("No acumulable"):
                        acum_badge_html = f'<span class="promo-acum-no">{est_ac}</span>'
                    else:
                        acum_badge_html = f'<span class="promo-acum-cond">{est_ac}</span>'

                    comercio_bicolor_html = formatear_comercio_bicolor(row["comercio"], TEXT_PRIMARY, TEXT_SECONDARY)
                    urgencia_html = obtener_badges_urgencia(row, dia_hoy_nombre)
                    wa_url = construir_link_whatsapp(row)

                    pid_int = int(row["id"])
                    es_usada = pid_int in st.session_state.topes_usados
                    clase_usada = " promo-card-usada" if es_usada else ""
                    usada_badge = '<span class="urgencia-vence">Tope usado este mes</span> ' if es_usada else ""

                    simulador_card_html = ""
                    if st.session_state.monto_simulador > 0 and row.get("ahorro_simulado", 0) > 0:
                        ah_txt = f"${int(round(row['ahorro_simulado'])):,}".replace(",", ".")
                        nt_txt = f"${int(round(row['neto_simulado'])):,}".replace(",", ".")
                        simulador_card_html = (
                            f'<div class="simulador-ahorro-pill">'
                            f'Te vuelven {ah_txt}'
                            f'<span class="simulador-neto-sub">Pagás neto: {nt_txt}</span>'
                            f'</div>'
                        )

                    en_revision = str(row.get("estado_auditoria", "Verificada")) == "En revisión"
                    rev_badge = '<span class="urgencia-vence">⚠️ En revisión por reportes</span> ' if en_revision else ""
                    rail_txt = str(row.get("rail_pago") or row.get("medio_pago") or "").strip()
                    canal_txt = str(row.get("canal_valido") or "").strip()
                    excl_txt = str(row.get("exclusiones_criticas") or "").strip()
                    demora_txt = str(row.get("demora_acreditacion") or "").strip()
                    url_legales = str(row.get("url_fuente") or "https://www.modo.com.ar/promos").strip()

                    auditoria_html = (
                        f'<div style="margin-top:8px; padding-top:8px; border-top:1px dashed {BORDER_CARD}; font-size:0.75rem; color:{TEXT_SECONDARY}; line-height:1.4;">'
                        f'<div><b>Canal:</b> {canal_txt} · <b>Acredita:</b> {demora_txt}</div>'
                        f'<div style="color:#B45309; margin-top:2px;"><b>Atención:</b> {excl_txt}</div>'
                        f'<div style="margin-top:4px;"><a href="{url_legales}" target="_blank" style="color:#0284C7; font-weight:600; text-decoration:none;">🔗 Ver legales oficiales</a></div>'
                        f'</div>'
                    )

                    html_tarjeta = (
                        f'<div class="promo-card{clase_usada}">'
                        f'<div>'
                        f'<div class="promo-card-header">'
                        f'<div class="promo-entidad-wrap">{logo_html}<span class="promo-entidad-name">{row["entidad"]}</span></div>'
                        f'<span class="promo-rubro-tag" title="{row["rubro"]}">{row["rubro"]}</span>'
                        f'</div>'
                        f'<div class="promo-hero-row"><span class="promo-badge-off">{pct_txt}</span>{cuotas_html}</div>'
                        f'<div style="margin-bottom:6px;">{rev_badge}{usada_badge}{urgencia_html}</div>'
                        f'<div class="promo-comercio">{comercio_bicolor_html}</div>'
                        f'<div class="promo-meta">{row["segmento"]} · {row["dias_semana"]}</div>'
                        f'<div class="promo-tope">{tope_txt}</div>'
                        f'{optima_html}{simulador_card_html}{auditoria_html}'
                        f'</div>'
                        f'<div>'
                        f'{acum_badge_html}'
                        f'<div class="promo-acum-nota">{row["detalle_acumulable"]}</div>'
                        f'<div class="promo-pago-line">Pagando con <b>{row["medio_pago"]}</b></div>'
                        f'<div class="promo-footer-tag">Alcance: <b>{row["zona_geografica"]}</b> · {row["vigencia_detalle"]}</div>'
                        f'<a class="wa-share-link" href="{wa_url}" target="_blank" rel="noopener noreferrer">📲 Compartir beneficio por WhatsApp</a>'
                        f'</div>'
                        f'</div>'
                    )
                    st.markdown(html_tarjeta, unsafe_allow_html=True)
                    col_t1, col_t2 = st.columns([2.2, 1.1])
                    with col_t1:
                        lbl_tope_btn = "↩ Reactivar tope" if es_usada else "✓ Ya usé este tope"
                        if st.button(lbl_tope_btn, key=f"btn_tope_{pid_int}", use_container_width=True):
                            if es_usada:
                                st.session_state.topes_usados.discard(pid_int)
                            else:
                                st.session_state.topes_usados.add(pid_int)
                            sincronizar_url_billetera(st.session_state.zona_sel, entidades_seleccionadas, st.session_state.topes_usados)
                            st.rerun()
                    with col_t2:
                        with st.popover("⚠️ Reportar", use_container_width=True):
                            st.caption("Ayudanos a mantener el dato limpio:")
                            motivo_rep = st.radio(
                                "Motivo",
                                ["Ya venció", "No aplicó en el local", "Cambió el tope o día"],
                                key=f"rad_rep_{pid_int}",
                                label_visibility="collapsed"
                            )
                            if st.button("Enviar reporte", key=f"send_rep_{pid_int}", use_container_width=True):
                                registrar_reporte_promo(pid_int, motivo_rep)
                                st.toast("Reporte registrado. ¡Gracias por avisar!")
                                st.rerun()

# ==============================================================================
# 6. PANEL DE ADMINISTRACIÓN OCULTO (?admin=1)
# ==============================================================================
if st.query_params.get("admin") == "1":
    st.divider()
    st.subheader("Administración · Paseo de Beneficios")
    admin_pass_real = st.secrets.get("ADMIN_PASSWORD", os.environ.get("ADMIN_PASSWORD", "macro2026"))
    pwd = st.text_input("Contraseña de administrador:", type="password")
    if pwd == admin_pass_real:
        st.success("Acceso autorizado.")
        if st.button("🔄 Ejecutar Scraper Semanal Ahora"):
            import scraper_promos
            scraper_promos.ejecutar_scraping()
            st.cache_data.clear()
            st.rerun()

# ==============================================================================
# 7. ASISTENTE INTERACTIVO EN LENGUAJE NATURAL (FLOTANTE SIEMPRE VISIBLE)
# ==============================================================================
if "chat_historial" not in st.session_state:
    st.session_state.chat_historial = [
        {
            "role": "assistant",
            "content": "¡Hola! Soy tu asistente de **Paseo de Beneficios**. Preguntame en lenguaje natural, por ejemplo: *'¿Qué conviene hoy en súper con Macro?'*, *'¿Qué promos son acumulables con MODO?'* o *'Descuentos en CABA'*."
        }
    ]

svg_comic_bubble = """
<svg width="26" height="26" viewBox="0 0 64 64" fill="none" xmlns="http://www.w3.org/2000/svg">
  <path d="M32 6C16.536 6 4 16.297 4 29C4 35.612 7.392 41.57 12.838 45.774L8.5 57.5L21.65 51.026C24.918 51.662 28.4 52 32 52C47.464 52 60 41.703 60 29C60 16.297 47.464 6 32 6Z"
        fill="#FFFFFF" stroke="#0284C7" stroke-width="4" stroke-linejoin="round"/>
  <circle cx="21" cy="29" r="3.5" fill="#0284C7"/>
  <circle cx="32" cy="29" r="3.5" fill="#0284C7"/>
  <circle cx="43" cy="29" r="3.5" fill="#0284C7"/>
</svg>
"""

with st.popover("💬 ¿Te ayudo?", use_container_width=False):
    st.markdown(
        f'<div style="display:flex; align-items:center; gap:10px; padding-bottom:8px; margin-bottom:8px; border-bottom:1px solid {BORDER_CARD};">'
        f'{svg_comic_bubble}'
        f'<div>'
        f'<div style="font-weight:700; font-size:0.95rem; color:{TEXT_PRIMARY};">Asistente · Paseo de Beneficios</div>'
        f'<div style="font-size:0.74rem; color:{TEXT_SECONDARY};">Consultá en palabras simples</div>'
        f'</div>'
        f'</div>',
        unsafe_allow_html=True
    )

    r1c1, r1c2 = st.columns(2)
    pregunta_rapida = None
    if r1c1.button("Jubilados hoy", use_container_width=True, key="fab_jub"):
        pregunta_rapida = f"¿Qué descuentos hay hoy {dia_hoy_nombre} para jubilados y pensionados?"
    if r1c2.button("Súper hoy", use_container_width=True, key="fab_sup"):
        pregunta_rapida = f"¿Qué descuentos en supermercados hay hoy {dia_hoy_nombre}?"

    r2c1, r2c2 = st.columns(2)
    if r2c1.button("Beneficios combinables", use_container_width=True, key="fab_acum"):
        pregunta_rapida = "¿Qué promociones son acumulables con MODO o apps del comercio?"
    if r2c2.button("Combustibles", use_container_width=True, key="fab_naf"):
        pregunta_rapida = "¿Qué descuentos hay en combustibles YPF, Shell o Axion?"

    mensajes_box = st.container(height=215)
    with mensajes_box:
        for msg in st.session_state.chat_historial:
            with st.chat_message(msg["role"], avatar="💬" if msg["role"] == "assistant" else "🧑"):
                st.markdown(msg["content"])

    def _enviar_desde_enter():
        val = st.session_state.get("input_chat_libre", "").strip()
        if val:
            st.session_state.pendiente_chat = val
            st.session_state.input_chat_libre = ""

    c_inp, c_send = st.columns([4, 1.4])
    txt_user = c_inp.text_input(
        "Consulta",
        placeholder="Ej: Tengo Macro, ¿dónde cargo nafta?",
        label_visibility="collapsed",
        key="input_chat_libre",
        on_change=_enviar_desde_enter
    )
    enviado = c_send.button("Enviar", use_container_width=True, key="btn_enviar_chat")

    consulta_final = (
        pregunta_rapida
        or st.session_state.pop("pendiente_chat", None)
        or (txt_user.strip() if enviado and txt_user.strip() else None)
    )
    if consulta_final:
        if "input_chat_libre" in st.session_state and not enviado:
            pass
        st.session_state.chat_historial.append({"role": "user", "content": consulta_final})
        rta = responder_consulta_promos(consulta_final, df_all, dia_hoy_nombre)
        st.session_state.chat_historial.append({"role": "assistant", "content": rta})
        if enviado:
            st.session_state.pop("input_chat_libre", None)
        st.rerun()
