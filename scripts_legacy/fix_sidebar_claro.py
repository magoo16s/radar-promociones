with open("app_promos.py", "r") as f:
    code = f.read()

css_extra = """
    /* Ocultar barra superior fantasma (Share / Deploy) para que no pise los botones */
    header[data-testid="stHeader"],
    div[data-testid="stToolbar"],
    div[data-testid="stDecoration"] {
        display: none !important;
    }

    /* Cabecera de expanders (Bancos y Billeteras, Segmento, Medio de Pago) acorde al tema */
    .stApp details,
    section[data-testid="stSidebar"] details {
        background-color: {BG_CARD} !important;
        border: 1px solid {BORDER_CARD} !important;
        border-radius: 10px !important;
    }
    .stApp details summary,
    section[data-testid="stSidebar"] details summary,
    section[data-testid="stSidebar"] details summary:hover,
    section[data-testid="stSidebar"] details[open] > summary {
        background-color: {INPUT_BG} !important;
        color: {TEXT_PRIMARY} !important;
        border-radius: 8px !important;
    }
    section[data-testid="stSidebar"] details summary svg {
        fill: {TEXT_PRIMARY} !important;
        color: {TEXT_PRIMARY} !important;
    }

    /* Caja de búsqueda interna ("Buscar entidades...") y todos los inputs en Modo Claro/Oscuro */
    .stApp div[data-baseweb="base-input"],
    .stApp div[data-baseweb="input"],
    section[data-testid="stSidebar"] div[data-baseweb="base-input"],
    section[data-testid="stSidebar"] div[data-baseweb="input"] {
        background-color: {INPUT_BG} !important;
        border: 1px solid {INPUT_BORDER} !important;
        border-radius: 8px !important;
    }
    section[data-testid="stSidebar"] input::placeholder,
    .stApp input::placeholder {
        color: {TEXT_SECONDARY} !important;
        opacity: 0.85 !important;
    }

    /* Checkboxes: cuadradito blanco con borde gris en Modo Claro y tilde azul Macro */
    div[data-testid="stCheckbox"] label span:first-child {
        background-color: {INPUT_BG} !important;
        border: 1.5px solid {INPUT_BORDER} !important;
        border-radius: 4px !important;
    }
    div[data-testid="stCheckbox"] input:checked + div,
    div[data-testid="stCheckbox"] label:has(input:checked) span:first-child {
        background-color: {ACCENT_MAIN} !important;
        border-color: {ACCENT_MAIN} !important;
    }
    div[data-testid="stCheckbox"] input {
        accent-color: {ACCENT_MAIN} !important;
    }
</style>
"""

# Reemplazamos las variables dentro de css_extra con interpolación f-string en el código
css_extra_interp = (
    css_extra
    .replace("{BG_CARD}", "{BG_CARD}")
)

# Insertar justo antes de </style> dentro del f-string existente
target = "</style>\n\"\"\", unsafe_allow_html=True)"
if target in code:
    code = code.replace(target, css_extra + "\"\"\", unsafe_allow_html=True)", 1)
    with open("app_promos.py", "w") as f:
        f.write(code)
    print("✅ Checkboxes, buscador lateral, cabecera de acordeón y barra Share ajustados.")
else:
    print("⚠️ No se encontró el cierre </style>.")
