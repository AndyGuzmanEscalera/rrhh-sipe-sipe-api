"""El informe evalúa con el turno vigente hoy, no con asignaciones históricas por fecha."""
from datetime import date

from tests.conftest import EMPLOYEE
from tests.test_shift_management import SHIFTS, ASSIGNMENT


ROUTE = f'/rrhh/attendance/employees/{EMPLOYEE}/report'


def test_range_before_assignment_uses_current_shift(client, monkeypatch):
    monkeypatch.setattr('app.shifts.management.local_today', lambda: date(2026, 7, 15))
    monkeypatch.setattr('app.shifts.repository.local_today', lambda: date(2026, 7, 15))
    shift = client.post(SHIFTS, json={'name': 'Actual', 'blocks': [
        {'entry_time': '08:00', 'exit_time': '16:00', 'entry_tolerance': 10},
    ]}).json()
    assert client.put(
        ASSIGNMENT,
        json={'shift_id': shift['id'], 'effective_from': '2026-07-01'},
    ).status_code == 200
    response = client.get(
        ROUTE,
        params={'date_from': '2026-06-10', 'date_to': '2026-06-12'},
    )
    assert response.status_code == 200, response.text
    report = response.json()
    assert 'employee_shift_source' not in report['pending_configuration']
    assert report['configured_shift_names'] == ['Actual']
    for day in report['days']:
        assert day['schedule'] is not None
        assert day['schedule']['name'] == 'Actual'