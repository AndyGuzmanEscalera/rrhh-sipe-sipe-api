from datetime import timedelta

from app.attendance.day_detail import filter_detail_days, include_day_in_detail
from app.attendance.evaluation import evaluate_day
from app.attendance.evaluation_models import DaySchedule, DayStatus
from tests.test_engine import DAY, EMPLOYEE, params, plan, stamp


def test_include_future_and_nonworking_without_marks():
    today = DAY + timedelta(days=5)
    future_day = DAY + timedelta(days=7)
    future = evaluate_day(
        EMPLOYEE,
        future_day,
        plan(future_day),
        params(),
        (),
        True,
        stamp("20:00:00", day=today),
    )
    assert include_day_in_detail(future, today) is False

    off = evaluate_day(
        EMPLOYEE,
        DAY,
        DaySchedule(day=DAY, shift_id="nonworking", name="No laborable", events=()),
        params(),
        (),
        True,
        stamp("20:00:00", day=DAY + timedelta(days=2)),
    )
    assert include_day_in_detail(off, DAY + timedelta(days=2)) is False


def test_future_workday_excluded_from_detail():
    today = DAY + timedelta(days=2)
    future = DAY + timedelta(days=5)
    day = evaluate_day(EMPLOYEE, future, plan(future), params(), (), True, stamp("20:00:00", day=today))
    assert filter_detail_days((day,), today) == ()


def test_consecutive_absence_days_all_visible():
    later = stamp("20:00:00", day=DAY + timedelta(days=5))
    days = tuple(
        evaluate_day(EMPLOYEE, DAY + timedelta(days=i), plan(DAY + timedelta(days=i)), params(), (), True, later)
        for i in range(3)
    )
    assert all(d.status == DayStatus.ANOMALY for d in days)
    assert len(filter_detail_days(days, DAY + timedelta(days=5))) == 3


def test_closed_workday_without_marks_is_absence_and_visible():
    later = stamp("20:00:00", day=DAY + timedelta(days=2))
    day = evaluate_day(EMPLOYEE, DAY, plan(), params(), (), True, later)
    assert day.status == DayStatus.ANOMALY
    assert day.absence_minutes and day.absence_minutes > 0
    detail = filter_detail_days((day,), DAY + timedelta(days=2))
    assert len(detail) == 1