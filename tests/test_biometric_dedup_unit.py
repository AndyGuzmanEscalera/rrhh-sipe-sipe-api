from datetime import datetime
from types import SimpleNamespace

from app.biometric.dedup import (
    dedupe_report_rows,
    normalize_mark_timestamp,
    report_logical_key,
)


def test_normalize_timestamp_strips_microseconds():
    assert normalize_mark_timestamp(datetime(2026, 7, 15, 8, 10, 0, 500000)) == datetime(2026, 7, 15, 8, 10, 0)


def test_report_logical_key_trims_user_id():
    key = report_logical_key(' 007 ', datetime(2026, 7, 15, 8, 10, 0))
    assert key == ('007', datetime(2026, 7, 15, 8, 10, 0))


def test_dedupe_report_rows_keeps_one_per_second():
    mark_a = SimpleNamespace(
        user_id='007',
        timestamp=datetime(2026, 7, 15, 8, 10, 0),
        record_id='aaa',
        source='SOURCE_FILE',
        funcionario_id=None,
    )
    mark_b = SimpleNamespace(
        user_id='007',
        timestamp=datetime(2026, 7, 15, 8, 10, 0),
        record_id='bbb',
        source='SOURCE_API',
        funcionario_id=None,
    )
    mark_c = SimpleNamespace(
        user_id='007',
        timestamp=datetime(2026, 7, 15, 8, 10, 1),
        record_id='ccc',
        source='SOURCE_API',
        funcionario_id=None,
    )
    result = dedupe_report_rows((mark_a, mark_b, mark_c))
    assert len(result) == 2
    assert result[0].record_id == 'bbb'
    assert result[1].record_id == 'ccc'


def test_dedupe_keeps_excluded_mark_and_canonical_active():
    excluded = SimpleNamespace(
        user_id='007',
        timestamp=datetime(2026, 7, 15, 8, 10, 0),
        record_id='excluded',
        source='SOURCE_FILE',
        funcionario_id=None,
    )
    active_dup = SimpleNamespace(
        user_id='007',
        timestamp=datetime(2026, 7, 15, 8, 10, 0),
        record_id='api',
        source='SOURCE_API',
        funcionario_id=None,
    )
    inactive = SimpleNamespace(is_active=False)
    result = dedupe_report_rows(
        (excluded, active_dup),
        activations={'excluded': inactive},
    )
    assert {row.record_id for row in result} == {'excluded', 'api'}


def test_dedupe_collapses_two_active_candidates_same_second():
    first = SimpleNamespace(
        user_id='007',
        timestamp=datetime(2026, 7, 15, 8, 10, 0),
        record_id='a',
        source='SOURCE_FILE',
        funcionario_id=None,
    )
    second = SimpleNamespace(
        user_id='007',
        timestamp=datetime(2026, 7, 15, 8, 10, 0),
        record_id='b',
        source='SOURCE_API',
        funcionario_id=None,
    )
    active = SimpleNamespace(is_active=True)
    result = dedupe_report_rows((first, second), activations={'a': active, 'b': active})
    assert len(result) == 1
    assert result[0].record_id == 'b'