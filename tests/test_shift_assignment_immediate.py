"""Asignación de turno efectiva el mismo día (America/La_Paz vía local_today inyectado)."""
from datetime import date

from tests.conftest import EMPLOYEE

SHIFTS = '/rrhh/work-shifts'
ASSIGNMENT = f'/rrhh/employee-shift-assignments/{EMPLOYEE}'
BLOCK = {'entry_time': '08:00', 'exit_time': '18:00', 'entry_tolerance': 5}
DAY = date(2026, 11, 3)


def test_reasignacion_mismo_dia_actualiza_turno_vigente(client, monkeypatch):
    monkeypatch.setattr('app.shifts.management.local_today', lambda: DAY)
    first_id = client.post(SHIFTS, json={'name': 'A', 'blocks': [BLOCK]}).json()['id']
    second_id = client.post(SHIFTS, json={'name': 'B', 'blocks': [BLOCK]}).json()['id']

    assert client.put(ASSIGNMENT, json={'shift_id': first_id}).json()['assignment']['shift_id'] == first_id
    replace = client.put(ASSIGNMENT, json={'shift_id': second_id}).json()
    assert replace['assignment']['shift_id'] == second_id

    rows = client.get(ASSIGNMENT).json()
    assert len(rows) == 1
    assert rows[0]['shift_id'] == second_id
    assert rows[0]['valid_from'] == DAY.isoformat()

    again = client.put(ASSIGNMENT, json={'shift_id': second_id}).json()
    assert again['assignment']['shift_id'] == second_id

    removed = client.put(ASSIGNMENT, json={'shift_id': None}).json()
    assert removed['assignment'] is None
    assert client.get(ASSIGNMENT).json() == []