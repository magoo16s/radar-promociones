with open("app_promos.py", "r") as f:
    code = f.read()

old_flex = (
    'f\'<div style="display:flex; justify-content:space-between; align-items:center; gap:6px; margin-bottom:10px; flex-wrap:nowrap;">\''
    'f\'<div style="display:flex; align-items:center; gap:5px; flex-wrap:nowrap; overflow:hidden;">\''
)

new_flex = (
    'f\'<div style="display:flex; justify-content:space-between; align-items:flex-start; gap:8px; margin-bottom:10px;">\''
    'f\'<div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap; flex:1; min-width:0;">\''
)

if old_flex in code:
    code = code.replace(old_flex, new_flex)
else:
    code = code.replace("align-items:center; gap:6px; margin-bottom:10px; flex-wrap:nowrap;", "align-items:flex-start; gap:8px; margin-bottom:10px;")
    code = code.replace("align-items:center; gap:5px; flex-wrap:nowrap; overflow:hidden;", "align-items:center; gap:6px; flex-wrap:wrap; flex:1; min-width:0;")

with open("app_promos.py", "w") as f:
    f.write(code)
print("✅ Salto automático de etiquetas aplicado a todas las tarjetas.")
