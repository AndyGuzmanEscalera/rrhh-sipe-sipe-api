from datetime import date
from uuid import uuid4

from app.attendance.day_detail import filter_detail_days, include_day_in_detail
from app.attendance.evaluation import evaluate_day
from app.attendance.evaluation_models import DaySchedule, DayStatus
from app.shifts.models import CalendarDay, Shift
from app.shifts.repository import ShiftRepository
from app.shifts.working_weekdays import parse_working_weekdays, shift_applies_on_date

SATURDAY = date(2026, 12, 5)
MONDAY = date(2026, 12, 7)
EMPLOYEE = uuid4()


def _shift(weekdays):
    return Shift(
        id=uuid4(),
        name='Administrativo',
        valid_from=date(2020, 1, 1),
        valid_to=None,
        is_active=True,
        windows={'working_weekdays': weekdays},
    )


def test_shift_applies_weekday_not_weekend_without_calendar():
    shift = _shift([1, 2, 3, 4, 5])
    assert shift_applies_on_date(shift, MONDAY, None)
    assert not shift_applies_on_date(shift, SATURDAY, None)


def test_calendar_can_force_weekend_work():
    shift = _shift([1, 2, 3, 4, 5])
    entry = CalendarDay(
        id=uuid4(),
        funcionario_id_external=EMPLOYEE,
        date=SATURDAY,
        is_working=True,
        confirmed_by_user_id_external=None,
    )
    assert shift_applies_on_date(shift, SATURDAY, entry)


def test_missing_working_weekdays_requires_calendar():
    shift = _shift([])
    shift.windows = {}
    assert not shift_applies_on_date(shift, MONDAY, None)
    assert parse_working_weekdays(shift) == frozenset()


def test_december_weekend_excluded_from_detail_without_marks():
    weekend = DaySchedule(
        day=SATURDAY,
        shift_id='nonworking',
        name='Día no laborable confirmado',
        events=(),
    )
    day = evaluate_day(EMPLOYEE, SATURDAY, weekend, None, (), None, None)
    assert day.status is DayStatus.NO_DATA
    assert include_day_in_detail(day, date(2026, 12, 16)) is False
    assert filter_detail_days((day,), date(2026, 12, 16)) == ()


def test_weekend_with_marks_stays_visible():
    from tests.test_engine import EMPLOYEE as ENGINE_EMPLOYEE, marks, params, plan, stamp

    scheduled = plan(SATURDAY)
    day = evaluate_day(
        ENGINE_EMPLOYEE,
        SATURDAY,
        scheduled,
        params(),
        marks('08:00:00', '12:00:00', '14:00:00', '18:00:00', day=SATURDAY),
        True,
        stamp('20:00:00', day=date(2026, 12, 8)),
    )
    assert day.original_records
    assert include_day_in_detail(day, date(2026, 12, 16)) is True