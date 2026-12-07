"""API HTTP: guardar papeleta sin número de hoja."""
from datetime import date

from tests.conftest import EMPLOYEE


def test_put_exit_authorizations_without_sheet_number(client):
    day = date(2026, 11, 30)
    body = {
        'authorized_from': f'{day.isoformat()}T07:24:00',
        'authorized_to': f'{day.isoformat()}T15:12:00',
        'reason_code': 'other',
        'modality': 'hours',
        'detail': 'Mantenimiento de camaras CS. Vinto Chico',
    }
    response = client.put(
        f'/rrhh/attendance/employees/{EMPLOYEE}/exit-authorizations',
        json=body,
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data['sheet_number'] is None
    assert data['reason_code'] == 'other'
    assert data['observation'].startswith('Papeleta —')