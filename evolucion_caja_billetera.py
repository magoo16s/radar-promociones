import py_compile

with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

# ==============================================================================
# 1. PERSISTENCIA EN URL (st.query_params) + ESTADOS DE MODO CAJA, MONTO Y TOPES
# ==============================================================================
init_marker = 'if "zona_sel" not in st.session_state:'
init_persistencia = '''# Sincronización inicial desde URL (st.query_params) para recordar Mi Billetera y Topes usados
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

if "zona_sel" not in st.session_state:'''

assert init_marker in code, "No se encontró init_marker"
code = code.replace(init_marker, init_persistencia, 1)

# Helper para sincronizar billetera y topes usados hacia st.query_params
helper_sync = '''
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
'''

if "def sincronizar_url_billetera" not in code:
    code = code.replace("def obtener_ultima_actualizacion():", helper_sync + "\ndef obtener_ultima_actualizacion():", 1)

# ==============================================================================
# 2. CSS PARA SIMULADOR DE COMPRA, MODO CAJA Y TARJETAS CON TOPE USADO
# ==============================================================================
css_nuevos = """
    /* Pill de ahorro real en simulador */
    .simulador-ahorro-pill {{
        display: block;
        background: linear-gradient(135deg, #065F46 0%, #059669 100%);
        color: #FFFFFF;
        font-weight: 700;
        font-size: 0.85rem;
        padding: 7px 11px;
        border-radius: 10px;
        margin-top: 8px;
        box-shadow: 0 4px 12px rgba(5, 150, 105, 0.25);
        font-variant-numeric: tabular-nums;
    }}
    .simulador-neto-sub {{
        display: block;
        font-size: 0.74rem;
        font-weight: 500;
        color: #D1FAE5;
        margin-top: 1px;
    }}

    /* Modo Caja: tarjeta gigante de ejecución rápida */
    .caja-card {{
        background: {BG_CARD};
        border: 2px solid #0284C7;
        border-radius: 18px;
        padding: 18px 20px;
        margin-bottom: 14px;
        box-shadow: 0 10px 28px rgba(2, 132, 199, 0.16);
    }}
    .caja-step {{
        background: {BG_APP};
        border: 1px solid {BORDER_CARD};
        border-radius: 11px;
        padding: 9px 12px;
        margin-top: 8px;
        font-size: 0.88rem;
        color: {TEXT_PRIMARY};
    }}

    /* Tarjeta atenuada cuando el usuario marcó "Ya usé este tope" */
    .promo-card-usada {{
        opacity: 0.56;
        filter: grayscale(0.35);
    }}
"""

if ".simulador-ahorro-pill" not in code:
    code = code.replace("    /* Widget flotante chat abajo a la derecha", css_nuevos + "\n    /* Widget flotante chat abajo a la derecha", 1)

# ==============================================================================
# 3. PRECARGAR BANCOS DESDE URL SI EXISTEN EN st.session_state.bancos_qp_inicial
# ==============================================================================
if "bancos_qp_inicial" in code:
    # Buscar donde se arman los checkboxes de entidades en la columna izquierda
    target_chk = 'st.checkbox(ent, key=f"chk_ent_{ent}")'
    if target_chk in code:
        code = code.replace(
            target_chk,
            'st.checkbox(ent, value=(ent in st.session_state.get("bancos_qp_inicial", []) or st.session_state.get(f"chk_ent_{ent}", False)), key=f"chk_ent_{ent}")'
        )

# Llamar a sincronizar_url_billetera justo después de calcular entidades_seleccionadas
target_sync_call = '    ruta_zona = f" > {st.session_state.zona_sel}" if st.session_state.zona_sel != "Todo el país" else ""'
if "sincronizar_url_billetera(" not in code and target_sync_call in code:
    code = code.replace(
        target_sync_call,
        '    sincronizar_url_billetera(st.session_state.zona_sel, entidades_seleccionadas, st.session_state.topes_usados)\n' + target_sync_call,
        1
    )

# ==============================================================================
# 4. BARRA SUPERIOR INTERACTIVA: SIMULADOR DE COMPRA + MODO CAJA + INDICADOR BILLETERA
# ==============================================================================
marcador_breadcrumb = '    sello_upd = obtener_ultima_actualizacion()'
barra_herramientas_compra = '''    # BARRA DE HERRAMIENTAS DE COMPRA: SIMULADOR DE MONTO + MODO CAJA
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
        df = df[df["dias_semana"].str.contains(f"{dia_hoy_nombre}|Todos los días", case=False, na=False)]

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

    sello_upd = obtener_ultima_actualizacion()'''

assert marcador_breadcrumb in code, "No se encontró marcador_breadcrumb"
code = code.replace(marcador_breadcrumb, barra_herramientas_compra, 1)

# ==============================================================================
# 5. RENDERIZADO ESPECIAL EN MODO CAJA + PILL DE SIMULADOR + BOTÓN "YA USÉ ESTE TOPE"
# ==============================================================================
# Ocultar cinta editorial cuando Modo Caja está activo
code = code.replace(
    'if st.session_state.rubro_sel == "Todos" and not busqueda_libre.strip() and not df.empty:',
    'if not st.session_state.modo_caja and st.session_state.rubro_sel == "Todos" and not busqueda_libre.strip() and not df.empty:'
)

# Inyectar vista rápida Modo Caja antes de la grilla estándar
marcador_vacio = "    if df.empty:"
vista_modo_caja = '''    if st.session_state.modo_caja and not df.empty:
        st.markdown(
            f'<div style="background:linear-gradient(135deg,#0F2C59,#0284C7); color:#FFFFFF; padding:12px 16px; border-radius:13px; margin-bottom:14px; font-size:0.88rem;">'
            f'<b>⚡ Modo Caja activo ({dia_hoy_nombre})</b> · Mostrando exactamente qué app abrir y qué tarjeta pasar hoy para no perder el reintegro.'
            f'</div>',
            unsafe_allow_html=True
        )
        for _, r_c in df.head(12).iterrows():
            pct_c = f"{int(r_c['porcentaje'])}% OFF" if r_c["porcentaje"] > 0 else "Beneficio"
            tope_c = f"Tope ${int(r_c['tope_reintegro']):,}".replace(",", ".") if r_c["tope_reintegro"] > 0 else "Sin tope"
            sim_c_html = ""
            if st.session_state.monto_simulador > 0 and r_c["ahorro_simulado"] > 0:
                ah_f = f"${int(round(r_c['ahorro_simulado'])):,}".replace(",", ".")
                nt_f = f"${int(round(r_c['neto_simulado'])):,}".replace(",", ".")
                sim_c_html = f'<div class="simulador-ahorro-pill">En tu compra de ${st.session_state.monto_simulador:,} te vuelven {ah_f} <span class="simulador-neto-sub">Pagás neto: {nt_f}</span></div>'.replace(",", ".")

            app_instruccion = "Abrí la app MODO o la app de tu banco y escaneá con QR MODO." if "modo" in str(r_c["medio_pago"]).lower() else f"Pagá directo con {r_c['medio_pago']} (evitá billeteras de terceros)."
            st.markdown(f"""
            <div class="caja-card">
                <div style="display:flex; justify-content:space-between; align-items:center; gap:10px; flex-wrap:wrap;">
                    <span style="font-size:1.12rem; font-weight:800; color:{TEXT_PRIMARY};">{r_c['entidad']} · {r_c['comercio']}</span>
                    <span class="promo-badge-off" style="font-size:1.08rem;">{pct_c} · {tope_c}</span>
                </div>
                {sim_c_html}
                <div class="caja-step"><b>1. Cómo pagar:</b> {app_instruccion}</div>
                <div class="caja-step"><b>2. Acumulabilidad:</b> {r_c['estado_acumulable']} — {r_c['detalle_acumulable']}</div>
            </div>
            """, unsafe_allow_html=True)
    elif df.empty:'''

code = code.replace(marcador_vacio, vista_modo_caja, 1)

# Agregar pill de simulador y clase promo-card-usada + botón "Ya usé este tope" en las tarjetas normales
old_card_top = '''                    html_tarjeta = (
                        f'<div class="promo-card">' '''

new_card_top = '''                    pid_int = int(row["id"])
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

                    html_tarjeta = (
                        f'<div class="promo-card{clase_usada}">' '''

assert old_card_top.strip() in code, "No se encontró old_card_top"
code = code.replace(old_card_top.strip(), new_card_top.strip(), 1)

code = code.replace(
    'f\'<div style="margin-bottom:6px;">{urgencia_html}</div>\'',
    'f\'<div style="margin-bottom:6px;">{usada_badge}{urgencia_html}</div>\''
)
code = code.replace(
    'f\'{optima_html}\'',
    'f\'{optima_html}{simulador_card_html}\''
)

# Agregar botón discreto debajo de cada tarjeta para marcar/desmarcar "Ya usé este tope"
target_render_md = "                    st.markdown(html_tarjeta, unsafe_allow_html=True)"
boton_tope_usado = '''                    st.markdown(html_tarjeta, unsafe_allow_html=True)
                    lbl_tope_btn = "↩ Reactivar tope" if es_usada else "✓ Ya usé este tope este mes"
                    if st.button(lbl_tope_btn, key=f"btn_tope_{pid_int}", use_container_width=True):
                        if es_usada:
                            st.session_state.topes_usados.discard(pid_int)
                        else:
                            st.session_state.topes_usados.add(pid_int)
                        sincronizar_url_billetera(st.session_state.zona_sel, entidades_seleccionadas, st.session_state.topes_usados)
                        st.rerun()'''

assert target_render_md in code, "No se encontró target_render_md"
code = code.replace(target_render_md, boton_tope_usado, 1)

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("app_promos.py", doraise=True)
print("✅ Modo Caja, Simulador de Compra Real, Billetera Persistente y Control de Topes integrados.")
