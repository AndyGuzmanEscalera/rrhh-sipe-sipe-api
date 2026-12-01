"""Jornada de varios días: evaluación del informe por intervalo."""
from datetime import date, datetime

import pytest

from app.biometric.storage import persist_records
from app.attendance.special_schedules import create_schedule
from app.attendance.models import SpecialSchedule
from app.attendance.interval import parse_moment
from tests.conftest import EMPLOYEE
from tests.test_history import seed


REPORT = f'/rrhh/attendance/employees/{EMPLOYEE}/report'


def marks(db):
    persist_records(db, 'test-clock', [
        dict(user_id='007', timestamp='2026-07-20T08:05:00', status=89, punch=255, uid=1),
        dict(user_id='007', timestamp='2026-07-21T17:55:00', status=89, punch=255, uid=2),
        # Marca de otro día fuera del intervalo: no debe entrar.
        dict(user_id='007', timestamp='2026-07-25T09:00:00', status=89, punch=255, uid=3),
    ])
    db.commit()


def test_la_jornada_de_varios_dias_se_estima_como_una_sola_jornada(client, db):
    seed(db)
    marks(db)
    response = client.get(REPORT, params={
        'interval_start': '2026-07-20T08:00', 'interval_end': '2026-07-21T18:00',
        'morning_start_tolerance': 5, 'afternoon_end_tolerance': 5})
    assert response.status_code == 200, response.text
    report = response.json()
    # Un solo bloque de trabajo, no una jornada por dia.
    assert len(report['days']) == 1
    day = report['days'][0]
    assert day['schedule']['name'] == 'Jornada de varios días'
    assert [event['expected']['expected_at'] for event in day['events']] == [
        '2026-07-20T08:00:00', '2026-07-21T18:00:00']
    # Entrada 08:05 dentro de la tolerancia y salida 17:55 dentro de la
    # tolerancia: no hay atraso ni salida anticipada.
    assert day['late_minutes'] == 0
    assert day['early_exit_minutes'] == 0
    # Solo las marcas del intervalo.
    assert len(day['original_records']) == 2


def test_la_jornada_de_varios_dias_puede_cruzar_la_medianoche(client, db):
    seed(db)
    persist_records(db, 'test-clock', [
        dict(user_id='007', timestamp='2026-07-20T22:00:00', status=89, punch=255, uid=1),
        dict(user_id='007', timestamp='2026-07-21T06:00:00', status=89, punch=255, uid=2),
    ])
    db.commit()
    response = client.get(REPORT, params={
        'interval_start': '2026-07-20T22:00', 'interval_end': '2026-07-21T06:00'})
    assert response.status_code == 200, response.text
    day = response.json()['days'][0]
    assert len(response.json()['days']) == 1
    assert day['morning_entry'] == '2026-07-20T22:00:00'
    assert day['final_exit'] == '2026-07-21T06:00:00'
    assert day['late_minutes'] == 0
    assert day['early_exit_minutes'] == 0


def test_el_atraso_y_la_salida_anticipada_se_calculan_contra_el_intervalo(client, db):
    seed(db)
    persist_records(db, 'test-clock', [
        dict(user_id='007', timestamp='2026-07-20T08:20:00', status=89, punch=255, uid=1),
        dict(user_id='007', timestamp='2026-07-21T17:40:00', status=89, punch=255, uid=2),
    ])
    db.commit()
    response = client.get(REPORT, params={
        'interval_start': '2026-07-20T08:00', 'interval_end': '2026-07-21T18:00',
        'morning_start_tolerance': 5, 'afternoon_end_tolerance': 5})
    day = response.json()['days'][0]
    # 08:20 con 5 min de tolerancia: 15 min completos de atraso.
    assert day['late_minutes'] == 15
    # 17:40 con 5 min de tolerancia: 15 min completos de salida anticipada.
    assert day['early_exit_minutes'] == 15


def test_un_intervalo_invalido_es_rechazado(client, db):
    seed(db)
    response = client.get(REPORT, params={
        'interval_start': '2026-07-21T18:00', 'interval_end': '2026-07-20T08:00'})
    assert response.status_code == 422
    assert response.json()['detail']['code'] == 'invalid_report_interval'


def test_no_se_puede_mezclar_el_intervalo_con_el_rango_por_fechas(client, db):
    seed(db)
    response = client.get(REPORT, params={
        'interval_start': '2026-07-20T08:00', 'interval_end': '2026-07-21T18:00',
        'date_from': '2026-07-20', 'date_to': '2026-07-21'})
    assert response.status_code == 422
    assert response.json()['detail']['code'] == 'invalid_report_range'


def test_el_calendario_institucional_no_divide_la_jornada_en_silencio(client, db):
    from app.attendance.special_schedules import SpecialScheduleInput
    seed(db)
    marks(db)
    create_schedule(db, SpecialScheduleInput(date=date(2026, 7, 21), reason='Jornada institucional',
                                             shift_type='single',
                                             entry_time=datetime(2026, 7, 21, 9, 0).time(),
                                             exit_time=datetime(2026, 7, 21, 17, 0).time()),
                   actor_id=None)
    db.commit()
    response = client.get(REPORT, params={
        'interval_start': '2026-07-20T08:00', 'interval_end': '2026-07-21T18:00'})
    assert response.status_code == 200, response.text
    report = response.json()
    # La jornada sigue siendo una sola: el horario institucional no la parte.
    assert len(report['days']) == 1
    assert [event['expected']['expected_at'] for event in report['days'][0]['events']] == [
        '2026-07-20T08:00:00', '2026-07-21T18:00:00']
    # Pero el conflicto se informa.
    assert 'special_schedule_conflict' in report['pending_configuration']
    assert 'special_schedule_conflict' in report['days'][0]['pending_configuration']


def test_el_intervalo_respeta_la_desactivacion_de_marcaciones(client, db):
    seed(db)
    marks(db)
    day = client.get(REPORT, params={
        'interval_start': '2026-07-20T08:00', 'interval_end': '2026-07-21T18:00'}).json()['days'][0]
    target = day['original_records'][0]['record_id']
    client.put('/rrhh/attendance/record-activations/' + target, json={'is_active': False})
    updated = client.get(REPORT, params={
        'interval_start': '2026-07-20T08:00', 'interval_end': '2026-07-21T18:00'}).json()['days'][0]
    assert updated['excluded_record_ids'] == [target]
    assert len(updated['original_records']) == 2
