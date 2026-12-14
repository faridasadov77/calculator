"""JSON command-line interface for the offline calculator toolkit."""

import argparse
import json
import re
import sys
from dataclasses import asdict, is_dataclass
from datetime import date, time
from decimal import Decimal, InvalidOperation
from typing import Any, NoReturn, Sequence, TextIO

from .dates import add_date_interval, age_on, days_between
from .errors import CalculatorError
from .finance import (
    calculate_discount,
    calculate_sales_tax,
    calculate_tip,
    compound_interest,
    loan_amortization,
    simple_interest,
)
from .geometry import circle_properties, triangle_properties
from .health import body_mass_index, estimate_calorie_needs
from .times import time_duration
from .utilities import (
    calculate_fuel_cost,
    generate_password,
    random_integers,
    subnet_info,
)


def _decimal_argument(value: str) -> Decimal:
    """Parse a finite decimal for argparse, reporting ordinary input errors."""
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise argparse.ArgumentTypeError("must be a finite decimal number") from None
    if not number.is_finite():
        raise argparse.ArgumentTypeError("must be a finite decimal number")
    return number


def _date_argument(value: str) -> date:
    """Parse a strictly formatted ISO date across supported Python versions."""
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
        raise argparse.ArgumentTypeError("date must use YYYY-MM-DD format")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError("date must use YYYY-MM-DD format") from None


def _time_argument(value: str) -> time:
    """Parse an ISO 8601 wall-clock time for the duration CLI."""
    try:
        return time.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError("time must use HH:MM[:SS] format") from None


class _ParserExit(Exception):
    """Internal signal used to turn argparse exits into integer return values."""

    def __init__(self, status: int) -> None:
        self.status = status


class _ToolsArgumentParser(argparse.ArgumentParser):
    """Argument parser whose output is capturable by :func:`main`."""

    def __init__(
        self,
        *args: Any,
        stdout: TextIO | None = None,
        stderr: TextIO | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.output = sys.stdout if stdout is None else stdout
        self.errors = sys.stderr if stderr is None else stderr

    def _print_message(self, message: str, file: Any = None) -> None:
        if not message:
            return
        target = (
            self.output
            if file is sys.stdout
            else self.errors
            if file is sys.stderr
            else file
        )
        if target is not None:
            target.write(message)

    def exit(self, status: int = 0, message: str | None = None) -> NoReturn:
        if message:
            target = self.output if status == 0 else self.errors
            self._print_message(message, target)
        raise _ParserExit(status)

    def error(self, message: str) -> NoReturn:
        self.print_usage(self.errors)
        self.exit(2, f"{self.prog}: error: {message}\n")


def _parser(
    *, stdout: TextIO | None = None, stderr: TextIO | None = None
) -> argparse.ArgumentParser:
    parser = _ToolsArgumentParser(
        prog="calculator-tools",
        description="Offline calculators for finance, health, dates/times, geometry, and utilities. Output is JSON.",
        stdout=stdout,
        stderr=stderr,
    )
    commands = parser.add_subparsers(dest="command", required=True)

    loan = commands.add_parser("loan", help="monthly loan payment and amortization")
    loan.add_argument("principal", type=_decimal_argument)
    loan.add_argument("annual_rate_percent", type=_decimal_argument)
    loan.add_argument("term_months", type=int)
    loan.add_argument(
        "--extra-monthly-payment", type=_decimal_argument, default=Decimal(0)
    )
    loan.add_argument(
        "--schedule", action="store_true", help="include every payment row"
    )

    compound = commands.add_parser(
        "compound", help="compound growth with periodic deposits"
    )
    compound.add_argument("principal", type=_decimal_argument)
    compound.add_argument("annual_rate_percent", type=_decimal_argument)
    compound.add_argument("years", type=int)
    compound.add_argument("--compounds-per-year", type=int, default=12)
    compound.add_argument(
        "--contribution-per-period", type=_decimal_argument, default=Decimal(0)
    )
    compound.add_argument("--timing", choices=("beginning", "end"), default="end")

    simple = commands.add_parser("simple-interest", help="simple-interest projection")
    simple.add_argument("principal", type=_decimal_argument)
    simple.add_argument("annual_rate_percent", type=_decimal_argument)
    simple.add_argument("years", type=_decimal_argument)

    sales_tax = commands.add_parser("sales-tax", help="tax-inclusive price")
    sales_tax.add_argument("subtotal", type=_decimal_argument)
    sales_tax.add_argument("tax_rate_percent", type=_decimal_argument)

    discount = commands.add_parser("discount", help="discounted price")
    discount.add_argument("price", type=_decimal_argument)
    discount.add_argument("discount_percent", type=_decimal_argument)

    tip = commands.add_parser("tip", help="tip and equal bill split")
    tip.add_argument("bill", type=_decimal_argument)
    tip.add_argument("tip_percent", type=_decimal_argument)
    tip.add_argument("--people", type=int, default=1)

    bmi = commands.add_parser("bmi", help="BMI and healthy weight range")
    bmi.add_argument("weight_kg", type=_decimal_argument)
    bmi.add_argument("height_m", type=_decimal_argument)

    calories = commands.add_parser("calories", help="BMR and daily calorie estimate")
    calories.add_argument("weight_kg", type=_decimal_argument)
    calories.add_argument("height_cm", type=_decimal_argument)
    calories.add_argument("age_years", type=int)
    calories.add_argument("sex", choices=("female", "male"))
    calories.add_argument(
        "activity_level",
        choices=("sedentary", "light", "moderate", "active", "very_active"),
    )

    age = commands.add_parser("age", help="calendar age on an optional reference date")
    age.add_argument("birth_date", type=_date_argument)
    age.add_argument("--as-of", type=_date_argument)

    difference = commands.add_parser(
        "days-between", help="signed elapsed days between dates"
    )
    difference.add_argument("start", type=_date_argument)
    difference.add_argument("end", type=_date_argument)

    duration = commands.add_parser(
        "time-duration", help="elapsed time between clock readings"
    )
    duration.add_argument("start", type=_time_argument)
    duration.add_argument("end", type=_time_argument)
    duration.add_argument(
        "--overnight", action="store_true", help="allow crossing midnight"
    )

    date_add = commands.add_parser(
        "date-add", help="add calendar and elapsed-day offsets"
    )
    date_add.add_argument("value", type=_date_argument)
    date_add.add_argument("--years", type=int, default=0)
    date_add.add_argument("--months", type=int, default=0)
    date_add.add_argument("--weeks", type=int, default=0)
    date_add.add_argument("--days", type=int, default=0)

    circle = commands.add_parser(
        "circle", help="circle diameter, circumference, and area"
    )
    circle.add_argument("radius", type=_decimal_argument)

    triangle = commands.add_parser("triangle", help="triangle perimeter and Heron area")
    triangle.add_argument("side_a", type=_decimal_argument)
    triangle.add_argument("side_b", type=_decimal_argument)
    triangle.add_argument("side_c", type=_decimal_argument)

    fuel = commands.add_parser("fuel", help="trip fuel use and cost estimate")
    fuel.add_argument("distance_km", type=_decimal_argument)
    fuel.add_argument("consumption_l_per_100km", type=_decimal_argument)
    fuel.add_argument("price_per_liter", type=_decimal_argument)

    subnet = commands.add_parser("subnet", help="IPv4/IPv6 CIDR details")
    subnet.add_argument("address")
    subnet.add_argument("--strict", action="store_true")

    password = commands.add_parser("password", help="secure local password generation")
    password.add_argument("--length", type=int, default=20)
    password.add_argument("--no-lowercase", action="store_true")
    password.add_argument("--no-uppercase", action="store_true")
    password.add_argument("--no-digits", action="store_true")
    password.add_argument("--symbols", action="store_true")

    random = commands.add_parser(
        "random", help="secure inclusive-range integer generation"
    )
    random.add_argument("minimum", type=int)
    random.add_argument("maximum", type=int)
    random.add_argument("--count", type=int, default=1)
    for child in commands.choices.values():
        setattr(child, "output", parser.output)
        setattr(child, "errors", parser.errors)
    return parser


def _dispatch(args: argparse.Namespace) -> object:
    """Call one public calculator function for a parsed subcommand."""
    if args.command == "loan":
        result = loan_amortization(
            args.principal,
            args.annual_rate_percent,
            args.term_months,
            extra_monthly_payment=args.extra_monthly_payment,
        )
        rendered = asdict(result)
        if not args.schedule:
            rendered.pop("schedule")
        return rendered
    if args.command == "compound":
        return compound_interest(
            args.principal,
            args.annual_rate_percent,
            args.years,
            compounds_per_year=args.compounds_per_year,
            contribution_per_period=args.contribution_per_period,
            contribution_timing=args.timing,
        )
    if args.command == "simple-interest":
        return simple_interest(args.principal, args.annual_rate_percent, args.years)
    if args.command == "sales-tax":
        return calculate_sales_tax(args.subtotal, args.tax_rate_percent)
    if args.command == "discount":
        return calculate_discount(args.price, args.discount_percent)
    if args.command == "tip":
        return calculate_tip(args.bill, args.tip_percent, people=args.people)
    if args.command == "bmi":
        return body_mass_index(args.weight_kg, args.height_m)
    if args.command == "calories":
        return estimate_calorie_needs(
            args.weight_kg,
            args.height_cm,
            args.age_years,
            args.sex,
            args.activity_level,
        )
    if args.command == "age":
        return age_on(args.birth_date, args.as_of)
    if args.command == "days-between":
        return {"days": days_between(args.start, args.end)}
    if args.command == "time-duration":
        return time_duration(args.start, args.end, overnight=args.overnight)
    if args.command == "date-add":
        return {
            "date": add_date_interval(
                args.value,
                years=args.years,
                months=args.months,
                weeks=args.weeks,
                days=args.days,
            )
        }
    if args.command == "circle":
        return circle_properties(args.radius)
    if args.command == "triangle":
        return triangle_properties(args.side_a, args.side_b, args.side_c)
    if args.command == "fuel":
        return calculate_fuel_cost(
            args.distance_km,
            args.consumption_l_per_100km,
            args.price_per_liter,
        )
    if args.command == "subnet":
        return subnet_info(args.address, strict=args.strict)
    if args.command == "password":
        return generate_password(
            args.length,
            lowercase=not args.no_lowercase,
            uppercase=not args.no_uppercase,
            digits=not args.no_digits,
            symbols=args.symbols,
        )
    if args.command == "random":
        return {"values": random_integers(args.minimum, args.maximum, count=args.count)}
    raise AssertionError(f"unhandled calculator tool: {args.command}")


def _json_default(value: object) -> str:
    """Encode Decimal and date values as lossless, portable JSON strings."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(f"unsupported JSON value: {type(value).__name__}")


def main(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """Run ``calculator-tools`` and return an exit status instead of exiting."""
    output = sys.stdout if stdout is None else stdout
    errors = sys.stderr if stderr is None else stderr
    parser = _parser(stdout=output, stderr=errors)
    try:
        args = parser.parse_args(argv)
    except _ParserExit as exit_signal:
        return exit_signal.status
    try:
        result = _dispatch(args)
        if is_dataclass(result) and not isinstance(result, type):
            result = asdict(result)
        print(
            json.dumps(result, default=_json_default, ensure_ascii=False, indent=2),
            file=output,
        )
    except CalculatorError as error:
        record = {
            "error": {
                "code": error.code,
                "message": error.localized("en"),
                "details": error.details,
            }
        }
        print(json.dumps(record, ensure_ascii=False, indent=2), file=errors)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
