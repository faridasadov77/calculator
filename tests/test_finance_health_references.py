"""Independent finance/health references; provenance: docs/validation_references.md.

Fraction oracles use exact rational arithmetic and integer half-up rounding,
not production Decimal helpers. Published examples are separated from synthetic
boundary/formula checks. No network access or optional oracle package is needed.
"""

from decimal import ROUND_DOWN, Decimal, localcontext
from fractions import Fraction as F
from random import Random
from typing import Literal

import pytest

from faridasadov_calculator import (
    body_mass_index,
    calculate_discount,
    calculate_sales_tax,
    calculate_tip,
    compound_interest,
    estimate_bmr,
    estimate_calorie_needs,
    loan_amortization,
    monthly_loan_payment,
    simple_interest,
)


def rounded(value: F, places: int = 2) -> Decimal:
    """Exact nonnegative half-up rounding, independent of Decimal context."""
    assert value >= 0
    scale = 10**places
    scaled = value * scale
    units, remainder = divmod(scaled.numerator, scaled.denominator)
    units += 2 * remainder >= scaled.denominator
    return Decimal(
        f"{units // scale}.{units % scale:0{places}d}" if places else str(units)
    )


def test_investor_gov_compound_interest_example() -> None:
    # Investor.gov: $100 at 5% -> $105 after one year, $110.25 after two.
    assert compound_interest(100, 5, 1, compounds_per_year=1).future_value == Decimal(
        "105"
    )
    result = compound_interest(100, 5, 2, compounds_per_year=1)
    assert result.future_value == Decimal("110.25")
    assert result.interest_earned == Decimal("10.25")
    assert simple_interest(100, 5, 2).future_value == Decimal("110")


def test_nhs_bmi_worked_example() -> None:
    # NHS: 70 kg / (1.75 m)^2 = 22.9 (published to one decimal).
    result = body_mass_index(70, Decimal("1.75"))
    assert result.value == Decimal("22.86")
    assert rounded(F(result.value), 1) == Decimal("22.9")
    assert result.category == "normal"
    assert result.healthy_weight_min_kg == Decimal("56.7")
    assert result.healthy_weight_max_kg == Decimal("76.3")


@pytest.mark.parametrize("timing", ["beginning", "end"])
@pytest.mark.parametrize("frequency", [1, 4, 12, 365])
@pytest.mark.parametrize("rate", [0, 5, 12])
def test_compounding_against_exact_annuity_closed_form(
    timing: Literal["beginning", "end"], frequency: int, rate: int
) -> None:
    # Closed form, unlike production's period-by-period accumulation.
    periods = 3 * frequency
    r = F(rate, 100 * frequency)
    growth = (1 + r) ** periods
    annuity = (growth - 1) / r if r else F(periods)
    expected = 1000 * growth + 25 * annuity * (1 + r if timing == "beginning" else 1)
    result = compound_interest(
        1000,
        rate,
        3,
        compounds_per_year=frequency,
        contribution_per_period=25,
        contribution_timing=timing,
    )
    assert result.future_value == rounded(expected)
    assert result.total_contributions == 25 * periods
    assert result.interest_earned == rounded(expected) - 1000 - 25 * periods
    assert result.periods == periods


def test_seeded_loans_against_exact_present_value_and_cents_ledger() -> None:
    rng = Random(20261213)
    for _ in range(30):
        principal = rng.randint(100, 500_000)
        rate = rng.choice([0, 1, 5, 12, 24])
        months = rng.choice([1, 12, 36, 360])
        extra = rng.choice([0, 25, 1000])
        r = F(rate, 1200)
        # Present-value annuity factor: sum of discounted unit payments.
        payment = rounded(
            F(principal) / sum((1 + r) ** -k for k in range(1, months + 1))
        )
        assert monthly_loan_payment(principal, rate, months) == payment
        result = loan_amortization(principal, rate, months, extra_monthly_payment=extra)
        balance = F(principal)
        total_interest = F(0)
        total_paid = F(0)
        for k, row in enumerate(result.schedule, 1):
            interest = F(rounded(balance * r))
            due = balance + interest
            paid = due if k == months else min(F(payment) + extra, due)
            principal_paid = paid - interest
            balance -= principal_paid
            assert (
                row.period,
                row.interest,
                row.payment,
                row.principal,
                row.balance,
            ) == (
                k,
                rounded(interest),
                rounded(paid),
                rounded(principal_paid),
                rounded(balance),
            )
            total_interest += interest
            total_paid += paid
        assert balance == 0
        assert result.total_interest == rounded(total_interest)
        assert result.total_paid == rounded(total_paid)
        assert result.payments_made == len(result.schedule)


@pytest.mark.parametrize(
    "raw,expected", [("0.004999", "0.00"), ("0.005", "0.01"), ("0.005001", "0.01")]
)
def test_money_half_cent_boundaries(raw: str, expected: str) -> None:
    # $1 * rate/100 = raw; inputs themselves are separately cents-rounded.
    rate = Decimal(raw) * 100
    assert calculate_sales_tax(1, rate).tax_amount == Decimal(expected)
    assert calculate_discount(1, rate).discount_amount == Decimal(expected)
    assert calculate_tip(1, rate).tip_amount == Decimal(expected)
    assert simple_interest(1, rate, 1).interest_earned == Decimal(expected)
    assert compound_interest(
        1, rate, 1, compounds_per_year=1
    ).interest_earned == Decimal(expected)


def test_input_rounding_and_split_are_not_unrounded_or_remainder_allocated() -> None:
    assert calculate_sales_tax(Decimal("1.005"), 100).total == Decimal("2.02")
    split = calculate_tip(10, 0, people=3)
    assert split.per_person == Decimal("3.33")
    assert split.per_person * 3 != split.total
    assert monthly_loan_payment(Decimal("1.01"), 0, 2) == Decimal("0.51")
    assert [
        row.payment for row in loan_amortization(Decimal("1.01"), 0, 2).schedule
    ] == [Decimal("0.51"), Decimal("0.50")]


@pytest.mark.parametrize(
    "threshold,below,at",
    [
        ("18.5", "underweight", "normal"),
        ("25", "normal", "overweight"),
        ("30", "overweight", "obesity"),
    ],
)
def test_bmi_categories_use_raw_value_not_display(
    threshold: str, below: str, at: str
) -> None:
    for delta, category in [("-0.0001", below), ("0", at), ("0.0001", at)]:
        # Height=2 gives an exact rational BMI and keeps adult-sized weights.
        weight = (Decimal(threshold) + Decimal(delta)) * 4
        result = body_mass_index(weight, 2)
        assert result.value == Decimal(threshold)
        assert result.category == category


@pytest.mark.parametrize(
    "raw,expected",
    [("22.854999", "22.85"), ("22.855", "22.86"), ("22.855001", "22.86")],
)
def test_bmi_display_half_up(raw: str, expected: str) -> None:
    assert body_mass_index(Decimal(raw) * 4, 2).value == Decimal(expected)


@pytest.mark.parametrize("sex,offset", [("male", 5), ("female", -161)])
def test_mifflin_simplified_equation_and_all_activity_factors(
    sex: str, offset: int
) -> None:
    # Synthetic profiles evaluated with exact rational coefficients, not BMR API.
    for weight in [
        Decimal("60"),
        Decimal("70.0499"),
        Decimal("70.05"),
        Decimal("70.0501"),
    ]:
        raw = 10 * F(weight) + F(25, 4) * 180 - 5 * 30 + offset
        bmr = rounded(raw, 0)
        assert estimate_bmr(weight, 180, 30, sex) == bmr
        for level, factor in [
            ("sedentary", F(6, 5)),
            ("light", F(11, 8)),
            ("moderate", F(31, 20)),
            ("active", F(69, 40)),
            ("very_active", F(19, 10)),
        ]:
            result = estimate_calorie_needs(weight, 180, 30, sex, level)
            assert result.bmr_kcal_per_day == bmr
            assert F(result.activity_factor) == factor
            # Contract: round BMR first, then multiply and round TDEE.
            assert result.tdee_kcal_per_day == rounded(F(bmr) * factor, 0)


def test_references_survive_hostile_decimal_context() -> None:
    with localcontext() as ctx:
        ctx.prec = 6
        ctx.rounding = ROUND_DOWN
        test_investor_gov_compound_interest_example()
        assert body_mass_index(70, Decimal("1.75")).value == Decimal("22.86")
        assert estimate_bmr(Decimal("70.05"), 180, 30, "male") == Decimal("1681")
        assert monthly_loan_payment(100_000, 6, 360) == Decimal("599.55")


@pytest.mark.parametrize(
    "rate", ["0", "1e-20", "1e-40", "1e-46", "1e-47", "1e-100", "1e-1000", "0.01"]
)
@pytest.mark.parametrize(
    "principal,months", [("1200", 12), ("1.01", 2), ("1000000", 36)]
)
def test_small_loan_rates_match_exact_annuity_and_zero_rate_floor(
    rate: str, principal: str, months: int
) -> None:
    # Independent exact rational present-value oracle, including half-cent cases.
    r = F(Decimal(rate)) / 1200
    expected = rounded(
        F(Decimal(principal)) / sum((1 + r) ** -k for k in range(1, months + 1))
    )
    payment = monthly_loan_payment(Decimal(principal), Decimal(rate), months)
    assert payment == expected
    assert payment >= monthly_loan_payment(Decimal(principal), 0, months)


def test_small_loan_rate_schedule_uses_stable_payment() -> None:
    result = loan_amortization(1200, Decimal("1e-47"), 12)
    assert result.monthly_payment == Decimal("100.00")
    assert result.total_paid == Decimal("1200.00")
    assert result.payments_made == 12


def test_loan_payment_extreme_rate_reports_overflow() -> None:
    from faridasadov_calculator.errors import CalculatorError

    with pytest.raises(CalculatorError) as exc:
        monthly_loan_payment(10**20, Decimal("1e999999999"), 12)
    assert exc.value.code == "overflow"
