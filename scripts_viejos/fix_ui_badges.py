with open("app_promos.py", "r") as f:
    code = f.read()

# 1. Evitar que el contenedor superior y la píldora de porcentaje se partan en dos renglones
code = code.replace(
    '.coupon-top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; gap: 8px; }',
    '.coupon-top { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 10px; gap: 10px; }\n    .badges-wrap { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }'
)
code = code.replace(
    '.pct-pill { background: linear-gradient(135deg, #10B981 0%, #059669 100%); color: #FFFFFF; font-weight: 800; font-size: 1.12rem; padding: 4px 12px; border-radius: 10px; }',
    '.pct-pill { background: linear-gradient(135deg, #10B981 0%, #059669 100%); color: #FFFFFF; font-weight: 800; font-size: 1.05rem; padding: 5px 12px; border-radius: 10px; white-space: nowrap; flex-shrink: 0; }'
)

# 2. Envolver los badges en .badges-wrap y darle display:inline-flex + white-space:nowrap al badge violeta
old_top_html = '''        f'<div class="coupon-top"><div>'
        f'<span class="ent-pill" style="background:{bg_marca}; border: 1px solid {acento_marca};">{r["entidad"]}</span>'
        f'<span class="{seg_cls}">{r["segmento"]}</span>'
        f'{f" <span style=\\'background:rgba(168,85,247,0.22); color:#E9D5FF; border:1px solid #A855F7; font-size:0.74rem; font-weight:700; padding:3px 8px; border-radius:8px; margin-left:4px;\\'>💎 {r.get(\\'programa_loyalty\\', \\'\\')}</span>" if r.get("programa_loyalty", "Descuento Directo") != "Descuento Directo" else ""}'
        f'</div>'
        f'<span class="pct-pill">{int(r["porcentaje"])}% OFF</span></div>\''''

new_top_html = '''        f'<div class="coupon-top"><div class="badges-wrap">'
        f'<span class="ent-pill" style="background:{bg_marca}; border: 1px solid {acento_marca}; white-space:nowrap;">{r["entidad"]}</span>'
        f'<span class="{seg_cls}" style="white-space:nowrap;">{r["segmento"]}</span>'
        f'{f"<span style=\\'display:inline-flex; align-items:center; gap:4px; background:rgba(168,85,247,0.22); color:#E9D5FF; border:1px solid #A855F7; font-size:0.74rem; font-weight:700; padding:3px 9px; border-radius:8px; white-space:nowrap;\\'>🏆 {r.get(\\'programa_loyalty\\', \\'\\')}</span>" if r.get("programa_loyalty", "Descuento Directo") != "Descuento Directo" else ""}'
        f'</div>'
        f'<span class="pct-pill">{int(r["porcentaje"])}% OFF</span></div>\''''

code = code.replace(old_top_html, new_top_html)

# 3. Renombrar la solapa y encabezados a una denominación genérica para todas las entidades
code = code.replace('"💎 Puntos & Niveles Loyalty"', '"🏆 Programas de Puntos y Beneficios"')
code = code.replace(
    'st.subheader("💎 Programas de Fidelidad, Puntos e Inversiones (Loyalty)")',
    'st.subheader("🏆 Programas de Puntos, Clubes y Niveles por Saldo / Consumo")'
)
code = code.replace(
    'prog_sel = lc1.selectbox("Programa de Fidelidad:",',
    'prog_sel = lc1.selectbox("Programa / Club de Puntos:",'
)

with open("app_promos.py", "w") as f:
    f.write(code)
print("✅ Badges alineados en una sola pieza y solapa actualizada.")
