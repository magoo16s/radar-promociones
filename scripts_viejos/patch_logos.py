with open("app_promos.py", "r") as f:
    code = f.read()

# 1. Importar obtener_logo_html
if "obtener_logo_html" not in code:
    code = code.replace(
        "from scraper_promos import ejecutar_scraper_completo, asegurar_esquema_vigencia",
        "from scraper_promos import ejecutar_scraper_completo, asegurar_esquema_vigencia\nfrom logos_entidades import obtener_logo_html"
    )

# 2. Integrar logo dentro de la píldora de entidad en render_tarjeta_promo
old_ent_pill = '''f'<span class="ent-pill" style="background:{bg_marca}; border: 1px solid {acento_marca}; font-size:0.74rem; padding:3px 8px; white-space:nowrap;">{r["entidad"]}</span>\''''
new_ent_pill = '''f'<span class="ent-pill" style="display:inline-flex; align-items:center; gap:6px; background:{bg_marca}; border: 1px solid {acento_marca}; font-size:0.74rem; padding:3px 8px 3px 4px; white-space:nowrap;">{obtener_logo_html(r["entidad"], 16)}{r["entidad"]}</span>\''''
code = code.replace(old_ent_pill, new_ent_pill)

# 3. Encabezado con logo grande en la pestaña "Mapa por Banco"
old_banco_hdr = '''    banco_elegido = st.selectbox("Seleccioná una entidad:", todas_entidades)
    df_b = df_all[df_all["entidad"] == banco_elegido].copy()'''

new_banco_hdr = '''    banco_elegido = st.selectbox("Seleccioná una entidad:", todas_entidades)
    df_b = df_all[df_all["entidad"] == banco_elegido].copy()
    bg_b, ac_b = COLORES_MARCA.get(banco_elegido, ("#1E293B", "#38BDF8"))
    st.markdown(
        f'<div style="display:flex; align-items:center; gap:14px; background:rgba(15,23,42,0.85); border:1px solid {ac_b}; border-left:6px solid {ac_b}; border-radius:14px; padding:12px 18px; margin:10px 0 14px 0;">'
        f'{obtener_logo_html(banco_elegido, 36)}'
        f'<div><div style="font-size:1.25rem; font-weight:800; color:#FFFFFF;">{banco_elegido}</div>'
        f'<div style="font-size:0.82rem; color:#94A3B8;">{len(df_b)} beneficios activos en {df_b["segmento"].nunique()} segmento(s)</div></div></div>',
        unsafe_allow_html=True
    )'''
code = code.replace(old_banco_hdr, new_banco_hdr)

# 4. Logo en la primera columna de la Grilla Semanal
old_grilla_td = '''f"<tr><td style='border-left: 4px solid {acento};'><strong>{r['entidad']}</strong><br><span style='color:#FCD34D; font-size:0.78rem;'>{r['segmento']}</span></td>"'''
new_grilla_td = '''f"<tr><td style='border-left: 4px solid {acento};'><div style='display:flex; align-items:center; gap:8px;'>{obtener_logo_html(r['entidad'], 22)}<div><strong>{r['entidad']}</strong><br><span style='color:#FCD34D; font-size:0.76rem;'>{r['segmento']}</span></div></div></td>"'''
code = code.replace(old_grilla_td, new_grilla_td)

with open("app_promos.py", "w") as f:
    f.write(code)
print("✅ Logos vectoriales integrados en tarjetas, comparador por banco y grilla.")
