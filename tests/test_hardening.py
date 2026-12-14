"""Regression tests for numerical guards, parser hardening, diagnostics and ans.

Each test corresponds to a concrete weakness fixed after the 0.2.0 review:
silent arithmetic underflow, meaningless huge-angle trig, display fallback
contradicting snapped roots, tangent poles, lenient hand-built to_rpn input,
stdout pollution in non-interactive CLI modes, batch whitespace length drift,
missing English separator hints, lack of source offsets, and no ans binding.
"""

import io
import math
from decimal import Decimal, localcontext
from typing import Callable, cast
from unittest.mock import patch

import pytest

import faridasadov_calculator.core as core
import faridasadov_calculator.functions as functions
from faridasadov_calculator import (
    CONSTANTS,
    FUNCTIONS,
    AmbiguousNumberError,
    CalculatorError,
    NumberStyle,
    Token,
    TokenType,
    eval_rpn,
    evaluate_expression,
    main,
    to_rpn,
    tokenize,
)
from faridasadov_calculator.cli import (
    _caret_lines,
    _display_result,
    _format_result,
    _print_diagnostic,
)
from faridasadov_calculator.core import (
    MAX_EXACT_TRIG_MULTIPLE,
    MAX_EXPRESSION_LENGTH,
    evaluate_display,
    evaluate_for_display,
)
from faridasadov_calculator.number import DECIMAL_CONTEXT


def test_decimal_cli_format_preserves_significant_digits_without_context_rounding() -> (
    None
):
    value = Decimal("1.23456789012345678901234567890123456789012345678901E-400")
    assert (
        _format_result(value)
        == "1.23456789012345678901234567890123456789012345678901e-400"
    )
    assert _format_result(Decimal("1E+400")) == "1e+400"
    assert _format_result(Decimal("-0")) == "0"


class TestDecimalFallbackDispatch:
    def test_numeric_validation_and_named_values(self) -> None:
        assert core._checked(Decimal("2.5")) == Decimal("2.5")
        with pytest.raises(CalculatorError, match="çok büyük"):
            core._checked(Decimal("Infinity"))
        with pytest.raises(CalculatorError) as error:
            core._check_decimal_result(Decimal(0), nonzero_inputs=True)
        assert error.value.code == "underflow"
        assert core._check_decimal_result(Decimal(0), nonzero_inputs=False) == 0

        assert evaluate_expression("ans", names={"ans": Decimal("1e-400")}) == Decimal(
            "1e-400"
        )
        assert evaluate_expression("ans", names={"ans": 5e-324}) == Decimal("5e-324")
        assert evaluate_expression("ans", names={"ans": 0}) == 0.0
        for invalid in (True, "2", Decimal("Infinity"), float("inf")):
            with pytest.raises(CalculatorError) as error:
                evaluate_expression(
                    "ans", names=cast(dict[str, float | Decimal], {"ans": invalid})
                )
            assert error.value.code == "invalid_name_value"

        large_integer = evaluate_expression("ans", names={"ans": 10**400})
        assert isinstance(large_integer, Decimal)
        assert large_integer.adjusted() == 400

    def test_float_operations_fall_back_on_extremes(self) -> None:
        assert core.OPERATORS["*"](1e200, 1e200) == Decimal("1e400")
        assert core.OPERATORS["*"](5e-324, 1.0) == Decimal("5e-324")
        assert core.OPERATORS["+"](1e308, 1e308) == Decimal("2e308")
        assert core.OPERATORS["+"](5e-324, 0.0) == Decimal("5e-324")
        assert core.OPERATORS["+"](1e308, -1e308) == 0.0
        assert core.OPERATORS["-"](5e-324, 0.0) == Decimal("5e-324")
        assert core.OPERATORS["-"](1e308, -1e308) == Decimal("2e308")
        assert core.OPERATORS["/"](1e308, 1e-308) == Decimal("1e616")
        assert core.OPERATORS["/"](1e-300, 1e300) == Decimal("1e-600")
        assert core.OPERATORS["%"](Decimal(-5), Decimal(3)) == Decimal(1)
        with pytest.raises(CalculatorError) as error:
            core.OPERATORS["%"](Decimal(5), Decimal(0))
        assert error.value.code == "division_zero"

    def test_power_decimal_fallback_domains_and_ranges(self) -> None:
        assert core.OPERATORS["**"](10.0, 400.0) == Decimal("1e400")
        assert core.OPERATORS["**"](0.5, 2000.0) == Decimal(
            "8.7098098162172166755761954947788722958591037427054E-603"
        )
        with pytest.raises(CalculatorError) as error:
            core.OPERATORS["**"](Decimal(0), Decimal(-1))
        assert error.value.code == "zero_power"
        with pytest.raises(CalculatorError) as error:
            core.OPERATORS["**"](Decimal(-1), Decimal("0.5"))
        assert error.value.code == "complex_power"
        with pytest.raises(CalculatorError) as error:
            core.OPERATORS["**"](Decimal("1e999999999"), Decimal(2))
        assert error.value.code == "overflow"

    def test_decimal_function_paths_and_trig_display(self) -> None:
        tiny = Decimal("1e-400")
        assert core._FUNCTIONS["sin"](tiny) > 0  # type: ignore[operator]
        assert core._FUNCTIONS["cos"](tiny) == Decimal(1)
        assert core._FUNCTIONS["tan"](tiny) > 0  # type: ignore[operator]
        assert abs(
            cast(Decimal, core._FUNCTIONS["sin"](Decimal("0.25")))
            - Decimal(str(math.sin(0.25)))
        ) < Decimal("1e-15")
        assert abs(
            cast(Decimal, core._FUNCTIONS["cos"](Decimal("0.25")))
            - Decimal(str(math.cos(0.25)))
        ) < Decimal("1e-15")
        assert abs(
            cast(Decimal, core._FUNCTIONS["tan"](Decimal("0.25")))
            - Decimal(str(math.tan(0.25)))
        ) < Decimal("1e-15")
        assert core._FUNCTIONS["sqrt"](tiny) == Decimal("1e-200")
        assert core._FUNCTIONS["cbrt"](Decimal(0)) == 0
        assert core._FUNCTIONS["cbrt"](Decimal(-8)) == Decimal(-2)
        assert core._FUNCTIONS["log"](Decimal("1e-400")) == Decimal(-400)
        assert core._FUNCTIONS["log2"](Decimal(2)) == Decimal(1)
        assert core._FUNCTIONS["ln"](Decimal(1)) == Decimal(0)
        for function_name, expected in (
            ("asin", math.asin(0.5)),
            ("acos", math.acos(0.5)),
            ("atan", math.atan(0.5)),
        ):
            assert abs(
                cast(Decimal, core._FUNCTIONS[function_name](Decimal("0.5")))
                - Decimal(str(expected))
            ) < Decimal("1e-15")
        assert core._FUNCTIONS["exp"](Decimal(-1000)) > 0  # type: ignore[operator]
        assert isinstance(core._FUNCTIONS["exp"](1000.0), Decimal)
        assert isinstance(core._FUNCTIONS["exp"](-1000.0), Decimal)
        for name in ("floor", "ceil", "round", "trunc", "abs"):
            assert isinstance(core._FUNCTIONS[name](Decimal("1.25")), Decimal)
        decimal_pi = cast(Decimal, core._constant_value("pi", DECIMAL_CONTEXT.prec))
        with localcontext(DECIMAL_CONTEXT):
            decimal_half_pi = decimal_pi / 2
            decimal_two_pi = decimal_pi * 2
            decimal_three_half_pi = decimal_half_pi * 3
            neg_decimal_pi = -decimal_pi
            neg_decimal_half_pi = -decimal_half_pi
        # sin: exact zero only at integer multiples of pi
        assert core._display_trig("sin", decimal_pi, Decimal("1e-16")) == 0
        assert core._display_trig("sin", decimal_two_pi, Decimal("1e-16")) == 0
        assert core._display_trig("sin", neg_decimal_pi, Decimal("1e-16")) == 0
        assert core._display_trig("sin", decimal_half_pi, Decimal("0.999")) == Decimal(
            "0.999"
        )
        # cos: exact zero only at odd multiples of pi/2
        assert core._display_trig("cos", decimal_half_pi, Decimal("1e-16")) == 0
        assert core._display_trig("cos", decimal_three_half_pi, Decimal("1e-16")) == 0
        assert core._display_trig("cos", decimal_pi, Decimal("-0.999")) == Decimal(
            "-0.999"
        )
        assert core._display_trig("cos", decimal_two_pi, Decimal("0.999")) == Decimal(
            "0.999"
        )
        # tan: pole at odd multiples of pi/2, zero at integer multiples of pi
        with pytest.raises(CalculatorError) as error:
            core._display_trig("tan", decimal_half_pi, Decimal("1e16"))
        assert error.value.code == "tan_pole"
        with pytest.raises(CalculatorError) as error:
            core._display_trig("tan", decimal_three_half_pi, Decimal("1e16"))
        assert error.value.code == "tan_pole"
        with pytest.raises(CalculatorError) as error:
            core._display_trig("tan", neg_decimal_half_pi, Decimal("1e16"))
        assert error.value.code == "tan_pole"
        assert core._display_trig("tan", decimal_pi, Decimal("1e-16")) == 0
        assert core._display_trig("tan", decimal_two_pi, Decimal("1e-16")) == 0
        # Non-multiple stays untouched.
        assert core._display_trig("sin", Decimal("0.25"), Decimal("0.2")) == Decimal(
            "0.2"
        )
        # Huge short-digit argument must not be mis-snapped as a pi multiple.
        huge = Decimal("2e54")
        assert core._display_trig("sin", huge, Decimal("0.12345")) == Decimal("0.12345")
        assert core._display_trig("cos", huge, Decimal("0.12345")) == Decimal("0.12345")
        with pytest.raises(CalculatorError) as error:
            core._check_angle(1e20)
        assert error.value.code == "trig_precision"


class TestUnderflowGuards:
    @pytest.mark.parametrize(
        ("expression", "expected"),
        [
            ("1e-300 * 1e-300", Decimal("1e-600")),
            ("-1e-200 * 1e-200", Decimal("-1e-400")),
            ("1e-300 / 1e300", Decimal("1e-600")),
            ("10 ** -400", Decimal("1e-400")),
            (
                "0.5 ** 2000",
                Decimal("8.7098098162172166755761954947788722958591037427054E-603"),
            ),
            ("(-1e-200) ** 3", Decimal("-1e-600")),
            (
                "exp(-1000)",
                Decimal("5.0759588975494567652918094795743369193055992828928E-435"),
            ),
        ],
    )
    def test_tiny_results_are_preserved(
        self, expression: str, expected: Decimal
    ) -> None:
        assert evaluate_expression(expression) == expected

    def test_tiny_denominator_reciprocal_is_preserved(self) -> None:
        assert evaluate_expression("1 / (1e-300 * 1e-300)") == Decimal("1e600")

    @pytest.mark.parametrize(
        "expression",
        [
            "0 * 1e-300",
            "1e-300 * 0",
            "0 / 1e300",
            "0 ** 5",
            "(-0) ** 3",
            "1e-300 - 1e-300",
        ],
    )
    def test_exact_zero_results_do_not_raise_underflow(self, expression: str) -> None:
        assert evaluate_expression(expression) == 0.0

    def test_subnormal_survives_identity_operations(self) -> None:
        tiny = evaluate_expression("5e-324")
        assert tiny == Decimal("5e-324")
        assert evaluate_expression("5e-324 * 1") == tiny
        assert evaluate_expression("5e-324 / 1") == tiny

    def test_display_exact_root_remains_zero(self) -> None:
        assert evaluate_expression("1e-320 * sin(pi)") == Decimal(
            "1.2246467991473532E-336"
        )
        assert evaluate_for_display("1e-320 * sin(pi)") == 0.0


class TestTrigGuardsAndDisplayCoherence:
    @pytest.mark.parametrize("func", ["sin", "cos", "tan"])
    @pytest.mark.parametrize("argument", ["1e20", "2 ** 54", "-(2 ** 54)"])
    def test_angle_with_ulp_at_least_pi_is_rejected(
        self, func: str, argument: str
    ) -> None:
        with pytest.raises(CalculatorError) as error:
            evaluate_expression(f"{func}({argument})")
        assert error.value.code == "trig_precision"

    def test_angle_below_pi_ulp_still_evaluates_and_atan_is_unbounded(self) -> None:
        # At 2**53 the float spacing is 2.0 < pi; at 2**54 it is 4.0 > pi.
        assert evaluate_expression("sin(2 ** 53)") == math.sin(float(2**53))
        assert evaluate_expression("atan(1e20)") == math.atan(1e20)

    def test_display_division_by_snapped_zero_matches_sin_pi_minus_pi(self) -> None:
        raw = evaluate_expression("1 / sin(pi)")
        assert math.isfinite(raw)  # type: ignore[arg-type]
        for expression in ("1 / sin(pi)", "1 / sin(pi - pi)"):
            with pytest.raises(CalculatorError) as error:
                evaluate_for_display(expression)
            assert error.value.code == "division_zero"

    def test_raw_mode_keeps_ieee_results_for_snapped_roots_and_poles(self) -> None:
        assert evaluate_for_display("sin(pi)") == 0.0
        assert evaluate_expression("sin(pi)") == math.sin(math.pi)
        assert math.isfinite(evaluate_expression("tan(pi/2)"))  # type: ignore[arg-type]

    def test_display_tangent_pole_multiple_bound(self) -> None:
        half_pi = math.pi / 2
        inside = (MAX_EXACT_TRIG_MULTIPLE - 1) * half_pi  # odd, within bound
        with pytest.raises(CalculatorError) as error:
            eval_rpn([inside, "tan"], display_roots=True)
        assert error.value.code == "tan_pole"
        outside = (MAX_EXACT_TRIG_MULTIPLE + 1) * half_pi  # odd, beyond bound
        assert eval_rpn([outside, "tan"], display_roots=True) == math.tan(outside)

    def test_display_root_multiple_bound(self) -> None:
        inside = MAX_EXACT_TRIG_MULTIPLE * math.pi
        outside = (MAX_EXACT_TRIG_MULTIPLE + 1) * math.pi
        assert eval_rpn([inside, "sin"], display_roots=True) == 0.0
        assert eval_rpn([outside, "sin"], display_roots=True) == math.sin(outside)

    def test_raw_error_is_retained_when_display_also_fails(self) -> None:
        with pytest.raises(CalculatorError) as error:
            evaluate_for_display("sqrt(-1) * sin(pi)")
        assert error.value.code == "sqrt_domain"
        assert error.value.__cause__ is None

    def test_precomputed_raw_result_is_verified_for_trig(self) -> None:
        raw = evaluate_expression("sin(pi) + 2")
        with patch(
            "faridasadov_calculator.evaluator.eval_rpn", wraps=eval_rpn
        ) as evaluator:
            assert evaluate_display("sin(pi) + 2", NumberStyle.AUTO, raw) == 2.0
        assert evaluator.call_count == 2

    def test_display_result_helper_parses_once(self) -> None:
        raw = evaluate_expression("cos(pi/2) + 3")
        with patch(
            "faridasadov_calculator.evaluator.tokenize", wraps=tokenize
        ) as parser:
            assert _display_result("cos(pi/2) + 3", raw, NumberStyle.AUTO) == "3"
        parser.assert_called_once()


class TestToRpnHardening:
    def test_constants_mapping_is_read_only(self) -> None:
        mutable = cast(dict[str, float], CONSTANTS)
        with pytest.raises(TypeError):
            mutable["phi"] = 1.618

    @pytest.mark.parametrize("op", ["@@", "^", "**="])
    def test_unknown_operator_rejected_before_rpn(self, op: str) -> None:
        tokens = [
            Token(TokenType.NUMBER, 1.0),
            Token(TokenType.OPERATOR, op, position=3),
            Token(TokenType.NUMBER, 2.0),
        ]
        with pytest.raises(CalculatorError) as error:
            to_rpn(tokens)
        assert error.value.code == "invalid_expression"
        assert error.value.position == 3

    def test_unknown_function_token_rejected(self) -> None:
        tokens = [
            Token(TokenType.FUNCTION, "mystery", position=1),
            Token(TokenType.LPAREN, "("),
            Token(TokenType.NUMBER, 1.0),
            Token(TokenType.RPAREN, ")"),
        ]
        with pytest.raises(CalculatorError) as error:
            to_rpn(tokens)
        assert error.value.code == "unknown_name"
        assert error.value.position == 1

    @pytest.mark.parametrize("tail", [[], [Token(TokenType.NUMBER, 4.0)]])
    def test_function_token_without_open_paren_rejected(
        self, tail: list[Token]
    ) -> None:
        with pytest.raises(CalculatorError) as error:
            to_rpn([Token(TokenType.FUNCTION, "sqrt", position=0), *tail])
        assert error.value.code == "function_parenthesis"

    @pytest.mark.parametrize("bad", ["3", True, None])
    def test_non_numeric_number_token_rejected(self, bad: object) -> None:
        token = Token(TokenType.NUMBER, cast(float, bad), position=4)
        with pytest.raises(CalculatorError) as error:
            to_rpn([token])
        assert error.value.code == "invalid_expression"
        assert error.value.position == 4

    def test_huge_int_number_token_reports_overflow(self) -> None:
        with pytest.raises(CalculatorError) as error:
            to_rpn([Token(TokenType.NUMBER, cast(float, 10**400))])
        assert error.value.code == "overflow"

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_non_finite_number_token_rejected(self, bad: float) -> None:
        with pytest.raises(CalculatorError) as error:
            to_rpn([Token(TokenType.NUMBER, bad)])
        assert error.value.code == "invalid_expression"

    def test_paren_and_unary_tokens_follow_type_not_stale_text(self) -> None:
        tokens = [
            Token(TokenType.UNARY_MINUS, "+"),
            Token(TokenType.LPAREN, "not-a-paren"),
            Token(TokenType.NUMBER, 3),
            Token(TokenType.RPAREN, "not-a-paren"),
        ]
        rpn = to_rpn(tokens)
        assert rpn == [3.0, "u-"]
        assert eval_rpn(rpn) == -3.0


class TestNewFunctionsAndNames:
    @pytest.mark.parametrize(
        ("expression", "expected"),
        [
            ("log2(8)", 3.0),
            ("LOG2(0.5)", -1.0),
            ("2log2(4)", 4.0),
            ("cbrt(-8)", -2.0),
            ("cbrt(27)", 3.0),
            ("cbrt(0)", 0.0),
            ("round(2.5)", 2.0),
            ("round(3.5)", 4.0),
            ("round(-2.5)", -2.0),
            ("round(2.6)", 3.0),
            ("trunc(-2.9)", -2.0),
            ("trunc(2.9)", 2.0),
            ("factorial(0)", 1.0),
            ("factorial(5)", 120.0),
            ("tau / pi", 2.0),
            ("pi2", 2 * math.pi),
        ],
    )
    def test_new_functions_and_constant(self, expression: str, expected: float) -> None:
        assert evaluate_expression(expression) == pytest.approx(expected)

    @pytest.mark.parametrize("expression", ["log2(0)", "log2(-4)"])
    def test_log2_domain(self, expression: str) -> None:
        with pytest.raises(CalculatorError) as error:
            evaluate_expression(expression)
        assert error.value.code == "log_domain"

    def test_unknown_digit_suffixed_function_still_requires_parenthesis(self) -> None:
        with pytest.raises(CalculatorError) as error:
            evaluate_expression("log10(1)")
        assert error.value.code == "function_parenthesis"

    def test_display_sin_tau_is_zero(self) -> None:
        assert evaluate_for_display("sin(tau)") == 0.0

    @pytest.mark.parametrize(
        "value", [0.0, -0.0, 8.0, -8.0, 27.0, -27.0, 1e300, -1e-300, 5e-324]
    )
    def test_cbrt_python310_fallback(
        self, monkeypatch: pytest.MonkeyPatch, value: float
    ) -> None:
        monkeypatch.setattr(functions, "_MATH_CBRT", None)
        if value == 0.0:
            assert core._cbrt(value) == 0.0
            return
        actual = core._cbrt(value)
        native: Callable[[float], float] | None = getattr(math, "cbrt", None)
        if native is not None:
            assert actual == pytest.approx(native(value), rel=1e-15)
        assert actual**3 == pytest.approx(value, rel=1e-14, abs=5e-324)
        assert math.copysign(1.0, actual) == math.copysign(1.0, value)

    def test_named_values_are_opt_in_and_case_insensitive(self) -> None:
        with pytest.raises(CalculatorError) as error:
            evaluate_expression("ans + 1")
        assert error.value.code == "unknown_name"
        assert evaluate_expression("ANS * 2 + x", names={"ans": 3, "x": 4}) == 10.0
        assert evaluate_expression("ans2", names={"ans": 3}) == 6.0
        assert evaluate_for_display("ans + sin(pi)", names={"ans": 5}) == 5.0

    def test_named_value_normalizes_negative_zero_and_accepts_int(self) -> None:
        zero = evaluate_expression("x", names={"x": -0.0})
        assert math.copysign(1.0, zero) == 1.0  # type: ignore[arg-type]
        assert evaluate_expression("x", names={"x": 7}) == 7.0

    def test_builtins_cannot_be_shadowed_by_names(self) -> None:
        assert evaluate_expression("pi + sin(0)", names={"pi": 3.0, "sin": 9.0}) == (
            math.pi
        )

    @pytest.mark.parametrize(
        "bad", [True, False, "3", None, float("nan"), float("inf")]
    )
    def test_invalid_named_values_rejected_with_position(self, bad: object) -> None:
        names = cast(dict[str, float], {"x": bad})
        with pytest.raises(CalculatorError) as error:
            evaluate_expression("  x + 1", names=names)
        assert error.value.code == "invalid_name_value"
        assert error.value.position == 2
        assert error.value.localized("en") == "'x' must be a finite real number"

    def test_hand_built_named_constant_token(self) -> None:
        assert to_rpn([Token(TokenType.CONSTANT, "ans")], names={"ans": 4}) == [4.0]


class TestSourcePositions:
    def test_token_positions_index_unstripped_input(self) -> None:
        tokens = tokenize("  2 + 3")
        assert [t.position for t in tokens] == [2, 4, 6]
        assert tokens == [
            Token(TokenType.NUMBER, 2.0),
            Token(TokenType.OPERATOR, "+"),
            Token(TokenType.NUMBER, 3.0),
        ]

    @pytest.mark.parametrize(
        ("expression", "code", "position"),
        [
            ("  2 + ?", "invalid_character", 6),
            ("  foo(1)", "unknown_name", 2),
            ("  1,000", "ambiguous", 2),
            ("  2,5,6", "invalid_number", 2),
            ("  1,000,000", "grouping", 2),
            ("  2,5", "separator", 2),
            ("  inf", "infinity", 2),
            ("  nan", "nan", 2),
            ("  1e1000000000", "overflow", 2),
            ("  1e-1000000000", "underflow", 2),
            ("  (2 + 3", "parenthesis", 2),
            ("( (2)", "parenthesis", 0),
            ("(2) + (3", "parenthesis", 6),
            ("2) + 1", "parenthesis", 1),
            ("  sqrt 4", "function_parenthesis", 2),
            ("5 3", "missing_operator", 2),
            ("(5 +)", "missing_operand", 3),
            ("5 +", "missing_operand", 2),
            ("sin()", "function_arity", 4),
            ("* 5", "invalid_expression", 0),
            ("()", "missing_operand", 1),
        ],
    )
    def test_error_positions(self, expression: str, code: str, position: int) -> None:
        style = NumberStyle.DECIMAL_POINT if code == "separator" else NumberStyle.AUTO
        with pytest.raises(CalculatorError) as error:
            evaluate_expression(expression, style)
        assert error.value.code == code
        assert error.value.position == position
        if code == "ambiguous":
            assert isinstance(error.value, AmbiguousNumberError)
        if expression == "  2,5,6":
            assert error.value.details["literal"] == "2,5,6"


class TestCaretDiagnostics:
    def test_no_caret_without_position_or_for_multiline(self) -> None:
        assert _caret_lines("1/0", CalculatorError("division_zero")) == []
        assert _caret_lines("1 + ?", ValueError("plain")) == []
        multi = CalculatorError("invalid_character", character="?", position=4)
        assert _caret_lines("1 +\n?", multi) == []
        assert _caret_lines("1 +\r?", multi) == []

    @pytest.mark.parametrize("position", [-1, 10])
    def test_out_of_range_position_is_ignored(self, position: int) -> None:
        error = CalculatorError("invalid_character", character="?", position=position)
        assert _caret_lines("1 + ?", error) == []

    def test_escaped_tabs_align_caret(self) -> None:
        error = CalculatorError("invalid_character", character="?", position=6)
        first, caret = _caret_lines("  2\t+ ?", error)
        assert first == "    2\\t+ ?"
        assert caret == "         ^"
        assert first[caret.index("^")] == "?"

    def test_position_at_end_of_expression(self) -> None:
        error = CalculatorError("invalid_expression", position=3)
        assert _caret_lines("1 +", error) == ["  1 +", "     ^"]

    def test_long_expression_windowing(self) -> None:
        expr = "1" + " " * 118 + "?" + " " * 60 + "2"
        # Near start: no leading ellipsis, trailing ellipsis.
        near_start = CalculatorError("invalid_expression", position=2)
        first, caret = _caret_lines(expr, near_start)
        assert (
            first.startswith("  1")
            and first.endswith("...")
            and "..." not in first[2:-3]
        )
        assert caret.index("^") == 4

        # Middle: both ellipses, caret centered in the window.
        middle = CalculatorError("invalid_character", character="?", position=119)
        first, caret = _caret_lines(expr, middle)
        assert first.startswith("  ...") and first.endswith("...")
        assert first[caret.index("^")] == "?"

        # Near end: leading ellipsis only, start clamped to len - window.
        near_end = CalculatorError("invalid_expression", position=len(expr))
        first, caret = _caret_lines(expr, near_end)
        assert first.startswith("  ...") and not first.endswith("...")
        assert caret.index("^") == len(first)

    def test_print_diagnostic_without_expression_omits_excerpt(self) -> None:
        buffer = io.StringIO()
        _print_diagnostic(CalculatorError("division_zero"), "en", buffer)
        assert buffer.getvalue() == "Error: Division or modulo by zero is undefined\n"


class TestEnglishSeparatorDetails:
    def test_separator_error_names_forbidden_separator_and_locale_hint(self) -> None:
        with pytest.raises(CalculatorError) as point:
            evaluate_expression("2,5", NumberStyle.DECIMAL_POINT)
        assert point.value.localized("en") == (
            "Invalid number format: '2,5' — separator ',' is not allowed in this "
            "number style; thousands separators are unsupported in this style; "
            "use '.' as the decimal separator"
        )
        with pytest.raises(CalculatorError) as comma:
            evaluate_expression("2.5", NumberStyle.DECIMAL_COMMA)
        assert comma.value.localized("en") == (
            "Invalid number format: '2.5' — separator '.' is not allowed in this "
            "number style; thousands separators are unsupported in this style; "
            "use ',' as the decimal separator"
        )

    def test_grouping_error_keeps_english_hint_and_embedder_fallback(self) -> None:
        with pytest.raises(CalculatorError) as error:
            evaluate_expression("1,000,000", "auto")
        assert error.value.localized("en") == (
            "Invalid number format: '1,000,000' — thousands separators are "
            "unsupported in this style; use '.' or ',' as the decimal separator (one per number)"
        )
        manual = CalculatorError("grouping", literal="1_000", hint="hint text")
        assert manual.localized("en").endswith("hint text")
        assert manual.localized("tr").endswith("hint text")
        both = CalculatorError(
            "grouping", literal="1_000", hint="ipucu", hint_en="english hint"
        )
        assert both.localized("en").endswith("english hint")
        assert both.localized("tr").endswith("ipucu")


class TestCliStreamsBatchAndAns:
    def test_single_expression_syntax_error_goes_to_stderr_with_caret(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        with pytest.raises(SystemExit) as raised:
            main(["--language", "en", "-e", "2 + ?"])
        assert raised.value.code == 1
        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == "Error: Invalid character: '?'\n  2 + ?\n      ^\n"

    def test_batch_results_and_numbered_errors_are_separated(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        lines = "2 + 3\r\n\r\nans * 2\r\n1/0\r\n  ?\r\nans + 1\r\n"
        monkeypatch.setattr("sys.stdin", io.StringIO(lines))
        with pytest.raises(SystemExit) as raised:
            main(["--language", "en", "-"])
        assert raised.value.code == 1
        captured = capsys.readouterr()
        assert captured.out == "Result: 5\nResult: 10\nResult: 11\n"
        assert captured.err.splitlines() == [
            "Line 4: Error: Division or modulo by zero is undefined",
            "Line 5: Error: Invalid character: '?'",
            "    ?",
            "    ^",
        ]

    def test_batch_turkish_line_numbers(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr("sys.stdin", io.StringIO("\n1/0\n"))
        with pytest.raises(SystemExit):
            main(["-"])
        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == "Satır 2: Hata: Sıfıra bölme veya mod alma tanımsızdır\n"

    def test_batch_counts_leading_and_trailing_whitespace_toward_limit(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        padded = " " * (MAX_EXPRESSION_LENGTH - 3) + "1+1"
        oversized = " " * (MAX_EXPRESSION_LENGTH - 2) + "1+1"
        trailing = "2+2" + " " * (MAX_EXPRESSION_LENGTH - 2)
        blank = " " * (MAX_EXPRESSION_LENGTH + 1)
        source = f"{blank}\n{padded}\n{oversized}\n{trailing}\n"
        monkeypatch.setattr("sys.stdin", io.StringIO(source))
        with pytest.raises(SystemExit) as raised:
            main(["--language", "en", "-"])
        assert raised.value.code == 1
        captured = capsys.readouterr()
        assert captured.out == "Result: 2\n"
        assert captured.err.count("Expression is too long") == 3
        assert "Line 1: Error: Expression is too long" in captured.err
        assert "Line 3: Error: Expression is too long" in captured.err
        assert "Line 4: Error: Expression is too long" in captured.err

    def test_batch_ans_unset_until_first_success_and_raw_mode(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr("sys.stdin", io.StringIO("ans\n0 ** sin(pi)\nans\n"))
        with pytest.raises(SystemExit):
            main(["--language", "en", "--raw", "-"])
        captured = capsys.readouterr()
        assert captured.out == "Result: 0\nResult: 0\n"
        assert "Line 1: Error: Unknown function or constant: 'ans'" in captured.err
        assert "  ans\n  ^\n" in captured.err

    def test_interactive_ans_survives_errors_and_mentions_ans_in_banner(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        inputs = iter(["ans", "6 * 7", "1/0", "ans / 2", "2 + ?", "q"])
        monkeypatch.setattr(
            "faridasadov_calculator.cli._read_interactive", lambda _: next(inputs)
        )
        main(["--language", "en"])
        captured = capsys.readouterr()
        assert captured.err == ""
        assert "'ans'" in captured.out
        assert "Result: 42\n" in captured.out
        assert "Result: 21\n" in captured.out
        assert "Unknown function or constant: 'ans'" in captured.out
        assert "Error: Division or modulo by zero is undefined" in captured.out
        assert "  2 + ?\n      ^\n" in captured.out

    def test_interactive_raw_ans_uses_unadjusted_float(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        inputs = iter(["sin(pi)", "1 / ans", "q"])
        monkeypatch.setattr(
            "faridasadov_calculator.cli._read_interactive", lambda _: next(inputs)
        )
        main(["--language", "en", "--raw"])
        captured = capsys.readouterr()
        expected = _format_result(1.0 / math.sin(math.pi))
        assert f"Result: {expected}\n" in captured.out

    def test_cli_rejects_tan_pole_and_division_by_snapped_root(self) -> None:
        import subprocess
        import sys

        for expression, fragment in [
            ("tan(pi/2)", "odd multiples of pi/2"),
            ("1/sin(pi)", "Division or modulo by zero"),
        ]:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "faridasadov_calculator",
                    "--language",
                    "en",
                    "-e",
                    expression,
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            assert result.returncode == 1
            assert result.stdout == ""
            assert fragment in result.stderr

    def test_functions_table_exposes_new_names(self) -> None:
        assert {"cbrt", "log2", "round", "trunc"} <= set(FUNCTIONS)
        assert set(CONSTANTS) == {"pi", "e", "tau"}


class TestCalculatorErrorRobustness:
    def test_unknown_error_code_has_a_fallback_message(self) -> None:
        error = CalculatorError("custom_code", detail="value")
        assert "custom_code" in str(error)
        assert "custom_code" in error.localized("en")

    def test_missing_template_detail_has_a_fallback_message(self) -> None:
        error = CalculatorError("unknown_name")
        assert "eksik ayrıntı" in str(error)
        assert "missing detail" in error.localized("en")

    def test_long_user_detail_is_bounded_without_mutating_structured_details(
        self,
    ) -> None:
        name = "a" * 10_000
        error = CalculatorError("unknown_name", name=name)
        assert len(str(error)) < 200
        assert len(error.localized("en")) < 200
        assert error.details["name"] == name
        assert "10000 characters" in error.localized("en")

    def test_maximum_length_cli_error_stays_bounded(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        with pytest.raises(SystemExit) as raised:
            main(["--language", "en", "-e", "x" * MAX_EXPRESSION_LENGTH])
        assert raised.value.code == 1
        captured = capsys.readouterr()
        assert len(captured.err) < 500
        assert "100000 characters" in captured.err
