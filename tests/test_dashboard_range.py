import pytest
from app.dashboard.service import _validate_range
from app.core.errors import problem
from datetime import date


def test_dashboard_rejects_inverted_range():
    with pytest.raises(Exception) as exc:
        _validate_range(date(2026, 3, 10), date(2026, 3, 1))
    assert exc.value.status_code == 422