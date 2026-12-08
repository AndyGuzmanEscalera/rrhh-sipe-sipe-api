"""La sincronización de fotos continúa ante fallos individuales."""
import os
import uuid
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest

from app.biometric.api_client.errors import BiometricApiError
from app.biometric.models import Sync
from app.biometric.photo_sync import PHOTO_SYNC_MARKER, execute_photo_sync
from app.biometric.storage import ensure_device
from app.core.security import correspondencia_client_for_bearer
from app.external.correspondencia.client import CorrespondenciaClient
from app.external.correspondencia.config import CorrespondenciaConfig
from app.external.correspondencia.schemas import Employee
from tests.conftest import ACTOR, EMPLOYEE

def _has_test_database() -> bool:
    url = os.environ.get('RRHH_TEST_DATABASE_URL', '')
    return url.startswith('postgresql') and 'rrhh_api_test_' in url


pytestmark = pytest.mark.skipif(not _has_test_database(), reason='requires RRHH_TEST_DATABASE_URL')


class SequenceBiometric:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.config = SimpleNamespace(device_id='test-clock')
        self.calls = []

    @contextmanager
    def device_lock(self, engine):
        yield

    def photo(self, ci):
        self.calls.append(ci)
        action = self.outcomes.pop(0)
        if isinstance(action, Exception):
            raise action
        return action, 'image/jpeg'


def _employees(*documents):
    return [
        Employee(id=uuid.uuid4(), first_name='A', last_name=str(index), document_number=doc, is_active=True)
        for index, doc in enumerate(documents, start=1)
    ]


def test_sequence_continues_after_missing_and_transient_errors(db, factory):
    ensure_device(db, 'test-clock')
    job_row = __import__('app.biometric.photo_sync', fromlist=['enqueue_photo_sync']).enqueue_photo_sync(
        db, 'test-clock', ACTOR,
    )
    employees = _employees('ok1', 'missing', 'bad', 'ok4')

    def handler(request):
        if request.url.path.endswith('/auth/me'):
            return httpx.Response(200, json={'id': str(ACTOR), 'username': 'g', 'is_active': True,
                                           'roles': ['MANAGER'], 'permissions': ['rrhh.manage']})
        if request.url.path.endswith('/admin/employees') and request.method == 'GET':
            return httpx.Response(200, json={
                'page': 1, 'total_pages': 1,
                'items': [e.model_dump(mode='json') for e in employees],
            })
        if request.method == 'GET' and request.url.path.endswith('/photo'):
            return httpx.Response(404, json={'detail': 'missing'})
        if request.method == 'PUT' and request.url.path.endswith('/photo'):
            return httpx.Response(204)
        return httpx.Response(404)

    client = CorrespondenciaClient(
        CorrespondenciaConfig('https://correspondencia.example.test/api', 'token'),
        httpx.MockTransport(handler),
    )
    biometric = SequenceBiometric([
        b'\xff\xd8ok1',
        BiometricApiError('biometric_photo_not_found', 'sin foto'),
        BiometricApiError('biometric_device_unreachable', 'fallo temporal'),
        BiometricApiError('biometric_device_unreachable', 'fallo temporal'),
        BiometricApiError('biometric_device_unreachable', 'fallo temporal'),
        b'\xff\xd8ok4',
    ])

    import app.biometric.photo_sync as module

    original = correspondencia_client_for_bearer
    module.correspondencia_client_for_bearer = lambda _bearer: client
    module.PHOTO_RETRY_DELAY_SECONDS = 0
    try:
        execute_photo_sync(job_row.id, 'delegated', factory=factory, service_factory=lambda: biometric)
    finally:
        module.correspondencia_client_for_bearer = original

    with factory() as session:
        row = session.get(Sync, job_row.id)
        assert row.status == 'completed'
        stats = row.planned_ranges[0]['photo_sync']
        assert stats['saved'] == 2
        assert stats['no_biometric_photo'] == 1
        assert stats['errors'] == 1
        assert biometric.calls[0] == 'ok1'
        assert biometric.calls[-1] == 'ok4'
        assert 'missing' in biometric.calls
        assert 'bad' in biometric.calls