"""Offline financial calculators using deterministic Decimal arithmetic.

Rates are expressed as percentages (for example, ``6.5`` means 6.5%).
Currency outputs are rounded to cents with ``ROUND_HALF_UP``; no currency,
tax jurisdiction, or market-data assumptions are built in.
"""

from dataclasses import dataclass
from decimal import Decimal, DecimalException, localcontext
from typing import Literal

from ._calculators import CENT, Numeric, decimal_input, integer_input, money
from .errors import CalculatorError
from .number import DECIMAL_CONTEXT

MAX_LOAN_TERM_MONTHS = 1200
MAX_COMPOUNDING_PERIODS = 100_000


@dataclass(frozen=True, slots=True)
class LoanPayment:
    """One rounded row in a loan amortization schedule."""

    period: int
    payment: Decimal
    principal: Decimal
    interest: Decimal
    balance: Decimal


@dataclass(frozen=True, slots=True)
class LoanSummary:
    """Payment estimate and the full realized amortization schedule."""

    principal: Decimal
    annual_rate_percent: Decimal
    term_months: int
    monthly_payment: Decimal
    extra_monthly_payment: Decimal
    total_paid: Decimal
    total_interest: Decimal
    payments_made: int
    schedule: tuple[LoanPayment, ...]


@dataclass(frozen=True, slots=True)
class CompoundInterestResult:
    """Future value with optional equal deposits at each compounding period."""

    principal: Decimal
    annual_rate_percent: Decimal
    years: int
    compounds_per_year: int
    contribution_per_period: Decimal
    contribution_timing: str
    total_contributions: Decimal
    future_value: Decimal
    interest_earned: Decimal
    periods: int


@dataclass(frozen=True, slots=True)
class SimpleInterestResult:
    """Simple-interest total and its interest component."""

    principal: Decimal
    annual_rate_percent: Decimal
    years: Decimal
    interest_earned: Decimal
    future_value: Decimal


@dataclass(frozen=True, slots=True)
class SalesTaxResult:
    """Subtotal, tax amount, and tax-inclusive total."""

    subtotal: Decimal
    tax_rate_percent: Decimal
    tax_amount: Decimal
    total: Decimal


@dataclass(frozen=True, slots=True)
class DiscountResult:
    """Price before and after a percentage discount."""

    original_price: Decimal
    discount_percent: Decimal
    discount_amount: Decimal
    final_price: Decimal


@dataclass(frozen=True, slots=True)
class TipResult:
    """Tip and bill split, with the per-person amount rounded to cents."""

    bill: Decimal
    tip_percent: Decimal
    tip_amount: Decimal
    total: Decimal
    people: int
    per_person: Decimal


def _loan_payment_amount(
    principal: Decimal, annual_rate_percent: Decimal, term_months: int
) -> Decimal:
    """Calculate one scheduled monthly installment, rounded to cents."""
    try:
        with localcontext(DECIMAL_CONTEXT) as context:
            # Guard digits limit accumulated rounding over at most 1,200 terms.
            context.prec += 15
            monthly_rate = annual_rate_percent / Decimal(1200)
            # Sum the discounted payments by Horner's rule. Unlike the closed
            # form, this never subtracts nearly equal growth factors. If the
            # rate is too small to affect 1 + rate, it naturally tends to n.
            discount = Decimal(1) / (Decimal(1) + monthly_rate)
            annuity = Decimal(0)
            for _ in range(term_months):
                annuity = (annuity + 1) * discount
            unrounded = principal / annuity
            zero_rate_payment = principal / Decimal(term_months)
        # Rounding in the recurrence must not make a positive-rate payment
        # lower than the corresponding zero-rate payment.
        return max(money(unrounded), money(zero_rate_payment), CENT)
    except DecimalException as error:
        raise CalculatorError("overflow") from error


def monthly_loan_payment(
    principal: Numeric, annual_rate_percent: Numeric, term_months: int
) -> Decimal:
    """Return the fixed monthly payment for a fully amortizing loan.

    The annual nominal rate is divided by 12. The term must be 1–1,200
    months; the result is rounded to cents using half-up rounding.
    """
    amount = money(
        decimal_input(principal, "principal", minimum=0, minimum_exclusive=True)
    )
    if amount.is_zero():
        raise CalculatorError(
            "calculator_input", parameter="principal", expected="at least one cent"
        )
    rate = decimal_input(annual_rate_percent, "annual_rate_percent", minimum=0)
    months = integer_input(
        term_months, "term_months", minimum=1, maximum=MAX_LOAN_TERM_MONTHS
    )
    return _loan_payment_amount(amount, rate, months)


def loan_amortization(
    principal: Numeric,
    annual_rate_percent: Numeric,
    term_months: int,
    *,
    extra_monthly_payment: Numeric = 0,
) -> LoanSummary:
    """Calculate a cents-rounded monthly loan schedule.

    Interest is rounded to cents each month before principal is applied. The
    final installment is adjusted to the exact remaining balance plus that
    month's interest; an optional extra payment is applied every month. ``payments_made``
    can therefore be less than ``term_months``.
    """
    amount = money(
        decimal_input(principal, "principal", minimum=0, minimum_exclusive=True)
    )
    if amount.is_zero():
        raise CalculatorError(
            "calculator_input", parameter="principal", expected="at least one cent"
        )
    rate = decimal_input(annual_rate_percent, "annual_rate_percent", minimum=0)
    months = integer_input(
        term_months, "term_months", minimum=1, maximum=MAX_LOAN_TERM_MONTHS
    )
    extra = money(
        decimal_input(extra_monthly_payment, "extra_monthly_payment", minimum=0)
    )
    monthly_payment = _loan_payment_amount(amount, rate, months)
    with localcontext(DECIMAL_CONTEXT):
        monthly_rate = rate / Decimal(1200)
        balance = amount
        schedule: list[LoanPayment] = []
        try:
            for period in range(1, months + 1):
                interest = money(balance * monthly_rate)
                amount_due = balance + interest
                payment = (
                    amount_due
                    if period == months
                    else min(monthly_payment + extra, amount_due)
                )
                if payment <= interest:
                    raise CalculatorError(
                        "calculator_input",
                        parameter="annual_rate_percent",
                        expected="a payment greater than the accrued interest",
                    )
                principal_paid = money(payment - interest)
                balance = money(max(Decimal(0), balance - principal_paid))
                if balance.is_zero():
                    principal_paid = money(
                        amount - sum(row.principal for row in schedule)
                    )
                    payment = money(principal_paid + interest)
                schedule.append(
                    LoanPayment(
                        period=period,
                        payment=payment,
                        principal=principal_paid,
                        interest=interest,
                        balance=balance,
                    )
                )
                if balance.is_zero() and period < months:
                    break
        except DecimalException as error:
            raise CalculatorError("overflow") from error

        total_paid = money(sum((row.payment for row in schedule), Decimal(0)))
        total_interest = money(sum((row.interest for row in schedule), Decimal(0)))
    return LoanSummary(
        principal=amount,
        annual_rate_percent=rate,
        term_months=months,
        monthly_payment=monthly_payment,
        extra_monthly_payment=extra,
        total_paid=total_paid,
        total_interest=total_interest,
        payments_made=len(schedule),
        schedule=tuple(schedule),
    )


def compound_interest(
    principal: Numeric,
    annual_rate_percent: Numeric,
    years: int,
    *,
    compounds_per_year: int = 12,
    contribution_per_period: Numeric = 0,
    contribution_timing: Literal["beginning", "end"] = "end",
) -> CompoundInterestResult:
    """Project compound growth with optional equal periodic contributions.

    ``contribution_per_period`` is deposited once per compounding period.
    Contributions at the beginning of a period earn interest immediately;
    end-of-period deposits do not. Rates are non-negative and all monetary
    inputs and outputs are rounded to cents.
    """
    initial = money(decimal_input(principal, "principal", minimum=0))
    rate = decimal_input(annual_rate_percent, "annual_rate_percent", minimum=0)
    year_count = integer_input(years, "years", minimum=0, maximum=10_000)
    frequency = integer_input(
        compounds_per_year, "compounds_per_year", minimum=1, maximum=365
    )
    contribution = money(
        decimal_input(contribution_per_period, "contribution_per_period", minimum=0)
    )
    if contribution_timing not in ("beginning", "end"):
        raise CalculatorError(
            "calculator_input",
            parameter="contribution_timing",
            expected="'beginning' or 'end'",
        )
    periods = year_count * frequency
    if periods > MAX_COMPOUNDING_PERIODS:
        raise CalculatorError(
            "calculator_input",
            parameter="years",
            expected=f"at most {MAX_COMPOUNDING_PERIODS} total periods",
        )

    try:
        with localcontext(DECIMAL_CONTEXT):
            periodic_rate = rate / Decimal(100 * frequency)
            growth_factor = Decimal(1) + periodic_rate
            balance = initial
            for _ in range(periods):
                if contribution_timing == "beginning":
                    balance += contribution
                balance *= growth_factor
                if contribution_timing == "end":
                    balance += contribution
            future_value = money(balance)
            total_contributions = money(contribution * periods)
            interest_earned = money(future_value - initial - total_contributions)
    except DecimalException as error:
        raise CalculatorError("overflow") from error
    return CompoundInterestResult(
        principal=initial,
        annual_rate_percent=rate,
        years=year_count,
        compounds_per_year=frequency,
        contribution_per_period=contribution,
        contribution_timing=contribution_timing,
        total_contributions=total_contributions,
        future_value=future_value,
        interest_earned=interest_earned,
        periods=periods,
    )


def simple_interest(
    principal: Numeric, annual_rate_percent: Numeric, years: Numeric
) -> SimpleInterestResult:
    """Calculate simple interest ``principal × rate × time`` (annual rate %)."""
    initial = money(decimal_input(principal, "principal", minimum=0))
    rate = decimal_input(annual_rate_percent, "annual_rate_percent", minimum=0)
    duration = decimal_input(years, "years", minimum=0)
    try:
        with localcontext(DECIMAL_CONTEXT):
            future_value = money(initial * (Decimal(1) + rate * duration / 100))
            interest_earned = money(future_value - initial)
    except DecimalException as error:
        raise CalculatorError("overflow") from error
    return SimpleInterestResult(
        principal=initial,
        annual_rate_percent=rate,
        years=duration,
        interest_earned=interest_earned,
        future_value=future_value,
    )


def calculate_sales_tax(subtotal: Numeric, tax_rate_percent: Numeric) -> SalesTaxResult:
    """Apply a percentage sales tax to a pre-tax subtotal."""
    amount = money(decimal_input(subtotal, "subtotal", minimum=0))
    rate = decimal_input(tax_rate_percent, "tax_rate_percent", minimum=0)
    try:
        with localcontext(DECIMAL_CONTEXT):
            tax = money(amount * rate / 100)
            total = money(amount + tax)
    except DecimalException as error:
        raise CalculatorError("overflow") from error
    return SalesTaxResult(amount, rate, tax, total)


def calculate_discount(price: Numeric, discount_percent: Numeric) -> DiscountResult:
    """Apply a percentage discount from 0% through 100%."""
    amount = money(decimal_input(price, "price", minimum=0))
    rate = decimal_input(discount_percent, "discount_percent", minimum=0, maximum=100)
    with localcontext(DECIMAL_CONTEXT):
        discount = money(amount * rate / 100)
        final_price = money(amount - discount)
    return DiscountResult(amount, rate, discount, final_price)


def calculate_tip(bill: Numeric, tip_percent: Numeric, *, people: int = 1) -> TipResult:
    """Calculate a tip, the total bill, and an equal cents-rounded split."""
    amount = money(decimal_input(bill, "bill", minimum=0))
    rate = decimal_input(tip_percent, "tip_percent", minimum=0)
    party_size = integer_input(people, "people", minimum=1, maximum=100_000)
    try:
        with localcontext(DECIMAL_CONTEXT):
            tip = money(amount * rate / 100)
            total = money(amount + tip)
            per_person = money(total / party_size)
    except DecimalException as error:
        raise CalculatorError("overflow") from error
    return TipResult(amount, rate, tip, total, party_size, per_person)
