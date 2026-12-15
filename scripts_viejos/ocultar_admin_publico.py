with open("app_promos.py", "r") as f:
    code = f.read()

# 1. Configurar sidebar colapsado por defecto
code = code.replace(
    'st.set_page_config(page_title="Radar de Promociones Bancarias y Fintech", page_icon="💳", layout="wide")',
    'st.set_page_config(page_title="Radar de Promociones Bancarias y Fintech", page_icon="💳", layout="wide", initial_sidebar_state="collapsed")'
)

# 2. Ocultar sidebar, botón de menú y footer "Deploy / Made with Streamlit" para vista pública limpia
css_hide_admin = """
    section[data-testid="stSidebar"], button[data-testid="collapsedControl"], div[data-testid="stToolbar"], footer {
        display: none !important;
    }
</style>"""
code = code.replace("</style>", css_hide_admin, 1)

# 3. Reemplazar el bloque 'with st.sidebar:' por modo admin opcional vía URL (?admin=1)
inicio_sb = code.index("with st.sidebar:")
fin_sb = code.index("# --- ENCABEZADO HERO FINTECH ---")

bloque_admin_url = '''es_admin = False
if st.query_params.get("admin") == "1":
    with st.expander("🔐 Panel de Administración (Solo propietario)", expanded=True):
        clave = st.text_input("Clave de administrador:", type="password", key="admin_pwd")
        if clave == "macro2026":
            es_admin = True
            c_adm1, c_adm2 = st.columns([2, 3])
            if c_adm1.button("🕷️ Ejecutar Scraper Web + IA ahora", type="primary"):
                with st.spinner("Rastreando portales y estructurando con IA..."):
                    res = ejecutar_scraper_completo(origen="Manual Admin")
                st.success(f"Portales: {res['fuentes_ok']} | Activas: {res['nuevas']}")
                st.rerun()
            c_adm2.caption(f"🕒 Última sincronización: **{ult_fecha_txt}** | Total activas: **{len(df_all)}**")

'''

code = code[:inicio_sb] + bloque_admin_url + code[fin_sb:]

# 4. Mostrar la pestaña "Cargar Promo con IA" únicamente si es_admin es True
old_tabs = '''t_hoy, t_loyalty, t_social, t_banco, t_grilla, t_ingesta = st.tabs([
    f"🔥 ¿Qué hay HOY? ({dia_hoy_nombre})", "🏆 Programas de Puntos y Beneficios", "♿👴 Jubilados y CUD",
    "🏦 Mapa por Banco", "📅 Grilla Semanal", "🤖 Cargar Promo con IA"
])'''

new_tabs = '''lista_tabs = [
    f"🔥 ¿Qué hay HOY? ({dia_hoy_nombre})", "🏆 Programas de Puntos y Beneficios", "♿👴 Jubilados y CUD",
    "🏦 Mapa por Banco", "📅 Grilla Semanal"
]
if es_admin:
    lista_tabs.append("🤖 Cargar Promo con IA")
tabs_objs = st.tabs(lista_tabs)
t_hoy, t_loyalty, t_social, t_banco, t_grilla = tabs_objs[:5]'''

code = code.replace(old_tabs, new_tabs)

old_ingesta = '''with t_ingesta:
    st.subheader("🤖 Extractor IA de Legales y Promociones")'''

new_ingesta = '''if es_admin:
    with tabs_objs[5]:
        st.subheader("🤖 Extractor IA de Legales y Promociones")'''

# Indentar el contenido de t_ingesta dentro del if es_admin
idx_ing = code.index(old_ingesta)
antes_ing = code[:idx_ing]
despues_ing = code[idx_ing + len(old_ingesta):]
despues_ing_ind = "\n".join(("    " + l if l.strip() else l) for l in despues_ing.splitlines())

code = antes_ing + new_ingesta + despues_ing_ind + "\n"

with open("app_promos.py", "w") as f:
    f.write(code)
print("✅ Vista pública 100% limpia y modo administrador protegido por URL (?admin=1).")
