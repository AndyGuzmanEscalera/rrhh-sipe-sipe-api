"""Justificativos de marcación en evaluación diaria."""
import uuid
from datetime import datetime

from app.attendance.evaluation_models import DayStatus, IncidentType
from app.attendance.exit_authorization_eval import apply_exit_authorizations
from app.attendance.mark_justification_eval import apply_mark_justifications
from app.attendance.models import MarkJustification
from tests.conftest import EMPLOYEE
from tests.test_engine import DAY, evaluate, marks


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
    day = evaluate(('08:00:00', '12:00:00'))
    with_exit = apply_exit_authorizations(day, [])
    adjusted = apply_mark_justifications(with_exit, [_justification('09:00:00', '10:00:00')])
    assert adjusted.absence_seconds == with_exit.absence_seconds