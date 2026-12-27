# Changelog — Radar de Promociones

- **2026-12-27 | Frontend (`radar-promociones-app`) | OTA `production` (runtime 1.1.0):**
  - Normalización `"Tope no informado"` → `"Tope a confirmar"`, `DIAS_CORTOS` en selector de días, margen del badge en **Mis bancos** y toggle `"Ver más" / "Ver menos"` en **Asistente**.
- **2026-12-27 | Arquitectura / Docs:**
  - Diagrama end-to-end generado con Graphviz (`radar_flujo.dot/.png/.svg`) y guardado en `draw.io` local y Google Drive (*Flujo APP Promos*).
- **2026-12-26 | Backend (`~/agente-promos`):**
  - Aliases de búsqueda en `api_promos.py`, `enrich_mp_topes.py` con `--no-en-revision`, y `.gitignore` para `data/*_candidatas.json`.
