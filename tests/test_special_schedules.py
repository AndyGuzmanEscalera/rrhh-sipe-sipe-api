"""Calendario institucional: jornadas especiales por fecha."""
from datetime import date

import pytest

from tests.conftest import EMPLOYEE
from tests.test_history import seed


ROUTE = '/rrhh/attendance/special-schedules'
REPORT = f'/rrhh/attendance/employees/{EMPLOYEE}/report'


def create(client, **overrides):
    payload = {'date': '2026-07-01', 'reason': 'Jornada institucional de prueba',
               'shift_type': 'single', 'entry_time': '09:00', 'exit_time': '17:00'}
    payload.update(overrides)
    return client.post(ROUTE, json=payload)


def test_crea_jornada_institucional_y_queda_registrada(client, db):
    seed(db)
    response = create(client)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body['date'] == '2026-07-01'
    assert body['shift_type'] == 'single'
    assert body['is_active'] is True
    listing = client.get(ROUTE, params={'date_from': '2026-07-01', 'date_to': '2026-07-01'})
    assert listing.status_code == 200
    assert len(listing.json()) == 1


def test_la_jornada_institucional_tiene_prioridad_sobre_la_jornada_temporal(client, db):
    seed(db)
    create(client)
    report = client.get(REPORT, params={'date_from': '2026-07-01', 'date_to': '2026-07-01'}).json()
    day = report['days'][0]
    assert day['schedule']['name'] == 'Jornada institucional (1 turno)'
    assert day['schedule']['shift_id'].startswith('special-')
    expected = [event['expected']['expected_at'] for event in day['events']]
    assert expected == ['2026-07-01T09:00:00', '2026-07-01T17:00:00']
    # El motivo y el horario institucional se muestran en el detalle del día.
    assert day['special_schedule']['reason'] == 'Jornada institucional de prueba'
    assert day['special_schedule']['entry_time'] == '09:00:00'
    assert day['special_schedule']['exit_time'] == '17:00:00'


def test_solo_hay_una_jornada_institucional_activa_por_fecha(client, db):
    seed(db)
    assert create(client).status_code == 201
    second = create(client, reason='Otra jornada para la misma fecha')
    assert second.status_code == 409
    assert second.json()['detail']['code'] == 'special_schedule_already_active'


def test_desactivar_devuelve_el_control_a_la_jornada_temporal(client, db):
    seed(db)
    created = create(client).json()
    identifier = created['id']
    state = client.post(f'{ROUTE}/{identifier}/state', json={'is_active': False})
    assert state.status_code == 200
    assert state.json()['is_active'] is False
    report = client.get(REPORT, params={'date_from': '2026-07-01', 'date_to': '2026-07-01'}).json()
    day = report['days'][0]
    assert day['schedule']['name'] == 'Jornada temporal de consulta'
    assert day['special_schedule'] is None


def test_historial_de_cambios_con_usuario_responsable(client, db):
    seed(db)
    created = create(client).json()
    identifier = created['id']
    updated = client.put(f'{ROUTE}/{identifier}', json={
        'date': '2026-07-01', 'reason': 'Motivo corregido', 'shift_type': 'split',
        'entry_time': '08:30', 'exit_time': '12:30',
        'second_entry_time': '13:30', 'second_exit_time': '17:30'})
    assert updated.status_code == 200, updated.text
    client.post(f'{ROUTE}/{identifier}/state', json={'is_active': False})
    history = client.get(f'{ROUTE}/{identifier}/history')
    assert history.status_code == 200
    actions = [item['action'] for item in history.json()]
    assert actions == ['deactivated', 'updated', 'created']
    assert all(item['actor_user_id_external'] for item in history.json())
    change = next(item for item in history.json() if item['action'] == 'updated')
    assert change['detail']['reason'] == {'before': 'Jornada institucional de prueba', 'after': 'Motivo corregido'}


def test_jornada_institucional_de_dos_turnos(client, db):
    seed(db)
    response = create(client, shift_type='split', entry_time='08:30', exit_time='12:30',
                       second_entry_time='13:30', second_exit_time='17:30')
    assert response.status_code == 201, response.text
    report = client.get(REPORT, params={'date_from': '2026-07-01', 'date_to': '2026-07-01'}).json()
    day = report['days'][0]
    assert day['schedule']['name'] == 'Jornada institucional (2 turnos)'
    assert len(day['events']) == 4
    assert day['special_schedule']['shift_type'] == 'split'
    assert day['special_schedule']['second_entry_time'] == '13:30:00'


def test_el_motivo_institucional_no_es_una_penalizacion(client, db):
    seed(db)
    create(client, entry_time='09:00', exit_time='17:00')
    report = client.get(REPORT, params={'date_from': '2026-07-01', 'date_to': '2026-07-01'}).json()
    day = report['days'][0]
    descriptions = [incident['description'] for incident in day['incidents']]
    assert not any('Jornada institucional de prueba' in text for text in descriptions)
    # El retraso se mide contra el horario institucional (09:00), no contra el
    # horario temporal de consulta (08:00): la marca de 08:10 no es atraso.
    assert (day['late_seconds'] or 0) == 0


@pytest.mark.parametrize('payload', [
    {'exit_time': '07:00'},
    {'shift_type': 'split'},
    {'shift_type': 'split', 'second_entry_time': '13:30'},
    {'second_entry_time': '13:30', 'second_exit_time': '17:30'},
])
def test_horarios_invalidos_son_rechazados(client, db, payload):
    seed(db)
    response = create(client, **payload)
    assert response.status_code == 422, response.text
    assert response.json()['detail']['code'] in {'invalid_special_schedule', 'special_schedule_reason_required'}


def test_el_motivo_es_obligatorio(client, db):
    seed(db)
    response = create(client, reason='   ')
    assert response.status_code == 422
    assert response.json()['detail']['code'] == 'special_schedule_reason_required'


def test_la_jornada_institucional_no_altera_el_registro_raw(client, db):
    from sqlalchemy import select
    from app.biometric.models import Record
    seed(db)
    before = [(row.record_id, row.timestamp, row.uid_raw) for row in
              db.scalars(select(Record).order_by(Record.record_id))]
    create(client)
    client.get(REPORT, params={'date_from': '2026-07-01', 'date_to': '2026-07-01'})
    after = [(row.record_id, row.timestamp, row.uid_raw) for row in
             db.scalars(select(Record).order_by(Record.record_id))]
    assert after == before
