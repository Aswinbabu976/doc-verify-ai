import pytest

from estimate_inference_cost import estimate_cost


def test_electricity_cost_uses_kilowatt_hours():
    assert estimate_cost(3600, 100, 0.2) == pytest.approx(0.02)


def test_cost_rejects_invalid_assumptions():
    with pytest.raises(ValueError):
        estimate_cost(1, -1, 0.2)
    with pytest.raises(ValueError):
        estimate_cost(float("nan"), 100, 0.2)
