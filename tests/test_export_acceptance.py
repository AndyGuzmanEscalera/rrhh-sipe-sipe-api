"""Acceptance coverage of the persistent export workflow with synthetic data."""
from datetime import date
from io import BytesIO
from zipfile import ZipFile
from uuid import UUID, uuid4

from pypdf import PdfReader

from app.attendance.models import BulkExportJob
from app.exports.pdf_report import build_attendance_pdf
from app.exports.worker import _NO_SHIFT, recover_interrupted_jobs, run_once
from app.reports.service import ReportService
from tests.conftest import EMPLOYEE, FakeCorrespondencia


def test_export_queue_pdf_zip_download_and_history(client, db, factory, monkeypatch, tmp_path):
    from app.core.config import get_settings
    from app.core.security import get_actor
    from app.main import app

    monkeypatch.setenv('EXPORT_STORAGE_DIR', str(tmp_path))
    get_settings.cache_clear()
    try:
        endpoint = '/rrhh/attendance/exports'
        request = {'date_from': '2026-01-05', 'date_to': '2026-01-05'}
        response = client.post(endpoint, json=request)
        assert response.status_code == 202, response.text
        queued = response.json()
        assert queued['status'] == 'pending'
        assert client.get(endpoint).json()['items'][0]['id'] == queued['id']

        row = db.get(BulkExportJob, UUID(queued['id']))
        row.status = 'processing'
        row.processed_count = 1
        db.commit()
        recover_interrupted_jobs(factory)
        db.expire_all()
        assert row.status == 'pending'
        assert row.processed_count == 0

        from app.exports import worker
        original = worker.process_job

        def observed_process(session, job, frozen_client):
            with factory() as observer:
                assert observer.get(BulkExportJob, job.id).status == 'processing'
            original(session, job, frozen_client)

        monkeypatch.setattr(worker, 'process_job', observed_process)
        assert run_once(factory)
        db.expire_all()
        history = client.get(endpoint).json()['items']
        assert history[0]['status'] == 'completed', history
        assert history[0]['processed_count'] == 1
        assert history[0]['generated_count'] == 1

        downloaded = client.get(f"{endpoint}/{queued['id']}/download")
        assert downloaded.status_code == 200, downloaded.text
        with ZipFile(BytesIO(downloaded.content)) as archive:
            assert archive.testzip() is None
            assert archive.namelist() == ['sin_contrato/SYNTHETIC_EMPLOYEE.pdf']
            exported = PdfReader(BytesIO(archive.read(archive.namelist()[0])))
        day = date(2026, 1, 5)
        individual = ReportService(db, FakeCorrespondencia()).report_range(EMPLOYEE, day, day)
        expected = PdfReader(BytesIO(build_attendance_pdf(individual, _NO_SHIFT, [])))
        assert [page.extract_text() for page in exported.pages] == [
            page.extract_text() for page in expected.pages
        ]

        response = client.post(endpoint, json={**request, 'output_format': 'pdf',
                                               'employees': [
                                                   {'employee_id': str(EMPLOYEE)},
                                                   {'employee_id': str(uuid4())},
                                               ]})
        assert response.status_code == 202, response.text
        consolidated_id = response.json()['id']
        assert run_once(factory)
        consolidated = client.get(f'{endpoint}/{consolidated_id}/download')
        assert consolidated.status_code == 200, consolidated.text
        assert consolidated.headers['content-type'] == 'application/pdf'
        assert 'Asistencia_2026-01-05_2026-01-05.pdf' in consolidated.headers['content-disposition']
        assert len(PdfReader(BytesIO(consolidated.content)).pages) == 2 * len(expected.pages)

        original_actor = app.dependency_overrides[get_actor]
        other_actor = original_actor().model_copy(update={'id': uuid4()})
        app.dependency_overrides[get_actor] = lambda: other_actor
        try:
            assert client.get(endpoint).json()['items'] == []
            assert client.get(f"{endpoint}/{queued['id']}").status_code == 403
            assert client.get(f"{endpoint}/{queued['id']}/download").status_code == 403
        finally:
            app.dependency_overrides[get_actor] = original_actor

        failed = client.post(endpoint, json=request).json()
        def filesystem_error(*args):
            raise OSError('simulated workspace failure')

        monkeypatch.setattr(worker, 'process_job', filesystem_error)
        assert run_once(factory)
        assert client.get(f"{endpoint}/{failed['id']}").json()['status'] == 'failed'
        assert client.get(f"{endpoint}/{failed['id']}/download").status_code == 409
    finally:
        get_settings.cache_clear()
