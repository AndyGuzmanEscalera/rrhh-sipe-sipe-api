"""Parseo y validación de fecha/hora en ingestión biométrica."""
import pytest

from app.biometric.ingest_validate import normalize_record_payload
from app.biometric.storage import validate_rows
from app.biometric.timestamp_parse import TimestampParseError, parse_device_timestamp

MALCO_INVALID_DATES = [
    '2026-02-29 12:00',
    '2026-00-01 12:00',
    '2026-13-01 12:00',
    '2026-09-00 12:00',
    '2026-09-01 12:60',
    '2026-09-01 12:00:60',
    '2026-9-1 12:00',
    '01/09/2026 12:00',
    '2026-09-01 12:00:00Z',
]
MALCO_VALID_DATES = ['2024-02-29 23:59:59', '2026-09-01 12:00']


@pytest.mark.parametrize('raw,canonical', [
    ('2026-07-15 08:10:00', '2026-07-15 08:10:00'),
    ('2026-07-15T08:10:00', '2026-07-15 08:10:00'),
    ('  2026-07-15   08:10  ', '2026-07-15 08:10:00'),
    ('2026/07/15 08:10:00', '2026-07-15 08:10:00'),
    ('2026-11-18T07:54:13', '2026-11-18 07:54:13'),
])
def test_parse_common_device_formats(raw, canonical):
    parsed = parse_device_timestamp(raw)
    assert parsed.canonical == canonical
    assert parsed.value.microsecond == 0
    assert parsed.value.tzinfo is None


@pytest.mark.parametrize('raw', MALCO_INVALID_DATES)
def test_mallco_invalid_patterns_rejected(raw):
    with pytest.raises(TimestampParseError):
        parse_device_timestamp(raw)


def test_mallco_nine_invalid_two_valid_batch():
    rows = []
    line = 1
    for stamp in ['2024-02-29 23:59:59', *MALCO_INVALID_DATES, '2026-09-01 12:00']:
        rows.append(
            {
                'user_id': '007',
                'timestamp': stamp,
                'status': 15,
                'punch': 255,
                'uid': 1,
                'line_number': line,
                'raw_line': f'007\t{stamp}\t15\t255\t1\t0',
            }
        )
        line += 1
    valid, rejections = validate_rows(rows, 'test-clock')
    assert len(rows) == 11
    assert len(valid) == 2
    assert len(rejections) == 9
    assert rejections[0].line_number == 2
    assert rejections[0].reason


def test_large_batch_counts_like_mallco_reference():
    rows = []
    for index in range(93_099):
        stamp = '2026-01-01 08:00:00' if index != 42 else '2026-99-99 25:99:99'
        rows.append({'user_id': '1', 'timestamp': stamp, 'status': 15, 'punch': 255, 'line_number': index + 1})
    valid, rejections = validate_rows(rows, 'dev')
    assert len(valid) == 93_098
    assert len(rejections) == 1


def test_normalize_updates_raw_payload_timestamp():
    raw = {
        'user_id': ' 007',
        'timestamp': '2026-11-18T07:54:13',
        'status': 15,
        'punch': 255,
        'raw_line': 'x',
        'line_number': 1,
    }
    value, enriched = normalize_record_payload(raw, 'clock-1')
    assert value.timestamp.strftime('%Y-%m-%d %H:%M:%S') == '2026-11-18 07:54:13'
    assert enriched['timestamp'] == '2026-11-18 07:54:13'


def test_does_not_invent_datetime_for_garbage():
    with pytest.raises(TimestampParseError):
        parse_device_timestamp('not-a-date')