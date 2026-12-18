"""Deduplicación lógica de marcaciones (P0)."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.biometric.models import Record
from app.biometric.storage import ensure_device, insert_raw, persist_records, validate_rows
from app.attendance.repository import AttendanceRepository
from app.attendance.evaluation_models import EvaluationPeriod
from tests.conftest import ACTOR
from tests.test_sync import Service, execute, record


def test_same_second_different_punch_import_dedupes(client, db):
    first = record()
    payload = {
        'device_id': 'test-clock',
        'source_file_name': 'fixture.txt',
        'records': [first, {**first, 'punch': 254}, first],
    }
    summary = client.post('/rrhh/biometric/import', json=payload).json()
    assert (summary['received_records'], summary['new_records'], summary['duplicate_records']) == (3, 1, 2)
    assert db.scalar(select(func.count()).select_from(Record)) == 1


def test_reimport_same_dat_is_idempotent(client, db):
    payload = {
        'device_id': 'test-clock',
        'source_file_name': 'fixture.txt',
        'records': [record(), record('2026-07-15T08:10:02')],
    }
    first = client.post('/rrhh/biometric/import', json=payload).json()
    second = client.post('/rrhh/biometric/import', json=payload).json()
    assert first['new_records'] == 2 and second['new_records'] == 0 and second['duplicate_records'] == 2
    assert db.scalar(select(func.count()).select_from(Record)) == 2


def test_api_after_file_same_second_is_duplicate(client, db, factory):
    client.post('/rrhh/biometric/import', json={'device_id': 'test-clock', 'records': [record()]})
    job = execute(db, factory, Service([record(), record('2026-07-15T12:00:00')]), force=True)
    assert (job.records_inserted, job.records_duplicated) == (1, 1)
    assert db.scalar(select(func.count()).select_from(Record)) == 2


def test_concurrent_logical_duplicate_resolves_to_one(db, factory):
    ensure_device(db, 'test-clock')
    db.commit()
    gate = Barrier(2, timeout=5)
    first = record()
    second = {**first, 'punch': 254}

    def insert(rows):
        with factory.begin() as session:
            gate.wait()
            valid, _ = validate_rows(rows, 'test-clock')
            return insert_raw(session, 'test-clock', valid, 'SOURCE_API')

    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(insert, rows) for rows in ([first, second], [second, first])]
        assert sorted(future.result(timeout=10) for future in attempts) == [0, 1]
    assert db.scalar(select(func.count()).select_from(Record)) == 1


def test_repository_dedupes_same_second_for_reports(db, factory):
    ensure_device(db, 'test-clock')
    valid, _ = validate_rows([record(), {**record(), 'status': 25}], 'test-clock')
    insert_raw(db, 'test-clock', valid, 'SOURCE_API')
    db.commit()
    repo = AttendanceRepository(db)
    period = EvaluationPeriod(start_date=date(2026, 7, 15), end_exclusive=date(2026, 7, 16))
    marks = repo.records(ACTOR.id, period, document_number='007')
    assert len(marks) == 1


def test_different_employees_same_timestamp_both_kept(db):
    ensure_device(db, 'test-clock')
    rows_a, _ = validate_rows([record()], 'test-clock')
    rows_b, _ = validate_rows([{**record(), 'user_id': '008'}], 'test-clock')
    assert insert_raw(db, 'test-clock', rows_a, 'SOURCE_API') == 1
    assert insert_raw(db, 'test-clock', rows_b, 'SOURCE_API') == 1
    assert db.scalar(select(func.count()).select_from(Record)) == 2


def test_one_second_apart_both_kept(client, db):
    payload = {'device_id': 'test-clock', 'records': [record(), record('2026-07-15T08:10:01')]}
    summary = client.post('/rrhh/biometric/import', json=payload).json()
    assert summary['new_records'] == 2
    assert db.scalar(select(func.count()).select_from(Record)) == 2


def test_invalid_date_row_not_persisted(client):
    bad = {**record(), 'timestamp': 'not-a-date'}
    summary = client.post(
        '/rrhh/biometric/import',
        json={'device_id': 'test-clock', 'records': [bad, record()]},
    ).json()
    assert summary['error_records'] == 1 and summary['new_records'] == 1


def test_promote_unlinked_when_linked_sync_arrives(db, factory):
    from app.biometric.models import EmployeeLink

    ensure_device(db, 'test-clock')
    db.add(
        EmployeeLink(
            device_id='test-clock',
            biometric_user_id='007',
            funcionario_id_external=ACTOR,
            is_active=True,
        )
    )
    db.commit()
    rows, _ = validate_rows([record()], 'test-clock')
    assert insert_raw(db, 'test-clock', rows, 'SOURCE_API') == 1
    db.commit()
    second, _ = validate_rows([{**record(), 'status': 25, 'punch': 254}], 'test-clock')
    assert insert_raw(db, 'test-clock', second, 'SOURCE_FILE') == 0
    assert db.scalar(select(func.count()).select_from(Record)) == 1
    row = db.scalar(select(Record))
    assert row.funcionario_id_external == ACTOR and row.status_raw == 15


def test_ingest_frozen_blocks_import_and_sync(client, db, monkeypatch):
    monkeypatch.setenv('BIOMETRIC_INGEST_FROZEN', 'true')
    from app.core.config import get_settings

    get_settings.cache_clear()
    response = client.post(
        '/rrhh/biometric/import',
        json={'device_id': 'test-clock', 'records': [record()]},
    )
    assert response.status_code == 503
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        from app.biometric.worker import enqueue

        enqueue(db, 'test-clock', date(2026, 7, 15), date(2026, 7, 15), ACTOR)
    assert error.value.status_code == 503
    get_settings.cache_clear()
    monkeypatch.delenv('BIOMETRIC_INGEST_FROZEN', raising=False)


def test_alembic_head_upgrades_without_0014(db):
    from alembic import command
    from alembic.config import Config

    ensure_device(db, 'test-clock')
    insert_raw(db, 'test-clock', validate_rows([record()], 'test-clock')[0], 'SOURCE_API')
    db.commit()
    cfg = Config('alembic.ini')
    cfg.set_main_option('sqlalchemy.url', str(db.get_bind().url.render_as_string(hide_password=False)))
    command.upgrade(cfg, 'head')


def test_report_evaluation_uses_single_active_mark_per_second(db):
    from app.attendance.record_activations import set_record_activation_state
    from app.attendance.service import AttendanceService
    from tests.conftest import FakeCorrespondencia

    ensure_device(db, 'test-clock')
    insert_raw(db, 'test-clock', validate_rows([record()], 'test-clock')[0], 'SOURCE_FILE')
    insert_raw(db, 'test-clock', validate_rows([{**record(), 'punch': 254}], 'test-clock')[0], 'SOURCE_API')
    db.commit()
    rows = db.scalars(select(Record)).all()
    assert len(rows) == 2
    set_record_activation_state(db, rows[0].record_id, is_active=False, reason='dup', actor_id=ACTOR)
    db.commit()
    repo = AttendanceRepository(db)
    period = EvaluationPeriod(start_date=date(2026, 7, 15), end_exclusive=date(2026, 7, 16))
    loaded = repo.records(ACTOR, period, document_number='007')
    service = AttendanceService(db, FakeCorrespondencia())
    active, excluded = service._apply_activation_states(loaded)
    assert len(excluded) == 1
    assert len(active) == 1
    assert len(loaded) == 2


def test_deduplicate_script_report_only(db):
    ensure_device(db, 'test-clock')
    rows, _ = validate_rows([record(), {**record(), 'punch': 254}], 'test-clock')
    insert_raw(db, 'test-clock', rows, 'SOURCE_API')
    db.commit()
    from app.scripts.deduplicate_attendance_marks import plan

    planned, skipped = plan(db)
    assert len(planned) == 1 and db.scalar(select(func.count()).select_from(Record)) == 2
    assert planned[0]['note']


@pytest.mark.performance
def test_large_import_performance(db):
    from datetime import timedelta

    ensure_device(db, 'test-clock')
    base = datetime(2026, 1, 1, 0, 0, 0)
    generated = []
    for index in range(100_000):
        stamp = base + timedelta(seconds=index)
        generated.append(
            {
                'user_id': f'{(index % 50) + 1:03d}',
                'timestamp': stamp.isoformat(timespec='seconds'),
                'status': 15,
                'punch': 255,
                'uid': index,
            }
        )
    valid, errors = validate_rows(generated, 'test-clock')
    assert errors == 0
    inserted = insert_raw(db, 'test-clock', valid, 'SOURCE_FILE', source_file_name='bulk.txt')
    dup = insert_raw(db, 'test-clock', valid, 'SOURCE_FILE', source_file_name='bulk.txt')
    assert inserted > 0 and dup == 0