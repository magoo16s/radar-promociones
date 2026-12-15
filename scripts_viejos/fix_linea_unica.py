with open("app_promos.py", "r") as f:
    lines = f.readlines()

nueva_funcion = '''def render_tarjeta_promo(r: pd.Series):
    compra_optima = int(round(r["tope_reintegro"] / (r["porcentaje"] / 100.0))) if r["porcentaje"] > 0 else 0
    bg_marca, acento_marca = COLORES_MARCA.get(r["entidad"], ("#1E293B", "#38BDF8"))
    seg_raw = str(r["segmento"])
    seg_low = seg_raw.lower()
    if any(k in seg_low for k in ["jubilado", "pensionado", "discapacidad", "cud"]):
        seg_cls = "seg-pill-soc"
    elif any(k in seg_low for k in ["black", "selecta", "éminent", "eminent", "premium", "signature", "singular", "identité", "exclusive", "búho", "top", "alto"]):
        seg_cls = "seg-pill-vip"
    else:
        seg_cls = "seg-pill-std"

    prog = str(r.get("programa_loyalty", "Descuento Directo"))
    # Evitamos redundancia en el badge para que entre todo en una sola línea
    seg_corto = seg_raw.replace(" / Loyalty", "").replace(" / Quiero!", "").replace(" / SuperClub+", "").replace(" / Puntos BBVA", "").replace(" / Club Nación", "")
    prog_corto = prog.replace(" / Loyalty", "").replace(" Santander", "").replace(" Galicia", "")
    prog_badge = ""
    if prog and prog != "Descuento Directo":
        prog_badge = f'<span style="display:inline-flex; align-items:center; gap:3px; background:rgba(168,85,247,0.24); color:#E9D5FF; border:1px solid #A855F7; font-size:0.71rem; font-weight:700; padding:3px 7px; border-radius:7px; white-space:nowrap;">🏆 {prog_corto}</span>'

    cuotas_txt = f"  •  💳 <b style='color:#FDE047;'>{int(r['cuotas_sin_interes'])} cuotas s/int</b>" if r["cuotas_sin_interes"] > 0 else ""
    tope_fmt = f"${int(r['tope_reintegro']):,}".replace(",", ".")
    opt_fmt = f"${compra_optima:,}".replace(",", ".")

    html = (
        f'<div class="coupon-card" style="border-left: 5px solid {acento_marca};">'
        f'<div style="display:flex; justify-content:space-between; align-items:center; gap:6px; margin-bottom:10px; flex-wrap:nowrap;">'
        f'<div style="display:flex; align-items:center; gap:5px; flex-wrap:nowrap; overflow:hidden;">'
        f'<span class="ent-pill" style="background:{bg_marca}; border: 1px solid {acento_marca}; font-size:0.74rem; padding:3px 8px; white-space:nowrap;">{r["entidad"]}</span>'
        f'<span class="{seg_cls}" style="font-size:0.71rem; padding:3px 7px; white-space:nowrap;">{seg_corto}</span>'
        f'{prog_badge}'
        f'</div>'
        f'<span class="pct-pill" style="font-size:0.95rem; padding:4px 10px; white-space:nowrap; flex-shrink:0;">{int(r["porcentaje"])}% OFF</span>'
        f'</div>'
        f'<div style="font-size:1.04rem; font-weight:700; color:#FFFFFF; margin-bottom:2px;">{r["comercio"]}</div>'
        f'<div style="font-size:0.78rem; color:#94A3B8; font-weight:600; text-transform:uppercase;">{r["rubro"]}</div>'
        f'<div class="coupon-divider"></div>'
        f'<div class="coupon-metrics">'
        f'<div><span style="color:#94A3B8; font-size:0.74rem; display:block;">TOPE REINTEGRO</span><b style="color:#F8FAFC;">{tope_fmt}</b> <span style="color:#94A3B8; font-size:0.76rem;">({r["frecuencia_tope"]})</span></div>'
        f'<div style="text-align:right;"><span style="color:#94A3B8; font-size:0.74rem; display:block;">COMPRA ÓPTIMA (100% TOPE)</span><b style="color:#38BDF8;">{opt_fmt}</b></div></div>'
        f'<div style="font-size:0.84rem; color:#CBD5E1; line-height:1.5;">'
        f'📱 <b>Pago:</b> {r["medio_pago"]}{cuotas_txt}<br>'
        f'📅 <b>Días:</b> <span style="color:#6EE7B7; font-weight:600;">{r["dias_semana"]}</span><br>'
        f'<span style="color:#94A3B8; font-size:0.80rem;">ℹ️ {r["vigencia_detalle"]}</span></div></div>'
    )
    st.markdown(html, unsafe_allow_html=True)
'''

inicio = next(i for i, l in enumerate(lines) if l.startswith("def render_tarjeta_promo"))
fin = next(i for i, l in enumerate(lines) if l.startswith("def extraer_y_guardar_promo_ia"))

nuevo_codigo = "".join(lines[:inicio]) + nueva_funcion + "\n" + "".join(lines[fin:])
with open("app_promos.py", "w") as f:
    f.write(nuevo_codigo)
print("✅ Encabezado de tarjeta compactado en una sola línea.")
