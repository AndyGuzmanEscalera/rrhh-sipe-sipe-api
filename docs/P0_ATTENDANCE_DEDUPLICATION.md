# P0 — Deduplicación lógica de marcaciones (sin DELETE)

## Principio

- **Todas** las filas en `biometric_records` son evidencia RAW inmutable (trigger `rrhh_guard_raw_evidence`).
- **Una** marcación efectiva por persona (CI) y segundo en cálculo, reportes y listados RRHH.
- **Ingestión** (TXT + API): no insertar si ya existe la misma marcación lógica (CI + segundo).
- **Lectura**: `app.biometric.dedup.dedupe_report_rows` / `app.biometric.effective_marks` (usado por `AttendanceRepository`).
- **No** hay migración de índices únicos 0014 (retirada). **No** hay saneamiento físico.

## Módulos

| Módulo | Rol |
|--------|-----|
| `app/biometric/dedup.py` | Claves lógicas, preferencia canónica, dedupe en lectura |
| `app/biometric/effective_marks.py` | API única de lectura deduplicada |
| `app/biometric/storage.py` | Skip en batch + advisory lock + conflicto `record_id` |
| `app/scripts/audit_attendance_duplicates.py` | Auditoría RAW (solo lectura) |
| `app/scripts/deduplicate_attendance_marks.py` | Informe canónico vs redundante (solo lectura) |

## SERVITHOR

Procedimiento automatizado: `rrhh_sipe_sipe_api_deploy/scripts/deploy_logical_dedup_servithor.sh`

## Activaciones manuales

Marcas con `record_activation.is_active = false` se muestran pero no entran al cálculo; el dedupe **no** sustituye una exclusión por otra fila del mismo segundo.