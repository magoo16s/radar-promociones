with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

bloque_mal = """    .promo-acum-si {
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
    }"""

bloque_bien = """    .promo-acum-si {{
        display: inline-block;
        font-size: 0.74rem;
        font-weight: 600;
        color: #166534;
        background-color: #DCFCE7;
        border: 1px solid #BBF7D0;
        padding: 2px 8px;
        border-radius: 6px;
        margin-top: 8px;
    }}
    .promo-acum-no {{
        display: inline-block;
        font-size: 0.74rem;
        font-weight: 600;
        color: #9A3412;
        background-color: #FFEDD5;
        border: 1px solid #FED7AA;
        padding: 2px 8px;
        border-radius: 6px;
        margin-top: 8px;
    }}
    .promo-acum-cond {{
        display: inline-block;
        font-size: 0.74rem;
        font-weight: 500;
        color: {TEXT_SECONDARY};
        background-color: {BG_APP};
        border: 1px solid {BORDER_CARD};
        padding: 2px 8px;
        border-radius: 6px;
        margin-top: 8px;
    }}
    .promo-acum-nota {{
        font-size: 0.75rem;
        color: {TEXT_SECONDARY};
        margin-top: 4px;
        line-height: 1.35;
    }}"""

if bloque_mal in code:
    code = code.replace(bloque_mal, bloque_bien, 1)
    with open("app_promos.py", "w", encoding="utf-8") as f:
        f.write(code)
    import py_compile
    py_compile.compile("app_promos.py", doraise=True)
    print("✅ Llaves escapadas y sintaxis verificada.")
else:
    print("⚠️ No se encontró el bloque exacto; revisá las líneas cercanas a 561 en app_promos.py.")
