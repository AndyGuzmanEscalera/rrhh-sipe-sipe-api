"""Activacion y desactivacion de marcaciones individuales."""
from datetime import date

import pytest
from sqlalchemy import select

from app.biometric.models import Record
from app.biometric.storage import persist_records
from app.attendance.models import RecordActivation, RecordActivationAudit, WorkdayActivationAudit
from tests.conftest import EMPLOYEE
from tests.test_history import seed


REPORT = f'/rrhh/attendance/employees/{EMPLOYEE}/report'
ACTIVATIONS = '/rrhh/attendance/record-activations'


def day_report(client, day='2026-07-01'):
    response = client.get(REPORT, params={'date_from': day, 'date_to': day})
    assert response.status_code == 200, response.text
    return response.json()['days'][0]


def first_mark_id(client):
    day = day_report(client)
    return day['original_records'][0]['record_id'], day


def test_workday_activation_preserves_raw_and_prior_exclusions(client, db):
    from app.core.security import get_actor
    from app.main import app

    seed(db)
    record_id, original = first_mark_id(client)
    endpoint = f'/rrhh/attendance/employees/{EMPLOYEE}/days/2026-07-01/activation'
    assert client.put(f'{ACTIVATIONS}/{record_id}', json={'is_active': False}).status_code == 200
    assert client.put(endpoint, json={'is_active': False}).status_code == 422
    request = {'is_active': False, 'reason': 'Incidente de captura'}
    original_actor = app.dependency_overrides[get_actor]
    app.dependency_overrides[get_actor] = lambda: original_actor().model_copy(
        update={'permissions': ['rrhh.read']})
    try:
        assert client.put(endpoint, json=request).status_code == 403
    finally:
        app.dependency_overrides[get_actor] = original_actor
    for _ in range(2):
        assert client.put(endpoint, json=request).status_code == 200
    disabled = day_report(client)
    assert not disabled['workday_marks_active']
    assert disabled['original_records'] == original['original_records']
    assert set(disabled['excluded_record_ids']) == {
        row['record_id'] for row in original['original_records']}
    assert all(event['record_id'] is None for event in disabled['events'])
    assert client.put(endpoint, json={'is_active': True}).status_code == 200
    restored = day_report(client)
    assert restored['workday_marks_active']
    assert restored['excluded_record_ids'] == [record_id]
    assert restored['original_records'] == original['original_records']
    audit = list(db.scalars(select(WorkdayActivationAudit).order_by(WorkdayActivationAudit.id)))
    assert [row.is_active for row in audit] == [False, True]
    assert audit[0].reason == request['reason']
    assert audit[0].actor_user_id == original_actor().id


def test_desactivar_una_marca_no_altera_el_raw_pero_sale_del_calculo(client, db):
    seed(db)
    before = [(row.record_id, row.timestamp, row.uid_raw, row.status_raw, row.punch_raw)
              for row in db.scalars(select(Record).order_by(Record.record_id))]
    day = day_report(client)
    target = day['original_records'][0]['record_id']
    # Antes de desactivar, esa marca es la entrada evaluada del dia.
    assert day['events'][0]['record_id'] == target

    response = client.put(f'{ACTIVATIONS}/{target}', json={'is_active': False,
                                                            'reason': 'Marcacion duplicada'})
    assert response.status_code == 200, response.text
    assert response.json()['is_active'] is False

    updated = day_report(client)
    # El RAW sigue intacto y la marca permanece visible en el detalle del dia.
    assert len(updated['original_records']) == len(day['original_records'])
    assert updated['excluded_record_ids'] == [target]
    # Pero ya no participa del calculo: la entrada evaluada es otra marca.
    assert updated['events'][0]['record_id'] != target

    after = [(row.record_id, row.timestamp, row.uid_raw, row.status_raw, row.punch_raw)
             for row in db.scalars(select(Record).order_by(Record.record_id))]
    assert after == before


def test_la_decision_se_conserva_al_reimportar_la_misma_marca(client, db):
    seed(db)
    day = day_report(client)
    target = day['original_records'][0]['record_id']
    client.put(f'{ACTIVATIONS}/{target}', json={'is_active': False})
    # La misma marca vuelve a importarse (nueva sincronizacion).
    persist_records(db, 'test-clock', [
        dict(user_id='007', timestamp='2026-07-01T08:10:00', status=89, punch=255, uid=12)])
    db.commit()
    updated = day_report(client)
    assert updated['excluded_record_ids'] == [target]
    assert updated['events'][0]['record_id'] != target


def test_reactivar_devuelve_la_marca_al_calculo(client, db):
    seed(db)
    day = day_report(client)
    target = day['original_records'][0]['record_id']
    client.put(f'{ACTIVATIONS}/{target}', json={'is_active': False})
    assert day_report(client)['excluded_record_ids'] == [target]
    response = client.put(f'{ACTIVATIONS}/{target}', json={'is_active': True})
    assert response.status_code == 200
    restored = day_report(client)
    assert restored['excluded_record_ids'] == []
    assert restored['events'][0]['record_id'] == target


def test_todas_las_marcaciones_desactivadas_dejan_el_dia_sin_marcas_evaluadas(client, db):
    seed(db)
    day = day_report(client)
    for record in day['original_records']:
        client.put(f'{ACTIVATIONS}/{record["record_id"]}', json={'is_active': False})
    updated = day_report(client)
    assert len(updated['excluded_record_ids']) == len(day['original_records'])
    assert len(updated['original_records']) == len(day['original_records'])
    assert all(event['record_id'] is None for event in updated['events'])
    assert updated['late_minutes'] in (None, 0)


def test_el_estado_de_activacion_se_consulta(client, db):
    seed(db)
    day = day_report(client)
    target = day['original_records'][0]['record_id']
    client.put(f'{ACTIVATIONS}/{target}', json={'is_active': False, 'reason': 'Duplicada'})
    listing = client.get(ACTIVATIONS)
    assert listing.status_code == 200
    rows = {row['record_id']: row for row in listing.json()}
    assert rows[target]['is_active'] is False
    assert rows[target]['reason'] == 'Duplicada'
    filtered = client.get(ACTIVATIONS, params={'record_ids': target}).json()
    assert len(filtered) == 1


def test_una_marca_inexistente_es_rechazada(client, db):
    seed(db)
    response = client.put(f'{ACTIVATIONS}/no-existe', json={'is_active': False})
    assert response.status_code == 404
    assert response.json()['detail']['code'] == 'record_not_found'


def test_cada_decision_queda_auditada_con_usuario_responsable(client, db):
    seed(db)
    day = day_report(client)
    target = day['original_records'][0]['record_id']
    client.put(f'{ACTIVATIONS}/{target}', json={'is_active': False})
    client.put(f'{ACTIVATIONS}/{target}', json={'is_active': True})
    audits = db.scalars(select(RecordActivationAudit).where(
        RecordActivationAudit.record_id == target).order_by(RecordActivationAudit.created_at))
    actions = [(row.is_active, row.reason) for row in audits]
    assert actions == [(False, None), (True, None)]
    row = db.scalar(select(RecordActivation).where(RecordActivation.record_id == target))
    assert row.is_active is True
    assert row.decided_by_user_id_external is not None
