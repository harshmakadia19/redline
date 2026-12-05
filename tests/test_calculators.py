from decimal import Decimal

import pytest

from redline.data.calculators import (
    calculate_current_ratio,
    calculate_debt_to_equity,
    calculate_net_margin,
    calculate_revenue_growth,
)


def test_calculators_return_expected_deterministic_ratios() -> None:
    assert calculate_revenue_growth(120, 100, period="FY2026").value == 0.2
    assert calculate_net_margin(Decimal("10"), Decimal("100"), period="FY2026").value == 0.1
    assert calculate_current_ratio(50, 25, period="FY2026").value == 2.0
    assert calculate_debt_to_equity(30, 60, period="FY2026").value == 0.5


@pytest.mark.parametrize(
    "calculator, numerator",
    [
        (calculate_revenue_growth, 10),
        (calculate_net_margin, 10),
        (calculate_current_ratio, 10),
        (calculate_debt_to_equity, 10),
    ],
)
def test_ratio_calculators_reject_zero_denominators(
    calculator,
    numerator: int,
) -> None:
    with pytest.raises(ZeroDivisionError):
        calculator(numerator, 0, period="FY2026")


def test_calculators_reject_non_finite_inputs() -> None:
    with pytest.raises(ValueError, match="finite"):
        calculate_net_margin(float("inf"), 10, period="FY2026")
