import re
import py_compile

with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

# 1. Helper para registrar reportes comunitarios en SQLite
helper_reportes = '''
def registrar_reporte_promo(promo_id, motivo):
    conn = sqlite3.connect("promos_bancarias.db")
    cur = conn.cursor()
    ahora = datetime.now().strftime("%d/%m/%Y %H:%M")
    cur.execute(
        "INSERT INTO reportes_usuarios (promo_id, motivo, fecha_hora) VALUES (?, ?, ?)",
        (int(promo_id), motivo, ahora)
    )
    cur.execute(
        "UPDATE promociones SET reportes_count = COALESCE(reportes_count, 0) + 1 WHERE id = ?",
        (int(promo_id),)
    )
    cur.execute(
        "UPDATE promociones SET estado_auditoria = 'En revisión' WHERE id = ? AND COALESCE(reportes_count, 0) >= 2",
        (int(promo_id),)
    )
    conn.commit()
    conn.close()
'''

if "def registrar_reporte_promo" not in code:
    code = code.replace("def obtener_ultima_actualizacion():", helper_reportes + "\ndef obtener_ultima_actualizacion():", 1)

# 2. Asegurar columnas nuevas en df_all y excluir promociones con estado_auditoria == 'Vencida'
old_cols_loop = 'for col_n, def_v in [("zona_geografica", "Todo el país"), ("estado_acumulable", "Condicional · Según local"), ("detalle_acumulable", ""), ("alerta_vencimiento", "")]:'
new_cols_loop = '''for col_n, def_v in [
    ("zona_geografica", "Todo el país"),
    ("estado_acumulable", "Condicional · Según local"),
    ("detalle_acumulable", ""),
    ("alerta_vencimiento", ""),
    ("canal_valido", "Presencial y Online"),
    ("rail_pago", ""),
    ("exclusiones_criticas", ""),
    ("demora_acreditacion", "En resumen de tarjeta"),
    ("url_fuente", "https://www.modo.com.ar/promos"),
    ("estado_auditoria", "Verificada"),
    ("reportes_count", 0),
]:'''

if old_cols_loop in code:
    code = code.replace(old_cols_loop, new_cols_loop, 1)

# Filtrar vencidas apenas se carga df_all
if 'df_all = df_all[df_all["estado_auditoria"] != "Vencida"]' not in code:
    code = code.replace(
        'df_all["zona_geografica"] = df_all["zona_geografica"].fillna("Todo el país")',
        'df_all["zona_geografica"] = df_all["zona_geografica"].fillna("Todo el país")\n    df_all = df_all[df_all["estado_auditoria"].fillna("Verificada") != "Vencida"].copy()',
        1
    )

# 3. Reescribir detectar_combos_del_dia para que NUNCA invente porcentajes extra;
#    solo combina dos registros vigentes reales de la base que no sean "No acumulable".
nuevo_detector_combos = '''def detectar_combos_del_dia(df_dia):
    if df_dia.empty:
        return []
    df_validas = df_dia[
        (~df_dia["estado_acumulable"].str.startswith("No acumulable", na=False)) &
        (df_dia["estado_auditoria"].fillna("Verificada") == "Verificada") &
        (df_dia["porcentaje"] > 0)
    ].copy()
    if len(df_validas) < 2:
        return []

    combos = []
    vistas = set()
    filas = df_validas.to_dict("records")
    for i in range(len(filas)):
        for j in range(i + 1, len(filas)):
            a, b = filas[i], filas[j]
            if a["entidad"] == b["entidad"]:
                continue
            if a["rubro"] != b["rubro"]:
                continue
            coms_a = {c.strip().lower() for c in str(a["comercio"]).split("/") if c.strip()}
            coms_b = {c.strip().lower() for c in str(b["comercio"]).split("/") if c.strip()}
            comun = coms_a.intersection(coms_b)
            if not comun:
                continue
            com_nombre = sorted(comun)[0].title()
            clave = tuple(sorted([a["entidad"], b["entidad"]]) + [com_nombre])
            if clave in vistas:
                continue
            vistas.add(clave)
            # Solo suma porcentajes si una es billetera/MODO y otra banco, aclarando que aplica sujeto a tope individual
            es_billetera_a = a["entidad"] in ["MODO", "Mercado Pago", "Personal Pay", "Ualá", "Naranja X", "Cuenta DNI", "Buepp"]
            es_billetera_b = b["entidad"] in ["MODO", "Mercado Pago", "Personal Pay", "Ualá", "Naranja X", "Cuenta DNI", "Buepp"]
            if es_billetera_a != es_billetera_b:
                pct_total = int(a["porcentaje"]) + int(b["porcentaje"])
                combos.append({
                    "titulo": f"{a['entidad']} ({int(a['porcentaje'])}%) + {b['entidad']} ({int(b['porcentaje'])}%) en {com_nombre}",
                    "ahorro_texto": f"Hasta {pct_total}% combinado (dos promos vigentes reales)",
                    "detalle": f"1) {a['rail_pago'] or a['medio_pago']} · 2) {b['rail_pago'] or b['medio_pago']}. Sujeto a topes individuales de cada entidad."
                })
    return combos[:6]
'''

pattern_combos = re.compile(r"def detectar_combos_del_dia\(.*?\n(?=# =|def |if __name__|with st\.)", re.S)
if pattern_combos.search(code):
    code = pattern_combos.sub(nuevo_detector_combos + "\n\n", code, count=1)

# 4. Mostrar rail_pago, canal_valido, exclusiones y demora en Modo Caja
old_caja_steps = '''                f'<div class="caja-step"><b>1. Cómo pagar:</b> {app_instruccion}</div>'
                f'<div class="caja-step"><b>2. Acumulabilidad:</b> {r_c["estado_acumulable"]} — {r_c["detalle_acumulable"]}</div>' '''

new_caja_steps = '''                f'<div class="caja-step"><b>1. Cómo pagar ({r_c.get("canal_valido", "Presencial")}):</b> {r_c.get("rail_pago") or app_instruccion}</div>'
                f'<div class="caja-step"><b>2. Letra chica y acreditación:</b> {r_c.get("exclusiones_criticas", "")} · <i>{r_c.get("demora_acreditacion", "")}</i></div>'
                f'<div class="caja-step"><b>3. Acumulabilidad:</b> {r_c["estado_acumulable"]} · <a href="{r_c.get("url_fuente", "https://www.modo.com.ar/promos")}" target="_blank" style="color:#0284C7; font-weight:600; text-decoration:none;">🔗 Ver legales oficiales</a></div>' '''

if old_caja_steps.strip() in code:
    code = code.replace(old_caja_steps.strip(), new_caja_steps.strip(), 1)

# 5. En las tarjetas estándar: mostrar badge si está "En revisión", línea compacta de rail/exclusiones/demora y enlace a legales oficiales
old_card_footer = '''                    html_tarjeta = (
                        f'<div class="promo-card{clase_usada}">' '''

new_card_footer = '''                    en_revision = str(row.get("estado_auditoria", "Verificada")) == "En revisión"
                    rev_badge = '<span class="urgencia-vence">⚠️ En revisión por reportes</span> ' if en_revision else ""
                    rail_txt = str(row.get("rail_pago") or row.get("medio_pago") or "").strip()
                    canal_txt = str(row.get("canal_valido") or "").strip()
                    excl_txt = str(row.get("exclusiones_criticas") or "").strip()
                    demora_txt = str(row.get("demora_acreditacion") or "").strip()
                    url_legales = str(row.get("url_fuente") or "https://www.modo.com.ar/promos").strip()

                    auditoria_html = (
                        f'<div style="margin-top:8px; padding-top:8px; border-top:1px dashed {BORDER_CARD}; font-size:0.75rem; color:{TEXT_SECONDARY}; line-height:1.4;">'
                        f'<div><b>Canal:</b> {canal_txt} · <b>Acredita:</b> {demora_txt}</div>'
                        f'<div style="color:#B45309; margin-top:2px;"><b>Atención:</b> {excl_txt}</div>'
                        f'<div style="margin-top:4px;"><a href="{url_legales}" target="_blank" style="color:#0284C7; font-weight:600; text-decoration:none;">🔗 Ver legales oficiales</a></div>'
                        f'</div>'
                    )

                    html_tarjeta = (
                        f'<div class="promo-card{clase_usada}">' '''

assert old_card_footer.strip() in code, "No se encontró old_card_footer"
code = code.replace(old_card_footer.strip(), new_card_footer.strip(), 1)

code = code.replace(
    'f\'<div style="margin-bottom:6px;">{usada_badge}{urgencia_html}</div>\'',
    'f\'<div style="margin-bottom:6px;">{rev_badge}{usada_badge}{urgencia_html}</div>\''
)
code = code.replace(
    'f\'{optima_html}{simulador_card_html}\'',
    'f\'{optima_html}{simulador_card_html}{auditoria_html}\''
)

# 6. Agregar fila compacta debajo de cada tarjeta con "✓ Ya usé este tope" + popover "⚠️ Reportar"
old_tope_block = '''                    lbl_tope_btn = "↩ Reactivar tope" if es_usada else "✓ Ya usé este tope este mes"
                    if st.button(lbl_tope_btn, key=f"btn_tope_{pid_int}", use_container_width=True):
                        if es_usada:
                            st.session_state.topes_usados.discard(pid_int)
                        else:
                            st.session_state.topes_usados.add(pid_int)
                        sincronizar_url_billetera(st.session_state.zona_sel, entidades_seleccionadas, st.session_state.topes_usados)
                        st.rerun()'''

new_tope_y_reporte_block = '''                    col_t1, col_t2 = st.columns([2.2, 1.1])
                    with col_t1:
                        lbl_tope_btn = "↩ Reactivar tope" if es_usada else "✓ Ya usé este tope"
                        if st.button(lbl_tope_btn, key=f"btn_tope_{pid_int}", use_container_width=True):
                            if es_usada:
                                st.session_state.topes_usados.discard(pid_int)
                            else:
                                st.session_state.topes_usados.add(pid_int)
                            sincronizar_url_billetera(st.session_state.zona_sel, entidades_seleccionadas, st.session_state.topes_usados)
                            st.rerun()
                    with col_t2:
                        with st.popover("⚠️ Reportar", use_container_width=True):
                            st.caption("Ayudanos a mantener el dato limpio:")
                            motivo_rep = st.radio(
                                "Motivo",
                                ["Ya venció", "No aplicó en el local", "Cambió el tope o día"],
                                key=f"rad_rep_{pid_int}",
                                label_visibility="collapsed"
                            )
                            if st.button("Enviar reporte", key=f"send_rep_{pid_int}", use_container_width=True):
                                registrar_reporte_promo(pid_int, motivo_rep)
                                st.toast("Reporte registrado. ¡Gracias por avisar!")
                                st.rerun()'''

assert old_tope_block in code, "No se encontró old_tope_block"
code = code.replace(old_tope_block, new_tope_y_reporte_block, 1)

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("app_promos.py", doraise=True)
print("✅ Paso 2 aplicado: reglas anti-rechazo, legales oficiales, combos reales y reporte estilo Waze.")
