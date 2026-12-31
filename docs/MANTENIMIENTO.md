# Radar Promociones — Guía de Mantenimiento por Excepción

## 1. Principio rector (Gestión por excepción)

Si a la mañana Telegram (`radar_promos_monitor_bot`) reporta **`✅ Auditoría diaria · OK`** y no llegó ninguna alerta de `notify_on_fail.sh`:

> **No abrir la terminal ni tocar código.** El sistema está sano y operando solo.

---

## 2. Mapa rápido de automatización actual

| Cuándo (ART) | Dónde corre | Job / Script | Qué hace |
|---|---|---|---|
| **04:15 diario** | Cron Zorin OS (notebook) | `mp_sync_0415` (`./start_brave_cdp.sh` + `scripts/run_mp_sync.sh`) | Captura Mercado Pago vía Brave CDP (`127.0.0.1:9222`), sube a Turso e invalida caché de Render. |
| **04:30 diario** | Cron Zorin OS (notebook) | `santander_sync_0430` (`scripts/run_santander_sync.sh`) | Sincroniza Banco Santander (`/bff-benefits/`, `--scope core`) desde IP residencial (evita tarpit de Akamai en GitHub Actions) e invalida caché de Render. |
| **Diario** | GitHub Actions | `.github/workflows/actualizar_promos.yml` | Corre `actualizar_promos_turso.py` (PlayDigital, MODO, Galicia, BNA, Ciudad, Ualá, Personal Pay), Naranja X, Brubank, Banco Provincia (tarjetas), Cuenta DNI (JSON oficial), Payway, `POST /cache/clear`, `verificar_post_scraping.py` y `scripts/auditoria_diaria.py`. |
| **Lunes 08:30** | Cron Zorin OS (notebook) | `./actualizar_lunes.sh` | Refresco y control adicional de inicio de semana (`logs/actualizar_lunes_*.log`). |

---

## 3. Rutina diaria (10 segundos desde el celular)

1. Mirá el mensaje diario de Telegram de `radar_promos_monitor_bot`:
   - Si dice **`✅ Auditoría diaria · OK`** y no hay avisos de `notify_on_fail.sh`, listo.
2. **Qué ignorar siempre en el día a día:**
   - `ℹ️ Brechas conocidas: Personal Pay (Nivel 2, Nivel 3, Nivel 4)` — solo están disponibles logueado in-app; ya están separadas como informativas y no son error.
   - `Top búsquedas sin match exacto (7 días)` — ruido natural de la ventana móvil de 7 días. Revisalo **a lo sumo una vez por mes** si querés pulir sinónimos o aliases.

---

## 4. Playbook por excepción

| Alerta | Causa habitual | Acción rápida | Cuándo NO hacer nada |
|---|---|---|---|
| `notify_on_fail: mp_sync_0415` | Sesión de Mercado Pago vencida en Brave CDP, Brave cerrado o corte puntual de red. | Correr `./start_brave_cdp.sh`, iniciar sesión en Mercado Pago si expiró, dejar **1 sola pestaña** abierta en Beneficios y ejecutar `scripts/run_mp_sync.sh`. | Si fue un corte puntual de internet de madrugada y Brave sigue logueado: esperar a la corrida de la madrugada siguiente. |
| `notify_on_fail: santander_sync_0430` | Timeout/tarpit puntual de Akamai, corte de red o fallo solo en el `POST /cache/clear` final. | Revisar `tail -n 20 logs/santander_sync_$(date +%Y-%m-%d).log`. Si el sync terminó OK y falló solo `/cache/clear`, correr el `curl` de invalidación. | Si falló **1 solo día** por red/Akamai (el guardrail protege las filas activas y no las desactiva). Investigar recién si falla **2 días seguidos**. |
| `Turso vs Render: Δ distinto de 0` | Caché de Render sin invalidar tras un sync o cold start fallido en `/cache/clear`. | Ejecutar:<br>`curl -sS -X POST "https://radar-promociones.onrender.com/cache/clear" -H "X-Admin-Secret: $ADMIN_SECRET"` | Diferencias explicadas por filas con `en_revision = 1` (ya descontadas en el chequeo `visibles vs Render`). |
| Caída de entidad o `vencidas > 0` | Fin de vigencia mensual (31→01) mientras los bancos rotan las campañas del mes nuevo. | Recién el **día 3**, si persiste, correr en **dry-run** (sin `--apply`) el conector afectado (`sync_bapro_turso.py`, `sync_cuentadni_turso.py`, `sync_brubank_turso.py`, `sync_santander_turso.py`). | **Los días 1 y 2 de cada mes no tocar nada.** Banco Provincia, Cuenta DNI, Brubank y Santander rotan sus campañas entre el 31 y el 2. |
| Aviso de `cron-job.org` (Keep-Alive) | Cold start lento o reinicio momentáneo de Render que causó timeout en el ping. | Abrir `https://radar-promociones.onrender.com/health`. Si devuelve `{"status":"ok"}`, solo reactivar el job en `cron-job.org` si se pausó automáticamente. | Si fue un fallo aislado que se recuperó solo en el siguiente ping y el job sigue activo. |

---

## 5. Chequeo semanal de 2 minutos (domingo o lunes)

1. Desde `~/agente-promos`, correr el chequeo 100% solo lectura:
   ```bash
   .venv/bin/python scripts/check_semanal.py
   ```
   *(Fuera de la notebook, usar `.venv/bin/python scripts/check_semanal.py --no-cdp`.)*
2. Si imprime `[OK] Todo sano, cerrá la terminal.`, hacer una búsqueda rápida real desde la app móvil (ej. un súper o farmacia) para confirmar que responde bien de punta a punta y cerrar.

---

## 6. Reglas anti-agujero negro

- **No mezclar mantenimiento con features nuevas:** cuando aparezca una idea (nuevo banco, mejora de UI, nuevo rubro), anotarla aparte y no abrirla en medio de un chequeo operativo.
- **Lotear mejoras cada 2 a 4 semanas** en una sesión acotada con principio y fin claros.
- **Regla de corte:** si Telegram dice `✅ OK` y desde la app no ves fallas reales, **no es urgente**.
