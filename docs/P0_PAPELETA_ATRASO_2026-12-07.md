# P0 — Papeletas no justifican atrasos (caso 07/12/2026)

## Síntoma en producción (API `qa-570f811f59f6`, RRHH 1.0.26)

| Campo | Valor |
|--------|--------|
| Marcaciones | 11:13, 12:09, 12:55, 18:20 |
| Papeleta | Comisión de trabajo 08:00–11:30 (REUNIÓN) |
| `late_minutes` | 218 |
| `status` | OBSERVACIÓN |

**Esperado:** ingreso 11:13 dentro del autorizado → `late_minutes = 0`, estado coherente con papeleta (p. ej. JUSTIFICADO).

## Origen de los 218 minutos (diagnóstico)

| Componente | Minutos | Origen |
|------------|---------|--------|
| Atraso legado sin ancla | **188** | Retorno 11:13 medido contra entrada 08:00 (sin `authorized_intervals` en evaluación o papeleta no cargada). |
| Ausencia matutina residual | **30** | Hueco 08:00–11:13 no cubierto en trayectoria ordered/apply anterior. |
| **Total confundido en UAT** | **218** | Suma o visualización de penalizaciones; el campo correcto `late_minutes` debe quedar en **0** con papeleta activa. |

Evento responsable del atraso bruto: **`morning_entry`** (marca 11:13).

## Causa raíz (código)

En `app/attendance/exit_authorization_eval.py`, con `authorization_aware=True` (ruta usada por `ReportService`):

1. **Suma de atrasos invertida:**  
   `if authorization_aware or not covered_by_any(...)` hacía que, con `authorization_aware=True`, **siempre** se sumaran los `late_seconds` de todos los eventos, incluso los cubiertos por la papeleta. El retorno puntual a las 11:13 seguía contabilizando el atraso calculado contra las 08:00.

2. **Incidencias LATE no filtradas:**  
   Con `authorization_aware=True` solo se omitían incidencias `EARLY_EXIT` en eventos cubiertos, no `LATE`. Resultado: `late_minutes` podía quedar en 0 tras un arreglo parcial pero el día seguía en **OBSERVACIÓN**.

No hay caché de evaluación diaria: el informe se recalcula desde marcaciones RAW + papeletas en cada consulta (dashboard TTL ~120 s en agregados, no en detalle por día).

## Antes / después (unitario, mismo caso)

Simulación sin `authorized_intervals` en `evaluate_day` (motor crudo) + papeleta en `apply_exit_authorizations`:

| Métrica | Antes del fix | Después del fix |
|---------|----------------|-----------------|
| `late_minutes` | 188–193 (según tolerancia) | **0** |
| `status` | OBSERVACIÓN | **JUSTIFICADO** |

Con `authorized_intervals` en el motor y retorno 11:40: se conservan **10** min de atraso de retorno tardío.

## Pruebas

- `tests/test_exit_authorizations.py` — regresión P0 y caso 07/12/2026 (legacy + ordered).
- `tests/test_export_pdf_visual_inputs.py::test_meeting_return_with_shift_assignment_not_special_schedule` — HTTP + `ReportService` con turno asignado (requiere `RRHH_TEST_DATABASE_URL`).

```powershell
cd c:\dev\rrhh_sipe_sipe_api
python -m pytest tests/test_exit_authorizations.py -q
$env:RRHH_TEST_DATABASE_URL='postgresql+psycopg://...'
python -m pytest tests/test_export_pdf_visual_inputs.py::test_meeting_return_with_shift_assignment_not_special_schedule -q
```

## Recálculo de períodos ya generados

No se modifican marcaciones RAW ni filas de papeleta. Al desplegar la API corregida, **volver a abrir el informe** (detalle, PDF, ZIP) recalcula con el motor nuevo.

## Release

Integrar en **RRHH 1.0.27** junto con días laborables del turno. **No desplegar automáticamente** hasta validación UAT del bundle API+deploy+frontend.