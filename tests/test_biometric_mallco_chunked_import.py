"""Simulación Mallco (93.099 líneas) vía importación en lotes como Flutter."""
import pytest

MALCO_INVALID = [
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


def _mallco_rows(total: int = 93_099):
    invalid_at = {1000 + index * 11_000 for index in range(9)}
    rows = []
    invalid_iter = iter(MALCO_INVALID)
    for index in range(total):
        if index in invalid_at:
            stamp = next(invalid_iter)
        else:
            stamp = f'2026-03-{(index % 28) + 1:02d} {(index % 24):02d}:{(index % 60):02d}:00'
        rows.append(
            {
                'user_id': f'{(index % 500) + 1:04d}',
                'timestamp': stamp,
                'status': 15,
                'punch': 255,
                'uid': index,
                'line_number': index + 1,
            }
        )
    return rows


@pytest.mark.integration
def test_mallco_chunked_import_counts(client, db):
    chunk_size = 10_000
    all_rows = _mallco_rows()
    assert len(all_rows) == 93_099
    first_total_new = 0
    first_total_dup = 0
    for offset in range(0, len(all_rows), chunk_size):
        chunk = all_rows[offset : offset + chunk_size]
        parser_errors = 9 if offset == 0 else 0
        response = client.post(
            '/rrhh/biometric/import',
            json={
                'device_id': 'test-clock',
                'source_file_name': 'mallco_sim.txt',
                'records': chunk,
                'received_records': len(chunk) + parser_errors,
                'error_records': parser_errors,
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body['status'] == 'completed'
        if offset == 0:
            first_total_new = body['new_records']
            first_total_dup = body['duplicate_records']

    reimport_new = 0
    for offset in range(0, len(all_rows), chunk_size):
        chunk = [row for row in all_rows[offset : offset + chunk_size] if row['timestamp'] not in MALCO_INVALID]
        response = client.post(
            '/rrhh/biometric/import',
            json={
                'device_id': 'test-clock',
                'source_file_name': 'mallco_sim.txt',
                'records': chunk,
                'received_records': len(chunk),
                'error_records': 0,
            },
        )
        assert response.status_code == 200
        reimport_new += response.json()['new_records']
    assert reimport_new == 0
    assert first_total_new > 0