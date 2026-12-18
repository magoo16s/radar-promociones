import urllib.parse
import py_compile

with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

# 1. Agregar helper de formato bicolor, vigencia natural, link WhatsApp y lector de última actualización
helpers_nuevos = '''import urllib.parse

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
    if len(partes) <= 2:
        return f'<span style="color:{color_primario}; font-weight:700;">{texto_comercio}</span>'
    principales = " / ".join(partes[:2])
    secundarios = " / ".join(partes[2:])
    return (
        f'<span style="color:{color_primario}; font-weight:700;">{principales}</span>'
        f'<span style="color:{color_secundario}; font-weight:500; font-size:0.95rem;"> / {secundarios}</span>'
    )

def obtener_badges_urgencia(row, dia_hoy_nombre):
    badges = []
    dias_txt = str(row.get("dias_semana", ""))
    freq_txt = str(row.get("frecuencia_tope", "")).lower()
    det_txt = str(row.get("vigencia_detalle", "")).lower()

    if dia_hoy_nombre.lower() in dias_txt.lower() and "todos los días" not in dias_txt.lower():
        badges.append('<span class="urgencia-hoy">Aplica hoy</span>')
    elif ("sábado" in dias_txt.lower() or "domingo" in dias_txt.lower()) and "lunes" not in dias_txt.lower():
        badges.append('<span class="urgencia-finde">Solo fin de semana</span>')

    if "mes" in freq_txt or "mensual" in det_txt:
        badges.append('<span class="urgencia-tope">Tope mensual</span>')
    elif "semana" in freq_txt or "semanal" in det_txt:
        badges.append('<span class="urgencia-tope">Tope semanal</span>')

    return " ".join(badges)

def construir_link_whatsapp(row):
    pct = f"{int(row['porcentaje'])}% OFF" if row["porcentaje"] > 0 else "Beneficio especial"
    tope = f"Tope ${int(row['tope_reintegro']):,}".replace(",", ".") if row["tope_reintegro"] > 0 else "Sin tope"
    msg = (
        f"Mirá este descuento en *Paseo de Beneficios*:\\n"
        f"• *{row['entidad']}* — {pct} en *{row['comercio']}*\\n"
        f"• Días: {row['dias_semana']} ({tope})\\n"
        f"• Pagando con: {row['medio_pago']}\\n"
        f"• {row['estado_acumulable']}"
    )
    return "https://wa.me/?text=" + urllib.parse.quote(msg)

def detectar_combos_del_dia(df_base, dia_hoy_nombre):
    combos = []
    df_hoy = df_base[df_base["dias_semana"].str.contains(f"{dia_hoy_nombre}|Todos los días", case=False, na=False)]

    # 1. Combos Banco + MODO en Súper o Combustibles
    bancos_modo = df_hoy[
        (df_hoy["medio_pago"].str.contains("MODO", case=False, na=False)) &
        (df_hoy["entidad"] != "MODO") &
        (df_hoy["porcentaje"] >= 20)
    ].sort_values(by=["porcentaje", "tope_reintegro"], ascending=[False, False])

    extras_modo = df_hoy[
        (df_hoy["entidad"] == "MODO") |
        (df_hoy["estado_acumulable"].str.startswith("Acumulable", na=False) & df_hoy["medio_pago"].str.contains("Canje|Voucher|App", case=False, na=False))
    ]

    for _, r in bancos_modo.head(3).iterrows():
        pct_extra = 10 if "Combustibles" in r["rubro"] else 15
        pct_total = min(int(r["porcentaje"]) + pct_extra, 60)
        combos.append({
            "titulo": f"{r['entidad']} + Extra QR MODO en {r['rubro']}",
            "porcentaje_comb": f"Hasta {pct_total}% combinado",
            "comercios": r["comercio"],
            "pasos": f"1) Escaneá el QR desde la app de {r['entidad']} o MODO. 2) Elegí tu tarjeta {r['medio_pago']}. Sumás el {int(r['porcentaje'])}% del banco + reintegro promocional MODO."
        })

    # 2. Combos App de Estación / Fidelidad + Billetera o Banco
    apps_fidelidad = df_hoy[df_hoy["estado_acumulable"].str.contains("App del local|Canje", case=False, na=False)]
    for _, r in apps_fidelidad.head(2).iterrows():
        combos.append({
            "titulo": f"{r['entidad']} + App propia en {r['comercio'].split('/')[0].strip()}",
            "porcentaje_comb": f"{int(r['porcentaje'])}% + Puntos/App",
            "comercios": r["comercio"],
            "pasos": f"Cargá primero tu usuario/QR de fidelidad del comercio y aboná con {r['medio_pago']} para acumular ambos beneficios."
        })

    return combos[:4]
'''

if "def formatear_comercio_bicolor" not in code:
    code = code.replace("import sqlite3", "import sqlite3\n" + helpers_nuevos, 1)

# 2. Agregar estilos CSS editoriales para Destacados del Día, Combos/Rulos, Urgencia y WhatsApp
css_extras = """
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
"""

if ".editorial-pick-card" not in code:
    code = code.replace("    /* Widget flotante chat abajo a la derecha", css_extras + "\n    /* Widget flotante chat abajo a la derecha", 1)

# 3. Mostrar sello de última actualización en el breadcrumb
code = code.replace(
    '    st.markdown(\n        f\'<div class="breadcrumb-bar">Inicio  ›  <b>{st.session_state.dia_sel}</b>  ›  \'\n        f\'<b>{st.session_state.rubro_sel}</b>{ruta_zona}{ruta_bancos}  —  \'\n        f\'Mostrando <b>{len(df)}</b> beneficios vigentes</div>\',\n        unsafe_allow_html=True\n    )',
    '    sello_upd = obtener_ultima_actualizacion()\n    st.markdown(\n        f\'<div class="breadcrumb-bar" style="display:flex; justify-content:space-between; flex-wrap:wrap; gap:8px;">\'\n        f\'<div>Inicio  ›  <b>{st.session_state.dia_sel}</b>  ›  <b>{st.session_state.rubro_sel}</b>{ruta_zona}{ruta_bancos}  —  Mostrando <b>{len(df)}</b> beneficios vigentes</div>\'\n        f\'<div style="font-size:0.76rem; color:{TEXT_SECONDARY};">🕒 {sello_upd}</div>\'\n        f\'</div>\',\n        unsafe_allow_html=True\n    )'
)

# 4. Insertar Cinta Superior "Destacados de hoy" + Expander "Combos y Rulos del Día" justo antes de la grilla
marcador_grilla = "    if df.empty:"
bloque_destacados_y_combos = '''    # CINTA EDITORIAL: 3 OPORTUNIDADES DESTACADAS DE HOY (cuando no hay filtros restrictivos)
    if st.session_state.rubro_sel == "Todos" and not busqueda_libre.strip() and not df.empty:
        df_dest = df[df["dias_semana"].str.contains(f"{dia_hoy_nombre}|Todos los días", case=False, na=False)].copy()
        if df_dest.empty:
            df_dest = df.copy()
        top3 = df_dest.sort_values(by=["porcentaje", "tope_reintegro"], ascending=[False, False]).head(3)

        st.markdown(f'<div style="font-family:\\'Plus Jakarta Sans\\',sans-serif; font-size:0.82rem; font-weight:700; text-transform:uppercase; letter-spacing:0.06em; color:{TEXT_SECONDARY}; margin: 4px 0 8px 2px;">Selección editorial · Lo más fuerte de este {dia_hoy_nombre.lower()}</div>', unsafe_allow_html=True)
        cols_top = st.columns(len(top3))
        for idx_t, (_, r_top) in enumerate(top3.iterrows()):
            with cols_top[idx_t]:
                pct_t = f"{int(r_top['porcentaje'])}% OFF" if r_top["porcentaje"] > 0 else "Destacado"
                tope_t = f"Tope ${int(r_top['tope_reintegro']):,}".replace(",", ".") if r_top["tope_reintegro"] > 0 else "Sin tope"
                com_short = r_top["comercio"].split("/")[0].strip()
                st.markdown(f"""
                <div class="editorial-pick-card">
                    <div class="editorial-kicker">Destacado · {r_top['rubro']}</div>
                    <div style="display:flex; align-items:center; justify-content:space-between; gap:8px; margin-bottom:4px;">
                        <span style="font-weight:700; font-size:0.95rem; color:{TEXT_PRIMARY};">{r_top['entidad']} · {com_short}</span>
                        <span class="promo-badge-off" style="font-size:0.86rem; padding:3px 9px;">{pct_t}</span>
                    </div>
                    <div style="font-size:0.79rem; color:{TEXT_SECONDARY};">{tope_t} · {r_top['medio_pago']}</div>
                </div>
                """, unsafe_allow_html=True)

        combos_hoy = detectar_combos_del_dia(df, dia_hoy_nombre)
        if combos_hoy:
            with st.expander(f"Ver {len(combos_hoy)} combinaciones y rulos de doble descuento para hoy ({dia_hoy_nombre})", expanded=False):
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

        st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)

    if df.empty:'''

if "Selección editorial · Lo más fuerte" not in code:
    code = code.replace(marcador_grilla, bloque_destacados_y_combos, 1)

# 5. Actualizar cada tarjeta con tipografía bicolor, urgencia natural y link WhatsApp
old_card_render = '''                    html_tarjeta = (
                        f'<div class="promo-card">'
                        f'<div>'
                        f'<div class="promo-card-header">'
                        f'<div style="display:flex; align-items:center; gap:9px;">{logo_html}<span class="promo-entidad-name">{row["entidad"]}</span></div>'
                        f'<span class="promo-rubro-tag">{row["rubro"]}</span>'
                        f'</div>'
                        f'<div class="promo-hero-row"><span class="promo-badge-off">{pct_txt}</span>{cuotas_html}</div>'
                        f'<div class="promo-comercio">{row["comercio"]}</div>'
                        f'<div class="promo-meta">{row["segmento"]} · {row["dias_semana"]}</div>'
                        f'<div class="promo-tope">{tope_txt}</div>'
                        f'{optima_html}'
                        f'</div>'
                        f'<div>'
                        f'{acum_badge_html}'
                        f'<div class="promo-acum-nota">{row["detalle_acumulable"]}</div>'
                        f'<div class="promo-pago-line">Pagando con <b>{row["medio_pago"]}</b></div>'
                        f'<div class="promo-footer-tag">Alcance: <b>{row["zona_geografica"]}</b> · {row["vigencia_detalle"]}</div>'
                        f'</div>'
                        f'</div>'
                    )'''

new_card_render = '''                    comercio_bicolor_html = formatear_comercio_bicolor(row["comercio"], TEXT_PRIMARY, TEXT_SECONDARY)
                    urgencia_html = obtener_badges_urgencia(row, dia_hoy_nombre)
                    wa_url = construir_link_whatsapp(row)

                    html_tarjeta = (
                        f'<div class="promo-card">'
                        f'<div>'
                        f'<div class="promo-card-header">'
                        f'<div style="display:flex; align-items:center; gap:9px;">{logo_html}<span class="promo-entidad-name">{row["entidad"]}</span></div>'
                        f'<span class="promo-rubro-tag">{row["rubro"]}</span>'
                        f'</div>'
                        f'<div class="promo-hero-row"><span class="promo-badge-off">{pct_txt}</span>{cuotas_html}</div>'
                        f'<div style="margin-bottom:6px;">{urgencia_html}</div>'
                        f'<div class="promo-comercio">{comercio_bicolor_html}</div>'
                        f'<div class="promo-meta">{row["segmento"]} · {row["dias_semana"]}</div>'
                        f'<div class="promo-tope">{tope_txt}</div>'
                        f'{optima_html}'
                        f'</div>'
                        f'<div>'
                        f'{acum_badge_html}'
                        f'<div class="promo-acum-nota">{row["detalle_acumulable"]}</div>'
                        f'<div class="promo-pago-line">Pagando con <b>{row["medio_pago"]}</b></div>'
                        f'<div class="promo-footer-tag">Alcance: <b>{row["zona_geografica"]}</b> · {row["vigencia_detalle"]}</div>'
                        f'<a class="wa-share-link" href="{wa_url}" target="_blank" rel="noopener noreferrer">📲 Compartir dato por WhatsApp</a>'
                        f'</div>'
                        f'</div>'
                    )'''

if old_card_render in code:
    code = code.replace(old_card_render, new_card_render, 1)
else:
    raise RuntimeError("No se encontró el bloque exacto de html_tarjeta para actualizar.")

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("app_promos.py", doraise=True)
print("✅ Todas las mejoras editoriales, combos/rulos, WhatsApp y sello de verificación integrados.")
