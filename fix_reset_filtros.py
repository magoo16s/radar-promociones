with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

# 1. Ejecutar el reset al inicio de la app (antes de instanciar ningun widget)
hook_inicio = '''# ==============================================================================
# INICIALIZACIÓN DE ESTADO + RECUPERACIÓN DE "MIS BANCOS" DESDE URL (?bancos=...)
# ==============================================================================
if st.session_state.pop("reset_pendiente", False):
    st.session_state.rubro_sel = "Todos"
    st.session_state.dia_sel = "Todos los días"
    st.session_state.solo_cuotas = False
    st.session_state.solo_jubilados_cud = False
    st.session_state.solo_modo = False
    for k in list(st.session_state.keys()):
        if k.startswith(("chk_ent_", "chk_seg_")):
            st.session_state[k] = False
    if "bancos" in st.query_params:
        del st.query_params["bancos"]
'''

code = code.replace(
    '# ==============================================================================\n# INICIALIZACIÓN DE ESTADO + RECUPERACIÓN DE "MIS BANCOS" DESDE URL (?bancos=...)\n# ==============================================================================',
    hook_inicio,
    1
)

# 2. Reemplazar los dos bloques que modificaban chk_ent_ / chk_seg_ tarde por reset_pendiente = True
bloque_viejo_1 = '''            if st.button("🔄 Limpiar todos los filtros", use_container_width=True):
                st.session_state.rubro_sel = "Todos"
                st.session_state.dia_sel = "Todos los días"
                st.session_state.solo_cuotas = False
                st.session_state.solo_jubilados_cud = False
                st.session_state.solo_modo = False
                for k in list(st.session_state.keys()):
                    if k.startswith(("chk_ent_", "chk_seg_")):
                        st.session_state[k] = False
                if "bancos" in st.query_params:
                    del st.query_params["bancos"]
                st.rerun()'''

bloque_nuevo_1 = '''            if st.button("🔄 Limpiar todos los filtros", use_container_width=True):
                st.session_state.reset_pendiente = True
                st.rerun()'''

code = code.replace(bloque_viejo_1, bloque_nuevo_1)

bloque_viejo_2 = '''        if st.button("🔄 Ver todas las promociones disponibles sin restricciones", type="primary"):
            st.session_state.rubro_sel = "Todos"
            st.session_state.dia_sel = "Todos los días"
            st.session_state.solo_cuotas = False
            st.session_state.solo_jubilados_cud = False
            st.session_state.solo_modo = False
            for k in list(st.session_state.keys()):
                if k.startswith(("chk_ent_", "chk_seg_")):
                    st.session_state[k] = False
            st.rerun()'''

bloque_nuevo_2 = '''        if st.button("🔄 Ver todas las promociones disponibles sin restricciones", type="primary"):
            st.session_state.reset_pendiente = True
            st.rerun()'''

code = code.replace(bloque_viejo_2, bloque_nuevo_2)

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

import py_compile
py_compile.compile("app_promos.py", doraise=True)
print("✅ Botón 'Limpiar todos los filtros' corregido sin StreamlitWidgetAlreadyInstantiatedError.")
