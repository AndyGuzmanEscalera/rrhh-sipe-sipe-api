"""Regresión P0 producción — caso 07/12/2026 (PostgreSQL + HTTP + export)."""
from datetime import date, datetime, time
from io import BytesIO

import pytest
from pypdf import PdfReader

from app.attendance.exit_authorizations import save_exit_authorization
from app.biometric.models import Coverage, EmployeeLink
from app.biometric.storage import ensure_device, persist_records
from app.dashboard.service import _aggregate_attendance
from app.exports.pdf_report import build_attendance_pdf
from app.exports.worker import _NO_SHIFT
from app.shifts.models import Assignment, Segment, Shift
from tests.conftest import ACTOR, EMPLOYEE, FakeCorrespondencia
from tests.test_history import parameters


@pytest.mark.skipif(
    not __import__('os').environ.get('RRHH_TEST_DATABASE_URL'),
    reason='Requiere RRHH_TEST_DATABASE_URL (PostgreSQL desechable / Docker)',
)
@pytest.mark.parametrize('ordered_marks', [False, True])
def test_p0_meeting_commission_end_to_end(client, db, monkeypatch, ordered_marks):
    from app.core.config import get_settings
    from app.reports.service import ReportService

    monkeypatch.setenv('ATTENDANCE_ORDERED_MARKS', str(ordered_marks).lower())
    get_settings.cache_clear()
    try:
        day = date(2026, 12, 7)
        ensure_device(db, 'test-clock')
        db.add(EmployeeLink(device_id='test-clock', biometric_user_id='007',
                            funcionario_id_external=EMPLOYEE))
        shift = Shift(name='Administrativo partido QA', valid_from=day, windows={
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
                           entry_kind=entry, exit_kind=exit_kind,
                           schedule_name='Administrativo partido QA'))
        stamps = ('11:13', '12:09', '12:55', '18:20')
        persist_records(db, 'test-clock', [
            dict(user_id='007', timestamp=f'{day.isoformat()}T{stamp}:00',
                 status=89, punch=255, uid=index)
            for index, stamp in enumerate(stamps)
        ])
        db.add(Coverage(device_id='test-clock', date=day, status='COMPLETE',
                        records_count=len(stamps), attempt_count=1))
        db.commit()
        save_exit_authorization(
            db, EMPLOYEE, day, datetime.combine(day, time(8)),
            datetime.combine(day, time(11, 30)), 'work_commission',
            'hours', 'REUNION', 'REG-0712', ACTOR)

        period = {'date_from': day.isoformat(), 'date_to': day.isoformat()}
        response = client.get(f'/rrhh/attendance/employees/{EMPLOYEE}/report', params=period)
        assert response.status_code == 200, response.text
        payload = response.json()['days'][0]
        assert payload['late_minutes'] == 0
        assert payload['status'] == 'JUSTIFIED'

        directory = FakeCorrespondencia()
        report = ReportService(db, directory).report_range(EMPLOYEE, day, day)
        evaluated = report.days[0]
        assert evaluated.late_minutes == 0
        assert (evaluated.absence_minutes or 0) == 0

        dashboard = _aggregate_attendance(directory, db, [directory.get_employee(EMPLOYEE)], day, day)
        assert dashboard['totals']['late_seconds'] == 0

        pdf = build_attendance_pdf(report, _NO_SHIFT, [])
        text = '\n'.join(page.extract_text() for page in PdfReader(BytesIO(pdf)).pages)
        assert all(stamp in text for stamp in stamps)
        assert 'REUNION' in text or 'Comisión' in text
    finally:
        get_settings.cache_clear()