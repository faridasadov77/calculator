"""Stable calculator error codes and localized message templates."""

# Both languages are defined together so adding a diagnostic cannot silently
# lose its detail in the CLI. API exceptions render in Turkish for compatibility.
MESSAGES: dict[str, tuple[str, str]] = {
    "resource_limit": (
        "Hesaplama kaynak sınırını aştı ({limit} işlem)",
        "Evaluation resource limit exceeded ({limit} operations)",
    ),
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
        "Geçersiz sayı formatı: '{literal}' — binlik ayırıcı desteklenmez (bu biçimde); {hint}",
        "Invalid number format: '{literal}' — thousands separators are unsupported in this style; {hint_en}",
    ),
    "separator": (
        "Geçersiz sayı formatı: '{literal}' — onaylanmayan ayırıcı '{separator}'; binlik ayırıcı desteklenmez (bu biçimde); {hint}",
        "Invalid number format: '{literal}' — separator '{separator}' is not allowed in this number style; thousands separators are unsupported in this style; {hint_en}",
    ),
    "ambiguous": (
        "Belirsiz sayı: '{literal}' — binlik ayırıcı olarak {thousands}, ondalık ayırıcı olarak {decimal} demek. Ondalık ayırıcıyı açıkça belirtin (Python API'de style='point'/'comma', CLI'de --number-style point/comma); binlik ayırıcı desteklenmez (auto biçiminde).",
        "Ambiguous number: '{literal}' — {thousands} with a thousands separator, {decimal} with a decimal separator. Choose the decimal separator explicitly (Python API: style='point' or 'comma'; CLI: --number-style point or comma); thousands separators are unsupported in auto mode.",
    ),
    "nan": ("NaN (Not a Number) geçersizdir", "NaN is not allowed"),
    "infinity": ("Sonsuz değer geçersizdir", "Infinity is not allowed"),
    "underflow": (
        "Sayı sıfıra yuvarlanacak kadar küçük (alt taşma)",
        "Number is too small to represent (underflow)",
    ),
    "overflow": (
        "Sayı veya sonuç çok büyük (taşma)",
        "Numeric value or result is too large (overflow)",
    ),
    "display_limit": (
        "Sayı gösterimi sınırı aşıldı (en fazla {limit} bit)",
        "Number rendering limit exceeded (maximum {limit} bits)",
    ),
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
        "Sıfıra bölme veya mod alma tanımsızdır",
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
    "calculator_input": (
        "'{parameter}' değeri bu hesaplama için geçerli değil: {expected}",
        "'{parameter}' is not valid for this calculation: {expected}",
    ),
    "tan_pole": (
        "Tanjant π/2'nin tek katlarında tanımsızdır",
        "Tangent is undefined at odd multiples of pi/2",
    ),
    "trig_precision": (
        "Trigonometri girdisi çok büyük; açı duyarlılığı kayboldu",
        "Trigonometric argument is too large for meaningful angle precision",
    ),
    "invalid_name_value": (
        "'{name}' değeri sonlu bir gerçek sayı olmalıdır",
        "'{name}' must be a finite real number",
    ),
    "precision_range": (
        "Ondalık hassasiyet {minimum} ile {maximum} basamak arasında olmalıdır",
        "Decimal precision must be between {minimum} and {maximum} digits",
    ),
    "unknown_angle_unit": (
        "Bilinmeyen açı birimi: '{unit}' (radians veya degrees kullanın)",
        "Unknown angle unit: '{unit}' (use radians or degrees)",
    ),
    # ``expected`` is derived from the structured ``minimum``/``maximum``
    # details in ``CalculatorError.localized`` so both languages render it
    # natively; a caller may still pass an explicit ``expected`` string.
    "function_arity": (
        "'{name}' fonksiyonu {expected} bağımsız değişken bekler; {actual} verildi",
        "'{name}' expects {expected} argument(s); got {actual}",
    ),
    "reserved_name": (
        "'{name}' adı sabit, fonksiyon veya ayrılmış ad olduğu için kullanılamaz",
        "'{name}' is reserved for a constant, function, or built-in name",
    ),
    "invalid_assignment": (
        "Bir ifadede yalnızca tek bir atama işleci kullanılabilir",
        "Only one assignment operator is allowed in an expression",
    ),
    "invalid_encoding": (
        "Geçersiz UTF-8 baytı (0x{byte}); girdi UTF-8 olarak kodlanmalıdır",
        "Invalid UTF-8 byte (0x{byte}); input must be encoded as UTF-8",
    ),
    "input_error": (
        "Girdi okunamadı: {message}",
        "Could not read input: {message}",
    ),
    "complex_unsupported": (
        "Karmaşık sayı kipinde '{name}' desteklenmiyor",
        "'{name}' is not supported in complex mode",
    ),
    "symbolic_unsupported": (
        "Yalnızca x değişkenli polinom işlemleri desteklenir",
        "Only polynomial operations in x are supported",
    ),
    "symbolic_limit": (
        "Polinomun derecesi veya katsayı büyüklüğü sınırı aşıldı",
        "Polynomial degree or coefficient size limit exceeded",
    ),
    "cas_unavailable": (
        "Sembolik matematik için SymPy kurulmalıdır",
        "SymPy must be installed to use symbolic mathematics",
    ),
    "cas_limit": (
        "Sembolik hesaplama sınırı aşıldı ({limit})",
        "Symbolic computation limit exceeded ({limit})",
    ),
    "cas_invalid_assumptions": (
        "Sembol varsayımları geçersiz",
        "Invalid symbolic assumptions",
    ),
    "cas_invalid_names": (
        "Sembol değerleri geçersiz",
        "Invalid symbolic names",
    ),
    "cas_invalid_name": (
        "Geçersiz sembol adı: '{name}'",
        "Invalid symbolic name: '{name}'",
    ),
    "cas_reserved_name": (
        "'{name}' sembol adı olarak kullanılamaz",
        "'{name}' cannot be used as a symbolic name",
    ),
    "cas_invalid_value": (
        "'{name}' geçerli bir sembolik sayı veya ifade değil",
        "'{name}' is not a valid symbolic number or expression",
    ),
    "cas_function_arguments": (
        "'{function}' fonksiyonuna geçersiz sayıda bağımsız değişken verildi",
        "Invalid number of arguments for '{function}'",
    ),
    "cas_unknown_function": (
        "Sembolik fonksiyon izin verilenler arasında değil: '{function}'",
        "Symbolic function is not allow-listed: '{function}'",
    ),
    "cas_function_error": (
        "'{function}' sembolik fonksiyonu bu girdilerle çalıştırılamadı",
        "Symbolic function '{function}' could not be applied to these arguments",
    ),
    "cas_result_error": (
        "Sembolik sonuç güvenli biçimde oluşturulamadı",
        "The symbolic result could not be represented safely",
    ),
    "cas_invalid_equation": (
        "Denklem tek bir '=' içermeli ve iki tarafı da dolu olmalıdır",
        "An equation must contain one '=' with a non-empty expression on each side",
    ),
    "cas_invalid_function_definition": (
        "Geçersiz fonksiyon tanımı; 'ad(parametreler) := gövde' biçimini kullanın",
        "Invalid function definition; use the form 'name(parameters) := body'",
    ),
    "cas_invalid_matrix": (
        "Matris satırları boş hücre içeremez",
        "Matrix rows cannot contain empty cells",
    ),
    "cas_matrix_shape": (
        "Matris satırlarının sütun sayıları eşit olmalıdır",
        "Matrix rows must have the same number of columns",
    ),
    "cas_backend_error": (
        "Sembolik motor bu ifadeyi işleyemedi ({operation}; {error})",
        "The symbolic engine could not process this expression ({operation}; {error})",
    ),
    "cas_operation_error": (
        "Sembolik '{operation}' işlemi çözülemedi",
        "Symbolic '{operation}' operation could not be completed",
    ),
    "cas_unknown_operation": (
        "Bilinmeyen sembolik işlem: '{operation}'",
        "Unknown symbolic operation: '{operation}'",
    ),
    "cas_order_range": (
        "Türev/seri derecesi 1 ile {maximum} arasında olmalıdır",
        "Derivative/series order must be between 1 and {maximum}",
    ),
    "cas_invalid_direction": (
        "Limit yönü '+' veya '-' olmalıdır",
        "Limit direction must be '+' or '-'",
    ),
    "unknown_unit": (
        "Bilinmeyen birim: '{unit}'",
        "Unknown unit: '{unit}'",
    ),
    "incompatible_units": (
        "Uyumsuz birimler: '{source}' ve '{target}'",
        "Incompatible units: '{source}' and '{target}'",
    ),
    "empty_expression": ("Boş ifade girilemez", "Expression cannot be empty"),
    "bit_width_range": (
        "Bit genişliği {minimum} ile {maximum} arasında olmalıdır",
        "Bit width must be between {minimum} and {maximum}",
    ),
    "integer_expected": (
        "Bitwise işlem tamsayı gerektirir",
        "Bitwise operation requires an integer operand",
    ),
}

_DETAIL_PREVIEW_LENGTH = 80
_DETAIL_PREVIEW_PREFIX = 28
_DETAIL_PREVIEW_SUFFIX = 20


def _bounded_detail(value: str, language: str) -> str:
    """Shorten user-controlled detail text before it reaches an error message."""
    if len(value) <= _DETAIL_PREVIEW_LENGTH:
        return value
    preview = value[:_DETAIL_PREVIEW_PREFIX] + "…" + value[-_DETAIL_PREVIEW_SUFFIX:]
    count = f"{len(value)} characters" if language == "en" else f"{len(value)} karakter"
    return f"{preview} ({count})"


def _arity_expectation(minimum: object, maximum: object, language: str) -> str:
    """Render an arity bound as an English or Turkish phrase.

    ``maximum is None`` means the function is variadic (``at least minimum``);
    equal bounds are the exact count. The detail stays structured in
    ``details`` so the JSON surfaces can branch on the numbers instead of
    parsing prose.
    """
    if maximum is None:
        return f"at least {minimum}" if language == "en" else f"en az {minimum}"
    if minimum == maximum:
        return str(minimum)
    return (
        f"{minimum} or {maximum}" if language == "en" else f"{minimum} veya {maximum}"
    )


class CalculatorError(ValueError):
    """A calculator failure with a stable code and structured parameters.

    ``position`` is an optional zero-based character offset into the original
    expression, used by the CLI to point at the offending input. It is kept
    separate from ``details`` so message templates never depend on it.
    """

    def __init__(
        self, code: str, *, position: int | None = None, **details: object
    ) -> None:
        self.code = code
        self.position = position
        self.details = details
        super().__init__(self.localized("tr"))

    def localized(self, language: str) -> str:
        """Render a localized message, including a safe fallback for custom errors."""
        templates = MESSAGES.get(self.code)
        if templates is None:
            code = _bounded_detail(self.code, language)
            return (
                f"Bilinmeyen hesaplama hatası: '{code}'"
                if language != "en"
                else f"Unknown calculator error: '{code}'"
            )

        details = {
            key: _bounded_detail(value, language) if isinstance(value, str) else value
            for key, value in self.details.items()
        }
        if (
            self.code == "function_arity"
            and "expected" not in details
            and "minimum" in details
        ):
            # ``_check_function_arity`` passes structured bounds; the phrase
            # is only built here so ``str(error)`` (Turkish) and
            # ``localized("en")`` never leak the other language's wording.
            details["expected"] = _arity_expectation(
                details["minimum"], details.get("maximum"), language
            )
        if language == "en" and "hint" in details and "hint_en" not in details:
            # Embedders constructing separator/grouping errors by hand may only
            # supply ``hint``; degrade gracefully instead of raising KeyError.
            details["hint_en"] = details["hint"]
        try:
            return templates[1 if language == "en" else 0].format(**details)
        except KeyError as missing:
            # A public exception constructed manually should remain a usable
            # ValueError even when its code is known but its details are not.
            detail = str(missing.args[0]) if missing.args else "?"
            return (
                f"Hesaplama hatası '{self.code}': eksik ayrıntı '{detail}'"
                if language != "en"
                else f"Calculator error '{self.code}': missing detail '{detail}'"
            )


class AmbiguousNumberError(CalculatorError):
    """A literal whose meaning depends on the decimal separator."""
