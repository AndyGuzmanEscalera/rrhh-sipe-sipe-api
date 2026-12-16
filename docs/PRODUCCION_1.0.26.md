# RRHH 1.0.26 — Activación en producción

## ATTENDANCE_ORDERED_MARKS

| Valor | Efecto |
|-------|--------|
| `false` | Selector legado (solo desarrollo o comparación UAT). |
| `true` | Selector ordenado: proximidad al horario esperado, salidas desde la hora programada, marcas adicionales conservadas, revisiones manuales respetadas. |

**Variable de entorno exacta:** `ATTENDANCE_ORDERED_MARKS` (bool, sin comillas en `.env`).

### Procedimiento recomendado (SERVITHOR)

1. Congelar respaldo de QA y documentar periodo (diciembre 2026 transcurrido).
2. Con `ATTENDANCE_ORDERED_MARKS=false`, exportar informes de muestra (≥30 funcionarios variados).
3. Reiniciar **api** y **export-worker** con `ATTENDANCE_ORDERED_MARKS=true` en `.env`.
4. Repetir las mismas consultas; archivar JSON/PDF de ambas corridas.
5. Comparar los JSON archivados con `python scripts/closure_algorithm_diff.py legacy.json ordered.json` y revisar atraso/ausencia.
6. Tras firma de UAT, dejar `ATTENDANCE_ORDERED_MARKS=true` en producción. Para rollback temporal, `false` y reinicio de api + worker.

### Alcance del cambio

- Afecta evaluaciones **solicitadas después** del reinicio.
- Exportaciones ya generadas conservan su archivo hasta vencimiento.
- Hojas de salida y justificativos se aplican en ambos selectores (hotfix `2146297` en develop).

## Detalle diario y ausencias

Requiere imagen API con SHA ≥ entrega 1.0.26 (`day_detail.py`, ausencias en jornadas cerradas con cobertura).

## Alembic

Mantener revisión `0013_export_format` salvo migración justificada en deploy.

## Pruebas mínimas pre-go-live

```bash
python -m pytest tests/test_engine.py tests/test_day_detail.py tests/test_exit_authorizations.py tests/test_mark_justification_eval.py -q
```

Con `DATABASE_URL` configurado, ejecutar además `tests/test_export_pdf_visual_inputs.py` y suite de integración.