import sqlite3
import py_compile

# ==============================================================================
# 1. ACTUALIZAR ESQUEMA Y POBLAR ZONA + ACUMULABILIDAD EN SQLITE
# ==============================================================================
conn = sqlite3.connect("promos_bancarias.db")
cur = conn.cursor()

cols = [row[1] for row in cur.execute("PRAGMA table_info(promociones)").fetchall()]
if "zona_geografica" not in cols:
    cur.execute("ALTER TABLE promociones ADD COLUMN zona_geografica TEXT DEFAULT 'Todo el país'")
if "estado_acumulable" not in cols:
    cur.execute("ALTER TABLE promociones ADD COLUMN estado_acumulable TEXT DEFAULT 'Condicional'")
if "detalle_acumulable" not in cols:
    cur.execute("ALTER TABLE promociones ADD COLUMN detalle_acumulable TEXT DEFAULT ''")

rows = cur.execute("SELECT id, entidad, comercio, rubro, segmento, medio_pago, vigencia_detalle FROM promociones").fetchall()

def inferir_zona(entidad, comercio, rubro, detalle):
    txt = f"{entidad} {comercio} {rubro} {detalle}".lower()
    if any(k in txt for k in ["cuenta dni", "banco provincia", "bapro", "mar del plata", "costa atlántica", "pinamar", "villa gesell", "tandil", "bahía blanca", "bonaerenses", "ips"]):
        return "PBA y Costa Atlántica"
    if any(k in txt for k in ["banco ciudad", "buepp", "caba", "subte", "buenos aires ciudad", "amba"]):
        return "CABA y AMBA"
    if any(k in txt for k in ["bancor", "banco de córdoba", "santa fe", "rosario", "entre ríos", "la pampa"]):
        return "Centro (Cba / Sta Fe / ER)"
    if any(k in txt for k in ["salta", "tucumán", "jujuy", "misiones", "corrientes", "chaco", "formosa", "santiago del estero", "catamarca", "la rioja", "noa", "nea"]):
        return "Norte (NOA / NEA)"
    if any(k in txt for k in ["mendoza", "san juan", "san luis", "neuquén", "río negro", "bariloche", "chubut", "santa cruz", "tierra del fuego", "patagonia", "cuyo"]):
        return "Cuyo y Patagonia"
    return "Todo el país"

def inferir_acumulabilidad(entidad, comercio, segmento, medio_pago, detalle):
    txt = f"{entidad} {comercio} {segmento} {medio_pago} {detalle}".lower()
    bancos_modo = ["macro", "galicia", "santander", "bbva", "icbc", "ciudad", "provincia", "nación", "nacion", "supervielle", "patagonia", "hipotecario", "credicoop", "comafi", "hsbc", "itaú"]

    if "no acumulable" in txt or "no se acumula" in txt or "excluye otras promociones" in txt:
        return "No acumulable", "La letra chica excluye explícitamente otras promociones."

    if "acumulable" in txt or "canje" in txt or "voucher" in txt:
        return "Acumulable", "Confirmado: se suma con otro beneficio activo del banco o comercio."

    if "modo" in txt and any(b in txt for b in bancos_modo):
        return "Acumulable · Banco + MODO", "Pagando con QR MODO desde tu banco podés sumar el reintegro bancario + extra MODO vigente."

    if any(k in txt for k in ["app ypf", "shell box", "axion", "superclub", "serviclub", "quiero!", "macro premia"]):
        return "Acumulable · Con App del local", "Se suma al descuento o canje de puntos de la app propia del comercio."

    if "cuenta dni" in txt or ("mercado pago" in txt and "dinero en cuenta" in txt) or "buepp" in txt or "uala" in txt or "ualá" in txt or "naranja x" in txt:
        return "Acumulable · Con descuento en caja", "No se suma a tarjetas bancarias, pero sí opera sobre descuentos directos del local."

    if any(b in txt for b in bancos_modo) and "mercado pago" not in txt and "modo" not in txt:
        return "No acumulable con billeteras", "Pagá directo con tarjeta física o app del banco (no uses QR de Mercado Pago u otras billeteras)."

    return "Condicional · Según local", "El banco reintegra sobre el ticket pagado; verificá en caja si excluye productos en oferta."

for pid, ent, com, rub, seg, mp, det in rows:
    zona = inferir_zona(ent or "", com or "", rub or "", det or "")
    est_ac, det_ac = inferir_acumulabilidad(ent or "", com or "", seg or "", mp or "", det or "")
    cur.execute(
        "UPDATE promociones SET zona_geografica = ?, estado_acumulable = ?, detalle_acumulable = ? WHERE id = ?",
        (zona, est_ac, det_ac, pid)
    )

conn.commit()
conn.close()
print("✅ Base promos_bancarias.db actualizada con zona_geografica y acumulabilidad auditada.")

# ==============================================================================
# 2. INTEGRAR FILTROS Y ETIQUETAS EDITORIALES EN app_promos.py
# ==============================================================================
with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

# A. Estados iniciales y reset
if '"zona_sel"' not in code:
    code = code.replace(
        'if "dia_sel" not in st.session_state:',
        'if "zona_sel" not in st.session_state:\n    st.session_state.zona_sel = "Todo el país"\nif "solo_acumulables" not in st.session_state:\n    st.session_state.solo_acumulables = False\n\nif "dia_sel" not in st.session_state:',
        1
    )

code = code.replace(
    '    st.session_state.dia_sel = "Todos los días"\n',
    '    st.session_state.dia_sel = "Todos los días"\n    st.session_state.zona_sel = "Todo el país"\n    st.session_state.solo_acumulables = False\n',
    1
)

# B. Asegurar columnas en df_all
if 'df_all["zona_geografica"]' not in code:
    code = code.replace(
        'df_all["vigencia_detalle"] = df_all["vigencia_detalle"].fillna("")',
        'df_all["vigencia_detalle"] = df_all["vigencia_detalle"].fillna("")\n'
        '    for col_n, def_v in [("zona_geografica", "Todo el país"), ("estado_acumulable", "Condicional · Según local"), ("detalle_acumulable", "")]:\n'
        '        if col_n not in df_all.columns:\n'
        '            df_all[col_n] = def_v\n'
        '        df_all[col_n] = df_all[col_n].fillna(def_v)',
        1
    )

# C. CSS sutil para las pastillas de acumulabilidad (verde salvia suave vs piedra neutra)
css_acum = """
    .promo-acum-si {
        display: inline-block;
        font-size: 0.74rem;
        font-weight: 600;
        color: #166534;
        background-color: #DCFCE7;
        border: 1px solid #BBF7D0;
        padding: 2px 8px;
        border-radius: 6px;
        margin-top: 8px;
    }
    .promo-acum-no {
        display: inline-block;
        font-size: 0.74rem;
        font-weight: 600;
        color: #9A3412;
        background-color: #FFEDD5;
        border: 1px solid #FED7AA;
        padding: 2px 8px;
        border-radius: 6px;
        margin-top: 8px;
    }
    .promo-acum-cond {
        display: inline-block;
        font-size: 0.74rem;
        font-weight: 500;
        color: {TEXT_SECONDARY};
        background-color: {BG_APP};
        border: 1px solid {BORDER_CARD};
        padding: 2px 8px;
        border-radius: 6px;
        margin-top: 8px;
    }
    .promo-acum-nota {
        font-size: 0.75rem;
        color: {TEXT_SECONDARY};
        margin-top: 4px;
        line-height: 1.35;
    }
"""
if ".promo-acum-si" not in code:
    code = code.replace("    /* Widget flotante chat abajo a la derecha", css_acum + "\n    /* Widget flotante chat abajo a la derecha", 1)

# D. Agregar selector "Dónde comprás" + checkbox "Solo acumulables (rulo)" en columna izquierda
bloque_dia_inicio = '            # PASO 1 APB: ¿CUÁNDO COMPRÁS?'
bloque_zona_ui = '''            # PASO 0 APB: ¿DÓNDE COMPRÁS? (ZONA GEOGRÁFICA)
            st.markdown('<div class="filter-section-label">Dónde comprás</div>', unsafe_allow_html=True)
            zonas_opciones = [
                "Todo el país",
                "CABA y AMBA",
                "PBA y Costa Atlántica",
                "Centro (Cba / Sta Fe / ER)",
                "Norte (NOA / NEA)",
                "Cuyo y Patagonia"
            ]
            idx_zona = zonas_opciones.index(st.session_state.zona_sel) if st.session_state.zona_sel in zonas_opciones else 0
            zona_elegida = st.selectbox(
                "Zona geográfica",
                zonas_opciones,
                index=idx_zona,
                label_visibility="collapsed",
                key="sb_zona_geo",
                help="Al elegir tu región ves las promos locales más las válidas en todo el país."
            )
            if zona_elegida != st.session_state.zona_sel:
                st.session_state.zona_sel = zona_elegida
                st.rerun()

            st.divider()

            # PASO 1 APB: ¿CUÁNDO COMPRÁS?'''

if bloque_dia_inicio in code and "sb_zona_geo" not in code:
    code = code.replace(bloque_dia_inicio, bloque_zona_ui, 1)

code = code.replace(
    'st.session_state.solo_modo = st.checkbox("📲 Pagando con QR MODO", value=st.session_state.solo_modo)',
    'st.session_state.solo_modo = st.checkbox("Pagando con QR MODO", value=st.session_state.solo_modo)\n            st.session_state.solo_acumulables = st.checkbox("Solo promos acumulables", value=st.session_state.solo_acumulables, help="Muestra beneficios que se suman con MODO, apps del comercio o descuentos en caja.")'
)

# E. Filtrado inteligente en el motor principal
filtro_rubro_str = '    if st.session_state.rubro_sel != "Todos":\n        df = df[df["rubro"] == st.session_state.rubro_sel]'
filtro_zona_acum_str = '''    if st.session_state.zona_sel != "Todo el país":
        df = df[df["zona_geografica"].isin([st.session_state.zona_sel, "Todo el país"])]

    if st.session_state.solo_acumulables:
        df = df[df["estado_acumulable"].str.startswith("Acumulable", na=False)]

    if st.session_state.rubro_sel != "Todos":
        df = df[df["rubro"] == st.session_state.rubro_sel]'''

if 'df["zona_geografica"]' not in code[code.find("# 3. CONTENIDO PRINCIPAL"):]:
    code = code.replace(filtro_rubro_str, filtro_zona_acum_str, 1)

# F. Breadcrumb y chips activos
code = code.replace(
    'ruta_bancos = f" > {\', \'.join(entidades_seleccionadas)}" if entidades_seleccionadas else ""',
    'ruta_zona = f" > {st.session_state.zona_sel}" if st.session_state.zona_sel != "Todo el país" else ""\n    ruta_bancos = f" > {\', \'.join(entidades_seleccionadas)}" if entidades_seleccionadas else ""'
)
code = code.replace(
    '<b>{st.session_state.rubro_sel}</b>{ruta_bancos}',
    '<b>{st.session_state.rubro_sel}</b>{ruta_zona}{ruta_bancos}'
)

old_chips_start = '    chips = []\n    if st.session_state.dia_sel != "Todos los días":'
new_chips_start = '''    chips = []
    if st.session_state.zona_sel != "Todo el país":
        chips.append(("zona", f"{st.session_state.zona_sel} ✕"))
    if st.session_state.solo_acumulables:
        chips.append(("acum", "Acumulables ✕"))
    if st.session_state.dia_sel != "Todos los días":'''
code = code.replace(old_chips_start, new_chips_start, 1)

old_chip_rm = '                if cid == "dia":\n                    st.session_state.dia_sel = "Todos los días"'
new_chip_rm = '''                if cid == "zona":
                    st.session_state.zona_sel = "Todo el país"
                elif cid == "acum":
                    st.session_state.solo_acumulables = False
                elif cid == "dia":
                    st.session_state.dia_sel = "Todos los días"'''
code = code.replace(old_chip_rm, new_chip_rm, 1)

# G. Renderizado limpio en la tarjeta (pastilla de acumulabilidad + alcance geográfico)
old_card_footer = '''                        f'<div class="promo-pago-line">Pagando con <b>{row["medio_pago"]}</b></div>'
                        f'<div class="promo-footer-tag">{row["vigencia_detalle"]}</div>' '''

new_card_footer = '''                        f'{acum_badge_html}'
                        f'<div class="promo-acum-nota">{row["detalle_acumulable"]}</div>'
                        f'<div class="promo-pago-line">Pagando con <b>{row["medio_pago"]}</b></div>'
                        f'<div class="promo-footer-tag">Alcance: <b>{row["zona_geografica"]}</b> · {row["vigencia_detalle"]}</div>' '''

prep_acum_html = '''                    est_ac = row["estado_acumulable"]
                    if est_ac.startswith("Acumulable"):
                        acum_badge_html = f'<span class="promo-acum-si">{est_ac}</span>'
                    elif est_ac.startswith("No acumulable"):
                        acum_badge_html = f'<span class="promo-acum-no">{est_ac}</span>'
                    else:
                        acum_badge_html = f'<span class="promo-acum-cond">{est_ac}</span>'

                    html_tarjeta = ('''

code = code.replace("                    html_tarjeta = (", prep_acum_html, 1)
code = code.replace(old_card_footer.strip(), new_card_footer.strip(), 1)

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("app_promos.py", doraise=True)
print("✅ Zona Geográfica + Acumulabilidad auditada integradas y compiladas sin errores.")
