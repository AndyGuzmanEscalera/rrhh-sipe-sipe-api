import os
import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import httpx
import pytest

def _has_test_database() -> bool:
    url = os.environ.get('RRHH_TEST_DATABASE_URL', '')
    return url.startswith('postgresql') and 'rrhh_api_test_' in url


pytestmark_db = pytest.mark.skipif(not _has_test_database(), reason='requires RRHH_TEST_DATABASE_URL')
from fastapi import HTTPException
from sqlalchemy import select

from app.biometric.models import Sync
from app.biometric.photo_sync import PHOTO_SYNC_MARKER, enqueue_photo_sync, execute_photo_sync
from app.biometric.api_client.errors import BiometricApiError
from app.biometric.storage import ensure_device
from app.core.security import correspondencia_client_for_bearer
from app.external.correspondencia.client import CorrespondenciaClient
from app.external.correspondencia.config import CorrespondenciaConfig
from app.external.correspondencia.schemas import Employee
from tests.conftest import ACTOR, EMPLOYEE


class StubBiometric:
    def __init__(self, photos=None, error=None):
        self.config = SimpleNamespace(device_id='test-clock')
        self.photos = photos or {}
        self.error = error

    @contextmanager
    def device_lock(self, engine):
        yield

    def photo(self, ci):
        if self.error:
            raise self.error
        if ci not in self.photos:
            raise BiometricApiError('biometric_api_not_found', 'missing')
        return self.photos[ci], 'image/jpeg'


def _corr_transport(state):
  def handler(request):
      auth = request.headers.get('authorization', '')
      if request.url.path.endswith('/auth/me') and auth != 'Bearer delegated-token':
          return httpx.Response(401, json={'detail': 'expired'})
      if request.url.path.endswith('/auth/me'):
          return httpx.Response(200, json={'id': str(ACTOR), 'username': 'g', 'is_active': True, 'roles': ['MANAGER'],
                                         'permissions': ['rrhh.manage', 'master_data.employees.manage']})
      if request.url.path.endswith('/admin/employees') and request.method == 'GET':
          return httpx.Response(200, json={'page': 1, 'total_pages': 1, 'items': [
              {'id': str(EMPLOYEE), 'first_name': 'A', 'last_name': 'B', 'document_number': '10697954',
               'is_active': True},
          ]})
      if request.url.path.endswith(f'/admin/employees/{EMPLOYEE}/photo') and request.method == 'GET':
          if state.get('has_photo'):
              return httpx.Response(200, content=b'jpeg', headers={'content-type': 'image/jpeg'})
          return httpx.Response(404, json={'detail': 'missing'})
      if request.url.path.endswith(f'/admin/employees/{EMPLOYEE}/photo') and request.method == 'PUT':
          state['uploads'] = state.get('uploads', 0) + 1
          return httpx.Response(204)
      return httpx.Response(404)

  return handler


@pytestmark_db
def test_enqueue_blocks_concurrent_photo_jobs(db):
    ensure_device(db, 'test-clock')
    enqueue_photo_sync(db, 'test-clock', ACTOR)
    with pytest.raises(HTTPException) as error:
        enqueue_photo_sync(db, 'test-clock', ACTOR)
    assert error.value.status_code == 409


@pytestmark_db
def test_execute_uses_delegated_bearer_and_skips_existing(db, factory):
    ensure_device(db, 'test-clock')
    job = enqueue_photo_sync(db, 'test-clock', ACTOR)
    state = {'has_photo': True, 'uploads': 0}
    transport = httpx.MockTransport(_corr_transport(state))
    client = CorrespondenciaClient(
        CorrespondenciaConfig('https://correspondencia.example.test/api', 'ignored'),
        transport,
    )

    def client_factory(_bearer):
        assert _bearer == 'delegated-token'
        return client

    import app.biometric.photo_sync as module

    original = correspondencia_client_for_bearer
    module.correspondencia_client_for_bearer = lambda bearer: client_factory(bearer)
    try:
        execute_photo_sync(
            job.id,
            'delegated-token',
            factory=factory,
            service_factory=lambda: StubBiometric({'10697954': b'new'}),
        )
    finally:
        module.correspondencia_client_for_bearer = original

    with factory() as session:
        row = session.get(Sync, job.id)
        assert row.status == 'completed'
        assert row.records_duplicated == 1
        assert state['uploads'] == 0


@pytestmark_db
def test_session_expiry_preserves_partial_counts(db, factory):
    ensure_device(db, 'test-clock')
    job = enqueue_photo_sync(db, 'test-clock', ACTOR)

    def handler(request):
        if request.url.path.endswith('/auth/me'):
            return httpx.Response(401, json={'detail': 'expired'})
        return httpx.Response(404)

    client = CorrespondenciaClient(
        CorrespondenciaConfig('https://correspondencia.example.test/api', 'x'),
        httpx.MockTransport(handler),
    )
    import app.biometric.photo_sync as module

    module.correspondencia_client_for_bearer = lambda _bearer: client
    try:
        execute_photo_sync(job.id, 'delegated-token', factory=factory,
                             service_factory=lambda: StubBiometric())
    finally:
        module.correspondencia_client_for_bearer = correspondencia_client_for_bearer

    with factory() as session:
        row = session.get(Sync, job.id)
        assert row.status == 'failed'
        assert row.error_code == 'photo_sync_session_expired'


def test_photo_sync_endpoint_delegates_background(monkeypatch):
    from unittest.mock import MagicMock

    from fastapi.testclient import TestClient
    from app.main import app
    from app.core.security import get_actor, make_client
    from app.db.session import get_db
    from app.external.correspondencia.schemas import Actor

    calls = []

    def fake_enqueue(db, device_id, actor_id, employee_id=None):
        return SimpleNamespace(
            id=uuid.uuid4(),
            device_id=device_id,
            origin='SOURCE_FILE',
            source_file_name=PHOTO_SYNC_MARKER,
            requested_from=None,
            requested_to=None,
            status='queued',
            planned_ranges=[{'photo_sync': {'saved': 0, 'no_biometric_photo': 0, 'skipped_existing': 0, 'errors': 0}}],
            records_received=0,
            records_inserted=0,
            records_duplicated=0,
            error_records=0,
            executed_by_user_id_external=actor_id,
            error_code=None,
            error_message=None,
            force=False,
            created_at=__import__('datetime').datetime.now(__import__('datetime').timezone.utc),
            started_at=None,
            finished_at=None,
        )

    def fake_execute(job_id, bearer):
        calls.append((job_id, bearer))

    class FakeCorr:
        pass

    monkeypatch.setattr('app.biometric.router.enqueue_photo_sync', fake_enqueue)
    monkeypatch.setattr('app.biometric.router.execute_photo_sync', fake_execute)
    def fake_db():
        yield MagicMock()

    app.dependency_overrides[get_db] = fake_db
    app.dependency_overrides[get_actor] = lambda: Actor(
        id=ACTOR, username='g', is_active=True, roles=['MANAGER'], permissions=['rrhh.manage'],
    )
    app.dependency_overrides[make_client] = lambda: FakeCorr()
    try:
        with TestClient(app) as http:
            response = http.post(
                '/rrhh/biometric/photos/sync',
                json={},
                headers={'Authorization': 'Bearer session-jwt'},
            )
        assert response.status_code == 202
        assert response.json()['source_file_name'] == PHOTO_SYNC_MARKER
        assert calls and calls[0][1] == 'session-jwt'
    finally:
        app.dependency_overrides.clear()


def test_fetch_biometric_photo_retries_transient_errors(monkeypatch):
    from contextlib import contextmanager

    from app.biometric import photo_sync
    from app.biometric.api_client.errors import BiometricApiError

    calls = []

    class StubService:
        @contextmanager
        def device_lock(self, _engine):
            yield

        def photo(self, _ci):
            calls.append(1)
            raise BiometricApiError('biometric_device_unreachable', 'temporal')

    monkeypatch.setattr(photo_sync, 'PHOTO_RETRY_DELAY_SECONDS', 0)
    with pytest.raises(BiometricApiError):
        photo_sync._fetch_biometric_photo(StubService(), None, '9411592')
    assert len(calls) == photo_sync.PHOTO_RETRY_ATTEMPTS


def test_worker_does_not_import_photo_consumer():
    import app.biometric.worker as worker

    assert 'run_photo_once' not in dir(worker)