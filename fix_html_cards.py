with open("app_promos.py", "r") as f:
    code = f.read()

inicio_card = code.find('st.markdown(f"""\n                <div class="promo-card">')
fin_card = code.find('                """, unsafe_allow_html=True)') + len('                """, unsafe_allow_html=True)')

card_limpia = '''html_tarjeta = (
                    f'<div class="promo-card">'
                    f'<div>'
                    f'<div style="display:flex; align-items:center; justify-content:space-between; margin-bottom:10px;">'
                    f'<div style="display:flex; align-items:center; gap:8px;">{logo_html}<span style="font-weight:700; font-size:0.9rem;">{row["entidad"]}</span></div>'
                    f'<span style="font-size:0.74rem; color:{TEXT_SECONDARY}; font-weight:600;">{row["rubro"]}</span>'
                    f'</div>'
                    f'<div><span class="promo-badge-off">{pct_txt}</span>{cuotas_html}</div>'
                    f'<div class="promo-comercio">{row["comercio"]}</div>'
                    f'<div class="promo-meta">💳 <b>{row["segmento"]}</b> • {row["medio_pago"]}</div>'
                    f'<div class="promo-meta">📅 {row["dias_semana"]}</div>'
                    f'<div class="promo-tope">{tope_txt}</div>'
                    f'</div>'
                    f'<div class="promo-footer-tag">{row["vigencia_detalle"]}</div>'
                    f'</div>'
                )
                st.markdown(html_tarjeta, unsafe_allow_html=True)'''

if inicio_card != -1 and fin_card != -1:
    code = code[:inicio_card] + card_limpia + code[fin_card:]
    with open("app_promos.py", "w") as f:
        f.write(code)
    print("✅ Plantilla HTML de tarjetas compactada sin sangrías.")
else:
    print("⚠️ No se encontró el bloque de la tarjeta.")
