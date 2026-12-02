from types import SimpleNamespace

from app.attendance.evaluation_models import EvaluationParameters
from app.attendance.special_schedules import evaluation_parameters


def _parameters():
    return EvaluationParameters(
        morning_entry_tolerance=300,
        morning_exit_tolerance=300,
        afternoon_entry_tolerance=300,
        afternoon_exit_tolerance=300,
        minimum_return_interval=0,
        duplicate_window=0,
    )


def test_special_split_schedule_overrides_only_entry_tolerances():
    schedule = SimpleNamespace(
        shift_type='split',
        entry_tolerance=2,
        exit_tolerance=3,
        second_entry_tolerance=4,
        second_exit_tolerance=5,
    )
    effective = evaluation_parameters(schedule, _parameters())
    assert effective.morning_entry_tolerance == 120
    assert effective.morning_exit_tolerance == 0
    assert effective.afternoon_entry_tolerance == 240
    assert effective.afternoon_exit_tolerance == 0


def test_legacy_schedule_without_tolerances_preserves_parameter_revision():
    schedule = SimpleNamespace(
        shift_type='single', entry_tolerance=None, exit_tolerance=None,
        second_entry_tolerance=None, second_exit_tolerance=None,
    )
    assert evaluation_parameters(schedule, _parameters()) == _parameters().model_copy(
        update={'morning_exit_tolerance': 0, 'afternoon_exit_tolerance': 0})
