# SERVITHOR — Release RRHH 1.0.27 (motor ordenado + papeletas)

## Requisitos

- Deploy `qa-<SHA12>` con SOURCE `develop` reciente (cadena papeletas + presentación lun–vie).
- **Sin** `backfill_working_weekdays.sql`.

## `.env` obligatorio (api, export-worker; worker biométrico si comparte imagen)

```env
ATTENDANCE_ORDERED_MARKS=true
```

Tras cambiar `.env` reiniciar **api** y **export-worker** (y cualquier réplica que evalúe asistencia). `get_settings` se cachea al arranque del proceso.

Contingencia temporal (solo UAT comparativo):

```env
ATTENDANCE_ORDERED_MARKS=false
```

## Comandos en servidor (no automático)

```bash
cd /ruta/deploy
git fetch origin main && git merge --ff-only origin/main
# Verificar release.json → qa-XXXXXXXXXXXX
bash scripts/preflight.sh
bash scripts/validate_release.sh
bash scripts/deploy.sh
bash scripts/healthcheck.sh
```

Frontend Cloudflare Pages: **1.0.27+1** (sin cambio de binario si solo API).

## Validación caso P0 — 07/12/2026

Sustituir `<EMPLOYEE_UUID>` y token RRHH.

```bash
curl -sS -H "Authorization: Bearer $TOKEN" \
  "$BASE/rrhh/attendance/employees/<EMPLOYEE_UUID>/report?date_from=2026-12-07&date_to=2026-12-07" \
  | jq '.days[0] | {date, late_minutes, absence_minutes, status, justification_observation}'
```

**Esperado:** `late_minutes: 0`, `status: "JUSTIFIED"`, texto de papeleta Comisión 08:00–11:30.

Diagnóstico papeleta activa (solo lectura SQL):

```sql
SELECT id, employee_id_external, attendance_date,
       authorized_from, authorized_to, is_active, reason, detail
FROM exit_authorizations
WHERE attendance_date = '2026-12-07'
  AND employee_id_external = '<EMPLOYEE_UUID>';
```

Si no hay fila activa o `employee_id_external` no coincide con el informe, el motor no puede aplicar la papeleta (marcaciones RAW siguen en evidencias).

## UAT comparativo legacy vs ordenado

En QA (no producción):

```bash
ATTENDANCE_ORDERED_MARKS=false  # reiniciar api → exportar JSON muestra
ATTENDANCE_ORDERED_MARKS=true   # reiniciar api → comparar
python scripts/closure_algorithm_diff.py legacy.json ordered.json
```

## Pruebas locales con Docker/PostgreSQL

```powershell
$env:RRHH_TEST_DATABASE_URL='postgresql+psycopg://rrhh_test:secret@127.0.0.1:55449/rrhh_api_test'
python -m pytest tests/test_attendance_production_regression.py tests/test_export_pdf_visual_inputs.py -q
```