"""Calendario institucional por turno."""
from datetime import date, time

import pytest

from app.attendance.models import SpecialSchedule
from app.attendance.special_schedules import SpecialScheduleInput, active_by_date, create_schedule
from app.shifts.models import Assignment, Shift
from tests.conftest import EMPLOYEE

DAY = date(2026, 8, 4)


@pytest.fixture
def shift_pair(db):
    general = Shift(name='General', valid_from=DAY, windows={})
    specific = Shift(name='Especifico', valid_from=DAY, windows={})
    db.add_all([general, specific])
    db.flush()
    db.add(Assignment(funcionario_id_external=EMPLOYEE, shift_id=specific.id, valid_from=DAY))
    db.commit()
    return general.id, specific.id


def test_specific_schedule_wins_over_general(db, shift_pair):
    general_id, specific_id = shift_pair
    create_schedule(db, SpecialScheduleInput(
        date=DAY, reason='General', entry_time=time(8, 0), exit_time=time(16, 0),
    ), EMPLOYEE)
    create_schedule(db, SpecialScheduleInput(
        date=DAY, reason='Turno tarde', entry_time=time(14, 0), exit_time=time(22, 0),
        shift_ids=[specific_id],
    ), EMPLOYEE)
    resolved = active_by_date(db, [DAY], shift_id=specific_id)
    assert resolved[DAY].reason == 'Turno tarde'
    fallback = active_by_date(db, [DAY], shift_id=general_id)
    assert fallback[DAY].reason == 'General'


def test_same_date_different_shifts_allowed(db, shift_pair):
    _, specific_id = shift_pair
    other = Shift(name='Otro', valid_from=DAY, windows={})
    db.add(other)
    db.flush()
    create_schedule(db, SpecialScheduleInput(
        date=DAY, reason='A', entry_time=time(8, 0), exit_time=time(12, 0),
        shift_ids=[specific_id],
    ), EMPLOYEE)
    create_schedule(db, SpecialScheduleInput(
        date=DAY, reason='B', entry_time=time(13, 0), exit_time=time(17, 0),
        shift_ids=[other.id],
    ), EMPLOYEE)
    from sqlalchemy import func, select
    count = db.scalar(select(func.count()).select_from(SpecialSchedule).where(
        SpecialSchedule.date == DAY, SpecialSchedule.is_active.is_(True)))
    assert count == 2
    rows = active_by_date(db, [DAY], shift_id=specific_id)
    assert rows[DAY].reason == 'A'