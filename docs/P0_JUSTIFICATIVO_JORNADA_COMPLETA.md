# P0 — Justificativo biométrico de jornada completa (02/11/2026)

## Antes

| Campo | Valor |
|-------|--------|
| Marcaciones | 0 |
| Eventos | Los 4 como «Justif. biom.» |
| `late_minutes` | 0 |
| `absence_minutes` | **480** |
| `status` | **ANOMALY** |
| Incidencias | `MISSING_MARK` + **`ABSENCE`** |

## Causa raíz

`apply_mark_justifications` marcaba eventos faltantes y filtraba `MISSING_MARK`, pero **no recalculaba ausencia** ni eliminaba la incidencia `ABSENCE`. El motor base (`evaluate_day` sin marcas) asigna 480 min (8 h de jornada partida 08–12 / 14–18).

## Después

| Campo | Valor |
|-------|--------|
| `absence_minutes` | **0** |
| `status` | **JUSTIFIED** |
| Incidencias | Sin `ABSENCE` ni `MISSING_MARK` en intervalo cubierto |
| RAW | Sin cambios |

## Regla

Intervalos justificados se fusionan con presencia real (`_authorized_presence` + `_absence_seconds`), igual criterio que papeletas pero en `mark_justification_eval.py`. Justificativos **parciales** solo cubren el tramo declarado (p. ej. mañana → 240 min ausencia tarde).

## Pruebas

```bash
python -m pytest tests/test_mark_justification_eval.py tests/test_mark_justification_integration.py -q
```