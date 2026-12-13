with open("app_promos.py", "r") as f:
    code = f.read()

css_definitivo = """
    /* Forzar esquema de color nativo del navegador segun tema elegido (gana a Zorin OS dark mode) */
    html, body, .stApp {{
        color-scheme: {"light" if es_claro else "dark"} !important;
    }}

    /* Inputs de texto (buscador superior y buscador de entidades) */
    div[data-testid="stTextInput"] div[data-baseweb="input"],
    div[data-testid="stTextInput"] div[data-baseweb="base-input"],
    div[data-testid="stTextInput"] input {{
        background-color: {INPUT_BG} !important;
        color: {INPUT_TXT} !important;
        -webkit-text-fill-color: {INPUT_TXT} !important;
        border-color: {INPUT_BORDER} !important;
    }}

    /* Selectboxes ("Todos los dias", "Ordenar por") */
    div[data-testid="stSelectbox"] div[data-baseweb="select"] > div,
    div[data-testid="stSelectbox"] div[data-baseweb="select"] > div > div {{
        background-color: {INPUT_BG} !important;
        color: {INPUT_TXT} !important;
        border-color: {INPUT_BORDER} !important;
    }}
    div[data-testid="stSelectbox"] svg {{
        fill: {INPUT_TXT} !important;
        color: {INPUT_TXT} !important;
    }}

    /* Checkboxes y Radio buttons */
    div[data-testid="stCheckbox"] [data-baseweb="checkbox"] > div:first-child {{
        background-color: {INPUT_BG} !important;
        border: 1.5px solid {INPUT_BORDER} !important;
    }}
    div[data-testid="stCheckbox"] [data-baseweb="checkbox"]:has(input:checked) > div:first-child {{
        background-color: {ACCENT_MAIN} !important;
        border-color: {ACCENT_MAIN} !important;
    }}
    div[data-testid="stRadio"] [role="radiogroup"] label > div:first-child {{
        background-color: {INPUT_BG} !important;
        border-color: {ACCENT_MAIN} !important;
    }}
</style>
"""

code = code.replace('</style>\n""", unsafe_allow_html=True)', css_definitivo + '""", unsafe_allow_html=True)', 1)

with open("app_promos.py", "w") as f:
    f.write(code)

import py_compile
py_compile.compile("app_promos.py", doraise=True)
print("✅ config.toml creado y color-scheme forzado independientemente de Zorin OS.")
