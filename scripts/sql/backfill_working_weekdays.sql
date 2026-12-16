-- Turnos sin patrón semanal: obligación solo vía calendario por funcionario.
-- Ejecutar una vez en QA/producción si los informes mostraban fines de semana vacíos.
-- Ajuste el arreglo según cada turno (1=lunes … 7=domingo).
UPDATE work_shifts
SET windows = COALESCE(windows, '{}'::jsonb) || '{"working_weekdays": [1, 2, 3, 4, 5]}'::jsonb
WHERE NOT (COALESCE(windows, '{}'::jsonb) ? 'working_weekdays');