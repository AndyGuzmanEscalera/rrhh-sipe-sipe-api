"""Directorio de funcionarios con turno vigente."""
from app.shifts import employee_directory


def test_matches_shift_filter():
    snapshot = {
        'e-1': {'shift_id': 's-1', 'shift_name': 'Consultor 1'},
    }
    assert employee_directory._matches_shift('e-1', 's-1', snapshot)
    assert employee_directory._matches_shift('e-1', 'all', snapshot)
    assert employee_directory._matches_shift('e-2', 'none', snapshot)
    assert not employee_directory._matches_shift('e-2', 's-1', snapshot)