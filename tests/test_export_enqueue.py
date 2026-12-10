"""Validación de exportación masiva."""
from datetime import date

import pytest
from fastapi import HTTPException

from app.exports.service import BulkExportInput, ExportEmployeeInput, enqueue_export, preview_export
from tests.conftest import EMPLOYEE


class ListingClient:
    def get_employee(self, employee_id):
        from app.external.correspondencia.schemas import Employee
        return Employee(id=employee_id, first_name='Synthetic', last_name='Employee',
                        document_number='007', contract_type='eventual')

    def list_employees(self, **filters):
        employee = self.get_employee(EMPLOYEE)
        return [employee], 1, 1


def test_preview_requires_employees_or_directory(db):
    client = ListingClient()
    payload = BulkExportInput(date_from=date(2026, 1, 1), date_to=date(2026, 1, 31))
    preview = preview_export(db, client, payload)
    assert preview['total_employees'] == 1


def test_enqueue_rejects_invalid_range():
    client = ListingClient()
    payload = BulkExportInput(
        date_from=date(2026, 1, 1), date_to=date(2027, 2, 1),
        employees=[ExportEmployeeInput(employee_id=EMPLOYEE)],
    )
    with pytest.raises(HTTPException) as exc:
        enqueue_export(None, client, payload, EMPLOYEE)
    assert exc.value.detail['code'] == 'invalid_export_range'