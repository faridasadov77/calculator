"""Expression tokenization and syntax validation."""

import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from typing import Any, Mapping

from .errors import AmbiguousNumberError, CalculatorError
from .functions import CONSTANTS, FUNCTIONS
from .number import (
    NAN_INF_RE,
    NumberStyle,
    _normalize_number_text,
    check_literal_style,
    coerce_style,
    normalize_grouped_mantissa,
    parse_number,
    validate_precision,
)
from .units import ENGINEERING_PREFIXES, SIZE_ABBREVIATIONS

MAX_EXPRESSION_LENGTH = 100_000


class TokenType(str, Enum):
    """Kinds of tokens emitted by the tokenizer."""

    NUMBER = "NUMBER"
    OPERATOR = "OPERATOR"
    LPAREN = "LPAREN"
    RPAREN = "RPAREN"
    UNARY_MINUS = "UNARY_MINUS"
    UNARY_PLUS = "UNARY_PLUS"
    FUNCTION = "FUNCTION"
    CONSTANT = "CONSTANT"
    ARGSEP = "ARGSEP"
    PERCENT = "PERCENT"
    FACTORIAL = "FACTORIAL"
    DEGREE = "DEGREE"
    UNARY_SQRT = "UNARY_SQRT"


@dataclass
class Token:
    """Represents a token in the expression.

    ``position`` is the zero-based start offset in the source string. It is
    excluded from equality so hand-built tokens still compare equal to
    tokenized ones while diagnostics can point at the exact character.
    """

    type: TokenType
    value: str | float | Decimal
    position: int | None = field(default=None, compare=False)


_OPERATOR_ALIASES = {"×": "*", "·": "*", "⋅": "*", "∙": "*", "•": "*", "÷": "/"}

# Unicode superscript exponents: "x²" is "x**2", "10⁻²" is "10**-2".
_SUPERSCRIPT_DIGITS = {
    "⁰": "0",
    "¹": "1",
    "²": "2",
    "³": "3",
    "⁴": "4",
    "⁵": "5",
    "⁶": "6",
    "⁷": "7",
    "⁸": "8",
    "⁹": "9",
}
_SUPERSCRIPT_MINUS = "⁻"


def _check_length(expr: str) -> None:
    """Validate an expression string and reject inputs over the length limit.

    The limit counts whitespace, so it has to be applied before any caller
    inspects the input for blankness: otherwise a whitespace-only expression
    over the limit would be reported as ``empty_expression`` instead of
    ``expression_too_long``. Keeping the check in one place means the public
    ``tokenize`` and the expression API cannot drift apart.
    """
    if not isinstance(expr, str):
        raise TypeError("expression must be a string")
    if len(expr) > MAX_EXPRESSION_LENGTH:
        raise CalculatorError("expression_too_long", limit=MAX_EXPRESSION_LENGTH)


def _identifier_end(source: str, start: int) -> int:
    """Scan the characters allowed after a variable's initial letter."""
    end = start
    while end < len(source):
        ch = source[end]
        if not (ch.isalpha() or ch == "\u0307" or "0" <= ch <= "9"):
            break
        end += 1
    return end


# Greek letter names calcpy treats as automatic symbols (its list spells
# lambda as "lamda"; both spellings are accepted here).
_GREEK_SYMBOL_BASES = frozenset(
    [
        "alpha",
        "beta",
        "gamma",
        "delta",
        "epsilon",
        "zeta",
        "eta",
        "theta",
        "iota",
        "kappa",
        "lamda",
        "lambda",
        "mu",
        "nu",
        "xi",
        "omicron",
        "pi",
        "rho",
        "sigma",
        "tau",
        "upsilon",
        "phi",
        "chi",
        "psi",
        "omega",
    ]
)


def _is_auto_symbol_candidate(
    candidate: str, names: Mapping[str, object] | None
) -> bool:
    """True for ``z2`` / ``alpha1`` style symbolic names (CAS grammar only).

    A trailing digit run is part of the symbol when what remains is a single
    letter or a Greek name, matching calcpy's ``is_auto_symbol``. Digit runs
    after built-in constants (``pi2``, ``e5``) keep their established
    implicit-multiplication meaning, and a bound variable named like the
    base (``z = 3``) wins over the symbol reading.
    """
    base = candidate.rstrip("0123456789")
    if not base or base == candidate or base in CONSTANTS:
        return False
    if names is not None and base in names:
        return False
    return len(base) == 1 or base in _GREEK_SYMBOL_BASES


def _next_is_call(source: str, index: int) -> bool:
    """True when the next non-whitespace character opens a call ``(``."""
    while index < len(source) and source[index].isspace():
        index += 1
    return index < len(source) and source[index] == "("


def _normalize_word(raw: str) -> str:
    """Case-fold identifiers, keeping precomposed and decomposed Turkish İ equal."""
    return (
        unicodedata.normalize("NFC", raw)
        .replace("İ", "i")
        .replace("i\u0307", "i")
        .casefold()
    )


# Every constant, function, and session built-in name that an assignment must
# not shadow. Shared by the evaluator's assignment rule and the session-file
# loader so crafted files cannot introduce names the grammar rejects.
_RESERVED_VARIABLE_NAMES = (
    frozenset(CONSTANTS) | frozenset(FUNCTIONS) | frozenset({"ans", "who", "who_ls"})
)


def _is_valid_variable_name(name: Any) -> bool:
    """Whether ``name`` is a legal, non-reserved session variable identifier."""
    if not isinstance(name, str) or not name or not name[0].isalpha():
        return False
    if _identifier_end(name, 1) != len(name):
        return False
    return _normalize_word(name) not in _RESERVED_VARIABLE_NAMES


def _relocate(
    error: CalculatorError, position: int, *, literal: str | None = None
) -> CalculatorError:
    """Re-raise a literal error with its source offset, preserving its subclass."""
    details = dict(error.details)
    if literal is not None and error.code == "invalid_number":
        details["literal"] = literal
    if isinstance(error, AmbiguousNumberError):
        return AmbiguousNumberError(error.code, position=position, **details)
    return CalculatorError(error.code, position=position, **details)


def _is_postfix_percent(source: str, index: int) -> bool:
    # A possible remainder RHS (including a unary sign) keeps its old meaning.
    # The degree sign continues a postfix chain ("50%°").
    index += 1
    while index < len(source) and source[index].isspace():
        index += 1
    return index == len(source) or source[index] in "),;*/^×·÷&|<>°"


def tokenize(
    expr: str,
    style: NumberStyle | str = NumberStyle.DECIMAL_POINT,
    *,
    names: Mapping[str, int | float | Decimal] | None = None,
    precision: int | None = None,
    allow_unknown_names: bool = False,
    function_names: frozenset[str] = frozenset(),
    unit_prefixes: bool = False,
) -> list[Token]:
    """Convert expression string into tokens (numbers, operators, parentheses, functions).

    ``style`` selects how numeric literals are read; see ``NumberStyle``. The
    default uses a decimal point; choose ``comma`` for a decimal comma or
    ``auto`` to reject potentially ambiguous literals.
    ``names`` optionally supplies extra constants keyed by lowercase canonical
    name (such as ``{"ans": ...}``); identifiers in ``expr`` match those keys
    case-insensitively. Built-in functions and ``pi``/``e``/``tau`` cannot be
    shadowed. Set ``precision`` to 2..1000 for Decimal literals.
    ``allow_unknown_names`` and ``function_names`` are reserved for the safe
    symbolic parser: they extend the recognized identifiers and functions
    without changing the default numeric grammar.
    Case-sensitive size abbreviations (``KB``, ``MB``, ``GB``, ``TB``) always
    resolve to numeric constants; ``unit_prefixes=True`` additionally enables
    the engineering prefixes ``k``, ``M``, ``G``, ``m``, ``u``/``µ``/``μ``,
    ``n`` and ``p`` (a bound name still wins over a prefix).
    The input is never stripped, so ``Token.position`` indexes ``expr``
    directly. Unicode decimal digits and minus signs are normalized without
    changing that position.
    """
    _check_length(expr)
    style = coerce_style(style)
    precision = validate_precision(precision)
    grouped = style in (NumberStyle.GROUPED_POINT, NumberStyle.GROUPED_COMMA)
    source = _normalize_number_text(expr)
    tokens: list[Token] = []
    function_call_parens: list[bool] = []
    checked_name_end = 0
    i = 0

    while i < len(source):
        ch = source[i]

        if ch.isspace() or ch in "“”":
            # Curly quotation marks are ignored, as in calcpy's
            # fix_lr_quotation_marks: “x” tokenizes like x. Positions are
            # preserved because each mark is a single character.
            i += 1
            continue

        if ch == "*" and i + 1 < len(source) and source[i + 1] == "*":
            # Exponentiation operator ** (must be checked before single-char operators)
            tokens.append(Token(TokenType.OPERATOR, "**", position=i))
            i += 2
        elif ch == "^" and i + 1 < len(source) and source[i + 1] == "^":
            # '^^' is bitwise XOR (calcpy's caret_power convention: a single
            # '^' is exponentiation, '^^' is xor). Python's precedence for
            # xor sits between '&' and '|'; the precedence table mirrors it.
            tokens.append(Token(TokenType.OPERATOR, "^^", position=i))
            i += 2
        elif ch == "^":
            # '^' is the exponent key on most calculator keypads: alias for '**'.
            tokens.append(Token(TokenType.OPERATOR, "**", position=i))
            i += 1
        elif ch == "/" and i + 1 < len(source) and source[i + 1] == "/":
            # Integer division //
            tokens.append(Token(TokenType.OPERATOR, "//", position=i))
            i += 2
        elif ch == "<" and i + 1 < len(source) and source[i + 1] == "<":
            # Left bit shift <<
            tokens.append(Token(TokenType.OPERATOR, "<<", position=i))
            i += 2
        elif ch == ">" and i + 1 < len(source) and source[i + 1] == ">":
            # Right bit shift >>
            tokens.append(Token(TokenType.OPERATOR, ">>", position=i))
            i += 2
        elif ch == "~":
            # Bitwise NOT unary prefix.
            tokens.append(Token(TokenType.UNARY_MINUS, "bnot", position=i))
            i += 1
        elif ch in "+-*/%&|()" or ch in _OPERATOR_ALIASES:
            operator_char = _OPERATOR_ALIASES.get(ch, ch)
            # Unary signs are accepted at the start, after another operator,
            # after an opening parenthesis, after a function argument comma,
            # and after the prefix radical ("√-4").
            if operator_char in "+-" and (
                not tokens
                or tokens[-1].type
                in (
                    TokenType.OPERATOR,
                    TokenType.LPAREN,
                    TokenType.ARGSEP,
                    TokenType.UNARY_MINUS,
                    TokenType.UNARY_PLUS,
                    TokenType.UNARY_SQRT,
                )
            ):
                tokens.append(
                    Token(
                        TokenType.UNARY_MINUS
                        if operator_char == "-"
                        else TokenType.UNARY_PLUS,
                        operator_char,
                        position=i,
                    )
                )
                i += 1
            else:
                if ch == "(":
                    function_call_parens.append(
                        bool(tokens and tokens[-1].type == TokenType.FUNCTION)
                    )
                    tokens.append(Token(TokenType.LPAREN, ch, position=i))
                elif ch == "%" and _is_postfix_percent(source, i):
                    tokens.append(Token(TokenType.PERCENT, ch, position=i))
                elif ch == ")":
                    if function_call_parens:
                        function_call_parens.pop()
                    tokens.append(Token(TokenType.RPAREN, ch, position=i))
                else:
                    tokens.append(Token(TokenType.OPERATOR, operator_char, position=i))
                i += 1
        elif (
            ch == ","
            # CAS mode tokenizes with ``allow_unknown_names`` and separates
            # call arguments with ',' even when numbers use decimal commas;
            # literal matrices then use ';' for cells.
            and (style != NumberStyle.DECIMAL_COMMA or allow_unknown_names)
            and not grouped
            and not (
                style == NumberStyle.AUTO
                and i > 0
                and i + 1 < len(source)
                and "0" <= source[i - 1] <= "9"
                and "0" <= source[i + 1] <= "9"
            )
            and function_call_parens
            and function_call_parens[-1]
        ) or (
            ch == ";"
            and (
                style == NumberStyle.DECIMAL_COMMA
                or grouped
                # CAS mode separates call arguments with ',' in every style,
                # so ';' is what a decimal-comma matrix literal uses there.
                or allow_unknown_names
            )
            and function_call_parens
            and function_call_parens[-1]
        ):
            tokens.append(Token(TokenType.ARGSEP, ch, position=i))
            i += 1
        elif "0" <= ch <= "9" or ch == ".":
            # Check for prefixed integer literal: 0b (binary), 0x (hex), 0o (octal).
            if ch == "0" and i + 2 < len(source) and source[i + 1] in "bBxXoO":
                prefix_char = source[i + 1].lower()
                if prefix_char == "b":
                    allowed = "01"
                elif prefix_char == "x":
                    allowed = "0123456789abcdefABCDEF"
                else:
                    allowed = "01234567"
                # Scan the whole candidate, including malformed separators, so
                # parse_number validates it as one literal at its source offset.
                j = i + 2
                while j < len(source) and (source[j] in allowed or source[j] == "_"):
                    j += 1
                if j > i + 2:
                    try:
                        number = parse_number(source[i:j], precision=precision)
                    except CalculatorError as error:
                        raise _relocate(error, i, literal=expr[i:j]) from None
                    tokens.append(Token(TokenType.NUMBER, number, position=i))
                    i = j
                    continue
            j = i
            mantissa_chars: list[str] = []
            while j < len(source):
                if (
                    "0" <= source[j] <= "9"
                    or source[j] in "._"
                    or (grouped and source[j] == ",")
                ):
                    mantissa_chars.append(source[j])
                    j += 1
                elif grouped:
                    break
                elif (
                    style == NumberStyle.DECIMAL_COMMA
                    and mantissa_chars
                    and "0" <= mantissa_chars[-1] <= "9"
                ):
                    # In comma mode, whitespace around the decimal comma is
                    # cosmetic; consume it only when digits bracket the comma.
                    comma = j
                    while comma < len(source) and source[comma].isspace():
                        comma += 1
                    if comma < len(source) and source[comma] == ",":
                        after_comma = comma + 1
                        while (
                            after_comma < len(source) and source[after_comma].isspace()
                        ):
                            after_comma += 1
                        if (
                            after_comma < len(source)
                            and "0" <= source[after_comma] <= "9"
                        ):
                            mantissa_chars.append(",")
                            j = after_comma
                            continue
                    break
                elif (
                    source[j] == ","
                    and not (
                        function_call_parens
                        and function_call_parens[-1]
                        and style == NumberStyle.DECIMAL_POINT
                    )
                    and j > i
                    and "0" <= source[j - 1] <= "9"
                    and j + 1 < len(source)
                    and "0" <= source[j + 1] <= "9"
                ):
                    # In auto/point mode, commas are consumed only when
                    # directly between digits, preserving their existing errors.
                    mantissa_chars.append(",")
                    j += 1
                else:
                    break
            mantissa = "".join(mantissa_chars)
            # Consume a candidate exponent (including misplaced underscores),
            # but leave a bare 'e' in "2e" as Euler's constant.
            exponent_start = j
            if j < len(source) and source[j] in "eE":
                k = j + 1
                if k < len(source) and source[k] in "+-":
                    k += 1
                if k < len(source) and ("0" <= source[k] <= "9" or source[k] == "_"):
                    while k < len(source) and (
                        "0" <= source[k] <= "9" or source[k] == "_"
                    ):
                        k += 1
                    j = k
            num_str = mantissa + source[exponent_start:j]
            try:
                if grouped:
                    normalized = normalize_grouped_mantissa(mantissa, num_str, style)
                    normalized += source[exponent_start:j]
                else:
                    check_literal_style(mantissa, num_str, style)
                    normalized = num_str.replace(",", ".")
                number = parse_number(normalized, precision=precision)
            except CalculatorError as error:
                # Quote the literal as typed (with its comma) and keep
                # AmbiguousNumberError catchable by callers.
                raise _relocate(error, i, literal=num_str) from None
            tokens.append(Token(TokenType.NUMBER, number, position=i))
            i = j
        elif ch == "!" and (i + 1 >= len(source) or source[i + 1] != "="):
            # Postfix factorial; "! " before "=" stays rejected as before.
            tokens.append(Token(TokenType.FACTORIAL, "!", position=i))
            i += 1
        elif ch == "°":
            # Degree sign: converts to radians (multiplication by pi/180).
            tokens.append(Token(TokenType.DEGREE, "°", position=i))
            i += 1
        elif ch == "√":
            # Prefix square root binding to the following primary.
            tokens.append(Token(TokenType.UNARY_SQRT, "√", position=i))
            i += 1
        elif ch in _SUPERSCRIPT_DIGITS or ch == _SUPERSCRIPT_MINUS:
            # Superscript exponents tokenize in place so positions stay exact:
            # "x⁻¹" becomes x ** -1 and "2²³" becomes 2 ** 23.
            start = i
            negative = ch == _SUPERSCRIPT_MINUS
            if negative:
                i += 1
                if i >= len(source) or source[i] not in _SUPERSCRIPT_DIGITS:
                    raise CalculatorError(
                        "invalid_character",
                        character=_SUPERSCRIPT_MINUS,
                        position=start,
                    )
            exponent = 0
            digit_position = i
            while i < len(source) and source[i] in _SUPERSCRIPT_DIGITS:
                exponent = exponent * 10 + int(_SUPERSCRIPT_DIGITS[source[i]])
                i += 1
            tokens.append(Token(TokenType.OPERATOR, "**", position=start))
            if negative:
                tokens.append(Token(TokenType.UNARY_MINUS, "-", position=start))
            # Match regular literals: Decimal under ``precision``, float
            # otherwise (an oversized exponent overflows like parse_number).
            # The symbolic evaluator tokenizes with precision, so it always
            # receives the Decimal form it requires.
            if precision is not None:
                value: float | Decimal = Decimal(exponent)
            else:
                try:
                    value = float(exponent)
                except OverflowError:
                    raise CalculatorError("overflow", position=digit_position) from None
            tokens.append(Token(TokenType.NUMBER, value, position=digit_position))
        elif ch == "_":
            # History names: "_" (last result) and "_12" (the 12th result),
            # supplied through ``names`` by stateful sessions. Without a
            # matching bound name this stays the historical invalid character.
            j = i + 1
            while j < len(source) and "0" <= source[j] <= "9":
                j += 1
            candidate = source[i:j]
            if names is not None and candidate in names:
                tokens.append(Token(TokenType.CONSTANT, candidate, position=i))
            elif names is not None or allow_unknown_names:
                raise CalculatorError("unknown_name", name=candidate, position=i)
            else:
                raise CalculatorError("invalid_character", character=ch, position=i)
            i = j
        elif ch.isalpha():
            # Functions and constants. Include U+0307 (combining dot above) so
            # decomposed Turkish 'I\u0307' / 'i\u0307' stays attached to the
            # word and normalizes the same way as precomposed 'İ'.
            j = i
            while j < len(source) and (source[j].isalpha() or source[j] == "\u0307"):
                j += 1
            # Check for known function names with underscores (e.g. trailing_zeros,
            # to_binary). Extend the identifier if the longer form is a known function.
            if j < len(source) and source[j] == "_":
                k = j
                while k < len(source) and (
                    source[k].isalnum() or source[k] in "_\u0307"
                ):
                    k += 1
                extended = _normalize_word(source[i:k])
                if extended in FUNCTIONS or extended in function_names:
                    j = k
            # The symbolic grammar also accepts indexed names such as x_1 and
            # Greek names. Keep this opt-in so ordinary calculator parsing does
            # not change its established identifier/implicit-product rules.
            if (
                allow_unknown_names
                and j < len(source)
                and source[j] == "_"
                and j + 1 < len(source)
                and (source[j + 1].isalnum() or source[j + 1] == "\u0307")
            ):
                k = j + 1
                while k < len(source) and (
                    source[k].isalnum() or source[k] in "_\u0307"
                ):
                    k += 1
                j = k
            # An explicitly bound mixed name (x2y) wins over x * 2 * y.
            # Probe each alphanumeric run only once: repeatedly searching
            # the suffixes of an unbound x2x2... would take quadratic time.
            if j < len(source) and "0" <= source[j] <= "9":
                k = j
                while k < len(source) and "0" <= source[k] <= "9":
                    k += 1
                # Names with a digit in the middle ("bin2int") are single
                # identifiers when the whole alphanumeric run is a known
                # function; otherwise the digit run stays a separate operand
                # ("log2x" is log2(x) by implicit multiplication, "x2" stays
                # x*2 in the numeric grammar).
                run_end = k
                while run_end < len(source) and (
                    source[run_end].isalpha()
                    or source[run_end] == "\u0307"
                    or "0" <= source[run_end] <= "9"
                ):
                    run_end += 1
                run_candidate = _normalize_word(source[i:run_end])
                if run_candidate in FUNCTIONS or run_candidate in function_names:
                    j = run_end
                    word = run_candidate
                    raw = source[i:j]
                    tokens.append(Token(TokenType.FUNCTION, word, position=i))
                    i = j
                    continue
                if names and i >= checked_name_end:
                    checked_name_end = _identifier_end(source, k)
                    if _normalize_word(source[i:checked_name_end]) in names:
                        k = checked_name_end
                # Otherwise keep suffixes like log2 and count2, and the
                # implicit multiplication in pi2 and ans2.
                candidate = _normalize_word(source[i:k])
                if (
                    candidate in FUNCTIONS
                    or candidate in function_names
                    or (names is not None and candidate in names)
                    or (
                        allow_unknown_names
                        and _is_auto_symbol_candidate(candidate, names)
                    )
                ):
                    j = k
            word = _normalize_word(source[i:j])
            raw = source[i:j]
            # Single-character aliases: π is pi, ⅈ (U+2148) is the imaginary
            # unit i, as in calcpy's user namespace.
            if raw == "π":
                word = "pi"
            elif raw == "ⅈ":
                word = "i"
            # A prefix-like word in call position ("n(1)") keeps its function
            # meaning when it names a function; elsewhere it is the prefix
            # ("2n", "n + 1", and even "k(3)" = 2000 * 3).
            call_position = False
            if unit_prefixes and raw in ENGINEERING_PREFIXES:
                probe = j
                while probe < len(source) and source[probe].isspace():
                    probe += 1
                call_position = probe < len(source) and source[probe] == "("
            if (
                unit_prefixes
                and raw in ENGINEERING_PREFIXES
                and not (call_position and word in function_names)
                and word not in CONSTANTS
                and not (names is not None and word in names)
            ):
                # Engineering prefixes are opt-in and case-sensitive ("m"/"M").
                # They win over function names so that, with the flag on, "n"
                # is 1e-9 rather than the CAS function name "n"; an explicitly
                # bound name still wins over a prefix.
                tokens.append(Token(TokenType.CONSTANT, raw, position=i))
            elif (
                allow_unknown_names
                and word in {"beta", "gamma"}
                and not _next_is_call(source, j)
            ):
                # calcpy deletes beta/gamma from its namespace so the Greek
                # names work as automatic symbols; the gamma/beta functions
                # stay available in call position ("gamma(3)").
                tokens.append(Token(TokenType.CONSTANT, word, position=i))
            elif word in FUNCTIONS or word in function_names:
                tokens.append(Token(TokenType.FUNCTION, word, position=i))
            elif word in CONSTANTS or (names is not None and word in names):
                tokens.append(Token(TokenType.CONSTANT, word, position=i))
            elif raw == "deg":
                # Degree factor (pi/180) as a named constant, always on,
                # matching calcpy's ``deg``: "30deg", "30/3deg".
                tokens.append(Token(TokenType.CONSTANT, raw, position=i))
            elif raw in SIZE_ABBREVIATIONS:
                # Size abbreviations are case-sensitive and always available.
                tokens.append(Token(TokenType.CONSTANT, raw, position=i))
            elif allow_unknown_names:
                tokens.append(Token(TokenType.CONSTANT, word, position=i))
            elif NAN_INF_RE.fullmatch(word):
                # nan/inf/infinity are not valid numbers in this calculator.
                # Route them through parse_number so they get the dedicated
                # NaN/infinity messages instead of a generic "unknown function
                # or constant" error, and so the NAN_INF_RE check in
                # parse_number stays the single source of truth for that.
                try:
                    parse_number(word)
                except CalculatorError as error:
                    raise _relocate(error, i) from None
            else:
                raise CalculatorError("unknown_name", name=word, position=i)
            i = j
        else:
            raise CalculatorError("invalid_character", character=ch, position=i)

    return tokens


def _validate_tokens(tokens: list[Token]) -> None:
    """Validate operand order, balanced parentheses, and function arguments."""
    if not tokens:
        raise CalculatorError("invalid_expression")

    for i, token in enumerate(tokens):
        if token.type == TokenType.FUNCTION and (
            i + 1 >= len(tokens) or tokens[i + 1].type != TokenType.LPAREN
        ):
            raise CalculatorError(
                "function_parenthesis", name=token.value, position=token.position
            )

    operand_end = {
        TokenType.NUMBER,
        TokenType.CONSTANT,
        TokenType.RPAREN,
        TokenType.PERCENT,
        TokenType.FACTORIAL,
        TokenType.DEGREE,
    }
    operand_start = {
        TokenType.NUMBER,
        TokenType.CONSTANT,
        TokenType.FUNCTION,
        TokenType.LPAREN,
        TokenType.UNARY_SQRT,
    }
    argument_start = operand_start | {TokenType.UNARY_MINUS, TokenType.UNARY_PLUS}
    open_parens: list[tuple[int | None, bool]] = []
    for i, token in enumerate(tokens):
        if token.type == TokenType.LPAREN:
            is_function_call = i > 0 and tokens[i - 1].type == TokenType.FUNCTION
            open_parens.append((token.position, is_function_call))
        elif token.type == TokenType.ARGSEP:
            if not open_parens or not open_parens[-1][1]:
                raise CalculatorError("invalid_expression", position=token.position)
            previous = tokens[i - 1].type if i else None
            following = tokens[i + 1].type if i + 1 < len(tokens) else None
            if previous not in operand_end or following not in argument_start:
                raise CalculatorError("missing_operand", position=token.position)
        elif token.type == TokenType.RPAREN:
            if not open_parens:
                raise CalculatorError("parenthesis", position=token.position)
            open_parens.pop()
    if open_parens:
        raise CalculatorError("parenthesis", position=open_parens[-1][0])

    # Every token type lists the token kinds that may precede it. Argument
    # separators are handled separately because they are legal only between
    # complete arguments in a direct function-call parenthesis.
    _unary_start = {
        TokenType.OPERATOR,
        TokenType.LPAREN,
        TokenType.ARGSEP,
        TokenType.UNARY_MINUS,
        TokenType.UNARY_PLUS,
    }
    allowed_predecessors = {
        TokenType.NUMBER: _unary_start | {TokenType.UNARY_SQRT},
        TokenType.CONSTANT: _unary_start | {TokenType.UNARY_SQRT},
        TokenType.FUNCTION: _unary_start | {TokenType.UNARY_SQRT},
        TokenType.UNARY_PLUS: _unary_start | {TokenType.UNARY_SQRT},
        TokenType.UNARY_MINUS: _unary_start | {TokenType.UNARY_SQRT},
        TokenType.UNARY_SQRT: _unary_start | {TokenType.UNARY_SQRT},
        TokenType.LPAREN: _unary_start | {TokenType.FUNCTION, TokenType.UNARY_SQRT},
        TokenType.OPERATOR: operand_end,
        TokenType.RPAREN: operand_end,
        TokenType.PERCENT: operand_end - {TokenType.PERCENT},
        TokenType.FACTORIAL: {
            TokenType.NUMBER,
            TokenType.CONSTANT,
            TokenType.RPAREN,
        },
        TokenType.DEGREE: operand_end - {TokenType.DEGREE},
    }
    valid_first = {
        TokenType.NUMBER,
        TokenType.CONSTANT,
        TokenType.UNARY_MINUS,
        TokenType.UNARY_PLUS,
        TokenType.UNARY_SQRT,
        TokenType.LPAREN,
        TokenType.FUNCTION,
    }

    for i, token in enumerate(tokens):
        if token.type == TokenType.ARGSEP:
            continue
        if i == 0:
            if token.type not in valid_first:
                raise CalculatorError("invalid_expression", position=token.position)
            continue
        if token.type not in allowed_predecessors:
            raise CalculatorError("invalid_expression", position=token.position)
        previous_type = tokens[i - 1].type
        if previous_type == TokenType.ARGSEP:
            # The separator pass above already validated the following token.
            continue
        if previous_type in operand_end and token.type in operand_start:
            raise CalculatorError("missing_operator", position=token.position)
        if (
            token.type == TokenType.RPAREN
            and previous_type == TokenType.LPAREN
            and i >= 2
            and tokens[i - 2].type == TokenType.FUNCTION
        ):
            # An empty argument list: "f()" for zero-parameter definitions.
            continue
        if previous_type not in allowed_predecessors[token.type]:
            if token.type == TokenType.RPAREN and previous_type in {
                TokenType.LPAREN,
                TokenType.OPERATOR,
                TokenType.UNARY_MINUS,
                TokenType.UNARY_PLUS,
                TokenType.ARGSEP,
            }:
                position = (
                    token.position
                    if previous_type == TokenType.LPAREN
                    else tokens[i - 1].position
                )
                raise CalculatorError("missing_operand", position=position)
            raise CalculatorError("invalid_expression", position=token.position)

    if tokens[-1].type not in operand_end:
        raise CalculatorError("missing_operand", position=tokens[-1].position)


def _is_unit_constant(token: Token) -> bool:
    """True for size abbreviations, engineering prefixes, and ``deg``."""
    if token.type != TokenType.CONSTANT:
        return False
    name = str(token.value)
    return name in SIZE_ABBREVIATIONS or name in ENGINEERING_PREFIXES or name == "deg"


def insert_implicit_multiplication(tokens: list[Token]) -> list[Token]:
    """Insert multiplication between adjacent operands, except two numbers.

    Products with a size abbreviation or engineering prefix use the
    tighter-binding ``"*u"`` operator so ``x/1MB`` is ``x / (1 * MB)`` and
    ``4G/3.2n`` divides by the prefixed value, matching calcpy's grouping.
    """
    result: list[Token] = []
    ends = {
        TokenType.NUMBER,
        TokenType.CONSTANT,
        TokenType.RPAREN,
        TokenType.PERCENT,
        TokenType.FACTORIAL,
        TokenType.DEGREE,
    }
    starts = {
        TokenType.NUMBER,
        TokenType.CONSTANT,
        TokenType.FUNCTION,
        TokenType.LPAREN,
        TokenType.UNARY_SQRT,
    }
    for token in tokens:
        if (
            result
            and result[-1].type in ends
            and token.type in starts
            and not (result[-1].type == token.type == TokenType.NUMBER)
        ):
            operator = "*u" if _is_unit_constant(token) else "*"
            result.append(Token(TokenType.OPERATOR, operator, position=token.position))
        result.append(token)
    return result
