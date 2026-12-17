"""Offline fitness estimates based on explicit, commonly used formulas.

BMI uses the standard adult categories. BMR uses the Mifflin–St Jeor
estimate; daily energy needs multiply that estimate by a caller-selected
activity factor. These are population-level estimates, not medical advice.
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, DecimalException, localcontext
from typing import Literal

from ._calculators import Numeric, decimal_input, integer_input
from .errors import CalculatorError
from .number import DECIMAL_CONTEXT

BMICategory = Literal["underweight", "normal", "overweight", "obesity"]
ActivityLevel = Literal["sedentary", "light", "moderate", "active", "very_active"]

_ACTIVITY_FACTORS: dict[str, Decimal] = {
    "sedentary": Decimal("1.2"),
    "light": Decimal("1.375"),
    "moderate": Decimal("1.55"),
    "active": Decimal("1.725"),
    "very_active": Decimal("1.9"),
}


@dataclass(frozen=True, slots=True)
class BMIResult:
    """BMI, its adult category, and a healthy-range weight estimate."""

    value: Decimal
    category: BMICategory
    healthy_weight_min_kg: Decimal
    healthy_weight_max_kg: Decimal


@dataclass(frozen=True, slots=True)
class CalorieNeedsResult:
    """Estimated resting and total daily energy expenditure in kcal/day."""

    bmr_kcal_per_day: Decimal
    tdee_kcal_per_day: Decimal
    activity_level: ActivityLevel
    activity_factor: Decimal


def body_mass_index(weight_kg: Numeric, height_m: Numeric) -> BMIResult:
    """Calculate BMI and the 18.5–24.9 BMI weight interval for a given height."""
    weight = decimal_input(weight_kg, "weight_kg", minimum=0, minimum_exclusive=True)
    height = decimal_input(height_m, "height_m", minimum=0, minimum_exclusive=True)
    try:
        with localcontext(DECIMAL_CONTEXT):
            height_squared = height * height
            raw_bmi = weight / height_squared
            value = raw_bmi.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            minimum_weight = (Decimal("18.5") * height_squared).quantize(
                Decimal("0.1"), rounding=ROUND_HALF_UP
            )
            maximum_weight = (Decimal("24.9") * height_squared).quantize(
                Decimal("0.1"), rounding=ROUND_HALF_UP
            )
    except DecimalException as error:
        raise CalculatorError("overflow") from error
    if raw_bmi < Decimal("18.5"):
        category: BMICategory = "underweight"
    elif raw_bmi < Decimal("25"):
        category = "normal"
    elif raw_bmi < Decimal("30"):
        category = "overweight"
    else:
        category = "obesity"
    return BMIResult(value, category, minimum_weight, maximum_weight)


def estimate_bmr(
    weight_kg: Numeric,
    height_cm: Numeric,
    age_years: int,
    sex: Literal["female", "male"] | str,
) -> Decimal:
    """Estimate basal metabolic rate with the Mifflin–St Jeor equation.

    ``sex`` selects the equation's conventional male (``+5``) or female
    (``-161``) adjustment and is accepted case-insensitively. The result is
    rounded to the nearest whole kcal/day.
    """
    weight = decimal_input(weight_kg, "weight_kg", minimum=0, minimum_exclusive=True)
    height = decimal_input(height_cm, "height_cm", minimum=0, minimum_exclusive=True)
    age = integer_input(age_years, "age_years", minimum=0, maximum=130)
    if not isinstance(sex, str) or sex.casefold() not in ("female", "male"):
        raise CalculatorError(
            "calculator_input", parameter="sex", expected="'female' or 'male'"
        )
    adjustment = Decimal(5) if sex.casefold() == "male" else Decimal(-161)
    try:
        with localcontext(DECIMAL_CONTEXT):
            result = (
                Decimal(10) * weight
                + Decimal("6.25") * height
                - Decimal(5) * age
                + adjustment
            ).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    except DecimalException as error:
        raise CalculatorError("overflow") from error
    if result <= 0:
        # The estimate is a combination of all three inputs (a tiny weight
        # or height or a large age can drive it to zero); blaming one in-
        # range parameter would send the user to fix the wrong input.
        raise CalculatorError(
            "calculator_input",
            parameter="weight_kg, height_cm, age_years",
            expected="a positive BMR estimate for these inputs",
        )
    return result


def estimate_calorie_needs(
    weight_kg: Numeric,
    height_cm: Numeric,
    age_years: int,
    sex: Literal["female", "male"] | str,
    activity_level: ActivityLevel | str,
) -> CalorieNeedsResult:
    """Estimate TDEE from Mifflin–St Jeor BMR and a standard activity factor.

    Activity levels are ``sedentary``, ``light``, ``moderate``, ``active``,
    and ``very_active`` (factors 1.2, 1.375, 1.55, 1.725, and 1.9).
    The whole-kcal rounded BMR is multiplied by that factor, then TDEE is
    rounded half-up to whole kcal/day. Activity factors are estimation
    assumptions, not coefficients from the Mifflin–St Jeor study.
    """
    if not isinstance(activity_level, str):
        raise CalculatorError(
            "calculator_input",
            parameter="activity_level",
            expected="a known activity level",
        )
    canonical_level = activity_level.casefold()
    if canonical_level not in _ACTIVITY_FACTORS:
        raise CalculatorError(
            "calculator_input",
            parameter="activity_level",
            expected="a known activity level",
        )
    factor = _ACTIVITY_FACTORS[canonical_level]
    bmr = estimate_bmr(weight_kg, height_cm, age_years, sex)
    try:
        with localcontext(DECIMAL_CONTEXT):
            tdee = (bmr * factor).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    except DecimalException as error:
        # ``bmr`` is a rounded whole number, so a weight large enough to fit
        # the context still overflows while scaling it by the activity
        # factor; that must stay a calculator error like every other
        # numeric overflow instead of leaking ``decimal.InvalidOperation``.
        raise CalculatorError("overflow") from error
    return CalorieNeedsResult(
        bmr_kcal_per_day=bmr,
        tdee_kcal_per_day=tdee,
        activity_level=canonical_level,  # type: ignore[arg-type]
        activity_factor=factor,
    )
