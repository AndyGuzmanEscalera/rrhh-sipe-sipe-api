from datetime import date

from sqlalchemy import select

from app.attendance.models import SpecialSchedule
from app.biometric.models import Record
from app.biometric.storage import ensure_device, persist_records
from tests.conftest import ACTOR, EMPLOYEE

SHIFTS = '/rrhh/work-shifts'
ASSIGNMENTS = '/rrhh/employee-shift-assignments'
ASSIGNMENT = f'{ASSIGNMENTS}/{EMPLOYEE}'
REPORT = f'/rrhh/attendance/employees/{EMPLOYEE}/report'
SPECIALS = '/rrhh/attendance/special-schedules'
TODAY = date(2026, 7, 6)
NEXT = date(2026, 7, 7)
BLOCK = {'entry_time': '08:00', 'exit_time': '18:00', 'entry_tolerance': 5}
WEEKDAYS = [1, 2, 3, 4, 5]


def test_catalog_assignments_revision_dates_and_audit(client, monkeypatch):
    monkeypatch.setattr('app.shifts.management.local_today', lambda: TODAY)
    single = client.post(SHIFTS, json={'name': 'Continuo', 'blocks': [BLOCK], 'working_weekdays': WEEKDAYS})
    assert single.status_code == 201, single.text
    single_id = single.json()['id']
    split_payload = {'name': 'Administrativo', 'description': 'Atención al público', 'working_weekdays': WEEKDAYS,
                     'blocks': [
        {**BLOCK, 'exit_time': '12:00'},
        {'entry_time': '14:00', 'exit_time': '18:00', 'entry_tolerance': 3},
    ]}
    split = client.post(SHIFTS, json=split_payload)
    assert split.status_code == 201, split.text
    split_id = split.json()['id']
    assert split.json()['shift_type'] == 'split'
    assert len(client.get(SHIFTS, params={'q': 'PÚBLICO'}).json()) == 1
    for invalid in ({**BLOCK, 'entry_tolerance': -1}, {**BLOCK, 'entry_tolerance': 1.5},
                    {**BLOCK, 'exit_tolerance': 5}, {**BLOCK, 'exit_time': '07:00'}):
        assert client.post(SHIFTS, json={'name': 'Inválido', 'blocks': [invalid],
                                        'working_weekdays': WEEKDAYS}).status_code == 422
    assert client.post(SHIFTS, json={**split_payload, 'blocks': [BLOCK, *split_payload['blocks'][1:]]}).status_code == 422

    assert client.put(ASSIGNMENT, json={'shift_id': single_id}).status_code == 200
    assert client.get(SHIFTS, params={'q': 'continuo'}).json()[0]['assigned_count'] == 1
    renamed = client.put(f'{SHIFTS}/{single_id}', json={'name': 'Continuo revisado', 'working_weekdays': WEEKDAYS,
                         'blocks': [{**BLOCK, 'entry_time': '09:00'}]})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()['schedule_effective_from'] == NEXT.isoformat()

    transition = client.get(REPORT, params={'date_from': TODAY, 'date_to': NEXT}).json()
    assert transition['configured_shift_names'] == ['Continuo', 'Continuo revisado']
    assert [d['schedule']['events'][0]['expected_at'][11:16] for d in transition['days']] == ['08:00', '09:00']
    replace = client.put(ASSIGNMENT, json={'shift_id': split_id}).json()
    assert replace['assignment']['shift_id'] == split_id
    assert client.put(ASSIGNMENT, json={'shift_id': split_id}).status_code == 200
    mid_history = client.get(ASSIGNMENT).json()
    assert len(mid_history) == 1
    assert mid_history[0]['shift_id'] == split_id
    assert mid_history[0]['valid_from'] == TODAY.isoformat()
    clear_day = date(2026, 7, 8)
    monkeypatch.setattr('app.shifts.management.local_today', lambda: clear_day)
    assert client.put(ASSIGNMENT, json={'shift_id': None, 'effective_from': clear_day.isoformat()}).status_code == 200
    assert client.put(ASSIGNMENT, json={'shift_id': split_id, 'effective_from': clear_day.isoformat()}).status_code == 200
    history = client.get(ASSIGNMENT).json()
    assert history[-1]['shift_id'] == split_id
    assert history[-1]['valid_from'] == clear_day.isoformat()
    assert len(client.get(f'{ASSIGNMENT}/history').json()) == 2
    assert [row['shift_id'] for row in client.get(ASSIGNMENTS, params={
        'date_from': TODAY, 'date_to': TODAY}).json()] == [split_id]
    assert client.post(f'{SHIFTS}/{single_id}/state', json={'is_active': False}).json()['is_active'] is False
    assert client.put(ASSIGNMENT, json={'shift_id': single_id}).status_code == 422
    assert client.post(f'{SHIFTS}/{single_id}/state', json={'is_active': True}).json()['is_active'] is True
    assert {row['action'] for row in client.get(f'{SHIFTS}/{single_id}/history').json()} == {
        'created', 'updated', 'deactivated', 'activated'}
    actual = client.get(REPORT, params={'date_from': TODAY, 'date_to': NEXT}).json()
    assert actual['configured_shift_names'] == ['Continuo', 'Administrativo']
    assert [len(d['schedule']['events']) for d in actual['days']] == [2, 4]


def test_report_uses_calendar_and_keeps_unassigned_raw_and_exclusions(client, db, monkeypatch):
    monkeypatch.setattr('app.shifts.management.local_today', lambda: TODAY)
    ensure_device(db, 'test-clock')
    db.flush()
    persist_records(db, 'test-clock', [
        dict(user_id='007', timestamp=f'{TODAY}T{stamp}', status=89, punch=255, uid=i)
        for i, stamp in enumerate(('07:51:00', '08:12:00', '17:58:00'))
    ])
    db.commit()
    raw = db.execute(select(Record.record_id, Record.timestamp, Record.raw_payload)).all()
    def load():
        response = client.get(REPORT, params={'date_from': TODAY, 'date_to': TODAY, 'morning_start': '10:00'})
        assert response.status_code == 200, response.text
        return response.json()['days'][0]

    unassigned = load()
    assert unassigned['schedule'] is None and unassigned['late_minutes'] is None
    assert len(unassigned['original_records']) == 3
    assert unassigned['reason'] == 'missing_shift_assignment'

    shift = client.post(SHIFTS, json={'name': 'Continuo', 'blocks': [BLOCK], 'working_weekdays': WEEKDAYS}).json()
    assert client.put(ASSIGNMENT, json={'shift_id': shift['id']}).status_code == 200
    normal = load()
    assert normal['schedule']['name'] == 'Continuo'
    assert normal['morning_entry'][11:16] == '07:51'
    assert normal['late_minutes'] == 0
    assert normal['early_exit_minutes'] == 2

    special = SpecialSchedule(date=TODAY, reason='Institucional', shift_type='single',
                              entry_time=date_time('08:05'), exit_time=date_time('18:03'),
                              entry_tolerance=2, exit_tolerance=12, created_by_user_id_external=ACTOR)
    db.add(special)
    db.commit()
    override = load()
    assert override['special_schedule']['reason'] == 'Institucional'
    assert override['schedule']['events'][0]['expected_at'][11:16] == '08:05'
    assert override['parameters_snapshot']['morning_entry_tolerance'] == 120
    assert override['parameters_snapshot']['afternoon_exit_tolerance'] == 0
    assert override['early_exit_minutes'] == 5
    assert db.get(SpecialSchedule, special.id).exit_tolerance == 12
    first = override['original_records'][0]['record_id']
    assert client.put(f'/rrhh/attendance/record-activations/{first}', json={'is_active': False}).status_code == 200
    excluded = load()
    assert excluded['excluded_record_ids'] == [first]
    assert excluded['late_minutes'] == 5
    assert len(excluded['original_records']) == 3
    assert db.execute(select(Record.record_id, Record.timestamp, Record.raw_payload)).all() == raw


def date_time(value):
    from datetime import time
    return time.fromisoformat(value)

