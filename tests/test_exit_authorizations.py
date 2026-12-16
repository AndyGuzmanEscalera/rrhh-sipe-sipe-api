"""Hojas de salida: evaluación y persistencia mínima."""
import uuid
from datetime import date, datetime, timedelta
import pytest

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


@pytest.mark.parametrize('ordered_marks', [False, True])
@pytest.mark.parametrize(('ranges', 'stamps', 'entry', 'late'), [
    ([('08:00:00', '11:09:00')], ('11:09:00', '12:15:00', '13:56:00', '18:05:00'),
     '11:09:00', 0),
    ([('08:00:00', '10:00:00'), ('09:30:00', '11:09:00')],
     ('11:19:00', '12:15:00', '13:56:00', '18:05:00'), '11:19:00', 10),
    ([('08:00:00', '12:00:00')], ('13:56:00', '18:05:00'), None, 0),
    ([('14:00:00', '18:00:00')], ('07:55:00', '12:15:00'), '07:55:00', 0),
    ([('08:00:00', '11:09:00')], ('12:15:00', '13:56:00', '18:05:00'), None, 0),
])
def test_exit_authorization_overlay(ordered_marks, ranges, stamps, entry, late):
    rows = [_auth(start, end) for start, end in ranges]
    evaluation = evaluate_day(
        EMPLOYEE, DAY, plan(), params(), marks(*stamps), ordered_marks=ordered_marks,
        authorized_intervals=tuple((row.authorized_from, row.authorized_to) for row in rows))
    result = apply_exit_authorizations(evaluation, rows, authorization_aware=True)
    assert result.morning_entry == (stamp(entry) if entry else None)
    assert result.late_minutes == late
    assert len(result.exit_authorizations) == len(rows)
    if entry is None and ranges[0][1] == '11:09:00':
        assert any(incident.type is IncidentType.MISSING_MARK and
                   incident.event_kind is EventKind.MORNING_ENTRY for incident in result.incidents)


@pytest.mark.parametrize('ordered_marks', [False, True])
@pytest.mark.parametrize(('return_time', 'late'), [('11:13:00', 0), ('11:30:00', 0), ('11:40:00', 10)])
def test_meeting_return_2026_12_07(ordered_marks, return_time, late):
    day = date(2026, 12, 7)
    row = _auth('08:00:00', '11:30:00', reason='Reunión', day=day)
    row.detail = 'Reunión'
    records = marks(return_time, '12:09:00', '12:55:00', '18:20:00', day=day)
    evaluation = evaluate_day(
        EMPLOYEE, day, plan(day), params(morning_entry_tolerance=0), records,
        ordered_marks=ordered_marks,
        authorized_intervals=((row.authorized_from, row.authorized_to),))
    result = apply_exit_authorizations(evaluation, [row], authorization_aware=True)

    assert (result.morning_entry, result.morning_exit, result.afternoon_entry, result.final_exit) == tuple(
        record.timestamp for record in records)
    assert result.late_minutes == late
    assert result.status is (DayStatus.OBSERVATION if late else DayStatus.JUSTIFIED)
    assert result.original_records == records
    assert 'Reunión' in result.justification_observation
    assert result.exit_authorization.authorized_to == stamp('11:30:00', day)


@pytest.mark.parametrize('start', ['11:00:00', '13:00:00'])
def test_ordered_marks_authorization_covers_afternoon_entry(start):
    row = _auth(start, '16:00:00')
    evaluation = evaluate_day(
        EMPLOYEE, DAY, plan(), params(afternoon_entry_tolerance=0),
        marks('07:55:00', '12:15:00', '16:10:00', '18:05:00'), ordered_marks=True,
        authorized_intervals=((row.authorized_from, row.authorized_to),))
    result = apply_exit_authorizations(evaluation, [row], authorization_aware=True)
    assert result.afternoon_entry == stamp('16:10:00')
    assert result.late_minutes == 10


def test_split_shift_missing_marks_covered_by_exit_sheet():
    day = evaluate(('08:00:00', '18:00:00'))
    assert any(incident.type is IncidentType.MISSING_MARK for incident in day.incidents)
    adjusted = apply_exit_authorization(day, _auth('09:00:00', '15:00:00'))
    assert adjusted.status is DayStatus.JUSTIFIED
    assert not any(incident.type is IncidentType.MISSING_MARK for incident in adjusted.incidents)
    assert adjusted.morning_entry is not None
    assert adjusted.morning_exit is None
    assert adjusted.justification_observation.startswith('Papeleta —')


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


def test_apply_exit_zeros_late_without_evaluate_intervals_legacy():
    """Regresión P0: papeleta activa debe anular atraso de retorno aunque evaluate_day no recibiera intervalos."""
    day = date(2026, 12, 7)
    row = _auth('08:00:00', '11:30:00', reason='Comisión de trabajo', day=day)
    row.detail = 'REUNION'
    records = marks('11:13:00', '12:09:00', '12:55:00', '18:20:00', day=day)
    evaluation = evaluate_day(
        EMPLOYEE, day, plan(day), params(morning_entry_tolerance=0), records,
        ordered_marks=False)
    assert (evaluation.late_minutes or 0) > 0
    result = apply_exit_authorizations(evaluation, [row], authorization_aware=True)
    assert result.late_minutes == 0
    assert result.status is DayStatus.JUSTIFIED
    assert 'REUNION' in (result.justification_observation or '')


def test_p0_dec_07_legacy_without_evaluate_intervals_recomputes_to_zero():
    """Regresión producción: 188 min crudos + papeleta → 0 (no 218 sumando ausencia)."""
    day = date(2026, 12, 7)
    row = _auth('08:00:00', '11:30:00', day=day)
    records = marks('11:13:00', '12:09:00', '12:55:00', '18:20:00', day=day)
    evaluation = evaluate_day(
        EMPLOYEE, day, plan(day), params(), records, ordered_marks=False)
    assert (evaluation.late_minutes or 0) >= 180
    result = apply_exit_authorizations(evaluation, [row], authorization_aware=True)
    assert result.late_minutes == 0
    assert (result.absence_minutes or 0) == 0


@pytest.mark.parametrize('ordered_marks', [False, True])
def test_p0_dec_07_poisoned_two_hundred_eighteen_late(ordered_marks):
    day = date(2026, 12, 7)
    row = _auth('08:00:00', '11:30:00', day=day)
    records = marks('11:13:00', '12:09:00', '12:55:00', '18:20:00', day=day)
    evaluation = evaluate_day(
        EMPLOYEE, day, plan(day), params(), records, ordered_marks=ordered_marks,
        authorized_intervals=((row.authorized_from, row.authorized_to),))
    poisoned_events = tuple(
        event.model_copy(update={'late_seconds': 218 * 60})
        if event.expected.kind is EventKind.MORNING_ENTRY else event
        for event in evaluation.events)
    poisoned = evaluation.model_copy(update={
        'events': poisoned_events, 'late_seconds': 218 * 60, 'late_minutes': 218})
    result = apply_exit_authorizations(poisoned, [row], authorization_aware=True)
    assert result.late_minutes == 0


def test_apply_exit_ignores_stale_late_on_covered_return_before_anchor():
    day = date(2026, 12, 7)
    row = _auth('08:00:00', '11:30:00', day=day)
    records = marks('11:13:00', '12:09:00', '12:55:00', '18:20:00', day=day)
    evaluation = evaluate_day(
        EMPLOYEE, day, plan(day), params(morning_entry_tolerance=0), records,
        ordered_marks=True,
        authorized_intervals=((row.authorized_from, row.authorized_to),))
    poisoned_events = tuple(
        event.model_copy(update={'late_seconds': 218 * 60})
        if event.expected.kind is EventKind.MORNING_ENTRY else event
        for event in evaluation.events)
    poisoned = evaluation.model_copy(update={
        'events': poisoned_events, 'late_seconds': 218 * 60, 'late_minutes': 218})
    result = apply_exit_authorizations(poisoned, [row], authorization_aware=True)
    assert result.late_minutes == 0


def test_inactive_exit_authorization_does_not_affect_calculation():
    day = date(2026, 12, 7)
    active = _auth('08:00:00', '11:30:00', reason='Vigente', day=day)
    inactive = _auth('08:00:00', '11:30:00', reason='Anulada', day=day)
    inactive.is_active = False
    records = marks('11:13:00', '12:09:00', '12:55:00', '18:20:00', day=day)
    base = evaluate_day(
        EMPLOYEE, day, plan(day), params(morning_entry_tolerance=0), records,
        ordered_marks=True,
        authorized_intervals=((active.authorized_from, active.authorized_to),))
    with_active = apply_exit_authorizations(base, [active], authorization_aware=True)
    with_inactive = apply_exit_authorizations(base, [inactive], authorization_aware=True)
    assert with_active.late_minutes == 0
    assert with_inactive.late_minutes == base.late_minutes
    assert not with_inactive.exit_authorizations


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

