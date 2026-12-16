"""Integration fixture for pixel comparisons with the official Flutter generator."""
from datetime import date, datetime, time, timedelta
import json
import os
from pathlib import Path
from time import perf_counter
from uuid import UUID, uuid4
from zipfile import ZipFile
from io import BytesIO

import pytest
from pypdf import PdfReader

from app.attendance.exit_authorizations import save_exit_authorization
from app.attendance.models import SpecialSchedule
from app.biometric.models import Coverage, EmployeeLink
from app.biometric.storage import ensure_device, persist_records
from app.exports.worker import _employee_filename, run_once
from app.shifts.models import Assignment, Segment, Shift
from tests.conftest import ACTOR, EMPLOYEE
from tests.test_history import parameters


@pytest.mark.parametrize('ordered_marks', [False, True])
def test_meeting_return_with_shift_assignment_not_special_schedule(
        client, db, factory, tmp_path, monkeypatch, ordered_marks):
    """E2E: turno asignado + papeleta (sin jornada institucional) — caso producción 07/12/2026."""
    from app.core.config import get_settings
    from app.biometric.models import Coverage
    from app.reports.service import ReportService
    from tests.conftest import FakeCorrespondencia

    monkeypatch.setenv('ATTENDANCE_ORDERED_MARKS', str(ordered_marks).lower())
    get_settings.cache_clear()
    try:
        day = date(2026, 12, 7)
        ensure_device(db, 'test-clock')
        db.add(EmployeeLink(device_id='test-clock', biometric_user_id='007',
                            funcionario_id_external=EMPLOYEE))
        shift = Shift(name='Administrativo partido', valid_from=day, windows={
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
                           schedule_name='Administrativo partido'))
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
        result = response.json()['days'][0]
        assert result['late_minutes'] == 0
        assert result['status'] == 'JUSTIFIED'
        report = ReportService(db, FakeCorrespondencia()).report_range(EMPLOYEE, day, day)
        evaluated = report.days[0]
        assert evaluated.late_minutes == 0
        assert evaluated.status.value == 'JUSTIFIED'
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize('ordered_marks', [False, True])
def test_meeting_return_is_consistent_in_reports(client, db, factory, tmp_path, monkeypatch, ordered_marks):
    from app.core.config import get_settings
    from app.dashboard.service import _aggregate_attendance
    from app.exports.pdf_report import build_attendance_pdf
    from app.exports.worker import _NO_SHIFT
    from app.reports.service import ReportService
    from tests.conftest import FakeCorrespondencia

    monkeypatch.setenv('ATTENDANCE_ORDERED_MARKS', str(ordered_marks).lower())
    monkeypatch.setenv('EXPORT_STORAGE_DIR', str(tmp_path))
    get_settings.cache_clear()
    try:
        day = date(2026, 12, 7)
        ensure_device(db, 'test-clock')
        db.add(EmployeeLink(device_id='test-clock', biometric_user_id='007',
                            funcionario_id_external=EMPLOYEE))
        db.add(parameters(day, None, 0))
        db.add(SpecialSchedule(date=day, reason='Turno de prueba', shift_type='split',
                               entry_time=time(8), exit_time=time(12), second_entry_time=time(14),
                               second_exit_time=time(18), is_active=True))
        stamps = ('11:13', '12:09', '12:55', '18:20')
        persist_records(db, 'test-clock', [
            dict(user_id='007', timestamp=f'{day.isoformat()}T{stamp}:00',
                 status=89, punch=255, uid=index)
            for index, stamp in enumerate(stamps)
        ])
        db.commit()
        save_exit_authorization(db, EMPLOYEE, day, datetime.combine(day, time(8)),
                                datetime.combine(day, time(11, 30)), 'work_commission',
                                'hours', 'Reunión', 'REG-0712', ACTOR)

        period = {'date_from': day.isoformat(), 'date_to': day.isoformat()}
        response = client.get(f'/rrhh/attendance/employees/{EMPLOYEE}/report', params=period)
        assert response.status_code == 200, response.text
        result = response.json()['days'][0]
        assert [result[kind][11:16] for kind in
                ('morning_entry', 'morning_exit', 'afternoon_entry', 'final_exit')] == list(stamps)
        assert result['late_minutes'] == 0
        assert result['status'] == 'JUSTIFIED'
        assert 'Reunión' in result['justification_observation']
        directory = FakeCorrespondencia()
        dashboard = _aggregate_attendance(directory, db, [directory.get_employee(EMPLOYEE)], day, day)
        assert dashboard['totals']['late_seconds'] == 0
        assert dashboard['regular_employee_days'] == 1

        report = ReportService(db, directory).report_range(EMPLOYEE, day, day)
        individual = build_attendance_pdf(report, _NO_SHIFT, [])
        individual_text = '\n'.join(page.extract_text() for page in PdfReader(BytesIO(individual)).pages)
        assert all(text in individual_text for text in (*stamps, 'Reunión'))
        endpoint = '/rrhh/attendance/exports'
        queue = client.post(endpoint, json={**period, 'output_format': 'pdf'})
        assert queue.status_code == 202, queue.text
        assert run_once(factory)
        downloaded = client.get(f"{endpoint}/{queue.json()['id']}/download")
        assert downloaded.status_code == 200, downloaded.text
        exported = '\n'.join(page.extract_text() for page in PdfReader(BytesIO(downloaded.content)).pages)
        assert all(text in exported for text in (*stamps, 'Reunión'))
    finally:
        get_settings.cache_clear()


def test_worker_pdf_filename_does_not_overwrite_duplicates(tmp_path):
    name = 'Elena Muñoz Pérez'
    first = _employee_filename(name, EMPLOYEE, tmp_path)
    assert first == 'ELENA_MUNOZ_PEREZ.pdf'
    (tmp_path / first).touch()
    second = _employee_filename(name, EMPLOYEE, tmp_path)
    assert second == f'ELENA_MUNOZ_PEREZ_{EMPLOYEE.hex}.pdf'
    (tmp_path / second).touch()
    assert _employee_filename(name, EMPLOYEE, tmp_path).endswith('_2.pdf')
    assert '/' not in _employee_filename('../../otro', uuid4(), tmp_path)


def test_worker_pdf_visual_inputs(client, db, factory, tmp_path, monkeypatch):
    from app.core.config import get_settings
    from app.external.correspondencia.schemas import Employee

    class Directory:
        def get_employee(self, employee_id):
            return Employee(id=employee_id, first_name='Elena Lucía',
                            last_name='Muñoz Pérez', document_number='007',
                            unit_name='Administración', position_name='Técnica',
                            contract_type='planta')

        def list_employees(self, **filters):
            return [self.get_employee(EMPLOYEE)], 1, 1

    from app.core.security import make_client
    from app.main import app
    monkeypatch.setitem(app.dependency_overrides, make_client, Directory)
    monkeypatch.setenv('EXPORT_STORAGE_DIR', str(tmp_path))
    get_settings.cache_clear()
    try:
        start = date(2026, 2, 2)
        end = start + timedelta(days=44)
        ensure_device(db, 'test-clock')
        db.add(EmployeeLink(device_id='test-clock', biometric_user_id='007',
                            funcionario_id_external=EMPLOYEE))
        shift = Shift(name='Turno administrativo', valid_from=start, windows={
            'morning_entry': ['07:00', '10:00'], 'morning_exit': ['11:00', '13:00'],
            'afternoon_entry': ['13:20', '15:00'], 'final_exit': ['17:00', '19:00'],
        })
        db.add(shift)
        db.flush()
        db.add(Assignment(funcionario_id_external=EMPLOYEE, shift_id=shift.id, valid_from=start))
        db.add(parameters(start, None, 300))
        for sequence, start_hour, end_hour, entry, exit_kind in [
            (1, 8, 12, 'morning_entry', 'morning_exit'),
            (2, 14, 18, 'afternoon_entry', 'final_exit'),
        ]:
            db.add(Segment(shift_id=shift.id, sequence=sequence, valid_from=start,
                           start_time=time(start_hour), end_time=time(end_hour),
                           entry_kind=entry, exit_kind=exit_kind,
                           schedule_name='Turno administrativo'))
        db.commit()
        for offset in range(45):
            day = start + timedelta(days=offset)
            values = ('08:11', '12:00', '14:00', '18:00') if offset % 2 else ('08:00', '12:00', '14:00', '18:00')
            db.add(Coverage(device_id='test-clock', date=day, status='COMPLETE',
                            records_count=len(values), attempt_count=1))
            persist_records(db, 'test-clock', [
                dict(user_id='007', timestamp=f'{day.isoformat()}T{stamp}:00',
                     status=89, punch=255, uid=index)
                for index, stamp in enumerate(values)
            ])
        db.commit()
        save_exit_authorization(db, EMPLOYEE, start,
            datetime.combine(start, time(10)), datetime.combine(start, time(11)),
            'work_commission', 'hours',
            'Comisión autorizada para revisión del archivo municipal y conciliación de actas.',
            'PARIDAD-001', ACTOR)

        db.add(SpecialSchedule(date=start + timedelta(days=2), reason='Jornada institucional de prueba',
                               shift_type='split', entry_time=time(8), exit_time=time(12),
                               second_entry_time=time(14), second_exit_time=time(18), is_active=True))
        db.commit()

        period = {'date_from': start.isoformat(), 'date_to': end.isoformat()}
        response = client.get(f'/rrhh/attendance/employees/{EMPLOYEE}/report', params=period)
        assert response.status_code == 200, response.text
        individual = response.json()
        assert len(individual['days']) == 45
        shift_options = client.get('/rrhh/work-shifts').json()
        match = next(item for item in shift_options if item['name'] == shift.name)
        schedules = client.get('/rrhh/attendance/special-schedules', params={**period, 'active': True}).json()
        assert len(schedules) == 1

        queue = client.post('/rrhh/attendance/exports', json=period)
        assert queue.status_code == 202, queue.text
        job_id = UUID(queue.json()['id'])
        assert run_once(factory)
        db.expire_all()
        downloaded = client.get(f'/rrhh/attendance/exports/{job_id}/download')
        assert downloaded.status_code == 200, downloaded.text
        archive = tmp_path / 'export.zip'
        archive.write_bytes(downloaded.content)
        with ZipFile(archive) as result:
            assert result.namelist() == ['planta/ELENA_LUCIA_MUNOZ_PEREZ.pdf']
            pdf = result.read(result.namelist()[0])
        population = int(os.environ.get('RRHH_PDF_TEST_POPULATION', '2'))
        employees = [EMPLOYEE, *(UUID(int=2**127 + i) for i in range(1, population))]
        queue_pdf = client.post('/rrhh/attendance/exports', json={
            **period, 'output_format': 'pdf',
            'employees': [{'employee_id': str(employee_id)} for employee_id in employees],
        })
        assert queue_pdf.status_code == 202, queue_pdf.text
        started = perf_counter()
        assert run_once(factory)
        elapsed = perf_counter() - started
        db.expire_all()
        job = queue_pdf.json()['id']
        status = client.get(f'/rrhh/attendance/exports/{job}').json()
        assert status['generated_count'] == population
        consolidated = client.get(f'/rrhh/attendance/exports/{job}/download')
        assert consolidated.status_code == 200, consolidated.text
        pages = PdfReader(BytesIO(pdf)).pages
        combined = PdfReader(BytesIO(consolidated.content)).pages
        assert len(pages) > 1
        assert len(combined) > len(pages)
        assert [page.extract_text() for page in combined[:len(pages)]] == [
            page.extract_text() for page in pages]
        print(f'Export worker: {population} informes, {len(combined)} páginas, {elapsed:.3f} s')
        out = os.environ.get('RRHH_PDF_PARITY_OUTPUT')
        if out:
            target = Path(out)
            (target / 'masivo.pdf').write_bytes(pdf)
            (target / 'consolidado.pdf').write_bytes(consolidated.content)
            (target / 'exportacion.zip').write_bytes(downloaded.content)
            (target / 'entradas.json').write_text(json.dumps(
                {'report': individual, 'shift': match, 'schedules': schedules},
                ensure_ascii=False), encoding='utf-8')
    finally:
        get_settings.cache_clear()
