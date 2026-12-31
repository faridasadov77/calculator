"""Regression tests for the no-network finance, health, date, and utility APIs."""

from collections.abc import Callable
from datetime import date, datetime, time, timezone
from decimal import Decimal, InvalidOperation, localcontext

import pytest

import faridasadov_calculator.finance as finance_module
from faridasadov_calculator import (
    CalculatorError,
    add_date_interval,
    age_on,
    body_mass_index,
    calculate_discount,
    calculate_fuel_cost,
    calculate_sales_tax,
    calculate_tip,
    circle_properties,
    compound_interest,
    convert_units,
    days_between,
    estimate_bmr,
    estimate_calorie_needs,
    generate_password,
    loan_amortization,
    monthly_loan_payment,
    random_integers,
    simple_interest,
    subnet_info,
    time_duration,
    triangle_properties,
)
from faridasadov_calculator._calculators import (
    boolean_input,
    decimal_input,
    integer_input,
    money,
    quantize,
)


@pytest.mark.parametrize(
    ("principal", "rate", "months", "expected"),
    [
        (100_000, 6.5, 360, Decimal("632.07")),
        (1200, 0, 12, Decimal("100.00")),
        (1, 0, 1200, Decimal("0.01")),
    ],
)
def test_monthly_loan_payment_uses_standard_amortization(
    principal: int, rate: float, months: int, expected: Decimal
) -> None:
    assert monthly_loan_payment(principal, rate, months) == expected


def test_loan_schedule_reconciles_cents_and_adjusts_final_payment() -> None:
    result = loan_amortization(1000, 0, 3)
    assert [row.payment for row in result.schedule] == [
        Decimal("333.33"),
        Decimal("333.33"),
        Decimal("333.34"),
    ]
    assert result.schedule[-1].balance == 0
    assert result.total_paid == Decimal("1000.00")
    assert result.total_interest == Decimal("0.00")
    assert result.payments_made == 3
    assert sum(row.principal for row in result.schedule) == Decimal("1000.00")


def test_loan_schedule_includes_interest_and_shortens_for_extra_payments() -> None:
    regular = loan_amortization(100_000, 6.5, 360)
    accelerated = loan_amortization(100_000, 6.5, 360, extra_monthly_payment=100)
    paid_off_immediately = loan_amortization(100, 5, 12, extra_monthly_payment=1000)
    assert regular.schedule[0].interest == Decimal("541.67")
    assert regular.schedule[0].principal == Decimal("90.40")
    assert regular.schedule[-1].balance == 0
    assert accelerated.payments_made < regular.payments_made
    assert accelerated.total_interest < regular.total_interest
    assert paid_off_immediately.payments_made == 1
    assert paid_off_immediately.total_paid == Decimal("100.42")
    assert paid_off_immediately.schedule[0].balance == 0


def test_loan_schedule_maps_decimal_failure_during_amortization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    def fail_during_schedule(value: Decimal) -> Decimal:
        nonlocal calls
        calls += 1
        if calls == 3:
            raise InvalidOperation
        return value

    monkeypatch.setattr(finance_module, "money", fail_during_schedule)
    monkeypatch.setattr(
        finance_module, "_loan_payment_amount", lambda *_: Decimal("100")
    )
    with pytest.raises(CalculatorError) as error:
        loan_amortization(100, 0, 1)
    assert error.value.code == "overflow"


def test_finance_rejects_invalid_loan_values_and_unamortizing_cents() -> None:
    cases: list[tuple[Callable[[], object], str]] = [
        (lambda: monthly_loan_payment(0, 5, 12), "principal"),
        (lambda: monthly_loan_payment(Decimal("0.001"), 5, 12), "principal"),
        (lambda: loan_amortization(Decimal("0.001"), 5, 12), "principal"),
        (lambda: monthly_loan_payment(100, -1, 12), "annual_rate_percent"),
        (lambda: monthly_loan_payment(100, 5, 0), "term_months"),
        (lambda: monthly_loan_payment(100, 5, 1201), "term_months"),
        (lambda: monthly_loan_payment(100, 5, 12.0), "term_months"),  # type: ignore[arg-type]
        (
            lambda: loan_amortization(100, 5, 12, extra_monthly_payment=-1),
            "extra_monthly_payment",
        ),
        (lambda: loan_amortization(Decimal("0.01"), 1200, 1200), "annual_rate_percent"),
        (lambda: monthly_loan_payment(100, Decimal("1e999999999"), 360), "overflow"),
    ]
    for operation, expected in cases:
        with pytest.raises(CalculatorError) as error:
            operation()
        assert error.value.code == (
            "overflow" if expected == "overflow" else "calculator_input"
        )
        if expected != "overflow":
            assert error.value.details["parameter"] == expected


def test_compound_interest_timing_and_zero_periods() -> None:
    annual = compound_interest(1000, 5, 1, compounds_per_year=1)
    beginning = compound_interest(
        1000,
        12,
        1,
        compounds_per_year=1,
        contribution_per_period=100,
        contribution_timing="beginning",
    )
    end = compound_interest(
        1000,
        12,
        1,
        compounds_per_year=1,
        contribution_per_period=100,
        contribution_timing="end",
    )
    no_time = compound_interest(100, 5, 0, contribution_per_period=50)
    assert annual.future_value == Decimal("1050.00")
    assert beginning.future_value == Decimal("1232.00")
    assert end.future_value == Decimal("1220.00")
    assert beginning.total_contributions == Decimal("100.00")
    assert end.interest_earned == Decimal("120.00")
    assert no_time.future_value == Decimal("100.00")
    assert no_time.periods == 0
    with localcontext() as context:
        context.prec = 2
        large = compound_interest(
            0,
            0,
            1,
            compounds_per_year=12,
            contribution_per_period=Decimal("123456789012345678901234567890.12"),
        )
    assert large.total_contributions == Decimal("1481481468148148146814814814681.44")


def test_compound_interest_validates_inputs_and_bounds_work() -> None:
    cases: list[Callable[[], object]] = [
        lambda: compound_interest(-1, 5, 1),
        lambda: compound_interest(1, -5, 1),
        lambda: compound_interest(1, 5, -1),
        lambda: compound_interest(1, 5, 1, compounds_per_year=0),
        lambda: compound_interest(1, 5, 1, compounds_per_year=366),
        lambda: compound_interest(1, 5, 1, contribution_per_period=-1),
        lambda: compound_interest(1, 5, 1, contribution_timing="middle"),  # type: ignore[arg-type]
        lambda: compound_interest(1, 5, 10_000),
        lambda: compound_interest(1, Decimal("1e999999999"), 1),
    ]
    for operation in cases:
        with pytest.raises(CalculatorError):
            operation()


def test_simple_interest_sales_tax_discount_and_tip() -> None:
    simple = simple_interest(1000, 5, Decimal("2.5"))
    tax = calculate_sales_tax(125, 20)
    discount = calculate_discount(99.99, 20)
    no_discount = calculate_discount(99.99, 0)
    free = calculate_discount(99.99, 100)
    tip = calculate_tip(80, 18, people=3)
    assert simple.interest_earned == Decimal("125.00")
    assert simple.future_value == Decimal("1125.00")
    assert (tax.tax_amount, tax.total) == (Decimal("25.00"), Decimal("150.00"))
    assert (discount.discount_amount, discount.final_price) == (
        Decimal("20.00"),
        Decimal("79.99"),
    )
    assert no_discount.final_price == Decimal("99.99")
    assert free.final_price == Decimal("0.00")
    assert (tip.tip_amount, tip.total, tip.per_person) == (
        Decimal("14.40"),
        Decimal("94.40"),
        Decimal("31.47"),
    )


def test_price_tools_reject_bad_values_and_map_decimal_overflow() -> None:
    cases: list[Callable[[], object]] = [
        lambda: simple_interest(1, -1, 1),
        lambda: simple_interest(1, 1, -1),
        lambda: simple_interest(1000, Decimal("1e999999999"), 1),
        lambda: calculate_sales_tax(-1, 5),
        lambda: calculate_sales_tax(1000, Decimal("1e999999999")),
        lambda: calculate_discount(10, -1),
        lambda: calculate_discount(10, 100.01),
        lambda: calculate_tip(10, -1),
        lambda: calculate_tip(10, 5, people=0),
        lambda: calculate_tip(10, 5, people=True),
        lambda: calculate_tip(10, Decimal("1e999999999")),
    ]
    for operation in cases:
        with pytest.raises(CalculatorError):
            operation()


def test_bmi_categories_and_healthy_weight_range() -> None:
    underweight = body_mass_index(18.49, 1)
    normal = body_mass_index(18.5, 1)
    overweight = body_mass_index(25, 1)
    obesity = body_mass_index(30, 1)
    typical = body_mass_index(70, 1.75)
    assert [
        underweight.category,
        normal.category,
        overweight.category,
        obesity.category,
    ] == ["underweight", "normal", "overweight", "obesity"]
    assert normal.value == Decimal("18.50")
    assert (normal.healthy_weight_min_kg, normal.healthy_weight_max_kg) == (
        Decimal("18.5"),
        Decimal("24.9"),
    )
    assert typical.value == Decimal("22.86")
    assert typical.category == "normal"


def test_bmi_rejects_invalid_values_and_handles_decimal_overflow() -> None:
    for weight, height in (
        (0, 1),
        (70, 0),
        (-1, 1),
        (70, -1),
        (True, 1),
        (70, float("nan")),
    ):
        with pytest.raises(CalculatorError):
            body_mass_index(weight, height)
    with pytest.raises(CalculatorError) as error:
        body_mass_index(70, Decimal("1e999999999"))
    assert error.value.code == "overflow"


def test_bmr_and_tdee_use_mifflin_st_jeor_and_activity_factors() -> None:
    assert estimate_bmr(70, 175, 30, "male") == Decimal("1649")
    assert estimate_bmr(70, 175, 30, "FEMALE") == Decimal("1483")
    expected = {
        "sedentary": (Decimal("1.2"), Decimal("1979")),
        "light": (Decimal("1.375"), Decimal("2267")),
        "moderate": (Decimal("1.55"), Decimal("2556")),
        "active": (Decimal("1.725"), Decimal("2845")),
        "very_active": (Decimal("1.9"), Decimal("3133")),
    }
    for level, (factor, tdee) in expected.items():
        result = estimate_calorie_needs(70, 175, 30, "male", level)
        assert result.bmr_kcal_per_day == Decimal("1649")
        assert result.tdee_kcal_per_day == tdee
        assert result.activity_factor == factor
        assert result.activity_level == level


def test_bmr_and_tdee_reject_invalid_profile_values() -> None:
    cases: list[Callable[[], object]] = [
        lambda: estimate_bmr(0, 175, 30, "male"),
        lambda: estimate_bmr(70, 0, 30, "male"),
        lambda: estimate_bmr(70, 175, -1, "male"),
        lambda: estimate_bmr(70, 175, 131, "male"),
        lambda: estimate_bmr(70, 175, True, "male"),
        lambda: estimate_bmr(70, 175, 30, "other"),
        lambda: estimate_bmr(70, 175, 30, None),  # type: ignore[arg-type]
        lambda: estimate_bmr(Decimal("0.1"), Decimal("0.1"), 130, "male"),
        lambda: estimate_bmr(Decimal("1e999999999"), 175, 30, "male"),
        lambda: estimate_calorie_needs(70, 175, 30, "male", "unknown"),
        lambda: estimate_calorie_needs(70, 175, 30, "male", None),  # type: ignore[arg-type]
    ]
    for operation in cases:
        with pytest.raises(CalculatorError):
            operation()


def test_non_positive_bmr_blames_the_combined_inputs() -> None:
    """A non-positive Mifflin-St Jeor result implicates all three inputs.

    ``age_years=130`` is inside the accepted 0..130 range, so blaming it
    alone sent users to fix the wrong parameter; the estimate is a
    combination of weight, height and age.
    """
    with pytest.raises(CalculatorError) as caught:
        estimate_bmr(Decimal("0.1"), Decimal("0.1"), 130, "male")
    assert caught.value.code == "calculator_input"
    assert caught.value.details["parameter"] == "weight_kg, height_cm, age_years"
    assert "positive BMR estimate" in caught.value.localized("en")


def test_age_uses_calendar_components_and_february_29_anniversary() -> None:
    result = age_on(date(1990, 6, 15), date(2025, 12, 14))
    leap_day = age_on(date(2000, 2, 29), date(2021, 2, 28))
    after_leap_day = age_on(date(2000, 2, 29), date(2020, 3, 1))
    birthday = age_on(date(2000, 5, 20), date(2020, 5, 20))
    before_birthday = age_on(date(2000, 12, 31), date(2024, 1, 1))
    assert (result.years, result.months, result.days) == (35, 5, 29)
    assert result.total_days == (date(2025, 12, 14) - date(1990, 6, 15)).days
    assert (leap_day.years, leap_day.months, leap_day.days) == (21, 0, 0)
    assert (after_leap_day.years, after_leap_day.months, after_leap_day.days) == (
        20,
        0,
        1,
    )
    assert (birthday.years, birthday.months, birthday.days) == (20, 0, 0)
    assert (before_birthday.years, before_birthday.months, before_birthday.days) == (
        23,
        0,
        1,
    )
    assert age_on(date.today()).total_days == 0


def test_date_calculators_preserve_signed_deltas_and_clamp_month_ends() -> None:
    assert days_between(date(2024, 1, 1), date(2024, 1, 31)) == 30
    assert days_between(date(2024, 1, 31), date(2024, 1, 1)) == -30
    assert add_date_interval(date(2024, 1, 31), months=1) == date(2024, 2, 29)
    assert add_date_interval(date(2023, 1, 31), months=1) == date(2023, 2, 28)
    assert add_date_interval(date(2020, 2, 29), years=1) == date(2021, 2, 28)
    assert add_date_interval(date(2024, 1, 1), weeks=2, days=3) == date(2024, 1, 18)
    assert add_date_interval(date(2024, 1, 1), days=-1) == date(2023, 12, 31)


def test_date_calculators_validate_order_types_and_overflow() -> None:
    invalid: list[Callable[[], object]] = [
        lambda: age_on(date(2025, 1, 1), date(2024, 1, 1)),
        lambda: age_on(datetime(2000, 1, 1)),
        lambda: age_on("2000-01-01"),  # type: ignore[arg-type]
        lambda: days_between(datetime(2024, 1, 1), date(2024, 1, 2)),
        lambda: days_between(date(2024, 1, 1), "2024-01-02"),  # type: ignore[arg-type]
        lambda: add_date_interval(date(2024, 1, 1), years=1.0),  # type: ignore[arg-type]
        lambda: add_date_interval(date(2024, 1, 1), months=True),
        lambda: add_date_interval(date(2024, 1, 1), years=1_000_001),
        lambda: add_date_interval(date.max, days=1),
        lambda: add_date_interval(date.min, months=-1),
    ]
    for operation in invalid:
        with pytest.raises(CalculatorError):
            operation()


def test_clock_time_duration_and_overnight_handling() -> None:
    shift = time_duration(time(9, 30), time(17, 0))
    overnight = time_duration(time(23, 45), time(0, 15), overnight=True)
    fractional = time_duration(time(12, 0, 0, 123456), time(12, 0, 1, 1))
    zero = time_duration(time(8, 0), time(8, 0), overnight=True)
    assert (shift.hours, shift.minutes, shift.seconds) == (7, 30, 0)
    assert shift.total_seconds == Decimal("27000")
    assert shift.total_hours == Decimal("7.5000")
    assert (overnight.hours, overnight.minutes, overnight.crosses_midnight) == (
        0,
        30,
        True,
    )
    assert overnight.total_seconds == Decimal("1800")
    assert fractional.microseconds == 876_545
    assert fractional.total_seconds == Decimal("0.876545")
    assert zero.total_seconds == 0 and zero.crosses_midnight is False


def test_clock_time_duration_rejects_ambiguous_or_timezone_inputs() -> None:
    invalid: list[Callable[[], object]] = [
        lambda: time_duration(time(23), time(1)),
        lambda: time_duration("09:00", time(10)),  # type: ignore[arg-type]
        lambda: time_duration(time(9, tzinfo=timezone.utc), time(10)),
        lambda: time_duration(time(10), time(9, tzinfo=timezone.utc)),
        lambda: time_duration(time(9), time(10), overnight=1),  # type: ignore[arg-type]
    ]
    for operation in invalid:
        with pytest.raises(CalculatorError):
            operation()


def test_circle_and_triangle_geometry() -> None:
    circle = circle_properties(2)
    zero_circle = circle_properties(0)
    triangle = triangle_properties(3, 4, 5)
    equilateral = triangle_properties(2, 2, 2)
    isosceles = triangle_properties(5, 5, 6)
    isosceles_last_pair = triangle_properties(5, 6, 6)
    assert circle.diameter == Decimal(4)
    assert circle.area == circle.circumference
    assert circle.area == Decimal("12.566370614359172953850573533118011536788677597500")
    assert zero_circle.area == zero_circle.circumference == Decimal(0)
    assert (triangle.perimeter, triangle.area, triangle.kind) == (
        Decimal(12),
        Decimal(6),
        "scalene",
    )
    assert equilateral.kind == "equilateral"
    assert isosceles.kind == "isosceles"
    assert isosceles_last_pair.kind == "isosceles"


def test_geometry_rejects_invalid_dimensions_and_unrepresentable_results() -> None:
    for operation in (
        lambda: circle_properties(-1),
        lambda: circle_properties(float("inf")),
        lambda: triangle_properties(0, 2, 2),
        lambda: triangle_properties(1, 2, 3),
        lambda: triangle_properties(1, 5, 1),
        lambda: triangle_properties(5, 1, 1),
        lambda: triangle_properties(
            Decimal("1e999999999"), Decimal("1e999999999"), Decimal("1e999999999")
        ),
    ):
        with pytest.raises(CalculatorError):
            operation()
    with pytest.raises(CalculatorError) as error:
        circle_properties(Decimal("1e999999999"))
    assert error.value.code == "overflow"


def test_fuel_cost_handles_trip_and_zero_distance() -> None:
    trip = calculate_fuel_cost(450, 8, 1.65)
    stationary = calculate_fuel_cost(0, 8, 1.65)
    no_fuel = calculate_fuel_cost(100, 0, 1.65)
    assert trip.fuel_consumed_liters == Decimal("36.000")
    assert trip.total_cost == Decimal("59.40")
    assert trip.cost_per_km == Decimal("0.1320")
    assert stationary.cost_per_km == Decimal(0)
    assert stationary.total_cost == Decimal("0.00")
    assert no_fuel.total_cost == Decimal("0.00")


def test_fuel_cost_rejects_negative_and_overflow_values() -> None:
    for distance, consumption, price in ((-1, 5, 2), (1, -5, 2), (1, 5, -2)):
        with pytest.raises(CalculatorError):
            calculate_fuel_cost(distance, consumption, price)
    with pytest.raises(CalculatorError) as error:
        calculate_fuel_cost(Decimal("1e999999999"), Decimal("1e999999999"), 2)
    assert error.value.code == "overflow"


def test_subnet_calculator_covers_ipv4_ipv6_and_host_prefixes() -> None:
    ipv4 = subnet_info("192.168.1.42/24")
    point_to_point = subnet_info("192.0.2.8/31")
    single_ipv4 = subnet_info("192.0.2.9/32")
    ipv6 = subnet_info("2001:db8::/126")
    ipv6_pair = subnet_info("2001:db8::/127")
    single_ipv6 = subnet_info("2001:db8::1/128")
    all_ipv4 = subnet_info("0.0.0.0/0")
    assert (ipv4.network, ipv4.usable_hosts, ipv4.first_host, ipv4.last_host) == (
        "192.168.1.0/24",
        254,
        "192.168.1.1",
        "192.168.1.254",
    )
    assert ipv4.broadcast_address == "192.168.1.255"
    assert (
        point_to_point.usable_hosts,
        point_to_point.first_host,
        point_to_point.last_host,
    ) == (2, "192.0.2.8", "192.0.2.9")
    assert (single_ipv4.usable_hosts, single_ipv4.first_host) == (1, "192.0.2.9")
    assert (ipv6.version, ipv6.usable_hosts, ipv6.first_host, ipv6.last_host) == (
        6,
        3,
        "2001:db8::1",
        "2001:db8::3",
    )
    assert ipv6.broadcast_address is None
    assert (ipv6_pair.usable_hosts, ipv6_pair.first_host) == (2, "2001:db8::")
    assert (single_ipv6.usable_hosts, single_ipv6.first_host) == (1, "2001:db8::1")
    assert all_ipv4.num_addresses == 2**32


def test_subnet_strictness_and_invalid_inputs() -> None:
    assert subnet_info("192.168.1.1/24", strict=False).network == "192.168.1.0/24"
    invalid: list[Callable[[], object]] = [
        lambda: subnet_info("192.168.1.1/24", strict=True),
        lambda: subnet_info("not-a-network"),
        lambda: subnet_info(123),  # type: ignore[arg-type]
        lambda: subnet_info("127.0.0.1", strict=1),  # type: ignore[arg-type]
    ]
    for operation in invalid:
        with pytest.raises(CalculatorError):
            operation()


def test_password_generator_guarantees_enabled_classes_and_honors_options() -> None:
    all_classes = generate_password(24, symbols=True)
    lowercase_only = generate_password(
        12, lowercase=True, uppercase=False, digits=False, symbols=False
    )
    symbols_only = generate_password(
        8, lowercase=False, uppercase=False, digits=False, symbols=True
    )
    assert len(all_classes) == 24
    assert any(char.islower() for char in all_classes)
    assert any(char.isupper() for char in all_classes)
    assert any(char.isdigit() for char in all_classes)
    assert any(char in "!@#$%^&*()-_=+[]{};:,.?" for char in all_classes)
    assert len(lowercase_only) == 12 and lowercase_only.islower()
    assert len(symbols_only) == 8 and set(symbols_only) <= set(
        "!@#$%^&*()-_=+[]{};:,.?"
    )


def test_password_and_random_generators_validate_bounds() -> None:
    invalid: list[Callable[[], object]] = [
        lambda: generate_password(7),
        lambda: generate_password(1025),
        lambda: generate_password(12, lowercase=False, uppercase=False, digits=False),
        lambda: generate_password(12, lowercase=1),  # type: ignore[arg-type]
        lambda: generate_password(12, symbols="yes"),  # type: ignore[arg-type]
        lambda: random_integers(2, 1),
        lambda: random_integers(1.0, 2),  # type: ignore[arg-type]
        lambda: random_integers(1, True),
        lambda: random_integers(1, 2, count=0),
        lambda: random_integers(1, 2, count=10_001),
        lambda: random_integers(1, 2, count=1.0),  # type: ignore[arg-type]
        lambda: random_integers(0, 2**4096),
    ]
    for operation in invalid:
        with pytest.raises(CalculatorError):
            operation()
    numbers = random_integers(-5, -5, count=3)
    assert numbers == (-5, -5, -5)
    assert len(random_integers(-100, 100, count=25)) == 25
    assert all(-100 <= value <= 100 for value in random_integers(-100, 100, count=25))


def test_unit_converter_covers_common_offline_calculator_dimensions() -> None:
    assert convert_units(1, "acre", "m2") == Decimal("4046.8564224")
    assert convert_units(1, "cup", "mL") == Decimal("236.5882365")
    assert convert_units(1, "kWh", "J") == Decimal("3600000")
    assert convert_units(1, "psi", "Pa") == Decimal("6894.757293168361")
    assert convert_units(1, "hp", "W") == Decimal("745.69987158227022")
    assert convert_units(1, "MB", "B") == Decimal("1048576")
    assert convert_units(8, "bit", "B") == Decimal("1")
    assert convert_units(1, "ft²", "ft2") == Decimal("1")


def test_shared_calculator_validation_and_rounding_helpers() -> None:
    assert decimal_input(1.2, "x") == Decimal("1.2")
    assert decimal_input(Decimal("1.25"), "x", minimum=1, maximum=2) == Decimal("1.25")
    assert decimal_input(1, "x", minimum=1, minimum_exclusive=False) == Decimal(1)
    assert integer_input(2, "n") == 2
    assert integer_input(2, "n", minimum=1, maximum=3) == 2
    assert boolean_input(True, "flag") is True
    assert quantize(Decimal("1.005")) == Decimal("1.01")
    assert money(Decimal("2.345")) == Decimal("2.35")
    assert money(Decimal("-0")) == Decimal("0.00")
    with localcontext() as context:
        context.prec = 3
        assert quantize(Decimal("123.456"), Decimal("0.01")) == Decimal("123.46")


def test_shared_calculator_helpers_reject_invalid_inputs_and_overflow() -> None:
    invalid_decimal_inputs: tuple[object, ...] = (
        True,
        "1",
        float("nan"),
        Decimal("Infinity"),
        Decimal("NaN"),
        0,
        3,
    )
    for value in invalid_decimal_inputs:
        with pytest.raises(CalculatorError):
            if value in (0, 3):
                decimal_input(value, "x", minimum=1, maximum=2)
            else:
                decimal_input(value, "x")  # type: ignore[arg-type]
    with pytest.raises(CalculatorError) as error:
        decimal_input(Decimal(0), "x", minimum=0, minimum_exclusive=True)
    assert error.value.details == {"parameter": "x", "expected": "greater than 0"}
    with pytest.raises(CalculatorError):
        integer_input(True, "n")
    with pytest.raises(CalculatorError):
        integer_input(1.0, "n")  # type: ignore[arg-type]
    with pytest.raises(CalculatorError):
        integer_input(0, "n", minimum=1)
    with pytest.raises(CalculatorError):
        integer_input(4, "n", maximum=3)
    with pytest.raises(CalculatorError):
        boolean_input(1, "flag")  # type: ignore[arg-type]
    with pytest.raises(CalculatorError) as overflow:
        quantize(Decimal("1e100"))
    assert overflow.value.code == "overflow"
    with pytest.raises(CalculatorError) as localized:
        decimal_input("bad", "weight")  # type: ignore[arg-type]
    assert "weight" in localized.value.localized("en")
    assert "weight" in localized.value.localized("tr")


def test_every_decimal_overflow_is_reported_as_a_calculator_error() -> None:
    """No standalone calculator may leak ``decimal`` exceptions.

    ``estimate_calorie_needs`` rounded its TDEE outside the guarded block, so a
    weight past the whole-kcal range raised a raw ``InvalidOperation``, and
    ``calculate_discount`` had no guard at all. Both are structured
    ``overflow`` errors now, chained to the decimal failure like the rest.
    """
    operations: list[Callable[[], object]] = [
        lambda: estimate_calorie_needs(Decimal("9e48"), 175, 30, "male", "active"),
        lambda: estimate_calorie_needs(Decimal("1e49"), 175, 30, "female", "sedentary"),
        lambda: calculate_discount(Decimal("1e999999999"), 5),
        lambda: calculate_discount(Decimal("1e48"), 100),
        lambda: estimate_bmr(Decimal("1e60"), 175, 30, "male"),
        lambda: body_mass_index(Decimal("1e49"), 1),
    ]
    for operation in operations:
        with pytest.raises(CalculatorError) as caught:
            operation()
        assert caught.value.code == "overflow"
        assert isinstance(caught.value.__cause__, ArithmeticError)


def test_calorie_needs_still_accepts_values_inside_the_context_range() -> None:
    # The guard must not narrow the accepted range: 5e48 still rounds fine.
    assert estimate_calorie_needs(Decimal("5e48"), 175, 30, "male", "active")


def _high_precision_triangle_area(
    a: Decimal, b: Decimal, c: Decimal, digits: int = 200
) -> Decimal:
    """Independent Heron reference at ``digits`` significant digits."""
    with localcontext() as context:
        context.prec = digits
        semiperimeter = (a + b + c) / 2
        product = (
            semiperimeter
            * (semiperimeter - a)
            * (semiperimeter - b)
            * (semiperimeter - c)
        )
        return +product.sqrt()


def test_triangle_area_stays_accurate_for_skinny_triangles() -> None:
    """Heron's formula lost 41% of the area on a nearly degenerate triangle.

    ``sqrt(s(s-a)(s-b)(s-c))`` subtracts nearly equal values, so for sides
    ``1, 1, 2 - 1e-49`` the ``s - c`` factor was rounded from ``5e-50`` and the
    area came out ``4.472...e-25`` instead of ``3.162...e-25``. The value below
    is the exact-area reference computed with mpmath at 120 digits.
    """
    skinny = (
        Decimal(1),
        Decimal(1),
        Decimal("1.9999999999999999999999999999999999999999999999999"),
    )
    result = triangle_properties(*skinny)
    assert result.area == Decimal(
        "3.1622776601683793319988935444327185337195551393250E-25"
    )
    assert result.kind == "isosceles"
    # Every side order must give the same area: the stable formula sorts them.
    for sides in (
        (skinny[1], skinny[2], skinny[0]),
        (skinny[2], skinny[0], skinny[1]),
    ):
        assert triangle_properties(*sides).area == result.area


@pytest.mark.parametrize(
    "sides",
    [
        (
            Decimal(1),
            Decimal(1),
            Decimal("1.00000000000000000000000000000000000000000000001"),
        ),
        (Decimal("1e-30"), Decimal("2e-30"), Decimal("2.9e-30")),
        (
            Decimal(7),
            Decimal("6.9999999999999999999999999999999999999999999999999"),
            Decimal(1),
        ),
        (Decimal("123456789.123456789"), Decimal("123456789.123456788"), Decimal(1)),
    ],
)
def test_triangle_area_matches_a_higher_precision_reference(
    sides: tuple[Decimal, Decimal, Decimal],
) -> None:
    """Near-degenerate sides agree with a 200-digit Heron reference."""
    result = triangle_properties(*sides)
    reference = _high_precision_triangle_area(*sides)
    relative = abs(result.area - reference) / reference
    # The public context keeps 50 significant digits; five are the established
    # tolerance elsewhere in this project.
    assert relative < Decimal(1).scaleb(-44), (result.area, reference)
