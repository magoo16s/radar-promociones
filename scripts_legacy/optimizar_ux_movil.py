import py_compile

with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

# 1. Mejorar CSS móvil (@media max-width: 768px): carrusel horizontal, tarjetas compactas y botones discretos
old_media_start = code.find("    /* Ajuste fino en celular (@media responsive) */")
old_media_end = code.find("    /* Ocultar por completo 'Press Enter to apply'", old_media_start)

nuevo_css_movil = """    /* Carrusel horizontal para Selección Editorial en celular */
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

"""

assert old_media_start != -1 and old_media_end != -1, "No se encontró el bloque @media en app_promos.py"
code = code[:old_media_start] + nuevo_css_movil + code[old_media_end:]

# 2. Convertir la cinta editorial de 3 columnas Streamlit a un contenedor HTML .editorial-carousel
#    (En escritorio se ve en 3 columnas idénticas, en celular desliza horizontalmente con el dedo)
old_editorial_block = '''        st.markdown(f'<div style="font-family:\\'Plus Jakarta Sans\\',sans-serif; font-size:0.82rem; font-weight:700; text-transform:uppercase; letter-spacing:0.06em; color:{TEXT_SECONDARY}; margin: 4px 0 8px 2px;">Selección editorial · Lo imperdible para hoy</div>', unsafe_allow_html=True)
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
                """, unsafe_allow_html=True)'''

new_editorial_block = '''        st.markdown(f'<div style="font-family:\\'Plus Jakarta Sans\\',sans-serif; font-size:0.82rem; font-weight:700; text-transform:uppercase; letter-spacing:0.06em; color:{TEXT_SECONDARY}; margin: 4px 0 8px 2px;">Selección editorial · Lo imperdible para hoy</div>', unsafe_allow_html=True)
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
        st.markdown("".join(cards_editorial_html), unsafe_allow_html=True)'''

assert old_editorial_block in code, "No se encontró old_editorial_block"
code = code.replace(old_editorial_block, new_editorial_block, 1)

# 3. Potenciar "Modo Caja" con filtro instantáneo de local en la fila ("¿En qué comercio estás?")
old_caja_header = '''    if st.session_state.modo_caja and not df.empty:
        st.markdown(
            f'<div style="background:linear-gradient(135deg,#0F2C59,#0284C7); color:#FFFFFF; padding:12px 16px; border-radius:13px; margin-bottom:14px; font-size:0.88rem;">'
            f'<b>⚡ Modo Caja activo ({dia_hoy_nombre})</b> · Mostrando exactamente qué app abrir y qué tarjeta pasar hoy para no perder el reintegro.'
            f'</div>',
            unsafe_allow_html=True
        )
        for _, r_c in df.head(12).iterrows():'''

new_caja_header = '''    if st.session_state.modo_caja:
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
        for _, r_c in df_caja_view.head(8).iterrows():'''

assert old_caja_header in code, "No se encontró old_caja_header"
code = code.replace(old_caja_header, new_caja_header, 1)

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("app_promos.py", doraise=True)
print("✅ UX móvil optimizada: carrusel táctil, Modo Caja con filtro rápido de local y tarjetas compactas.")
