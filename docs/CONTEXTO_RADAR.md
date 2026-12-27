# Contexto Técnico — Radar de Promociones

Última actualización: 2026-12-27

## Stack y rutas
- **Backend:** `~/agente-promos` (`origin/main`), Python + FastAPI en Render (`https://radar-promociones.onrender.com`), Turso (SQLite).
- **Frontend Mobile:** `~/proyectos/radar-promociones-app` (`origin/master`), Expo / React Native (`com.radarpromociones.app`), canal `production` (`runtime 1.1.0`).
- **Infra local 24/7:** Dell Latitude 5510 (Zorin OS 18.2 Core, Tailscale), `run_scrapers_cron.sh`, `start_brave_cdp.sh` (puerto 9222), `notify_on_fail.sh` → `radar_promos_monitor_bot`.
- **Diagrama de arquitectura:** `~/Escritorio/radar_flujo.dot` / `.png` / `.svg` y `radar_flujo.drawio` (resguardado también en Google Drive como *Flujo APP Promos*).

## Reglas de negocio (NO romper)
- **`en_revision`:** `reportes >= 2` pasa la promo a revisión. Los upserts automáticos no deben pisar promos en revisión (`COALESCE(en_revision, 0) = 0`).
- **`tope_reintegro`:** normalizar cualquier `"Tope no informado"` a `"Tope a confirmar"`. Respetar topes manuales/prioritarios (`scripts/enrich_mp_topes.py` con `--apply --no-en-revision`).
- **Zona horaria:** usar siempre `TZ_ART` (`America/Argentina/Buenos_Aires`) para `"hoy"`, `"mañana"` y registro de reportes.
- **Git:** `data/*_candidatas.json` va en `.gitignore`.

## Estado actual
- **Backend (`~/agente-promos`):**
  - Aliases de búsqueda en `api_promos.py` (`_BUSQUEDA_ALIASES`, `_expandir_aliases_busqueda`) y protección de tokens (`tokens_comercio_q`).
  - Scripts cron, alertas Telegram y Brave CDP (`77e1801`).
  - Fix de zona horaria `TZ_ART` (`e9a4431`).
- **Frontend (`~/proyectos/radar-promociones-app`):**
  - OTA publicada en `production` (`runtime 1.1.0`) con:
    - Normalización de `"Tope no informado"` → `"Tope a confirmar"` en `App.tsx` y `AssistantPromoCard.tsx`.
    - Etiquetas `DIAS_CORTOS` (`Lun`..`Dom`) en selector horizontal sin recorte y `navBadge` de **Mis bancos** con aire.
    - Respuestas largas del **Asistente** colapsables (`"Ver más" / "Ver menos"`, `shouldAutoScrollRef`) para priorizar `AssistantPromoCard`.
    - Validado con `npx tsc --noEmit`.

## Pendientes
1. Subir las 7 capturas PNG `1080×2400` (`~/Escritorio/capturas para google playsore`) y textos de ficha a Google Play Console.
2. Revisar keep-alive de `/health` en `cron-job.org` para evitar fallos por `Response data too big`.
3. Opcional: limpiar `~/Escritorio/radar_flujo.md` y `.minder` de prueba.
