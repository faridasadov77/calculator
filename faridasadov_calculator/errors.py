"""Stable calculator error codes and localized message templates."""

# Both languages are defined together so adding a diagnostic cannot silently
# lose its detail in the CLI. API exceptions render in Turkish for compatibility.
MESSAGES: dict[str, tuple[str, str]] = {
    "expression_too_long": (
        "İfade çok uzun (en fazla {limit} karakter)",
        "Expression is too long (maximum {limit} characters)",
    ),
    "empty_number": ("Boş sayı girişi", "Empty number"),
    "invalid_number": (
        "Geçersiz sayı formatı: '{literal}'",
        "Invalid number format: '{literal}'",
    ),
    "grouping": (
        "Geçersiz sayı formatı: '{literal}' — binlik ayırıcı desteklenmez; {hint}",
        "Invalid number format: '{literal}' — check --number-style; thousands separators are unsupported",
    ),
    "separator": (
        "Geçersiz sayı formatı: '{literal}' — onaylanmayan ayırıcı '{separator}'; binlik ayırıcı desteklenmez; {hint}",
        "Invalid number format: '{literal}' — check --number-style; thousands separators are unsupported",
    ),
    "ambiguous": (
        "Belirsiz sayı: '{literal}' — binlik ayırıcı olarak {thousands}, ondalık ayırıcı olarak {decimal} demek. Ondalık ayırıcı olarak nokta için --number-style point, virgül için --number-style comma kullanın; binlik ayırıcı desteklenmez.",
        "Ambiguous number: '{literal}' — {thousands} with a thousands separator, {decimal} with a decimal separator. Use --number-style point or comma; thousands separators are unsupported.",
    ),
    "nan": ("NaN (Not a Number) geçersizdir", "NaN is not allowed"),
    "infinity": ("Sonsuz değer geçersizdir", "Infinity is not allowed"),
    "underflow": (
        "Sayı sıfıra yuvarlanacak kadar küçük (alt taşma)",
        "Number is too small to represent (underflow)",
    ),
    "overflow": ("Sonuç çok büyük (taşma)", "Result is too large (overflow)"),
    "unknown_style": (
        "Bilinmeyen sayı biçimi: '{style}'",
        "Unknown number style: '{style}'",
    ),
    "zero_power": (
        "Sıfır negatif bir üsse yükseltilemez",
        "Zero cannot be raised to a negative power",
    ),
    "complex_power": (
        "Negatif sayının kesirli üssü tanımsızdır",
        "A negative base cannot have a fractional exponent",
    ),
    "invalid_expression": ("Geçersiz ifade", "Invalid expression"),
    "unknown_name": (
        "Bilinmeyen fonksiyon veya sabit: '{name}'",
        "Unknown function or constant: '{name}'",
    ),
    "unknown_constant": ("Bilinmeyen sabit: '{name}'", "Unknown constant: '{name}'"),
    "invalid_character": (
        "Geçersiz karakter: '{character}'",
        "Invalid character: '{character}'",
    ),
    "function_parenthesis": (
        "'{name}' fonksiyonundan sonra '(' gerekir",
        "'{name}' must be followed by '('",
    ),
    "parenthesis": ("Eşleşmeyen parantez", "Unmatched parentheses"),
    "missing_operator": (
        "İki operand arasında işleç gerekir",
        "An operator is required between operands",
    ),
    "missing_operand": ("Eksik operand", "Missing operand"),
    "division_zero": (
        "Sıfıra bölme tanımsızdır",
        "Division or modulo by zero is undefined",
    ),
    "sqrt_domain": (
        "Karekök negatif sayı için tanımsızdır",
        "Square root of a negative number is undefined",
    ),
    "log_domain": (
        "Logaritma sıfır veya negatif için tanımsızdır",
        "Logarithm requires a positive argument",
    ),
    "ln_domain": (
        "Doğal logaritma sıfır veya negatif için tanımsızdır",
        "Natural logarithm requires a positive argument",
    ),
    "domain": (
        "Fonksiyonun tanım kümesi dışında",
        "Argument is outside the function's domain",
    ),
    "empty_expression": ("Boş ifade girilemez", "Expression cannot be empty"),
}


class CalculatorError(ValueError):
    """A calculator failure with a stable code and structured parameters."""

    def __init__(self, code: str, **details: object) -> None:
        self.code = code
        self.details = details
        super().__init__(self.localized("tr"))

    def localized(self, language: str) -> str:
        return MESSAGES[self.code][1 if language == "en" else 0].format(**self.details)


class AmbiguousNumberError(CalculatorError):
    """A literal whose meaning depends on the decimal separator."""
