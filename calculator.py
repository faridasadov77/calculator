"""Simple calculator implementation."""

import argparse
import math
import operator
import re
import sys
import unicodedata
from dataclasses import dataclass
from enum import Enum
from typing import Iterable, NoReturn, Sequence

# The only numeric literal grammar the calculator accepts: an optional sign,
# ASCII digits with at most one dot, and an optional exponent. float() on its
# own additionally takes underscores ("1_000") and non-ASCII digits ("١٢"),
# which the expression tokenizer rejects — parse_number() must not let them
# slip in through the back door.
_ASCII_NUMBER_RE = re.compile(r"[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?")
# Spellings that float() additionally accepts for NaN/infinity. Used both by
# parse_number (to give dedicated messages instead of the generic format
# error) and by the tokenizer (to recognize nan/inf in an expression as
# invalid numbers rather than unknown function/constant names).
_NAN_INF_RE = re.compile(r"[+-]?(nan|inf|infinity)")
# A mantissa that is exactly one thousands group plus one group of three
# digits: "1,000", "12.345", "999,999". Both a thousands-separated integer
# and a plain decimal fit, so the intended value depends on the locale.
_AMBIGUOUS_GROUPING_RE = re.compile(r"[1-9][0-9]{0,2}[.,][0-9]{3}")


class NumberStyle(str, Enum):
    """How numeric literals in an expression are read.

    ``AUTO`` (the default) accepts both ``.`` and ``,`` as the decimal
    separator and rejects literals whose meaning depends on the locale, such
    as ``1,000``: with a decimal comma it is ``1``, with a thousands
    separator it is ``1000``. Silently picking one of the two readings is the
    failure mode this style exists to prevent.

    ``DECIMAL_POINT`` accepts only ``.`` as the decimal separator and rejects
    commas. ``DECIMAL_COMMA`` accepts only ``,`` and rejects dots. Thousands
    separators are not supported in either style.

    A plain string (``"auto"``, ``"point"``, ``"comma"``) compares equal to
    the matching member, so callers can pass either.
    """

    AUTO = "auto"
    DECIMAL_POINT = "point"
    DECIMAL_COMMA = "comma"


_STYLE_LABELS = {
    NumberStyle.AUTO: "nokta veya virgül; belirsiz sayılar reddedilir",
    NumberStyle.DECIMAL_POINT: "ondalık ayırıcı nokta; virgül reddedilir",
    NumberStyle.DECIMAL_COMMA: "ondalık ayırıcı virgül; nokta reddedilir",
}


class AmbiguousNumberError(ValueError):
    """A literal whose value depends on the assumed decimal separator.

    A ``ValueError`` subclass, so existing ``except ValueError`` handlers keep
    working while callers that want to react to ambiguity specifically (and
    not to other malformed input) can catch this class.
    """


class TokenType(str, Enum):
    """Kinds of tokens emitted by the tokenizer."""

    NUMBER = "NUMBER"
    OPERATOR = "OPERATOR"
    LPAREN = "LPAREN"
    RPAREN = "RPAREN"
    UNARY_MINUS = "UNARY_MINUS"
    FUNCTION = "FUNCTION"
    CONSTANT = "CONSTANT"


@dataclass
class Token:
    """Represents a token in the expression."""

    type: TokenType
    value: str | float


def parse_number(s: str) -> float:
    """Parse a string to float with validation.

    Accepts the calculator's ASCII number grammar — an optional leading sign,
    ASCII digits with at most one dot, and an optional exponent (``5``,
    ``-2.5``, ``.5``, ``5.``, ``1e5``, ``2.5e-3``) — plus surrounding
    whitespace. Everything ``float()`` would take on top of that, such as
    underscores as digit separators (``1_000``) and non-ASCII digits
    (``١٢``), is rejected with the same ``ValueError`` as any other invalid
    format. The expression tokenizer never passes a sign — unary minus is a
    separate token — so the sign here is a convenience of the standalone API.

    NaN and infinity spellings (``nan``, ``inf``, ``infinity``, case-insensitive)
    are rejected with dedicated messages.
    """
    s = s.strip()
    if not s:
        raise ValueError("Boş sayı girişi")

    if _ASCII_NUMBER_RE.fullmatch(s):
        value = float(s)
    elif _NAN_INF_RE.fullmatch(s.lower()):
        # Preserve the dedicated NaN/infinity messages float() used to produce.
        value = float(s.lower())
    else:
        raise ValueError(f"Geçersiz sayı formatı: '{s}'")

    if math.isnan(value):
        raise ValueError("NaN (Not a Number) geçersizdir")
    if math.isinf(value):
        raise ValueError("Sonsuz değer geçersizdir")

    if value == 0.0 and any(ch in "123456789" for ch in s.lower().split("e")[0]):
        raise ValueError("Sayı sıfıra yuvarlanacak kadar küçük (alt taşma)")

    # Normalise negative zero to 0.0 so the standalone API agrees with the
    # expression-result formatting, which also shows negative zero as 0.
    if value == 0.0:
        value = 0.0

    return value


def _checked(value: float) -> float:
    """Reject results that overflowed to inf (e.g. 10 ** 308 * 10) or became NaN."""
    if not math.isfinite(value):
        raise ValueError("Sonuç çok büyük (taşma)")
    return value


def _check_power(a: float, b: float) -> float:
    """Raise ValueError if a ** b would overflow, be complex, or divide by zero.

    Returns the validated result if successful.
    """
    try:
        result = a**b
    except OverflowError:
        raise ValueError("Sonuç çok büyük (taşma)") from None
    except ZeroDivisionError:
        raise ValueError("Sıfır negatif bir üsse yükseltilemez") from None
    if isinstance(result, complex):
        # ValueError (not TypeError) is deliberate: it keeps the calculator's
        # whole error surface as one catchable family for the CLI loop.
        raise ValueError("Negatif sayının kesirli üssü tanımsızdır")  # noqa: TRY004
    return _checked(result)


def _decimal_separator_hint(style: NumberStyle) -> str:
    """Return the separator advice appropriate for ``style``.

    In a fixed style the other separator is rejected, so suggesting it as
    a decimal separator would be wrong.
    """
    if style == NumberStyle.DECIMAL_COMMA:
        return "ondalık ayırıcı olarak ',' kullanın"
    if style == NumberStyle.DECIMAL_POINT:
        return "ondalık ayırıcı olarak '.' kullanın"
    return "nokta veya virgül ondalık ayırıcıdır"


def _check_literal_style(mantissa: str, literal: str, style: NumberStyle) -> None:
    """Enforce the selected separator policy on a numeric literal.

    ``literal`` is the input as typed (exponent included) and is quoted in
    the messages; ``mantissa`` is the same literal without its exponent,
    which is what the separator checks look at.
    """
    # Two separators can only be a thousands group (unsupported) or a
    # malformed literal such as "2,5,6" — never a supported number. Checking
    # this first also keeps "1,000,000.5" from being silently normalised to
    # 1000000.5 by the comma-to-dot rewrite below.
    if sum(mantissa.count(ch) for ch in ".,") > 1:
        raise ValueError(
            f"Geçersiz sayı formatı: '{literal}' — binlik ayırıcı desteklenmez; "
            + _decimal_separator_hint(style)
        )
    if style != NumberStyle.AUTO:
        forbidden = "," if style == NumberStyle.DECIMAL_POINT else "."
        if forbidden in mantissa:
            raise ValueError(
                f"Geçersiz sayı formatı: '{literal}' — onaylanmayan ayırıcı '{forbidden}'; "
                "binlik ayırıcı desteklenmez; " + _decimal_separator_hint(style)
            )
        return

    if _AMBIGUOUS_GROUPING_RE.fullmatch(mantissa):
        point = mantissa.replace(",", ".")
        integer, fraction = point.split(".")
        as_thousands = f"{int(integer)}{fraction}"  # 1,000 -> 1000
        as_decimal = point  # 1,000 -> 1.000 -> 1
        raise AmbiguousNumberError(
            f"Belirsiz sayı: '{literal}' — binlik ayırıcı olarak {as_thousands}, "
            f"ondalık ayırıcı olarak {as_decimal} demek. "
            "Ondalık ayırıcı olarak nokta için --number-style point, "
            "virgül için --number-style comma kullanın; "
            "binlik ayırıcı desteklenmez."
        )


def _coerce_style(style: NumberStyle | str) -> NumberStyle:
    """Normalize a NumberStyle or its string value, rejecting unknown values."""
    if isinstance(style, NumberStyle):
        return style
    try:
        return NumberStyle(style)
    except ValueError:
        raise ValueError(f"Bilinmeyen sayı biçimi: '{style}'") from None


def tokenize(expr: str, style: NumberStyle | str = NumberStyle.AUTO) -> list[Token]:
    """Convert expression string into tokens (numbers, operators, parentheses, functions).

    ``style`` selects how numeric literals are read; see ``NumberStyle``. The
    default rejects literals such as ``1,000`` whose value depends on the
    assumed decimal separator, instead of silently returning one reading.
    """
    style = _coerce_style(style)
    tokens = []
    i = 0
    expr = expr.strip()

    while i < len(expr):
        ch = expr[i]

        if ch.isspace():
            i += 1
            continue

        if ch == "*" and i + 1 < len(expr) and expr[i + 1] == "*":
            # Exponentiation operator ** (must be checked before single-char operators)
            tokens.append(Token(TokenType.OPERATOR, "**"))
            i += 2
        elif ch == "^":
            # '^' is the exponent key on most calculator keypads: alias for '**'.
            tokens.append(Token(TokenType.OPERATOR, "**"))
            i += 1
        elif ch in "+-*/()":
            # Handle unary minus (negative numbers)
            # Unary minus occurs after: start of expression, an operator, opening parenthesis, or another unary minus
            if ch == "-" and (
                not tokens
                or tokens[-1].type
                in (TokenType.OPERATOR, TokenType.LPAREN, TokenType.UNARY_MINUS)
            ):
                # This is a unary minus
                tokens.append(Token(TokenType.UNARY_MINUS, ch))
                i += 1
            else:
                if ch == "(":
                    tokens.append(Token(TokenType.LPAREN, ch))
                elif ch == ")":
                    tokens.append(Token(TokenType.RPAREN, ch))
                else:
                    tokens.append(Token(TokenType.OPERATOR, ch))
                i += 1
        elif "0" <= ch <= "9" or ch == ".":
            j = i
            while j < len(expr):
                if (
                    "0" <= expr[j] <= "9"
                    or expr[j] == "."
                    or (
                        expr[j] == ","
                        and j > i
                        and "0" <= expr[j - 1] <= "9"
                        and j + 1 < len(expr)
                        and "0" <= expr[j + 1] <= "9"
                    )
                ):
                    j += 1
                else:
                    break
            mantissa_end = j
            # Optional exponent (1e5, 2.5E-3). Only consumed when digits follow,
            # so "2 * e" and "2e" keep treating 'e' as Euler's constant.
            if j < len(expr) and expr[j] in "eE":
                k = j + 1
                if k < len(expr) and expr[k] in "+-":
                    k += 1
                if k < len(expr) and "0" <= expr[k] <= "9":
                    while k < len(expr) and "0" <= expr[k] <= "9":
                        k += 1
                    j = k
            num_str = expr[i:j]
            # The separator checks must see the mantissa the user typed, not
            # the raw text: "1.000e2" is as ambiguous as "1.000".
            mantissa = expr[i:mantissa_end]
            _check_literal_style(mantissa, num_str, style)
            try:
                number = parse_number(num_str.replace(",", "."))
            except ValueError as error:
                if str(error).startswith("Geçersiz sayı formatı:"):
                    raise ValueError(f"Geçersiz sayı formatı: '{num_str}'") from None
                raise
            tokens.append(Token(TokenType.NUMBER, number))
            i = j
        elif ch.isalpha():
            # Functions and constants. Include U+0307 (combining dot above) so
            # decomposed Turkish 'I\u0307' / 'i\u0307' stays attached to the
            # word and normalizes the same way as precomposed 'İ'.
            j = i
            while j < len(expr) and (expr[j].isalpha() or expr[j] == "\u0307"):
                j += 1
            word = (
                unicodedata.normalize("NFC", expr[i:j])
                .replace("İ", "i")
                .replace("i\u0307", "i")
                .lower()
            )
            if word in ("sqrt", "sin", "cos", "tan", "log", "ln"):
                tokens.append(Token(TokenType.FUNCTION, word))
            elif word in ("pi", "e"):
                tokens.append(Token(TokenType.CONSTANT, word))
            elif _NAN_INF_RE.fullmatch(word):
                # nan/inf/infinity are not valid numbers in this calculator.
                # Route them through parse_number so they get the dedicated
                # NaN/infinity messages instead of a generic "unknown function
                # or constant" error, and so the _NAN_INF_RE check in
                # parse_number stays the single source of truth for that.
                parse_number(word)  # raises ValueError
            else:
                raise ValueError(f"Bilinmeyen fonksiyon veya sabit: '{word}'")
            i = j
        else:
            raise ValueError(f"Geçersiz karakter: '{ch}'")

    return tokens


def _validate_tokens(tokens: list[Token]) -> None:
    """Validate token sequence to ensure proper alternation between operands and operators.

    Functions must be called with parentheses (e.g., sqrt(25) not sqrt 25).
    Operands and operators must alternate properly; an operand directly
    followed by another operand reports a missing operator specifically.
    """
    if not tokens:
        raise ValueError("Geçersiz ifade")

    # A function name must be immediately followed by '('.
    for i, token in enumerate(tokens):
        if token.type == TokenType.FUNCTION and (
            i + 1 >= len(tokens) or tokens[i + 1].type != TokenType.LPAREN
        ):
            raise ValueError(f"'{token.value}' fonksiyonundan sonra '(' gerekir")

    # Check parenthesis balance up front, so a stray ')' (e.g. ")5 + 3(")
    # reports the parenthesis error instead of a generic invalid-expression one.
    depth = 0
    for token in tokens:
        if token.type == TokenType.LPAREN:
            depth += 1
        elif token.type == TokenType.RPAREN:
            depth -= 1
            if depth < 0:
                raise ValueError("Eşleşmeyen parantez")
    if depth != 0:
        raise ValueError("Eşleşmeyen parantez")

    # Token types that end an operand, and token types that can only begin
    # one. An adjacency between the two means an operator is missing:
    # "5 3", "1e 5", "2pi", "5e", "5(3)", "sqrt(25) 3". None of those
    # sequences is valid, so this cannot mask a legitimate parse.
    operand_end = {TokenType.NUMBER, TokenType.CONSTANT, TokenType.RPAREN}
    operand_start = {
        TokenType.NUMBER,
        TokenType.CONSTANT,
        TokenType.FUNCTION,
        TokenType.LPAREN,
    }

    # Check that operands and operators alternate properly.
    # Each token type lists the token types allowed immediately before it.
    # UNARY_MINUS is listed for completeness: the tokenizer only emits it after
    # the start of the expression, an operator, or '(', but keeping the entry
    # means a future tokenizer change fails loudly instead of silently passing.
    allowed_predecessors = {
        TokenType.NUMBER: {TokenType.OPERATOR, TokenType.LPAREN, TokenType.UNARY_MINUS},
        TokenType.CONSTANT: {
            TokenType.OPERATOR,
            TokenType.LPAREN,
            TokenType.UNARY_MINUS,
        },
        TokenType.FUNCTION: {
            TokenType.OPERATOR,
            TokenType.LPAREN,
            TokenType.UNARY_MINUS,
        },
        TokenType.UNARY_MINUS: {
            TokenType.OPERATOR,
            TokenType.LPAREN,
            TokenType.UNARY_MINUS,
        },
        TokenType.LPAREN: {
            TokenType.OPERATOR,
            TokenType.LPAREN,
            TokenType.UNARY_MINUS,
            TokenType.FUNCTION,
        },
        TokenType.OPERATOR: {TokenType.NUMBER, TokenType.CONSTANT, TokenType.RPAREN},
        TokenType.RPAREN: {TokenType.NUMBER, TokenType.CONSTANT, TokenType.RPAREN},
    }
    valid_first = {
        TokenType.NUMBER,
        TokenType.CONSTANT,
        TokenType.UNARY_MINUS,
        TokenType.LPAREN,
        TokenType.FUNCTION,
    }

    for i, token in enumerate(tokens):
        if i == 0:
            if token.type not in valid_first:
                raise ValueError("Geçersiz ifade")
            continue
        if token.type not in allowed_predecessors:
            # Unknown token types can only come from a hand-built token list;
            # treat them as invalid rather than raising KeyError.
            raise ValueError("Geçersiz ifade")
        prev = tokens[i - 1].type
        if prev in operand_end and token.type in operand_start:
            # Name the real problem instead of the generic "Geçersiz ifade"
            # the alternation check below would report.
            raise ValueError("İki operand arasında işleç gerekir")
        if prev not in allowed_predecessors[token.type]:
            if token.type == TokenType.RPAREN and prev in {
                TokenType.OPERATOR,
                TokenType.UNARY_MINUS,
            }:
                raise ValueError("Eksik operand")
            raise ValueError("Geçersiz ifade")

    valid_last = {TokenType.NUMBER, TokenType.CONSTANT, TokenType.RPAREN}
    if tokens[-1].type not in valid_last:
        raise ValueError("Eksik operand")


def _divide(a: float, b: float) -> float:
    """Divide a by b, rejecting a zero divisor and non-finite results."""
    if b == 0:
        raise ValueError("Sıfıra bölme tanımsızdır")
    return _checked(a / b)


# Operator dispatch table. Every result passes through _checked (or
# _check_power) so overflow to inf and NaN surface as ValueError, the
# single exception family the CLI loop catches.
OPERATORS = {
    "+": lambda a, b: _checked(operator.add(a, b)),
    "-": lambda a, b: _checked(operator.sub(a, b)),
    "*": lambda a, b: _checked(operator.mul(a, b)),
    "/": _divide,
    "**": _check_power,
}

FUNCTIONS = {
    "sqrt": lambda a: math.sqrt(a) if a >= 0 else _raise_sqrt_negative(),
    "sin": lambda a: math.sin(a),
    "cos": lambda a: math.cos(a),
    "tan": lambda a: math.tan(a),
    "log": lambda a: math.log10(a) if a > 0 else _raise_log_negative(),
    "ln": lambda a: math.log(a) if a > 0 else _raise_ln_negative(),
}


# The three helpers below never return: they exist so a function can be used
# as an expression (``math.sqrt(a) if a >= 0 else _raise_sqrt_negative()``)
# without confusing the type checker about the result type.
def _raise_sqrt_negative() -> NoReturn:
    raise ValueError("Karekök negatif sayı için tanımsızdır")


def _raise_log_negative() -> NoReturn:
    raise ValueError("Logaritma sıfır veya negatif için tanımsızdır")


def _raise_ln_negative() -> NoReturn:
    raise ValueError("Doğal logaritma sıfır veya negatif için tanımsızdır")


def to_rpn(tokens: list[Token]) -> list[str | float]:
    """Convert tokens to Reverse Polish Notation using Shunting Yard algorithm."""
    output = []
    operators: list[str] = []

    precedence = {
        "+": 1,
        "-": 1,
        "*": 2,
        "/": 2,
        "u-": 3,
        "**": 4,
    }  # ** has highest precedence

    for token in tokens:
        if token.type == TokenType.NUMBER:
            output.append(token.value)
        elif token.type == TokenType.CONSTANT:
            if token.value == "pi":
                output.append(math.pi)
            elif token.value == "e":
                output.append(math.e)
            else:
                # The tokenizer only emits pi/e; anything else is a hand-built
                # token. Dropping it would silently change the result.
                raise ValueError(f"Bilinmeyen sabit: '{token.value}'")
        elif token.type == TokenType.UNARY_MINUS:
            # Unary minus has lower precedence than ** (standard math convention)
            operators.append("u-")  # Use 'u-' to distinguish from binary '-'
        elif token.type == TokenType.LPAREN:
            operators.append(str(token.value))
        elif token.type == TokenType.RPAREN:
            while operators and operators[-1] != "(":
                output.append(operators.pop())
            if not operators:
                raise ValueError("Eşleşmeyen parantez")
            operators.pop()  # Remove '('
            # If there's a function on the stack, apply it
            if operators and operators[-1] in FUNCTIONS:
                output.append(operators.pop())
        elif token.type == TokenType.FUNCTION:
            operators.append(str(token.value))
        elif token.type == TokenType.OPERATOR:
            # '**' is right-associative: pop only strictly higher precedence.
            # Other operators are left-associative: also pop equal precedence.
            # `token.value` is str | float, so narrow it once to a str.
            op = str(token.value)
            op_precedence = precedence.get(op, 0)
            while (
                operators
                and operators[-1] != "("
                and (
                    precedence.get(operators[-1], 0) > op_precedence
                    or (
                        op != "**" and precedence.get(operators[-1], 0) == op_precedence
                    )
                )
            ):
                output.append(operators.pop())
            operators.append(op)
        else:
            # Unknown token types can only come from a hand-built token list;
            # treat them as invalid rather than silently discarding them.
            raise ValueError("Geçersiz ifade")

    while operators:
        if operators[-1] in ("(", ")"):
            raise ValueError("Eşleşmeyen parantez")
        output.append(operators.pop())

    return output


def eval_rpn(rpn: list[str | float]) -> float:
    """Evaluate Reverse Polish Notation expression."""
    stack: list[float] = []

    for token in rpn:
        if isinstance(token, (int, float)) and not isinstance(token, bool):
            try:
                number = float(token)
            except OverflowError:
                raise ValueError("Sonuç çok büyük (taşma)") from None
            if not math.isfinite(number):
                raise ValueError("Geçersiz ifade")
            stack.append(number)
        elif not isinstance(token, str):
            raise ValueError("Geçersiz ifade")  # noqa: TRY004
        elif token == "u-":
            # Unary minus - only one operand needed
            if len(stack) < 1:
                raise ValueError("Geçersiz ifade")
            a = stack.pop()
            stack.append(_checked(-a))
        elif token in FUNCTIONS:
            # Functions - one operand
            if len(stack) < 1:
                raise ValueError("Geçersiz ifade")
            a = stack.pop()
            stack.append(_checked(FUNCTIONS[token](a)))
        elif token in OPERATORS:
            # Binary operators - need two operands
            if len(stack) < 2:
                raise ValueError("Geçersiz ifade")
            b = stack.pop()
            a = stack.pop()
            stack.append(OPERATORS[token](a, b))
        else:
            raise ValueError("Geçersiz ifade")

    if len(stack) != 1:
        raise ValueError("Geçersiz ifade")

    return stack[0]


def evaluate_expression(
    expr: str, style: NumberStyle | str = NumberStyle.AUTO
) -> float:
    """Evaluate a full mathematical expression with operator precedence.

    Supports:
    - Basic operations: +, -, *, /
    - Operator precedence: * and / before + and -
    - Left-to-right associativity
    - Parentheses for grouping
    - Negative numbers
    - Decimals
    - Flexible spacing
    - Exponentiation with ** (right-associative), also written ^
    - Functions: sqrt, sin, cos, tan, log (base 10), ln.
      They must be called with parentheses (e.g., sqrt(25)).
    - Constants: pi, e
    - Scientific notation: 1e5, 2.5E-3
    - Decimal comma between digits: 2,5 is the same number as 2.5
    - Exponentiation binds tighter than unary minus, so -2 ** 2 == -4 (like Python)

    ``style`` selects how numeric literals are read; see ``NumberStyle``. The
    default rejects literals such as ``1,000`` or ``1.000e2`` whose value
    depends on the assumed decimal separator, rather than returning one of
    the two possible answers without saying so. Pass ``NumberStyle.DECIMAL_POINT``
    or ``NumberStyle.DECIMAL_COMMA`` to fix the locale explicitly; the other
    separator is rejected, regardless of the number of fractional digits.
    """
    if not expr or not expr.strip():
        raise ValueError("Boş ifade girilemez")

    tokens = tokenize(expr, style)

    # Validate token sequence for strict syntax
    _validate_tokens(tokens)

    # Convert to RPN
    rpn = to_rpn(tokens)

    # Evaluate RPN
    return eval_rpn(rpn)


def parse_style(value: str) -> NumberStyle:
    """Translate a command-line ``--number-style`` value.

    ``auto`` keeps the locale-independent default; ``point`` and ``comma``
    fix the decimal separator, which is how a user states the locale that
    ``auto`` refuses to guess.
    """
    try:
        return NumberStyle(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"geçersiz sayı biçimi: '{value}' "
            f"(seçenekler: {', '.join(s.value for s in NumberStyle)})"
        ) from None


class _SingleExpressionAction(argparse.Action):
    """Store a single ``-e``/``--expression`` value, rejecting duplicates."""

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: str | Sequence[object] | None,
        option_string: str | None = None,
    ) -> None:
        if getattr(namespace, self.dest, None) is not None:
            parser.error(f"argument {option_string}: yalnızca bir kez belirtilebilir")
        setattr(namespace, self.dest, values)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="calculator",
        description="Türkçe arayüzlü ifade hesap makinesi.",
        allow_abbrev=False,
    )
    parser.add_argument(
        "--number-style",
        type=parse_style,
        default=NumberStyle.AUTO,
        metavar="{auto,point,comma}",
        help=(
            "sayıları okuma biçimi: auto (varsayılan) noktayı ve virgülü "
            "ondalık ayırıcı sayar ve 1,000 gibi belirsiz sayıları reddeder; "
            "point ondalık ayırıcıyı nokta, comma virgül olarak sabitler "
            "(diğeri binlik ayırıcı sayılır ve desteklenmez)"
        ),
    )
    parser.add_argument(
        "-e",
        "--expression",
        action=_SingleExpressionAction,
        metavar="İFADE",
        help="değerlendirilecek tek bir ifade; sonucu yazdırıp çıkılır",
    )
    parser.add_argument(
        "file",
        nargs="?",
        metavar="DOSYA",
        help='satır satır okunacak ifade dosyası; "-" standart girdiyi okur',
    )
    return parser


def _format_result(result: float) -> str:
    """Format a result for display, showing negative zero as zero."""
    if result == 0:
        result = 0.0
    return f"{result:.15g}"


def _run_batch(source: Iterable[str], number_style: NumberStyle) -> bool:
    """Read expressions from ``source`` one per line and print each result.

    Blank lines are skipped. A ``ValueError`` on one line is reported as a
    ``Hata:`` line and processing continues with the next line, so a single
    bad expression does not abort the whole batch. Returns ``True`` if every
    evaluated line succeeded, or ``False`` if at least one line failed.
    """
    had_error = False
    for line in source:
        expr = line.strip()
        if not expr:
            continue
        try:
            result = evaluate_expression(expr, number_style)
        except ValueError as error:
            print(f"Hata: {error}")
            had_error = True
            continue
        print(f"Sonuç: {_format_result(result)}")
    return not had_error


def _expression_args(argv: Sequence[str]) -> list[str]:
    """Attach explicit expression values so argparse accepts leading minuses.

    Preserve recognized options and the end-of-options marker, so missing
    values still produce argparse's normal diagnostics. ``-e`` itself is a
    valid expression (negated Euler's constant), so ``["-e", "-e"]`` attaches
    the second ``-e`` as the expression value rather than treating it as a
    missing-argument error.
    """
    normalized: list[str] = []
    non_expr_options = {"-h", "--help", "--expression", "--number-style", "--"}
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--":
            normalized.extend(argv[i:])
            break
        if arg == "--number-style" and i + 1 < len(argv):
            normalized.extend(argv[i : i + 2])
            i += 2
        elif (
            arg in {"-e", "--expression"}
            and i + 1 < len(argv)
            and argv[i + 1].split("=", 1)[0] not in non_expr_options
        ):
            normalized.append(f"{arg}={argv[i + 1]}")
            i += 2
        else:
            normalized.append(arg)
            i += 1
    return normalized


def main(
    argv: Sequence[str] | None = None, *, style: NumberStyle | str | None = None
) -> None:
    """Run the interactive CLI, or a non-interactive batch/single-expression mode.

    ``argv`` and ``style`` exist so tests and embedders can supply the parsed
    arguments directly; ``style`` overrides what ``argv`` would select.

    When ``-e``/``--expression`` is given, the single expression is evaluated
    and the result is printed (no banner), exiting non-zero on error. When a
    positional ``file`` is given, expressions are read from it one per line
    (use ``-`` for standard input), exiting non-zero after the batch if any
    line failed. Otherwise the interactive loop runs.
    """
    parser = _build_parser()
    args = parser.parse_args(_expression_args(sys.argv[1:] if argv is None else argv))
    if args.expression is not None and args.file is not None:
        parser.error("--expression ve DOSYA birlikte kullanılamaz")
    number_style = _coerce_style(style) if style is not None else args.number_style

    # Single-expression mode: clean, scripting-friendly output, no banner.
    if args.expression is not None:
        try:
            result = evaluate_expression(args.expression, number_style)
        except ValueError as error:
            print(f"Hata: {error}")
            sys.exit(1)
        print(f"Sonuç: {_format_result(result)}")
        return

    # Batch mode: expressions from a file (one per line) or from stdin ("-").
    if args.file is not None:
        try:
            if args.file == "-":
                succeeded = _run_batch(sys.stdin, number_style)
            else:
                with open(args.file, encoding="utf-8") as source:
                    succeeded = _run_batch(source, number_style)
        except (OSError, UnicodeError) as error:
            print(f"Hata: Girdi okunamadı: {error}", file=sys.stderr)
            sys.exit(1)
        if not succeeded:
            sys.exit(1)
        return

    print("Hesap Makinesi")
    print("İşlemler: +, -, *, /, ** veya ^ (üs alma)")
    print("Fonksiyonlar: sqrt, sin, cos, tan, log, ln")
    print("Sabitler: pi, e")
    print("Parantez desteklenir: (5 + 3) * 2")
    print("Örnekler: 5 + 3 * 2, (5 + 3) * 2, sqrt(25), 2 ** 3, sin(pi/2)")
    if number_style == NumberStyle.AUTO:
        print(
            "Sayı biçimi: otomatik (belirsiz sayılar reddedilir; --number-style point|comma)"
        )
    else:
        print(f"Sayı biçimi: {number_style.value} ({_STYLE_LABELS[number_style]})")
    print("Çıkmak için 'q' veya 'quit' yazın")

    while True:
        try:
            expr = input("\nİşlem girin (örn: 5 + 3): ")
            if expr.strip().lower() in {"q", "quit"}:
                break
            if not expr.strip():
                continue

            result = evaluate_expression(expr, number_style)
            print(f"Sonuç: {_format_result(result)}")

        except ValueError as e:
            print(f"Hata: {e}")
        except KeyboardInterrupt:
            print("\nÇıkılıyor...")
            break
        except EOFError:
            break

    print("Güle güle!")


if __name__ == "__main__":
    main()
