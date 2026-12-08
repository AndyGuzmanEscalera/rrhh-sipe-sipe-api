from datetime import date, datetime, time

from app.attendance.evaluation_models import DaySchedule, EventKind, ExpectedEvent
from app.attendance.evaluation_timing import evaluation_day_closed, period_includes_future_days


def _schedule(day: date, end_hour: int = 18):
    start = datetime.combine(day, time(8, 0))
    end = datetime.combine(day, time(end_hour, 0))
    return DaySchedule(
        day=day,
        name='Turno',
        shift_id='shift',
        events=(
            ExpectedEvent(
                kind=EventKind.MORNING_ENTRY,
                expected_at=start,
                window_start=start,
                window_end=end,
            ),
            ExpectedEvent(
                kind=EventKind.FINAL_EXIT,
                expected_at=end,
                window_start=start,
                window_end=end,
            ),
        ),
    )


def test_jornada_del_dia_cierra_cuando_paso_la_salida():
    day = date(2026, 12, 7)
    schedule = _schedule(day)
    now = datetime.combine(day, time(18, 15))
    assert evaluation_day_closed(day, schedule, day, now) is True


def test_jornada_del_dia_abierta_antes_de_la_salida():
    day = date(2026, 12, 7)
    schedule = _schedule(day)
    now = datetime.combine(day, time(17, 0))
    assert evaluation_day_closed(day, schedule, day, now) is False


def test_dias_futuros_no_estan_cerrados():
    today = date(2026, 12, 7)
    future = date(2026, 12, 10)
    now = datetime.combine(today, time(20, 0))
    assert evaluation_day_closed(future, _schedule(future), today, now) is False


def test_periodo_con_futuro():
    assert period_includes_future_days(date(2026, 12, 10), date(2026, 12, 7))