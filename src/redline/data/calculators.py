from decimal import Decimal

from ..schemas.quant import FinancialMetric


def _ratio(
    name: str,
    numerator: int | float | Decimal,
    denominator: int | float | Decimal,
    *,
    period: str,
    formula: str,
) -> FinancialMetric:
    numerator_value = Decimal(str(numerator))
    denominator_value = Decimal(str(denominator))

    if not numerator_value.is_finite() or not denominator_value.is_finite():
        raise ValueError("Ratio inputs must be finite numbers")
    if denominator_value == 0:
        raise ZeroDivisionError(f"{name} is undefined when its denominator is zero")

    value = float(numerator_value / denominator_value)
    return FinancialMetric(
        name=name,
        value=value,
        unit="ratio",
        period=period,
        formula=formula,
    )


def calculate_revenue_growth(
    current_revenue: int | float | Decimal,
    prior_revenue: int | float | Decimal,
    *,
    period: str,
) -> FinancialMetric:
    return _ratio(
        "revenue_growth",
        Decimal(str(current_revenue)) - Decimal(str(prior_revenue)),
        prior_revenue,
        period=period,
        formula="(current_revenue - prior_revenue) / prior_revenue",
    )


def calculate_net_margin(
    net_income: int | float | Decimal,
    revenue: int | float | Decimal,
    *,
    period: str,
) -> FinancialMetric:
    return _ratio(
        "net_margin",
        net_income,
        revenue,
        period=period,
        formula="net_income / revenue",
    )


def calculate_current_ratio(
    current_assets: int | float | Decimal,
    current_liabilities: int | float | Decimal,
    *,
    period: str,
) -> FinancialMetric:
    return _ratio(
        "current_ratio",
        current_assets,
        current_liabilities,
        period=period,
        formula="current_assets / current_liabilities",
    )


def calculate_debt_to_equity(
    total_debt: int | float | Decimal,
    total_equity: int | float | Decimal,
    *,
    period: str,
) -> FinancialMetric:
    return _ratio(
        "debt_to_equity",
        total_debt,
        total_equity,
        period=period,
        formula="total_debt / total_equity",
    )
