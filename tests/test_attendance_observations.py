"""Observaciones, duplicados lógicos y cobertura biométrica."""
import uuid
from datetime import date, datetime, time, timedelta

from app.attendance.coverage_pending import biometric_coverage_pending
from app.attendance.evaluation import evaluate_day
from app.attendance.evaluation_models import (
    DailyEvaluation,
    DaySchedule,
    DayStatus,
    EventAssessment,
    EventKind,
    ExpectedEvent,
    IncidentType,
    RawMark,
)
from app.attendance.mark_redundancy import drop_same_second_as_selected
from tests.test_engine import DAY, EMPLOYEE, params, plan, stamp


def _mark(record_id: str, timestamp: str, punch: int = 255) -> RawMark:
    return RawMark(
        record_id=record_id,
        device_id='dev',
        user_id='007',
        funcionario_id=EMPLOYEE,
        timestamp=stamp(timestamp),
        status=15,
        punch=punch,
        uid=1,
        source='SOURCE_API',
    )


def test_same_second_duplicate_not_additional_or_observation():
    primary = _mark('a', '08:00:00', punch=255)
    duplicate = _mark('b', '08:00:00', punch=254)
    day = evaluate_day(
        EMPLOYEE,
        DAY,
        plan(),
        params(),
        (primary, duplicate, _mark('c', '12:00:00'), _mark('d', '14:00:00'), _mark('e', '18:00:00')),
        True,
        ordered_marks=True,
    )
    assert day.additional_records == 0
    assert not any(i.type is IncidentType.EXTRA_MARK for i in day.incidents)
    assert not any(i.type is IncidentType.POSSIBLE_DUPLICATE for i in day.incidents)
    assert day.status is DayStatus.NORMAL


def test_real_additional_mark_keeps_short_message():
    day = evaluate_day(
        EMPLOYEE,
        DAY,
        plan(),
        params(),
        tuple(
            _mark(f'r{i}', t)
            for i, t in enumerate(('07:55:00', '10:30:00', '12:05:00', '13:55:00', '18:10:00'))
        ),
        True,
    )
    extra = [i for i in day.incidents if i.type is IncidentType.EXTRA_MARK]
    assert len(extra) == 1
    assert extra[0].description == 'Marcación adicional'
    assert day.status is DayStatus.NORMAL


def test_drop_same_second_as_selected_helper():
    selected = [_mark('a', '08:00:00')]
    additional = [_mark('b', '08:00:00'), _mark('c', '10:00:00')]
    assert [m.record_id for m in drop_same_second_as_selected(additional, selected)] == ['c']


def test_no_coverage_pending_when_events_assigned():
    schedule = plan()
    events = schedule.events
    assessments = tuple(
        EventAssessment(
            expected=event,
            record_id='x',
            recorded_at=event.expected_at,
            candidate_record_ids=('x',),
            association='ASSIGNED',
            status='NORMAL',
            late_seconds=0,
            gross_early_exit_seconds=0,
            early_exit_seconds=0,
            exit_tolerance_policy_pending=False,
        )
        for event in events
    )
    result = DailyEvaluation(
        date=DAY,
        status=DayStatus.NORMAL,
        original_records=(),
        schedule=schedule,
        coverage=False,
        events=assessments,
    )
    assert not biometric_coverage_pending(
        coverage_flag=False,
        devices={'dev1'},
        closed=True,
        result=result,
        has_marks=True,
    )


def test_coverage_pending_without_marks_and_incomplete_sync():
    result = DailyEvaluation(
        date=DAY,
        status=DayStatus.NO_DATA,
        reason='outside_confirmed_coverage',
        original_records=(),
        schedule=plan(),
        coverage=False,
        pending_configuration=(),
    )
    assert biometric_coverage_pending(
        coverage_flag=False,
        devices={'dev1'},
        closed=True,
        result=result,
        has_marks=False,
    )