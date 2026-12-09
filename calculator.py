"""Simple calculator implementation."""

import math
import operator
import re
from dataclasses import dataclass
from enum import Enum
from typing import NoReturn

_AMBIGUOUS_THOUSANDS_RE = re.compile(r"(?<![\w.,])([0-9]{1,3})[.,][0-9]{3}(?![\w.,])")
# The only numeric literal grammar the calculator accepts: an optional sign,
# ASCII digits with at most one dot, and an optional exponent. float() on its
# own additionally takes underscores ("1_000") and non-ASCII digits ("١٢"),
# which the expression tokenizer rejects — parse_number() must not let them
# slip in through the back door.
_ASCII_NUMBER_RE = re.compile(r"[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?")
# Spellings that float() additionally accepts for NaN/infinity, kept so those
# inputs still get the dedicated messages instead of the generic format error.
_NAN_INF_RE = re.compile(r"[+-]?(nan|inf|infinity)")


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


def tokenize(expr: str) -> list[Token]:
    """Convert expression string into tokens (numbers, operators, parentheses, functions)."""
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
            try:
                number = parse_number(num_str.replace(",", "."))
            except ValueError as error:
                if str(error).startswith("Geçersiz sayı formatı:"):
                    raise ValueError(f"Geçersiz sayı formatı: '{num_str}'") from None
                raise
            tokens.append(Token(TokenType.NUMBER, number))
            i = j
        elif ch.isalpha():
            # Functions and constants
            j = i
            while j < len(expr) and expr[j].isalpha():
                j += 1
            word = expr[i:j].replace("İ", "i").lower()
            if word in ("sqrt", "sin", "cos", "tan", "log", "ln"):
                tokens.append(Token(TokenType.FUNCTION, word))
            elif word in ("pi", "e"):
                tokens.append(Token(TokenType.CONSTANT, word))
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
        if isinstance(token, float):
            if not math.isfinite(token):
                raise ValueError("Geçersiz ifade")  # noqa: TRY004
            stack.append(token)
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


def evaluate_expression(expr: str) -> float:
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
    """
    if not expr or not expr.strip():
        raise ValueError("Boş ifade girilemez")

    tokens = tokenize(expr)

    # Validate token sequence for strict syntax
    _validate_tokens(tokens)

    # Convert to RPN
    rpn = to_rpn(tokens)

    # Evaluate RPN
    return eval_rpn(rpn)


def main() -> None:
    print("Hesap Makinesi")
    print("İşlemler: +, -, *, /, ** veya ^ (üs alma)")
    print("Fonksiyonlar: sqrt, sin, cos, tan, log, ln")
    print("Sabitler: pi, e")
    print("Parantez desteklenir: (5 + 3) * 2")
    print("Örnekler: 5 + 3 * 2, (5 + 3) * 2, sqrt(25), 2 ** 3, sin(pi/2)")
    print("Çıkmak için 'q' veya 'quit' yazın")

    while True:
        try:
            expr = input("\nİşlem girin (örn: 5 + 3): ")
            if expr.strip().lower() in {"q", "quit"}:
                break
            if not expr.strip():
                continue

            result = evaluate_expression(expr)
            if any(
                int(match.group(1)) > 0
                for match in _AMBIGUOUS_THOUSANDS_RE.finditer(expr)
            ):
                print(
                    "Uyarı: Binlik ayırıcı desteklenmez; nokta ve virgül ondalık ayırıcıdır."
                )
            if result == 0:
                result = 0.0
            print(f"Sonuç: {result:.15g}")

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
