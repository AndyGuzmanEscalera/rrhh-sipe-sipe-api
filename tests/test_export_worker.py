"""Regresión export-worker: cliente Correspondencia y ciclo sin cola."""
import uuid
from unittest.mock import MagicMock

import pytest

from app.exports.correspondencia import correspondencia_client_for_export_job
from app.exports.worker import run_once
from app.external.correspondencia.client import CorrespondenciaClient
from tests.conftest import EMPLOYEE


def test_correspondencia_client_constructor_requires_config():
    with pytest.raises(TypeError):
        CorrespondenciaClient()


def test_frozen_plan_client_resolves_employee_without_correspondencia_call():
    plan = [{
        'employee_id': str(EMPLOYEE),
        'full_name': 'Synthetic Employee',
        'document_number': '6437130',
        'contract_type': 'planta',
    }]
    client = correspondencia_client_for_export_job(plan)
    employee = client.get_employee(EMPLOYEE)
    assert employee.document_number == '6437130'
    assert employee.contract_type == 'planta'


def test_run_once_idle_does_not_build_correspondencia_client(monkeypatch):
    monkeypatch.setattr(
        'app.exports.worker.correspondencia_client_for_export_job',
        MagicMock(side_effect=AssertionError('client must not be built when idle')),
    )
    factory = MagicMock()
    session = MagicMock()
    session.__enter__ = MagicMock(return_value=session)
    session.__exit__ = MagicMock(return_value=False)
    session.scalar = MagicMock(return_value=None)
    factory.return_value = session
    assert run_once(factory) is False