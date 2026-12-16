"""Fines de semana: solo capa de presentación (informes/PDF/ZIP)."""
from datetime import date, timedelta

from app.attendance.day_detail import filter_detail_days, include_day_in_detail, is_weekend
from app.attendance.evaluation import evaluate_day
from app.attendance.evaluation_models import DaySchedule, DayStatus
from tests.test_engine import EMPLOYEE, marks, params, plan, stamp

SATURDAY = date(2026, 12, 5)
MONDAY = date(2026, 12, 7)


def test_weekend_flag():
    assert is_weekend(SATURDAY)
    assert is_weekend(date(2026, 12, 6))
    assert not is_weekend(MONDAY)


def test_saturday_excluded_even_with_marks():
    scheduled = plan(SATURDAY)
    day = evaluate_day(
        EMPLOYEE,
        SATURDAY,
        scheduled,
        params(),
        marks('08:00:00', '12:00:00', '14:00:00', '18:00:00', day=SATURDAY),
        True,
        stamp('20:00:00', day=date(2026, 12, 8)),
    )
    assert day.original_records
    assert not include_day_in_detail(day, date(2026, 12, 16))
    assert filter_detail_days((day,), date(2026, 12, 16)) == ()


def test_weekday_without_marks_stays_visible():
    today = MONDAY + timedelta(days=2)
    day = evaluate_day(EMPLOYEE, MONDAY, plan(MONDAY), params(), (), True, stamp('20:00:00', day=today))
    assert day.status is DayStatus.ANOMALY
    assert include_day_in_detail(day, today)
    assert len(filter_detail_days((day,), today)) == 1


def test_motor_still_evaluates_weekend_schedule():
    """El motor puede seguir evaluando sáb/dom; la presentación los oculta."""
    weekend = DaySchedule(
        day=SATURDAY,
        shift_id='split',
        name='Turno',
        events=plan(SATURDAY).events,
    )
    day = evaluate_day(EMPLOYEE, SATURDAY, weekend, params(), (), True, stamp('20:00:00', day=MONDAY))
    assert day.schedule and day.schedule.events
    assert not include_day_in_detail(day, MONDAY)