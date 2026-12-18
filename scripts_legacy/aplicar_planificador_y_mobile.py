import py_compile

with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

# 1. Cambiar título editorial a "Selección editorial · Lo imperdible para hoy"
code = code.replace(
    "Selección editorial · Lo más fuerte de este {dia_hoy_nombre.lower()}",
    "Selección editorial · Lo imperdible para hoy"
)

# 2. Asegurar columna alerta_vencimiento en df_all
code = code.replace(
    'for col_n, def_v in [("zona_geografica", "Todo el país"), ("estado_acumulable", "Condicional · Según local"), ("detalle_acumulable", "")]:',
    'for col_n, def_v in [("zona_geografica", "Todo el país"), ("estado_acumulable", "Condicional · Según local"), ("detalle_acumulable", ""), ("alerta_vencimiento", "")]:'
)

# 3. Sumar badge de vencimiento en obtener_badges_urgencia
old_urg = '''    if "mes" in freq_txt or "mensual" in det_txt:
        badges.append('<span class="urgencia-tope">Tope mensual</span>')'''

new_urg = '''    alerta_v = str(row.get("alerta_vencimiento", "")).strip()
    if alerta_v:
        badges.append(f'<span class="urgencia-vence">{alerta_v}</span>')
    if "mes" in freq_txt or "mensual" in det_txt:
        badges.append('<span class="urgencia-tope">Tope mensual</span>')'''

if "urgencia-vence" not in code:
    code = code.replace(old_urg, new_urg, 1)

# 4. Agregar función del Planificador Semanal Inteligente ("¿Qué día me conviene comprar?")
helper_planificador = '''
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
'''

if "def construir_planificador_semanal" not in code:
    code = code.replace("def detectar_combos_del_dia", helper_planificador + "\ndef detectar_combos_del_dia", 1)

# 5. Agregar CSS para .urgencia-vence, .planner-day-card y @media (max-width: 768px) responsive
css_mobile_y_planner = """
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

    /* Ajuste fino en celular (@media responsive) */
    @media (max-width: 768px) {{
        .main .block-container {{
            padding-left: 0.75rem !important;
            padding-right: 0.75rem !important;
            padding-bottom: 95px !important;
        }}
        .macro-topbar {{
            height: auto !important;
            min-height: 58px !important;
            padding: 12px 14px !important;
            border-radius: 14px !important;
        }}
        .macro-topbar-title {{
            font-size: 1.05rem !important;
            white-space: normal !important;
        }}
        .macro-topbar-sub {{
            font-size: 0.75rem !important;
            line-height: 1.3 !important;
        }}
        /* Eliminar desfasaje escalonado cuando las columnas se apilan en móvil */
        div[data-testid="stHorizontalBlock"]:has(.promo-card) > div[data-testid="column"]:nth-child(2) .promo-card {{
            transform: none !important;
        }}
        .promo-card {{
            padding: 16px !important;
            border-radius: 15px !important;
            margin-bottom: 12px !important;
        }}
        .promo-rubro-tag {{
            max-width: 105px !important;
        }}
        /* Reposicionar globito flotante en móvil para no tapar contenido ni Manage app */
        div[data-testid="stPopover"],
        div:has(> button[data-testid="stPopoverButton"]) {{
            bottom: 54px !important;
            right: 12px !important;
        }}
        .stApp div[data-testid="stPopover"] button,
        .stApp button[data-testid="stPopoverButton"] {{
            padding: 8px 16px !important;
            font-size: 0.86rem !important;
        }}
        div[data-testid="stPopoverBody"] {{
            width: calc(100vw - 24px) !important;
            max-width: calc(100vw - 24px) !important;
        }}
    }}
"""

if "@media (max-width: 768px)" not in code:
    code = code.replace("    /* Widget flotante chat abajo a la derecha", css_mobile_y_planner + "\n    /* Widget flotante chat abajo a la derecha", 1)

# 6. Insertar el desplegable del Planificador Semanal Inteligente junto a Combos/Rulos
target_insert_planner = "        st.markdown(\"<div style='height:8px;'></div>\", unsafe_allow_html=True)\n\n    if df.empty:"

bloque_planificador_ui = '''        # PLANIFICADOR SEMANAL INTELIGENTE ("¿QUÉ DÍA ME CONVIENE COMPRAR?")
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
                        st.markdown(f"""
                        <div class="planner-day-card">
                            <div class="planner-day-title">
                                <span>{item_p['dia']}</span>
                                {tag_hoy}
                            </div>
                            {items_html}
                        </div>
                        """, unsafe_allow_html=True)

        st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)

    if df.empty:'''

if "Planificador semanal inteligente" not in code:
    code = code.replace(target_insert_planner, bloque_planificador_ui, 1)

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("app_promos.py", doraise=True)
print("✅ Planificador semanal, @media móvil, scraper con vencimientos y título editorial integrados.")
