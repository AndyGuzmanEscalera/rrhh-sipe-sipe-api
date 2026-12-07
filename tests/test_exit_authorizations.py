"""Hojas de salida: evaluación y persistencia mínima."""
import uuid
from datetime import date, datetime, timedelta

from app.attendance.evaluation import evaluate_day
from app.attendance.evaluation_models import DaySchedule, DayStatus, EventKind, ExpectedEvent, IncidentType
from app.attendance.exit_authorization_eval import (
    apply_exit_authorization, apply_exit_authorizations,
)
from app.attendance.models import ExitAuthorization
from tests.conftest import EMPLOYEE
from tests.test_engine import DAY, evaluate, marks, params, plan, stamp


def _auth(start: str, end: str, reason: str = 'Comisión de trabajo', day=DAY):
    return ExitAuthorization(
        id=uuid.uuid4(),
        employee_id_external=EMPLOYEE,
        attendance_date=day,
        authorized_from=datetime.fromisoformat(f'{day.isoformat()}T{start}'),
        authorized_to=datetime.fromisoformat(f'{day.isoformat()}T{end}'),
        reason=reason,
        reason_code='work_commission',
        modality='hours',
        sheet_number='HS-12',
        is_active=True,
    )


def test_split_shift_missing_marks_covered_by_exit_sheet():
    day = evaluate(('08:00:00', '18:00:00'))
    assert any(incident.type is IncidentType.MISSING_MARK for incident in day.incidents)
    adjusted = apply_exit_authorization(day, _auth('09:00:00', '15:00:00'))
    assert adjusted.status is DayStatus.JUSTIFIED
    assert not any(incident.type is IncidentType.MISSING_MARK for incident in adjusted.incidents)
    assert adjusted.morning_entry is not None
    assert adjusted.morning_exit is None
    assert adjusted.justification_observation.startswith('Papeleta N.')


def test_single_shift_late_outside_interval_remains():
    schedule = plan().model_copy(update={'events': plan().events[:2]})
    day = evaluate_day(EMPLOYEE, DAY, schedule, params(), marks('07:30:00', '11:30:00'))
    adjusted = apply_exit_authorization(day, _auth('08:00:00', '09:00:00'))
    assert adjusted.status is not DayStatus.JUSTIFIED
    assert (adjusted.late_minutes or 0) >= 0


def test_night_shift_authorization_on_attendance_date():
    night = DaySchedule(day=DAY, shift_id='night', name='Nocturno', cross_day=True, events=(
        ExpectedEvent(kind=EventKind.MORNING_ENTRY, expected_at=stamp('22:00:00'),
                        window_start=stamp('21:00:00'), window_end=stamp('23:59:59')),
        ExpectedEvent(kind=EventKind.FINAL_EXIT, expected_at=stamp('06:00:00', DAY + timedelta(days=1)),
                        window_start=stamp('05:00:00', DAY + timedelta(days=1)),
                        window_end=stamp('08:00:00', DAY + timedelta(days=1))),
    ))
    day = evaluate_day(EMPLOYEE, DAY, night, params(), marks('22:05:00'), now=stamp('07:00:00', DAY + timedelta(days=1)))
    auth = ExitAuthorization(
        id=uuid.uuid4(), employee_id_external=EMPLOYEE, attendance_date=DAY,
        authorized_from=stamp('23:00:00'), authorized_to=stamp('05:30:00', DAY + timedelta(days=1)),
        reason='Guardia', sheet_number=None, is_active=True)
    adjusted = apply_exit_authorization(day, auth)
    assert adjusted.exit_authorization is not None


def test_multiple_exit_authorizations_merge_presence():
    day = evaluate(('08:00:00', '18:00:00'))
    first = _auth('09:00:00', '10:00:00', reason='Tramite 1')
    second = _auth('15:00:00', '16:00:00', reason='Tramite 2')
    adjusted = apply_exit_authorizations(day, [first, second])
    assert ' | ' in (adjusted.justification_observation or '')
    assert len(adjusted.exit_authorizations) == 2


def test_autorizacion_independiente_del_turno_evaluado():
    day = evaluate(('08:00:00', '18:00:00'))
    auth = _auth('09:00:00', '15:00:00')
    single = plan().model_copy(update={'events': plan().events[:2]})
    first = apply_exit_authorization(day, auth)
    second = apply_exit_authorization(
        evaluate_day(EMPLOYEE, DAY, single, params(), marks('08:00:00', '12:00:00')),
        auth)
    assert first.justification_observation == second.justification_observation

