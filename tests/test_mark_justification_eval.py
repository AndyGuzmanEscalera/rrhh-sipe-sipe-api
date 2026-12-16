"""Justificativos de marcación en evaluación diaria."""
import uuid
from datetime import date, datetime, time

from app.attendance.evaluation import evaluate_day
from app.attendance.evaluation_models import DayStatus, IncidentType
from app.attendance.exit_authorization_eval import apply_exit_authorizations
from app.attendance.mark_justification_eval import apply_mark_justifications
from app.attendance.models import MarkJustification
from tests.conftest import EMPLOYEE
from tests.test_engine import DAY, EMPLOYEE, evaluate, marks, params, plan, stamp


def _justification(start: str, end: str):
    return MarkJustification(
        id=uuid.uuid4(),
        starts_at=datetime.fromisoformat(f'{DAY.isoformat()}T{start}'),
        ends_at=datetime.fromisoformat(f'{DAY.isoformat()}T{end}'),
        reason='Capacitación',
        scope_type='employees',
        scope_shift_ids=[],
        is_active=True,
    )


def test_missing_marks_justified_without_changing_raw():
    day = evaluate(('08:00:00', '12:00:00'))
    missing = [event for event in day.events if event.record_id is None]
    assert missing
    adjusted = apply_mark_justifications(day, [_justification('08:00:00', '18:00:00')])
    assert adjusted.original_records == day.original_records
    assert adjusted.status is DayStatus.JUSTIFIED
    assert not any(incident.type is IncidentType.MISSING_MARK for incident in adjusted.incidents)
    assert all(event.biometric_justified or event.record_id for event in adjusted.events)
    assert adjusted.mark_justification_observation


def test_mark_justification_does_not_merge_absence_like_exit_slip():
    """Justificativo parcial breve no cubre la tarde pendiente ni anula toda la jornada."""
    day = evaluate(('08:00:00', '12:00:00'))
    with_exit = apply_exit_authorizations(day, [])
    adjusted = apply_mark_justifications(with_exit, [_justification('09:00:00', '10:00:00')])
    assert (adjusted.absence_seconds or 0) > 0


def test_all_saints_full_day_justification_no_absence():
    """P0: feriado 00:00–23:59, sin marcas, jornada partida → 0 ausencia, JUSTIFICADO."""
    day_date = date(2026, 11, 2)
    closed_at = stamp('20:00:00', day=date(2026, 12, 17))
    day = evaluate_day(EMPLOYEE, day_date, plan(day_date), params(), (), True, closed_at)
    assert (day.absence_minutes or 0) == 480
    assert day.status is DayStatus.ANOMALY
    holiday = MarkJustification(
        id=uuid.uuid4(),
        starts_at=datetime.combine(day_date, time.min),
        ends_at=datetime.combine(day_date, time(23, 59, 59)),
        reason='FERIADO TODO SANTOS',
        scope_type='employees',
        scope_shift_ids=[],
        is_active=True,
    )
    adjusted = apply_mark_justifications(day, [holiday])
    assert adjusted.original_records == ()
    assert adjusted.absence_minutes == 0
    assert adjusted.late_minutes == 0
    assert adjusted.status is DayStatus.JUSTIFIED
    assert all(event.biometric_justified for event in adjusted.events)
    assert not any(incident.type is IncidentType.ABSENCE for incident in adjusted.incidents)
    assert not any(incident.type is IncidentType.MISSING_MARK for incident in adjusted.incidents)


def test_partial_justification_keeps_uncovered_absence():
    day_date = date(2026, 11, 3)
    closed_at = stamp('20:00:00', day=date(2026, 12, 17))
    day = evaluate_day(EMPLOYEE, day_date, plan(day_date), params(), (), True, closed_at)
    partial = MarkJustification(
        id=uuid.uuid4(),
        starts_at=datetime.combine(day_date, datetime.strptime('08:00', '%H:%M').time()),
        ends_at=datetime.combine(day_date, datetime.strptime('12:00', '%H:%M').time()),
        reason='Mañana autorizada',
        scope_type='employees',
        scope_shift_ids=[],
        is_active=True,
    )
    adjusted = apply_mark_justifications(day, [partial])
    assert adjusted.absence_minutes == 240
    assert adjusted.status is DayStatus.ANOMALY