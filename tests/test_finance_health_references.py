"""Independent landmark checks for finance and health calculators.

Reference landmarks: Investor.gov compound-interest calculator (annual
compounding example), CFPB mortgage-payment formula, CDC adult BMI formula
and thresholds, and the Mifflin–St Jeor equation (Mifflin et al., 1990).
These tests deliberately assert both displayed rounding and formula inputs;
they do not treat estimates as individualized financial or medical advice.
"""

from decimal import Decimal

import pytest

from faridasadov_calculator import (
    body_mass_index,
    compound_interest,
    estimate_bmr,
    monthly_loan_payment,
)


@pytest.mark.parametrize(
    ("principal", "rate", "years", "frequency", "expected"),
    [
        # Investor.gov's standard calculator illustration: $10,000 at 6%
        # for 25 years, compounded annually, with no additional deposits.
        ("10000", "6", 25, 1, "42918.71"),
        # Simple landmark used to catch percent-vs-fraction and frequency errors.
        ("1000", "5", 1, 1, "1050.00"),
    ],
)
def test_compound_interest_matches_published_landmarks(
    principal: str, rate: str, years: int, frequency: int, expected: str
) -> None:
    result = compound_interest(
        Decimal(principal), Decimal(rate), years, compounds_per_year=frequency
    )
    assert result.future_value == Decimal(expected)
    assert result.total_contributions == Decimal("0.00")


def test_mortgage_payment_matches_standard_amortization_example() -> None:
    # CFPB's fixed-rate mortgage formula: principal × monthly rate ×
    # (1 + monthly rate)^n / ((1 + monthly rate)^n - 1).
    # $200,000, 4.5% nominal annual rate, 360 monthly payments.
    assert monthly_loan_payment(Decimal("200000"), Decimal("4.5"), 360) == Decimal("1013.37")


@pytest.mark.parametrize(
    ("weight", "height", "expected", "category"),
    [
        ("70", "1.75", "22.86", "normal"),
        # CDC adult-category cutoffs apply to the unrounded BMI, not its
        # two-decimal display. These values sit on exact category boundaries.
        ("18.5", "1", "18.50", "normal"),
        ("25", "1", "25.00", "overweight"),
        ("30", "1", "30.00", "obesity"),
    ],
)
def test_bmi_matches_adult_formula_and_category_boundaries(
    weight: str, height: str, expected: str, category: str
) -> None:
    result = body_mass_index(Decimal(weight), Decimal(height))
    assert result.value == Decimal(expected)
    assert result.category == category


def test_mifflin_st_jeor_published_equation_landmarks() -> None:
    # Mifflin et al. (1990): 10W + 6.25H - 5A + 5 (male),
    # or the same terms - 161 (female); units are kg, cm, years.
    assert estimate_bmr(Decimal("70"), Decimal("175"), 30, "male") == Decimal("1649")
    assert estimate_bmr(Decimal("70"), Decimal("175"), 30, "female") == Decimal("1483")


def test_finance_rounding_uses_half_up_at_cent_boundary() -> None:
    # Exact half-cent cases are observable policy boundaries, not an
    # approximate tolerance: 0.05 × 10% = 0.005 dollars.
    result = compound_interest(Decimal("0.05"), Decimal("10"), 1, compounds_per_year=1)
    assert result.future_value == Decimal("0.06")
