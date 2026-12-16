"""Integración: justificativo biométrico de jornada completa (PostgreSQL)."""
from datetime import date, datetime, time

import pytest

from app.attendance.mark_justifications import MarkJustificationInput, create_mark_justification
from app.biometric.models import Coverage
from app.biometric.storage import ensure_device
from app.reports.service import ReportService
from app.shifts.models import Assignment, Segment, Shift
from tests.conftest import ACTOR, EMPLOYEE, FakeCorrespondencia
from tests.test_history import parameters


@pytest.mark.skipif(
    not __import__('os').environ.get('RRHH_TEST_DATABASE_URL'),
    reason='Requiere RRHH_TEST_DATABASE_URL',
)
def test_all_saints_report_via_http(client, db, monkeypatch):
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        day = date(2026, 11, 2)
        ensure_device(db, 'test-clock')
        shift = Shift(name='Partido QA', valid_from=day, windows={
            'morning_entry': ['07:00', '10:00'], 'morning_exit': ['11:00', '13:00'],
            'afternoon_entry': ['13:20', '15:00'], 'final_exit': ['17:00', '19:00'],
        })
        db.add(shift)
        db.flush()
        db.add(Assignment(funcionario_id_external=EMPLOYEE, shift_id=shift.id, valid_from=day))
        db.add(parameters(day, None, 0))
        for sequence, start_hour, end_hour, entry, exit_kind in [
            (1, 8, 12, 'morning_entry', 'morning_exit'),
            (2, 14, 18, 'afternoon_entry', 'final_exit'),
        ]:
            db.add(Segment(shift_id=shift.id, sequence=sequence, valid_from=day,
                           start_time=time(start_hour), end_time=time(end_hour),
                           entry_kind=entry, exit_kind=exit_kind, schedule_name='Partido QA'))
        db.add(Coverage(device_id='test-clock', date=day, status='COMPLETE',
                        records_count=0, attempt_count=1))
        db.commit()

        create_mark_justification(db, FakeCorrespondencia(), MarkJustificationInput(
            starts_at=f'{day.isoformat()}T00:00:00',
            ends_at=f'{day.isoformat()}T23:59:59',
            reason='FERIADO TODO SANTOS',
            scope_type='employees',
            employee_ids=[EMPLOYEE],
            shift_ids=[],
        ), ACTOR)

        period = {'date_from': day.isoformat(), 'date_to': day.isoformat()}
        response = client.get(f'/rrhh/attendance/employees/{EMPLOYEE}/report', params=period)
        assert response.status_code == 200, response.text
        payload = response.json()['days'][0]
        assert payload['absence_minutes'] == 0
        assert payload['late_minutes'] == 0
        assert payload['status'] == 'JUSTIFIED'

        report = ReportService(db, FakeCorrespondencia()).report_range(EMPLOYEE, day, day)
        evaluated = report.days[0]
        assert evaluated.absence_minutes == 0
        assert evaluated.status.value == 'JUSTIFIED'
    finally:
        get_settings.cache_clear()