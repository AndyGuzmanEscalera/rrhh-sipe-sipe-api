"""Integración export-worker con ZIP (PostgreSQL desechable o mocks locales)."""
import os
import uuid
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from app.attendance.models import BulkExportJob
from app.exports.correspondencia import correspondencia_client_for_export_job
from app.exports.worker import process_job
from tests.conftest import EMPLOYEE


@pytest.mark.skipif(
    not os.environ.get('RRHH_TEST_DATABASE_URL'),
    reason='Requiere RRHH_TEST_DATABASE_URL en PostgreSQL desechable',
)
def test_process_job_generates_zip_with_synthetic_report(db, tmp_path, monkeypatch):
    monkeypatch.setattr('app.exports.worker._storage_root', lambda: tmp_path)
    job = BulkExportJob(
        id=uuid.uuid4(),
        status='processing',
        date_from=date(2026, 1, 1),
        date_to=date(2026, 1, 2),
        contract_filters=['planta'],
        employee_plan=[{
            'employee_id': str(EMPLOYEE),
            'full_name': 'Synthetic Employee',
            'document_number': '6437130',
            'contract_type': 'planta',
            'shift_id': None,
        }],
        total_employees=1,
        processed_count=0,
        generated_count=0,
        skipped_count=0,
        error_count=0,
        incidents=[],
        created_by_user_id_external=uuid.uuid4(),
        started_at=datetime.now(timezone.utc),
    )
    db.add(job)
    db.commit()

    report = MagicMock()
    report.days = (MagicMock(),)
    report.configured_shift_names = ()
    report.employee.full_name = 'Rocío Escarleth Maldonado Céspedes'

    class StubReportService:
        def __init__(self, db, client):
            pass

        def report_range(self, employee_id, start, end):
            return report

    monkeypatch.setattr('app.exports.worker.ReportService', StubReportService)
    monkeypatch.setattr('app.exports.worker.build_attendance_pdf', lambda *args, **kwargs: b'%PDF-1.4 test')
    client = correspondencia_client_for_export_job(job.employee_plan)
    process_job(db, job, client)
    assert job.status == 'completed'
    assert job.zip_path
    with zipfile.ZipFile(job.zip_path) as archive:
        names = archive.namelist()
        assert names == ['planta/ROCIO_ESCARLETH_MALDONADO_CESPEDES.pdf']