with open("app_promos.py", "r") as f:
    code = f.read()

# 1. Agregar badge de programa loyalty en render_tarjeta_promo
badge_old = '<span class="{seg_cls}">{r["segmento"]}</span></div>'
badge_new = (
    '<span class="{seg_cls}">{r["segmento"]}</span>'
    '{f" <span style=\'background:rgba(168,85,247,0.22); color:#E9D5FF; border:1px solid #A855F7; font-size:0.74rem; font-weight:700; padding:3px 8px; border-radius:8px; margin-left:4px;\'>💎 {r.get(\'programa_loyalty\', \'\')}</span>" if r.get("programa_loyalty", "Descuento Directo") != "Descuento Directo" else ""}'
    '</div>'
)
code = code.replace(badge_old, badge_new)

# 2. Sumar pestaña de Puntos & Niveles Loyalty
tabs_old = '''t_hoy, t_social, t_banco, t_grilla, t_ingesta = st.tabs([
    f"🔥 ¿Qué hay HOY? ({dia_hoy_nombre})", "♿👴 Jubilados, Pensionados y CUD",
    "🏦 Mapa por Banco y Paquete", "📅 Grilla Semanal Completa", "🤖 Cargar Promo con IA"
])'''

tabs_new = '''t_hoy, t_loyalty, t_social, t_banco, t_grilla, t_ingesta = st.tabs([
    f"🔥 ¿Qué hay HOY? ({dia_hoy_nombre})", "💎 Puntos & Niveles Loyalty", "♿👴 Jubilados y CUD",
    "🏦 Mapa por Banco", "📅 Grilla Semanal", "🤖 Cargar Promo con IA"
])'''
code = code.replace(tabs_old, tabs_new)

# 3. Bloque de contenido de la pestaña Loyalty justo antes de t_social
bloque_loyalty = '''with t_loyalty:
    st.subheader("💎 Programas de Fidelidad, Puntos e Inversiones (Loyalty)")
    st.info("🚀 **Ahorro acumulable:** Los canjes de puntos y niveles por saldos vista / inversiones (**Macro Premia / Loyalty**, **Quiero!**, **SuperClub+**, **Personal Pay Nivel 4**, **Ualá+**) suelen tener topes propios que se suman al descuento bancario del día.")
    df_loy = df_all[df_all["programa_loyalty"] != "Descuento Directo"].copy()
    lc1, lc2, lc3 = st.columns(3)
    prog_sel = lc1.selectbox("Programa de Fidelidad:", ["Todos"] + sorted(df_loy["programa_loyalty"].unique().tolist()))
    dia_loy = lc2.selectbox("Día:", ["Todos los días"] + DIAS_ES, key="dia_loy")
    rub_loy = lc3.selectbox("Rubro:", ["Todos"] + sorted(df_loy["rubro"].unique().tolist()), key="rub_loy")
    if prog_sel != "Todos": df_loy = df_loy[df_loy["programa_loyalty"] == prog_sel]
    if dia_loy != "Todos los días": df_loy = df_loy[df_loy["dias_semana"].str.contains(dia_loy, case=False, na=False)]
    if rub_loy != "Todos": df_loy = df_loy[df_loy["rubro"] == rub_loy]
    st.divider()
    if df_loy.empty:
        st.warning("No hay beneficios Loyalty para esa combinación de filtros.")
    else:
        for rubro_grp, sub in df_loy.groupby("rubro"):
            st.markdown(f"### 💎 {rubro_grp} ({len(sub)})")
            cols = st.columns(2)
            for idx, (_, row) in enumerate(sub.iterrows()):
                with cols[idx % 2]: render_tarjeta_promo(row)

with t_social:'''

code = code.replace("with t_social:", bloque_loyalty)

with open("app_promos.py", "w") as f:
    f.write(code)
print("✅ Pestaña Puntos & Niveles Loyalty integrada con éxito.")
