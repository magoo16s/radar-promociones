# Radar Promociones — Reglas del Repositorio (`~/agente-promos`)

## Entorno y Stack
- **Host local / server 24/7:** Dell Latitude 5510, Zorin OS 18.2 Core (Wayland).
- **Python:** Usar siempre `.venv/bin/python` (validar sintaxis con `py_compile` tras editar).
- **DB:** Turso (SQLite en edge).
- **API:** FastAPI en Render (`https://radar-promociones.onrender.com`), endpoint `/promos` (con caché/TTL) y `/health`.
- **Frontend:** Expo / React Native (`radar-promociones-app`, TypeScript, EAS `production`).
- **Scraping MP:** Brave CDP (`localhost:9222`, perfil `~/.config/brave-mp-cdp`), cron diario `04:15 ART` vía `scripts/run_mp_sync.sh` (logs en `logs/`), alertas en Telegram (`radar_promos_monitor_bot`).
- **Auditoría y operación remota:** `scripts/audit_and_curate_promos.py` (`scripts/run_audit_cron.sh` -> `logs/audit_cron.log` + `logs/audit_last.json`) y bot bidireccional `scripts/telegram_commander.py`.
- **IA en pipeline:** `gemini-3.5-flash-lite` con fallback a Anthropic Claude (`ANTHROPIC_API_KEY`).

## Reglas Obligatorias
1. **Visibilidad (`en_revision`):** `api_promos.py` filtra `COALESCE(en_revision, 0) = 0`.
   - `en_revision = 1` oculta la promo de `/promos` y del asistente.
   - `en_revision = 0` la mantiene visible.
   - En `scripts/enrich_mp_topes.py`, usar `--apply --no-en-revision` salvo pedido explícito de ocultarla.
2. **Protección de datos curados:** Al editar `scripts/sync_mp_hub_turso.py`, `sync_payway_to_promociones.py` o scrapers, no pisar campos curados manualmente (`tope_reintegro`, `frecuencia_tope`, `vigencia_detalle`) ni filas con `en_revision = 1`.
3. **Seguridad en Turso:** Antes de ejecutar cualquier `--apply`, `UPDATE` o `DELETE` masivo, correr `dry-run` (o `SELECT` de conteo) y mostrar `ANTES -> DESPUÉS`.
4. **Sin datos inventados:** No inventar `tope_reintegro`, vigencias ni IDs. Si falta un dato, dejar `null` u omitir limpiamente.
5. **Higiene de Git y validación de sintaxis:**
   - Validar sintaxis con `.venv/bin/python -m py_compile <archivos>` tras cada edición.
   - Nunca commitear `.env`, `logs/`, temporales ni credenciales/tokens.
   - Revisar `git status -s` antes de cualquier `commit` o `push`.
6. **Validación:**
   - Al probar `/promos` en Render, contemplar caché/TTL y cold start.
   - En filtros geográficos (ej. `Costa Atlántica`), mantener coherencia entre `api_promos.py` (`coincide_zona_jerarquica`) y frontend (`promo.ts`, `promosApi.ts`).

## Estilo de Trabajo
- Responder en español rioplatense técnico, directo y sin relleno.
- Preferir cambios mínimos, verificables y comandos listos para ejecutar en `~/agente-promos`.
