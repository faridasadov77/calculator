/**
 * Hesap makinesi motorunun JavaScript portu.
 *
 * Bu modül, `faridasadov_calculator` paketinin ifade motorunu (tokenizer →
 * örtük çarpma → sözdizimi doğrulama → shunting-yard → RPN değerlendirme)
 * tarayıcıda çalışacak şekilde port eder. Varsayılan sayı modeli Python
 * motorunun ikili64 (float) yoludur; çok büyük tam sonuçlar için BigInt
 * kullanılır. Python tarafındaki Decimal yedeklemesi (çok küçük/büyük
 * değerler) web sürümünde üst/alt taşma hatasına karşılık gelir.
 */

import { evaluateCasStatement, solveEquationForNumeric } from "./cas.js";
import { evaluateComplexExpression } from "./complex.js";
import { evaluateDecimalExpression } from "./decimal.js";
import { convertUnits, resolveUnit } from "./units.js";

export const MAX_EXPRESSION_LENGTH = 100000;
export const MAX_FACTORIAL = 10000;
export const MAX_HISTORY_ENTRIES = 10000;
/** BigInt sonuçlarının bit uzunluğu üst sınırı (bkz. `bigintPower`). */
export const MAX_BIGINT_RESULT_BITS = 1000000;
const MAX_EXACT_TRIG_MULTIPLE = 1000000;
const INTEGER_AGGREGATE_LIMIT = 10n ** 1000n;
const MAX_FLOAT_INT = Number.MAX_VALUE;
const MAX_FLOAT_INT_BIGINT = BigInt(MAX_FLOAT_INT);
// Python tarafındaki `_MAX_BIT_WIDTH - 1`: kaydırma miktarı bu değeri
// aşarsa yönünden bağımsız taşma hatası verilir.
const MAX_SHIFT = 1023n;

/** Prototip zincirinden gelmeyen sahiplik denetimi (kullanıcı anahtarları için). */
const hasOwn = (obj, key) => obj != null && Object.hasOwn(obj, key);
/** Prototipi olmayan sözlük; `"constructor" in dict` gibi tuzakları önler. */
const nullDict = (entries = {}) => Object.assign(Object.create(null), entries);

// ---------------------------------------------------------------------------
// Hata türü ve yerelleştirilmiş iletiler (errors.py ile aynı kodlar)
// ---------------------------------------------------------------------------

export const MESSAGES = nullDict({
  expression_too_long: "İfade çok uzun (en fazla {limit} karakter)",
  empty_expression: "Boş ifade",
  invalid_number: "Geçersiz sayı formatı: '{literal}'",
  separator: "Geçersiz sayı formatı: '{literal}' — onaylanmayan ayırıcı '{separator}'; binlik ayırıcı desteklenmez (bu biçimde); {hint}",
  grouping: "Geçersiz sayı formatı: '{literal}' — binlik ayırıcı desteklenmez (bu biçimde); {hint}",
  ambiguous: "Belirsiz sayı: '{literal}' — binlik ayırıcı olarak {thousands}, ondalık ayırıcı olarak {decimal} demek. Ondalık ayırıcıyı açıkça belirtin (Python API'de style='point'/'comma', CLI'de --number-style point/comma); binlik ayırıcı desteklenmez (auto biçiminde).",
  unknown_style: "Bilinmeyen sayı biçimi: '{style}'",
  invalid_number_value: "Geçersiz sayı",
  underflow: "Sayı sıfıra yuvarlanacak kadar küçük (alt taşma)",
  overflow: "Sayı veya sonuç çok büyük (taşma)",
  zero_power: "Sıfır negatif bir üsse yükseltilemez",
  complex_power: "Negatif sayının kesirli üssü tanımsızdır",
  invalid_expression: "Geçersiz ifade",
  unknown_name: "Bilinmeyen fonksiyon veya sabit: '{name}'",
  invalid_character: "Geçersiz karakter: '{character}'",
  function_parenthesis: "'{name}' fonksiyonundan sonra '(' gerekir",
  parenthesis: "Eşleşmeyen parantez",
  missing_operator: "İki operand arasında işleç gerekir",
  missing_operand: "Eksik operand",
  division_zero: "Sıfıra bölme veya mod alma tanımsızdır",
  sqrt_domain: "Karekök negatif sayı için tanımsızdır",
  log_domain: "Logaritma sıfır veya negatif için tanımsızdır",
  ln_domain: "Doğal logaritma sıfır veya negatif için tanımsızdır",
  domain: "Fonksiyonun tanım kümesi dışında",
  integer_expected: "Tam sayı bekleniyordu",
  tan_pole: "Tanjant π/2'nin tek katlarında tanımsızdır",
  trig_precision: "Trigonometri girdisi çok büyük; açı duyarlılığı kayboldu",
  function_arity: "'{name}' fonksiyonu {minimum}..{maximum} argüman alır (verilen: {actual})",
  reserved_name: "'{name}' adı ayırtılmış (kullanılamaz)",
  invalid_assignment: "Geçersiz atama",
  unknown_angle_unit: "Bilinmeyen açı birimi: '{unit}'",
  nan: "NaN (Not a Number) geçersizdir",
  infinity: "Sonsuz değer geçersizdir",
  unknown_constant: "Bilinmeyen sabit: '{name}'",
  invalid_name_value: "'{name}' değeri sonlu bir gerçek sayı olmalıdır",
  // Yeni kipler (karmaşık sayılar, sembolik CAS, birim dönüşümü, ondalık
  // hassasiyet, çevrimdışı araçlar) için errors.py ile aynı kodlar.
  resource_limit: "Hesaplama kaynak sınırını aştı ({limit} işlem)",
  empty_number: "Boş sayı girişi",
  display_limit: "Sayı gösterimi sınırı aşıldı (en fazla {limit} bit)",
  calculator_input: "'{parameter}' değeri bu hesaplama için geçerli değil: {expected}",
  precision_range: "Ondalık hassasiyet {minimum} ile {maximum} basamak arasında olmalıdır",
  unknown_unit: "Bilinmeyen birim: '{unit}'",
  incompatible_units: "Uyumsuz birimler: '{source}' ve '{target}'",
  complex_unsupported: "Karmaşık sayı kipinde '{name}' desteklenmiyor",
  symbolic_unsupported: "Yalnızca x değişkenli polinom işlemleri desteklenir",
  symbolic_limit: "Polinomun derecesi veya katsayı büyüklüğü sınırı aşıldı",
  cas_limit: "Sembolik hesaplama sınırı aşıldı ({limit})",
  cas_invalid_equation: "Denklem tek bir '=' içermeli ve iki tarafı da dolu olmalıdır",
  cas_unknown_function: "Sembolik fonksiyon izin verilenler arasında değil: '{function}'",
  cas_function_arguments: "'{function}' fonksiyonuna geçersiz sayıda bağımsız değişken verildi",
  cas_function_error: "'{function}' sembolik fonksiyonu bu girdilerle çalıştırılamadı",
  cas_operation_error: "Sembolik '{operation}' işlemi çözülemedi",
  cas_unknown_operation: "Bilinmeyen sembolik işlem: '{operation}'",
  cas_order_range: "Türev/seri derecesi 1 ile {maximum} arasında olmalıdır",
  cas_invalid_direction: "Limit yönü '+' veya '-' olmalıdır",
  cas_invalid_function_definition: "Geçersiz fonksiyon tanımı; 'ad(parametreler) := gövde' biçimini kullanın",
  cas_invalid_name: "Geçersiz sembol adı: '{name}'",
  cas_reserved_name: "'{name}' sembol adı olarak kullanılamaz",
  cas_invalid_value: "'{name}' geçerli bir sembolik sayı veya ifade değil",
  cas_result_error: "Sembolik sonuç güvenli biçimde oluşturulamadı",
  cas_invalid_matrix: "Matris satırları boş hücre içeremez",
  cas_matrix_shape: "Matris satırlarının sütun sayıları eşit olmalıdır",
});

export class CalcError extends Error {
  constructor(code, details = {}) {
    const template = (hasOwn(MESSAGES, code) ? MESSAGES[code] : undefined) ?? code;
    super(template.replace(/\{(\w+)\}/g, (_, key) => String(details[key] ?? `{${key}}`)));
    this.name = "CalcError";
    this.code = code;
    this.details = details;
  }
}

const fail = (code, details) => {
  throw new CalcError(code, details);
};

// ---------------------------------------------------------------------------
// Karakter ve sözcük normalizasyonu
// ---------------------------------------------------------------------------

const SUPERSCRIPT_DIGITS = nullDict({
  "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4",
  "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9",
});

const OPERATOR_ALIASES = nullDict({
  "×": "*", "·": "*", "⋅": "*", "∙": "*", "•": "*", "÷": "/",
});

// Her Unicode Nd bloğu, kod noktası ardışık 0..9 hanelerinden oluşur;
// aşağıdaki liste her bloğun '0' haneli kod noktasını tutar (Python'un
// `unicodedata.decimal` karşılığı; `Number(ch)` ASCII dışı hanelerde NaN
// verdiği için aralık araması gerekir).
const UNICODE_DECIMAL_ZEROS = [0x30, 0x660, 0x6f0, 0x7c0, 0x966, 0x9e6, 0xa66, 0xae6, 0xb66, 0xbe6, 0xc66, 0xce6, 0xd66, 0xde6, 0xe50, 0xed0, 0xf20, 0x1040, 0x1090, 0x17e0, 0x1810, 0x1946, 0x19d0, 0x1a80, 0x1a90, 0x1b50, 0x1bb0, 0x1c40, 0x1c50, 0xa620, 0xa8d0, 0xa900, 0xa9d0, 0xa9f0, 0xaa50, 0xabf0, 0xff10, 0x104a0, 0x10d30, 0x11066, 0x110f0, 0x11136, 0x111d0, 0x112f0, 0x11450, 0x114d0, 0x11650, 0x116c0, 0x11730, 0x118e0, 0x11950, 0x11c50, 0x11d50, 0x11da0, 0x16a60, 0x16ac0, 0x16b50, 0x1d7ce, 0x1d7d8, 0x1d7e2, 0x1d7ec, 0x1d7f6, 0x1e140, 0x1e2f0, 0x1e950, 0x1fbf0];

/** Nd haneli bir karakterin ondalık değerini ya da bulunamazsa `null` döner. */
function unicodeDigitValue(codePoint) {
  let lo = 0;
  let hi = UNICODE_DECIMAL_ZEROS.length - 1;
  let candidate = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (UNICODE_DECIMAL_ZEROS[mid] <= codePoint) {
      candidate = UNICODE_DECIMAL_ZEROS[mid];
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  if (candidate < 0) return null;
  const digit = codePoint - candidate;
  return digit <= 9 ? digit : null;
}

/** Unicode ondalık haneleri ve eksi işaretlerini ASCII'ye çevirir. */
function normalizeNumberText(value) {
  let out = "";
  for (const ch of value) {
    const codePoint = ch.codePointAt(0);
    if (codePoint > 127 && /\p{Nd}/u.test(ch)) {
      const digit = unicodeDigitValue(codePoint);
      out += digit === null ? ch : String(digit);
    } else {
      out += ch;
    }
  }
  return out.replace(/−/g, "-").replace(/–/g, "-");
}

/** Türkçe 'İ' ve birleşik noktalı 'i' dahil sözcükü Küçük harfe çevirir. */
function normalizeWord(raw) {
  return raw
    .normalize("NFC")
    .replace(/İ/g, "i")
    .replace(/i̇/g, "i")
    .toLowerCase();
}

// ---------------------------------------------------------------------------
// Sayısal sabitler
// ---------------------------------------------------------------------------

export const CONSTANTS = nullDict({
  pi: Math.PI,
  e: Math.E,
  tau: Math.PI * 2,
});

export const SIZE_ABBREVIATIONS = nullDict({
  KB: 1024,
  MB: 1024 ** 2,
  GB: 1024 ** 3,
  TB: 1024 ** 4,
});

export const ENGINEERING_PREFIXES = nullDict({
  k: 1e3, M: 1e6, G: 1e9, m: 1e-3, u: 1e-6, "µ": 1e-6, μ: 1e-6,
  n: 1e-9, p: 1e-12,
});

/**
 * Ondalık sayı biçimleri (Python tarafındaki `NumberStyle`, CLI'da
 * `--number-style`). "point": 1.5 / "comma": 1,5 / "auto": ikisini de
 * kabul eder ama üç haneli kesirleri belirsiz sayar / "grouped-point":
 * 1,000.5 / "grouped-comma": 1.000,5.
 */
export const NUMBER_STYLES = ["point", "comma", "auto", "grouped-point", "grouped-comma"];

export function validateNumberStyle(style) {
  if (style === null || style === undefined) return "point";
  if (!NUMBER_STYLES.includes(style)) fail("unknown_style", { style: String(style) });
  return style;
}

// ---------------------------------------------------------------------------
// Sayı ayrıştırma (number.py parse_number)
// ---------------------------------------------------------------------------

const DIGITS = "[0-9]+(?:_[0-9]+)*";
const EXPONENT_RE = `[eE][+-]?${DIGITS}`;
const ASCII_NUMBER_RE = new RegExp(
  `^[+-]?(?:${DIGITS}(?:\\.(?:${DIGITS})?)?|\\.${DIGITS})(?:${EXPONENT_RE})?$`,
);
const PREFIXED_NUMBER_RE = new RegExp(
  "^(?:0[bB][01]+(?:_[01]+)*|0[xX][0-9a-fA-F]+(?:_[0-9a-fA-F]+)*|0[oO][0-7]+(?:_[0-7]+)*)$",
);

function parseNumberLiteral(text) {
  const normalized = normalizeNumberText(text.trim());
  if (!normalized) fail("empty_number");
  if (PREFIXED_NUMBER_RE.test(normalized)) {
    const cleaned = normalized.replace(/_/g, "");
    const value = Number.parseInt(cleaned.replace(/^0[bBoOxX]/, ""), cleaned[1] === "x" || cleaned[1] === "X" ? 16 : cleaned[1] === "b" || cleaned[1] === "B" ? 2 : 8);
    if (!Number.isFinite(value)) fail("overflow");
    return value;
  }
  if (!ASCII_NUMBER_RE.test(normalized)) {
    fail("invalid_number", { literal: text });
  }
  const cleaned = normalized.replace(/_/g, "");
  const value = Number(cleaned);
  if (Number.isNaN(value)) fail("invalid_number", { literal: text });
  if (!Number.isFinite(value)) {
    // Çok büyük tam sayı bilimsel gösterimi (ör. 171!'in çıktısı
    // "1.24...e+309") Number() ile okunurken taşar; önce tam sayı bilimsel
    // gösteriminden kesin BigInt'i yeniden inşa edip geri döner, değilse
    // taşma hatası verir. Bu sayede büyük BigInt sonuçlar zincirleme
    // geri yazılabilir.
    const bigIntValue = parseBigIntScientific(cleaned);
    if (bigIntValue !== null) return bigIntValue;
    fail("overflow");
  }
  if (value === 0 && /[1-9]/.test(cleaned.split(/[eE]/)[0])) fail("underflow");
  return value;
}

/**
 * Tam sayı bilimsel gösterimden kesin BigInt yeniden inşa eder
 * (ör. "1.241018...e+309" => 171!). Sonsuza giden (taşan) bir sayının
 * Number() ile okunması anlamsız olduğundan yalnızca bu durumda kullanılır.
 * Kırılgan sayı değilse (ondalık kısmı vardıysa) null döner.
 */
function parseBigIntScientific(cleaned) {
  const match = /^(-?)(\d+)(?:\.(\d+))?[eE]([+-]?\d+)$/.exec(cleaned);
  if (!match) return null;
  const [, sign, intPart, fracPart = "", expText] = match;
  const exponent = Number(expText);
  const shift = exponent - fracPart.length;
  if (shift < 0) return null; // Negatif kaydırma: değer tam sayı değil.
  const digits = (intPart + fracPart).replace(/^0+/, "") || "0";
  // Sonuç boyutu sınırı: "1e999999999" gibi bir hazır bilgi, dev bir BigInt
  // ayırmaya çalışmadan taşma hatasına düşmelidir.
  const estimatedBits = Math.ceil((digits.length + shift) * Math.log2(10));
  if (!Number.isFinite(estimatedBits) || estimatedBits > MAX_BIGINT_RESULT_BITS) return null;
  let magnitude = BigInt(digits);
  if (shift > 0) magnitude *= 10n ** BigInt(shift);
  return sign === "-" && magnitude !== 0n ? -magnitude : magnitude;
}

// ---------------------------------------------------------------------------
// Tokenizer (tokenizer.py)
// ---------------------------------------------------------------------------

export const TokenType = {
  NUMBER: "NUMBER",
  OPERATOR: "OPERATOR",
  LPAREN: "LPAREN",
  RPAREN: "RPAREN",
  UNARY_MINUS: "UNARY_MINUS",
  UNARY_PLUS: "UNARY_PLUS",
  FUNCTION: "FUNCTION",
  CONSTANT: "CONSTANT",
  ARGSEP: "ARGSEP",
  PERCENT: "PERCENT",
  FACTORIAL: "FACTORIAL",
  DEGREE: "DEGREE",
  UNARY_SQRT: "UNARY_SQRT",
};

let _reservedNames = null;
function reservedNames() {
  if (!_reservedNames) {
    _reservedNames = new Set([
      ...Object.keys(CONSTANTS),
      ...Object.keys(FUNCTIONS),
      "ans", "who", "who_ls",
    ]);
  }
  return _reservedNames;
}

function isPostfixPercent(source, index) {
  let i = index + 1;
  while (i < source.length && /\s/.test(source[i])) i += 1;
  return i === source.length || "),;*/^×·÷&|<>°".includes(source[i]);
}

/**
 * İfadeyi tokenlara ayırır. `names`, oturum değişkenlerini (ans, _n, ...)
 * bağlar; anahtarlar küçük harfli kanonik addır.
 */
export function tokenize(expr, { names = null, symbolic = false, symbolicFunctions = null, rawNumbers = false, numberStyle = "point" } = {}) {
  const style = validateNumberStyle(numberStyle);
  const commaArgsep = style === "point" || style === "grouped-point" || style === "auto";
  const semicolonArgsep = symbolic || style === "comma" || style === "grouped-point" || style === "grouped-comma";
  if (typeof expr !== "string") throw new TypeError("expression must be a string");
  if (expr.length > MAX_EXPRESSION_LENGTH) {
    fail("expression_too_long", { limit: MAX_EXPRESSION_LENGTH });
  }
  const source = normalizeNumberText(expr);
  const tokens = [];
  const functionCallParens = [];
  let i = 0;

  const push = (type, value, position, extra = null) => {
    const token = { type, value, position };
    if (extra) Object.assign(token, extra);
    tokens.push(token);
    return token;
  };

  const decimalHint = () =>
    style === "comma" || style === "grouped-comma"
      ? "ondalık ayırıcı olarak ',' kullanın"
      : "ondalık ayırıcı olarak '.' kullanın";

  /**
   * Ondalık hazır bilgisini seçili sayı biçimine göre tarar ve
   * `{ end, canonical, literal }` döner. `canonical`, '.' ondalık ayırıcılı
   * metindir; binlik grupları atılmıştır.
   */
  function scanMantissa(start) {
    const digitAt = (idx) => idx < source.length && /[0-9]/.test(source[idx]);
    const scanChars = (from, re) => {
      let j = from;
      while (j < source.length && re.test(source[j])) j += 1;
      return j;
    };
    const exponentEnd = (from) => {
      let j = from;
      if (j < source.length && "eE".includes(source[j])) {
        let k = j + 1;
        if (k < source.length && "+-".includes(source[k])) k += 1;
        if (k < source.length && /[0-9_]/.test(source[k])) {
          while (k < source.length && /[0-9_]/.test(source[k])) k += 1;
          j = k;
        }
      }
      return j;
    };
    const validGroups = (parts) =>
      parts.length >= 2 &&
      /^\d{1,3}$/.test(parts[0]) &&
      parts.slice(1).every((part) => /^\d{3}$/.test(part));

    if (style === "point") {
      const coreEnd = scanChars(start, /[0-9._]/);
      const core = source.slice(start, coreEnd);
      const parts = core.split(".");
      if (
        parts.length >= 3 &&
        /^\d{1,3}$/.test(parts[0]) &&
        parts.slice(1, -1).every((part) => /^\d{3}$/.test(part)) &&
        /^\d+$/.test(parts[parts.length - 1])
      ) {
        fail("grouping", { literal: core, hint: decimalHint(), position: start });
      }
      const end = exponentEnd(coreEnd);
      return { end, canonical: source.slice(start, end), literal: source.slice(start, end) };
    }

    if (style === "auto") {
      let runEnd = start;
      while (runEnd < source.length) {
        const c = source[runEnd];
        if (/[0-9._]/.test(c)) {
          runEnd += 1;
          continue;
        }
        if (c === "," && runEnd > start && /[0-9]/.test(source[runEnd - 1]) && digitAt(runEnd + 1)) {
          runEnd += 1;
          continue;
        }
        break;
      }
      const core = source.slice(start, runEnd);
      const end = exponentEnd(runEnd);
      const expText = source.slice(runEnd, end);
      const sepIndexes = [];
      for (let idx = 0; idx < core.length; idx += 1) {
        if (core[idx] === "." || core[idx] === ",") sepIndexes.push(idx);
      }
      if (sepIndexes.length === 0) {
        return { end, canonical: core + expText, literal: core + expText };
      }
      const uniqueSeps = new Set(sepIndexes.map((idx) => core[idx]));
      if (uniqueSeps.size === 1 && sepIndexes.length >= 2) {
        const parts = core.split(core[sepIndexes[0]]);
        if (!validGroups(parts)) {
          fail("invalid_number", { literal: core, position: start });
        }
        return { end, canonical: parts.join("") + expText, literal: core + expText };
      }
      const lastSep = sepIndexes[sepIndexes.length - 1];
      const sepChar = core[lastSep];
      let intText = core.slice(0, lastSep);
      const fracText = core.slice(lastSep + 1);
      if (sepIndexes.length === 1) {
        if (/^\d{1,3}$/.test(intText) && /^\d{3}$/.test(fracText)) {
          fail("ambiguous", {
            literal: core,
            thousands: intText + fracText,
            decimal: `${intText}.${fracText}`,
            position: start,
          });
        }
      } else {
        const otherSep = sepChar === "," ? "." : ",";
        const parts = intText.split(otherSep);
        if (!validGroups(parts)) {
          fail("invalid_number", { literal: core, position: start });
        }
        intText = parts.join("");
      }
      return { end, canonical: `${intText}.${fracText}${expText}`, literal: core + expText };
    }

    if (style === "comma" || style === "grouped-comma") {
      const coreEnd = scanChars(start, /[0-9._]/);
      const core = source.slice(start, coreEnd);
      let j = coreEnd;
      let fracText = null;
      // grouped-comma'da virgül, ardında hane olmasa da ondalık ayırıcı
      // olarak tüketilir ("1," = 1.0; "1, 5" ardışık iki sayı olur).
      if (source[j] === "," && (digitAt(j + 1) || style === "grouped-comma")) {
        const fracEnd = scanChars(j + 1, /[0-9_]/);
        fracText = source.slice(j + 1, fracEnd);
        j = fracEnd;
      }
      const end = exponentEnd(j);
      const expText = source.slice(j, end);
      let intDigits = core;
      if (core.includes(".")) {
        const parts = core.split(".");
        if (validGroups(parts)) {
          if (style === "comma") {
            fail("grouping", { literal: source.slice(start, end), hint: decimalHint(), position: start });
          }
          intDigits = parts.join("");
        } else if (style === "comma") {
          fail("separator", { literal: core, separator: ".", hint: decimalHint(), position: start });
        } else {
          fail("invalid_number", { literal: core, position: start });
        }
      }
      const canonical = intDigits + (fracText !== null ? `.${fracText}` : "") + expText;
      return { end, canonical, literal: source.slice(start, end) };
    }

    // grouped-point: binlik ayırıcı ',', ondalık ayırıcı '.'
    let runEnd = start;
    while (runEnd < source.length) {
      const c = source[runEnd];
      if (/[0-9._]/.test(c)) {
        runEnd += 1;
        continue;
      }
      if (c === "," && runEnd > start && /[0-9]/.test(source[runEnd - 1]) && digitAt(runEnd + 1)) {
        runEnd += 1;
        continue;
      }
      break;
    }
    const core = source.slice(start, runEnd);
    const end = exponentEnd(runEnd);
    const expText = source.slice(runEnd, end);
    const dotParts = core.split(".");
    if (dotParts.length > 2) {
      fail("invalid_number", { literal: core, position: start });
    }
    let intDigits = dotParts[0];
    if (intDigits.includes(",")) {
      const parts = intDigits.split(",");
      if (!validGroups(parts)) {
        fail("invalid_number", { literal: core, position: start });
      }
      intDigits = parts.join("");
    }
    const canonical =
      intDigits + (dotParts.length === 2 ? `.${dotParts[1]}` : "") + expText;
    return { end, canonical, literal: source.slice(start, end) };
  }


  while (i < source.length) {
    const ch = source[i];

    if (/\s/.test(ch) || ch === "“" || ch === "”") {
      i += 1;
      continue;
    }

    if (ch === "*" && source[i + 1] === "*") {
      push(TokenType.OPERATOR, "**", i);
      i += 2;
      continue;
    }
    if (ch === "^" && source[i + 1] === "^") {
      push(TokenType.OPERATOR, "^^", i);
      i += 2;
      continue;
    }
    if (ch === "^") {
      push(TokenType.OPERATOR, "**", i);
      i += 1;
      continue;
    }
    if (ch === "/" && source[i + 1] === "/") {
      push(TokenType.OPERATOR, "//", i);
      i += 2;
      continue;
    }
    if (ch === "<" && source[i + 1] === "<") {
      push(TokenType.OPERATOR, "<<", i);
      i += 2;
      continue;
    }
    if (ch === ">" && source[i + 1] === ">") {
      push(TokenType.OPERATOR, ">>", i);
      i += 2;
      continue;
    }
    if (ch === "~") {
      push(TokenType.UNARY_MINUS, "bnot", i);
      i += 1;
      continue;
    }
    if (symbolic && ch === "=" && source[i + 1] !== "=") {
      // CAS kipi: denklemler ve solve(...) içi eşitlikler için '=' işleci.
      push(TokenType.OPERATOR, "=", i);
      i += 1;
      continue;
    }
    if ("+-*/%&|()".includes(ch) || hasOwn(OPERATOR_ALIASES, ch)) {
      const operatorChar = OPERATOR_ALIASES[ch] ?? ch;
      const unaryAllowed =
        tokens.length === 0 ||
        [TokenType.OPERATOR, TokenType.LPAREN, TokenType.ARGSEP,
          TokenType.UNARY_MINUS, TokenType.UNARY_PLUS, TokenType.UNARY_SQRT]
          .includes(tokens[tokens.length - 1].type);
      if ((operatorChar === "+" || operatorChar === "-") && unaryAllowed) {
        push(operatorChar === "-" ? TokenType.UNARY_MINUS : TokenType.UNARY_PLUS, operatorChar, i);
        i += 1;
        continue;
      }
      if (ch === "(") {
        functionCallParens.push(tokens.length > 0 && tokens[tokens.length - 1].type === TokenType.FUNCTION);
        push(TokenType.LPAREN, ch, i);
      } else if (ch === "%" && isPostfixPercent(source, i)) {
        push(TokenType.PERCENT, ch, i);
      } else if (ch === ")") {
        if (functionCallParens.length) functionCallParens.pop();
        push(TokenType.RPAREN, ch, i);
      } else {
        push(TokenType.OPERATOR, operatorChar, i);
      }
      i += 1;
      continue;
    }
    if ((ch === "," || ch === ";") && functionCallParens.length &&
        (functionCallParens[functionCallParens.length - 1] || symbolic) &&
        (ch === "," ? symbolic || commaArgsep : semicolonArgsep)) {
      // CAS kipinde sınırlı çağrıların (n, 1, 4) gibi demetleri de
      // parantez içinde ayıraç olarak okunur. Standart kipte davranış
      // değişmez: virgül yalnızca fonksiyon çağrısında ayıraçtır.
      push(TokenType.ARGSEP, ch, i);
      i += 1;
      continue;
    }
    if (ch === ",") {
      const prevDigit = i > 0 && /[0-9]/.test(source[i - 1]);
      const nextDigit = i + 1 < source.length && /[0-9]/.test(source[i + 1]);
      // Virgül biçiminde boşluklu virgül de ondalık ayırıcıdır:
      // "1 ,5", "1, 5" ve "1 , 5e2" tek sayı olarak okunur (son token
      // genişletilir). grouped-comma'da boşluklu virgül kabul edilmez.
      const lastToken = tokens[tokens.length - 1];
      let afterComma = i + 1;
      while (afterComma < source.length && /\s/.test(source[afterComma])) afterComma += 1;
      if (
        style === "comma" &&
        lastToken && lastToken.type === TokenType.NUMBER &&
        afterComma < source.length && /[0-9]/.test(source[afterComma]) &&
        typeof lastToken.canonical === "string" &&
        /^[0-9._]+$/.test(lastToken.canonical) &&
        !lastToken.canonical.includes(".")
      ) {
        let end = afterComma;
        while (end < source.length && /[0-9_]/.test(source[end])) end += 1;
        if (end < source.length && "eE".includes(source[end])) {
          let k = end + 1;
          if (k < source.length && "+-".includes(source[k])) k += 1;
          if (k < source.length && /[0-9_]/.test(source[k])) {
            while (k < source.length && /[0-9_]/.test(source[k])) k += 1;
            end = k;
          }
        }
        const fracAndExp = source.slice(afterComma, end);
        const eIndex = fracAndExp.search(/[eE]/);
        const fracText = eIndex < 0 ? fracAndExp : fracAndExp.slice(0, eIndex);
        const expText = eIndex < 0 ? "" : fracAndExp.slice(eIndex);
        const canonical = `${lastToken.canonical}.${fracText}${expText}`;
        lastToken.canonical = canonical;
        lastToken.literal += source.slice(i, end);
        lastToken.value = rawNumbers ? canonical : parseNumberLiteral(canonical);
        i = end;
        continue;
      }
      if (!prevDigit || !nextDigit) {
        fail("invalid_character", { character: ",", position: i });
      }
      // Fonksiyon çağrısı dışında, iki yanında hane olan virgül
      // ondalık/binlik ayırıcı denemesidir.
      let start = i;
      while (start > 0 && /[0-9._]/.test(source[start - 1])) start -= 1;
      let end = i + 1;
      while (end < source.length && /[0-9._]/.test(source[end])) end += 1;
      const literal = source.slice(start, end);
      if (literal.includes(".")) {
        fail("invalid_number", { literal, position: i });
      }
      fail("separator", {
        literal,
        separator: ",",
        hint: decimalHint(),
        position: i,
      });
    }
    if (/[0-9.]/.test(ch)) {
      // Ön ekli tam sayı: 0b / 0x / 0o
      if (ch === "0" && i + 1 < source.length && "bBxXoO".includes(source[i + 1])) {
        const prefix = source[i + 1].toLowerCase();
        const allowed = prefix === "b" ? "01" : prefix === "x" ? "0123456789abcdefABCDEF" : "01234567";
        let j = i + 2;
        while (j < source.length && (allowed.includes(source[j]) || source[j] === "_")) j += 1;
        if (j > i + 2) {
          // Taban için geçersiz bir basamak (örn. 0b102) sayı sözcüğünün parçasıdır.
          if (j < source.length && /[0-9]/.test(source[j]) && !allowed.includes(source[j])) {
            let k = j;
            while (k < source.length && /[0-9_]/.test(source[k])) k += 1;
            fail("invalid_number", { literal: source.slice(i, k), position: i });
          }
          push(TokenType.NUMBER, rawNumbers ? source.slice(i, j) : parseNumberLiteral(source.slice(i, j)), i, { literal: source.slice(i, j), canonical: source.slice(i, j) });
          i = j;
          continue;
        }
        // Geçerli basamak yok: `0x`, `0b2`, `0o8`. Önek harfi bağlı bir
        // değişkense (örn. x tanımlıyken `0x` = 0*x) normal sayı yoluna düş.
        const prefixBound = Boolean(names && hasOwn(names, prefix));
        const afterPrefix = source[i + 2];
        if (!prefixBound) {
          if (afterPrefix !== undefined && /[0-9]/.test(afterPrefix)) {
            let k = i + 2;
            while (k < source.length && /[0-9_]/.test(source[k])) k += 1;
            fail("invalid_number", { literal: source.slice(i, k), position: i });
          }
          if (afterPrefix === undefined || !/[A-Za-zÀ-ɏµμΜ0-9_]/.test(afterPrefix)) {
            fail("invalid_number", { literal: source.slice(i, i + 2), position: i });
          }
        }
      }
      const scanned = scanMantissa(i);
      push(TokenType.NUMBER, rawNumbers ? scanned.canonical : parseNumberLiteral(scanned.canonical), i, { literal: scanned.literal, canonical: scanned.canonical });
      i = scanned.end;
      continue;
    }
    if (ch === "!" && source[i + 1] !== "=") {
      push(TokenType.FACTORIAL, "!", i);
      i += 1;
      continue;
    }
    if (ch === "°") {
      push(TokenType.DEGREE, "°", i);
      i += 1;
      continue;
    }
    if (ch === "√") {
      push(TokenType.UNARY_SQRT, "√", i);
      i += 1;
      continue;
    }
    if (hasOwn(SUPERSCRIPT_DIGITS, ch) || ch === "⁻") {
      const start = i;
      let negative = false;
      if (ch === "⁻") {
        negative = true;
        i += 1;
        if (!hasOwn(SUPERSCRIPT_DIGITS, source[i])) {
          fail("invalid_character", { character: "⁻", position: start });
        }
      }
      let exponent = 0;
      while (hasOwn(SUPERSCRIPT_DIGITS, source[i])) {
        exponent = exponent * 10 + Number(SUPERSCRIPT_DIGITS[source[i]]);
        i += 1;
      }
      push(TokenType.OPERATOR, "**", start);
      if (negative) push(TokenType.UNARY_MINUS, "-", start);
      push(TokenType.NUMBER, exponent, start, { literal: String(exponent) });
      continue;
    }
    if (ch === "_") {
      let j = i + 1;
      while (j < source.length && /[0-9]/.test(source[j])) j += 1;
      const candidate = source.slice(i, j);
      if (names && hasOwn(names, candidate)) {
        push(TokenType.CONSTANT, candidate, i);
      } else if (names) {
        fail("unknown_name", { name: candidate, position: i });
      } else {
        fail("invalid_character", { character: ch, position: i });
      }
      i = j;
      continue;
    }
    if (ch === "ⅈ") {
      // calcpy kolaylığı: ⅈ, i (sanal birim) için Unicode karşılığıdır.
      push(TokenType.CONSTANT, "i", i);
      i += 1;
      continue;
    }
    if (symbolic && (/[A-Za-zÀ-ɏµμΜ]/.test(ch) || ch === "π")) {
      // CAS kipi: her ad bir semboldür; bilinen bir fonksiyon adından sonra
      // '(' geliyorsa fonksiyon çağrısıdır, aksi halde örtük çarpma kurulur.
      let j = i;
      if (ch === "π") j = i + 1;
      while (j < source.length && (/[A-Za-zÀ-ɏµμΜ0-9_]/.test(source[j]) || source[j] === "̇")) j += 1;
      const raw = source.slice(i, j);
      const word = raw === "π" ? "pi" : normalizeWord(raw);
      let k = j;
      while (k < source.length && /\s/.test(source[k])) k += 1;
      const isCall = source[k] === "(" && (hasOwn(FUNCTIONS, word) ||
        (symbolicFunctions != null && symbolicFunctions.has(word)));
      push(isCall ? TokenType.FUNCTION : TokenType.CONSTANT, word, i);
      i = j;
      continue;
    }
    if (/[A-Za-zÀ-ɏµμΜ]/.test(ch) || ch === "π") {
      let j = i;
      while (j < source.length && (/[A-Za-zÀ-ɏµμΜ]/.test(source[j]) || source[j] === "̇")) j += 1;
      // log2, to_binary gibi uzun fonksiyon adları için uzat.
      if (j < source.length && source[j] === "_") {
        let k = j;
        while (k < source.length && /[A-Za-z0-9_̇]/.test(source[k])) k += 1;
        const extended = normalizeWord(source.slice(i, k));
        if (hasOwn(FUNCTIONS, extended)) j = k;
      }
      // Rakam içeren adlar: atan2, log2, bin2int. Bütün alfanümerik koşu bir
      // fonksiyon adıysa onu al; değilse harf+rakam koşusunu (örn. log2)
      // yalnızca bilinen bir ad ise al.
      if (j < source.length && /[0-9]/.test(source[j])) {
        let k = j;
        while (k < source.length && /[0-9]/.test(source[k])) k += 1;
        let runEnd = k;
        while (runEnd < source.length && /[A-Za-zÀ-ɏµμΜ0-9̇]/.test(source[runEnd])) runEnd += 1;
        const runCandidate = normalizeWord(source.slice(i, runEnd));
        if (hasOwn(FUNCTIONS, runCandidate)) {
          j = runEnd;
        } else {
          const candidate = normalizeWord(source.slice(i, k));
          if (hasOwn(FUNCTIONS, candidate) || (names && hasOwn(names, candidate))) j = k;
        }
      }
      let word = normalizeWord(source.slice(i, j));
      const raw = source.slice(i, j);
      if (raw === "π") word = "pi";
      if (hasOwn(FUNCTIONS, word)) {
        push(TokenType.FUNCTION, word, i);
      } else if (hasOwn(CONSTANTS, word) || (names && hasOwn(names, word))) {
        push(TokenType.CONSTANT, word, i);
      } else if (raw === "deg") {
        push(TokenType.CONSTANT, raw, i);
      } else if (hasOwn(ENGINEERING_PREFIXES, raw) && !(names && hasOwn(names, word))) {
        // Mühendislik öneki (1k, 2M, 3.2n): bağlanmış değişken adı kazanır.
        push(TokenType.CONSTANT, raw, i);
      } else if (hasOwn(SIZE_ABBREVIATIONS, raw)) {
        push(TokenType.CONSTANT, raw, i);
      } else {
        fail("unknown_name", { name: word, position: i });
      }
      i = j;
      continue;
    }
    fail("invalid_character", { character: ch, position: i });
  }

  return tokens;
}

// ---------------------------------------------------------------------------
// Token doğrulama ve örtük çarpma
// ---------------------------------------------------------------------------

const OPERAND_END = new Set([
  TokenType.NUMBER, TokenType.CONSTANT, TokenType.RPAREN,
  TokenType.PERCENT, TokenType.FACTORIAL, TokenType.DEGREE,
]);
const OPERAND_START = new Set([
  TokenType.NUMBER, TokenType.CONSTANT, TokenType.FUNCTION,
  TokenType.LPAREN, TokenType.UNARY_SQRT,
]);

/** Boyut kısaltması, mühendislik öneki veya "deg" olan sabit token mi? */
function isUnitConstant(token) {
  if (token.type !== TokenType.CONSTANT) return false;
  const name = String(token.value);
  return (
    hasOwn(SIZE_ABBREVIATIONS, name) ||
    hasOwn(ENGINEERING_PREFIXES, name) ||
    name === "deg"
  );
}

export function insertImplicitMultiplication(tokens) {
  const result = [];
  for (const token of tokens) {
    const prev = result[result.length - 1];
    if (
      prev && OPERAND_END.has(prev.type) && OPERAND_START.has(token.type) &&
      !(prev.type === TokenType.NUMBER && token.type === TokenType.NUMBER)
    ) {
      // Boyut kısaltmaları/önekler/"deg" için sıkı bağlı "*u" çarpımı
      // kullanılır ("x/1MB" => x / (1 * MB)); diğerleri sıradan "*"dır.
      const op = isUnitConstant(token) ? "*u" : "*";
      result.push({ type: TokenType.OPERATOR, value: op, position: token.position });
    }
    result.push(token);
  }
  return result;
}

export function validateTokens(tokens, { allowTupleSeparators = false } = {}) {
  if (!tokens.length) fail("invalid_expression");

  for (let i = 0; i < tokens.length; i += 1) {
    const token = tokens[i];
    if (token.type === TokenType.FUNCTION &&
        (i + 1 >= tokens.length || tokens[i + 1].type !== TokenType.LPAREN)) {
      fail("function_parenthesis", { name: token.value, position: token.position });
    }
  }

  const openParens = [];
  for (let i = 0; i < tokens.length; i += 1) {
    const token = tokens[i];
    if (token.type === TokenType.LPAREN) {
      openParens.push({ position: token.position, isCall: i > 0 && tokens[i - 1].type === TokenType.FUNCTION });
    } else if (token.type === TokenType.ARGSEP) {
      if (!openParens.length ||
          (!openParens[openParens.length - 1].isCall && !allowTupleSeparators)) {
        fail("invalid_expression", { position: token.position });
      }
      const prev = i ? tokens[i - 1].type : null;
      const next = i + 1 < tokens.length ? tokens[i + 1].type : null;
      if (!OPERAND_END.has(prev) || ![...OPERAND_START, TokenType.UNARY_MINUS, TokenType.UNARY_PLUS].includes(next)) {
        fail("missing_operand", { position: token.position });
      }
    } else if (token.type === TokenType.RPAREN) {
      if (!openParens.length) fail("parenthesis", { position: token.position });
      openParens.pop();
    }
  }
  if (openParens.length) fail("parenthesis", { position: openParens[openParens.length - 1].position });

  const unaryStart = new Set([
    TokenType.OPERATOR, TokenType.LPAREN, TokenType.ARGSEP,
    TokenType.UNARY_MINUS, TokenType.UNARY_PLUS,
  ]);
  const allowedPredecessors = {
    [TokenType.NUMBER]: new Set([...unaryStart, TokenType.UNARY_SQRT]),
    [TokenType.CONSTANT]: new Set([...unaryStart, TokenType.UNARY_SQRT]),
    [TokenType.FUNCTION]: new Set([...unaryStart, TokenType.UNARY_SQRT]),
    [TokenType.UNARY_PLUS]: new Set([...unaryStart, TokenType.UNARY_SQRT]),
    [TokenType.UNARY_MINUS]: new Set([...unaryStart, TokenType.UNARY_SQRT]),
    [TokenType.UNARY_SQRT]: new Set([...unaryStart, TokenType.UNARY_SQRT]),
    [TokenType.LPAREN]: new Set([...unaryStart, TokenType.FUNCTION, TokenType.UNARY_SQRT]),
    [TokenType.OPERATOR]: OPERAND_END,
    [TokenType.RPAREN]: OPERAND_END,
    [TokenType.PERCENT]: new Set([...OPERAND_END].filter((t) => t !== TokenType.PERCENT)),
    [TokenType.FACTORIAL]: new Set([TokenType.NUMBER, TokenType.CONSTANT, TokenType.RPAREN]),
    [TokenType.DEGREE]: new Set([...OPERAND_END].filter((t) => t !== TokenType.DEGREE)),
  };
  const validFirst = new Set([
    TokenType.NUMBER, TokenType.CONSTANT, TokenType.UNARY_MINUS,
    TokenType.UNARY_PLUS, TokenType.UNARY_SQRT, TokenType.LPAREN, TokenType.FUNCTION,
  ]);

  for (let i = 0; i < tokens.length; i += 1) {
    const token = tokens[i];
    if (token.type === TokenType.ARGSEP) continue;
    if (i === 0) {
      if (!validFirst.has(token.type)) fail("invalid_expression", { position: token.position });
      continue;
    }
    if (!hasOwn(allowedPredecessors, token.type)) fail("invalid_expression", { position: token.position });
    const prevType = tokens[i - 1].type;
    if (prevType === TokenType.ARGSEP) continue;
    if (OPERAND_END.has(prevType) && OPERAND_START.has(token.type)) {
      fail("missing_operator", { position: token.position });
    }
    if (token.type === TokenType.RPAREN && prevType === TokenType.LPAREN && i >= 2 &&
        tokens[i - 2].type === TokenType.FUNCTION) {
      continue;
    }
    if (!allowedPredecessors[token.type].has(prevType)) {
      if (token.type === TokenType.RPAREN &&
          [TokenType.LPAREN, TokenType.OPERATOR, TokenType.UNARY_MINUS,
            TokenType.UNARY_PLUS, TokenType.ARGSEP].includes(prevType)) {
        const position = prevType === TokenType.LPAREN ? token.position : tokens[i - 1].position;
        fail("missing_operand", { position });
      }
      fail("invalid_expression", { position: token.position });
    }
  }
  const last = tokens[tokens.length - 1];
  if (!OPERAND_END.has(last.type)) fail("missing_operand", { position: last.position });
}

// ---------------------------------------------------------------------------
// Shunting-yard (evaluator.py _to_rpn)
// ---------------------------------------------------------------------------

const PRECEDENCE = nullDict({
  "|": 1, "^^": 2, "&": 3, "<<": 4, ">>": 4, "+": 5, "-": 5,
  "*": 6, "/": 6, "//": 6, "%": 6, "u-": 7, "u+": 7, "bnot": 7,
  "**": 8, sqrt: 9,
  // Boyut kısaltmaları/mühendislik önekleri ile "deg" için örtük çarpma
  // sıkıca bağlıdır ("1MB", "2k"): x/1MB ifadesi x / (1 * MB) olur.
  "*u": 10,
});

function functionToken(name, arity) {
  return arity === 1 ? name : `${name}#${arity}`;
}

export function toRpn(tokens, { names = null, values = null, numberParser = null } = {}) {
  const output = [];
  const operators = [];
  const argumentCounts = [];

  const constantValue = (name) => {
    if (hasOwn(CONSTANTS, name)) return CONSTANTS[name];
    if (names && hasOwn(names, name)) {
      const value = names[name];
      if (typeof value === "bigint") return value;
      if (typeof value === "number" && Number.isFinite(value)) return value;
      // Python'un `_named_value` kuralı: gösterim dizgisi (to_binary vb.)
      // ya da sonlu olmayan değer sayısal ad olarak kullanılamaz.
      fail("invalid_name_value", { name });
    }
    if (hasOwn(SIZE_ABBREVIATIONS, name)) return SIZE_ABBREVIATIONS[name];
    if (hasOwn(ENGINEERING_PREFIXES, name)) return ENGINEERING_PREFIXES[name];
    if (name === "deg") return Math.PI / 180;
    fail("unknown_constant", { name });
  };

  for (let i = 0; i < tokens.length; i += 1) {
    const token = tokens[i];
    switch (token.type) {
      case TokenType.NUMBER:
        output.push(numberParser ? numberParser(typeof token.value === "string" ? token.value : (token.literal ?? token.value), token.position) : token.value);
        break;
      case TokenType.CONSTANT:
        // `values` (karmaşık/ondalık/CAS kipleri) oturum değerlerini ve
        // özel sabitleri (ör. sanal birim i) doğrudan RPN'e koyar.
        if (values && hasOwn(values, String(token.value))) {
          output.push(values[String(token.value)]);
          break;
        }
        output.push(constantValue(String(token.value)));
        break;
      case TokenType.UNARY_MINUS:
        operators.push(token.value === "bnot" ? "bnot" : "u-");
        break;
      case TokenType.UNARY_PLUS:
        operators.push("u+");
        break;
      case TokenType.UNARY_SQRT:
        operators.push("sqrt");
        break;
      case TokenType.FACTORIAL:
        output.push("factorial");
        break;
      case TokenType.DEGREE:
        output.push("degree");
        break;
      case TokenType.LPAREN: {
        const isCall = i > 0 && tokens[i - 1].type === TokenType.FUNCTION;
        argumentCounts.push(isCall ? 0 : null);
        operators.push("(");
        break;
      }
      case TokenType.ARGSEP: {
        while (operators.length && operators[operators.length - 1] !== "(") {
          output.push(operators.pop());
        }
        const top = argumentCounts[argumentCounts.length - 1];
        if (!operators.length || argumentCounts.length === 0 || top === null) {
          fail("invalid_expression", { position: token.position });
        }
        argumentCounts[argumentCounts.length - 1] += 1;
        break;
      }
      case TokenType.RPAREN: {
        while (operators.length && operators[operators.length - 1] !== "(") {
          output.push(operators.pop());
        }
        if (!operators.length || !argumentCounts.length) {
          fail("parenthesis", { position: token.position });
        }
        operators.pop();
        const separators = argumentCounts.pop();
        if (operators.length && hasOwn(FUNCTIONS, operators[operators.length - 1])) {
          const name = operators.pop();
          const actual = i > 0 && tokens[i - 1].type === TokenType.LPAREN ? 0 : (separators || 0) + 1;
          checkFunctionArity(name, actual, token.position);
          output.push(functionToken(name, actual));
        }
        break;
      }
      case TokenType.FUNCTION: {
        const name = String(token.value);
        if (!hasOwn(FUNCTIONS, name)) fail("unknown_name", { name, position: token.position });
        if (i + 1 >= tokens.length || tokens[i + 1].type !== TokenType.LPAREN) {
          fail("function_parenthesis", { name, position: token.position });
        }
        operators.push(name);
        break;
      }
      case TokenType.PERCENT:
        output.push("percent");
        break;
      case TokenType.OPERATOR: {
        const op = String(token.value);
        if (!hasOwn(PRECEDENCE, op)) fail("invalid_expression", { position: token.position });
        const prec = PRECEDENCE[op];
        while (
          operators.length && operators[operators.length - 1] !== "(" && (
            PRECEDENCE[operators[operators.length - 1]] > prec ||
            (op !== "**" && PRECEDENCE[operators[operators.length - 1]] === prec)
          )
        ) {
          output.push(operators.pop());
        }
        operators.push(op);
        break;
      }
      default:
        fail("invalid_expression", { position: token.position });
    }
  }

  while (operators.length) {
    if (operators[operators.length - 1] === "(") fail("parenthesis");
    output.push(operators.pop());
  }
  return output;
}

// ---------------------------------------------------------------------------
// Sayı formatsı (cli/_shared.py)
// ---------------------------------------------------------------------------

function digitsFromExponential(text) {
  const match = /^(-?)(\d+)(?:\.(\d+))?e([+-]\d+)$/.exec(text);
  if (!match) return null;
  const [, sign, intPart, fracPart = "", expText] = match;
  return { sign, digits: (intPart + fracPart).replace(/^0+/, "") || "0", exponent: Number(expText) - (fracPart ? fracPart.length : 0) };
}

export function formatNumber(value) {
  if (typeof value !== "number") fail("invalid_expression");
  if (!Number.isFinite(value)) fail("overflow");
  if (value === 0) return "0";
  const parts = digitsFromExponential(value.toExponential());
  if (!parts) fail("overflow");
  const { sign, digits, exponent } = parts;
  const adjusted = digits.length - 1 + exponent;
  if (adjusted >= 16 || adjusted <= -5) {
    const mantissa = digits.length > 1 ? `${digits[0]}.${digits.slice(1)}` : digits;
    const expSign = adjusted < 0 ? "-" : "+";
    return `${sign}${mantissa}e${expSign}${String(Math.abs(adjusted)).padStart(2, "0")}`;
  }
  const point = digits.length + exponent;
  let body;
  if (point <= 0) body = "0." + "0".repeat(-point) + digits;
  else if (point >= digits.length) body = digits + "0".repeat(point - digits.length);
  else body = `${digits.slice(0, point)}.${digits.slice(point)}`;
  return sign + body;
}

function formatBigInt(value) {
  const negative = value < 0n;
  const text = (negative ? -value : value).toString();
  const stripped = text.replace(/0+$/, "") || "0";
  const zeros = text.length - stripped.length;
  const adjusted = text.length - 1;
  const sign = negative ? "-" : "";
  if (adjusted >= 16 || adjusted <= -5) {
    const mantissa = stripped.length > 1 ? `${stripped[0]}.${stripped.slice(1)}` : stripped;
    const expSign = adjusted < 0 ? "-" : "+";
    return `${sign}${mantissa}e${expSign}${String(Math.abs(adjusted)).padStart(2, "0")}`;
  }
  return sign + stripped + "0".repeat(zeros);
}

export function formatResult(value) {
  if (typeof value === "bigint") return formatBigInt(value);
  if (typeof value === "string") return value;
  if (typeof value === "number") return formatNumber(value);
  if (value !== null && typeof value === "object" && value.__calcReport === true) {
    return formatReportLines(value);
  }
  // Decimal / Complex gibi kiplere özgü değerler kendi metin biçimlerini
  // `toCalcText()` ile üretir (modül döngüsü olmadan duck typing).
  if (value !== null && typeof value === "object" && typeof value.toCalcText === "function") {
    return value.toCalcText();
  }
  // Sayısal olmayan iç değerler (örn. silinmiş değişkenin dönüşündeki eski
  // boolean hatası) taşma gibi görünmemeli; genel bir ifade hatasıdır.
  fail("invalid_expression");
}

export function formatIntegerBases(value, { bitWidth = null } = {}) {
  let integer;
  if (typeof value === "bigint") integer = value;
  else if (typeof value === "number" && Number.isInteger(value)) integer = BigInt(value);
  else fail("integer_expected");
  const negative = integer < 0n;
  const magnitude = negative ? -integer : integer;
  const binary = magnitude.toString(2);
  let body = binary;
  if (bitWidth !== null) {
    if (!Number.isInteger(bitWidth) || bitWidth < 1 || bitWidth > 64) {
      fail("domain", { minimum: 1, maximum: 64 });
    }
    body = binary.padStart(bitWidth, "0");
  }
  const sign = negative ? "-" : "";
  const overflowMark = bitWidth !== null && (integer < -(1n << BigInt(bitWidth - 1)) || integer >= 1n << BigInt(bitWidth - 1)) ? " ≠" : "";
  return `${sign}${magnitude} = ${sign}0x${magnitude.toString(16)} = ${sign}0b${body}${overflowMark}`;
}

// ---------------------------------------------------------------------------
// Sayı sorgusu (`expr?`): Python tarafındaki describe_number karşılığı
// ---------------------------------------------------------------------------

function bigintGcd(a, b) {
  let x = a < 0n ? -a : a;
  let y = b < 0n ? -b : b;
  while (y !== 0n) {
    const t = x % y;
    x = y;
    y = t;
  }
  return x;
}

const SMALL_PRIMES = [
  2n, 3n, 5n, 7n, 11n, 13n, 17n, 19n, 23n, 29n, 31n, 37n, 41n, 43n, 47n,
  53n, 59n, 61n, 67n, 71n, 73n, 79n, 83n, 89n, 97n,
];

function isProbablePrime(value) {
  if (value < 2n) return false;
  for (const p of SMALL_PRIMES) {
    if (value === p) return true;
    if (value % p === 0n) return false;
  }
  let d = value - 1n;
  let r = 0n;
  while ((d & 1n) === 0n) {
    d >>= 1n;
    r += 1n;
  }
  const modPow = (base, exp, mod) => {
    let result = 1n;
    let b = base % mod;
    let e = exp;
    while (e > 0n) {
      if ((e & 1n) === 1n) result = (result * b) % mod;
      b = (b * b) % mod;
      e >>= 1n;
    }
    return result;
  };
  for (const base of SMALL_PRIMES) {
    let x = modPow(base, d, value);
    if (x === 1n || x === value - 1n) continue;
    let composite = true;
    for (let i = 1n; i < r; i += 1n) {
      x = (x * x) % value;
      if (x === value - 1n) {
        composite = false;
        break;
      }
    }
    if (composite) return false;
  }
  return true;
}

/** Pollard-rho ile tek bileşik çarpan böler; adım sınırı aşılırsa null. */
function pollardRho(value) {
  if (value % 2n === 0n) return 2n;
  if (value % 3n === 0n) return 3n;
  let steps = 0;
  for (let attempt = 0n; attempt < 64n; attempt += 1n) {
    let x = 2n + attempt;
    let y = x;
    let d = 1n;
    const f = (v) => (v * v + attempt + 1n) % value;
    while (d === 1n) {
      x = f(x);
      y = f(f(y));
      d = bigintGcd(x > y ? x - y : y - x, value);
      steps += 1;
      if (steps > 120000) return null;
    }
    if (d !== value) return d;
  }
  return null;
}

function collectPrimeFactors(value, out) {
  if (value === 1n) return true;
  if (isProbablePrime(value)) {
    out.push(value);
    return true;
  }
  const divisor = pollardRho(value);
  if (divisor === null || divisor === value) return false;
  return collectPrimeFactors(divisor, out) && collectPrimeFactors(value / divisor, out);
}

/**
 * Tam sayıyı asal çarpanlarına ayırır (Python `factorint` karşılığı).
 * Çarpanlandırma adım sınırını aşarsa `null` döner (çağıran alan eklemez).
 */
function factorintBigInt(value) {
  if (value === 0n) return { "0": 1 };
  const negative = value < 0n;
  let rest = negative ? -value : value;
  const factors = [];
  for (const p of SMALL_PRIMES) {
    while (rest % p === 0n) {
      factors.push(p);
      rest /= p;
    }
  }
  if (rest > 1n) {
    const collected = [];
    if (!collectPrimeFactors(rest, collected)) return null;
    factors.push(...collected);
  }
  factors.sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
  const out = {};
  for (const prime of factors) {
    const key = prime.toString();
    out[key] = (out[key] ?? 0) + 1;
  }
  if (negative) out["-1"] = 1;
  return out;
}

/** Ondalık metinden tam sayı değeri çıkarır; tam sayı değilse null. */
function parseDecimalIntegerText(text) {
  const match = /^(-?)(\d+)(?:\.(\d+))?(?:[eE]([+-]?\d+))?$/.exec(String(text).trim());
  if (!match) return null;
  const [, sign, intPart, fracPart = "", expText] = match;
  const exponent = expText === undefined ? 0 : Number(expText);
  if (!Number.isSafeInteger(exponent) || Math.abs(exponent) > 100000000) return null;
  const digits = (intPart + fracPart).replace(/^0+(?=\d)/, "");
  const shift = exponent - fracPart.length;
  let magnitude;
  if (shift >= 0) {
    if (digits.length + shift > 1100000) return null;
    magnitude = BigInt(digits) * 10n ** BigInt(shift);
  } else {
    const cut = -shift;
    if (cut >= digits.length) return BigInt(digits || "0") === 0n ? 0n : null;
    if (!/^0*$/.test(digits.slice(-cut))) return null;
    magnitude = BigInt(digits.slice(0, -cut) || "0");
  }
  return sign === "-" && magnitude !== 0n ? -magnitude : magnitude;
}

function numericReport(value, type, integerValue, finite) {
  const report = { value, type, is_integer: integerValue !== null, is_finite: finite };
  if (integerValue !== null && finite) {
    const magnitude = integerValue < 0n ? -integerValue : integerValue;
    const bitLength = magnitude === 0n ? 0 : magnitude.toString(2).length;
    report.bit_length = bitLength;
    report.sign = integerValue < 0n ? -1 : integerValue > 0n ? 1 : 0;
    report.hex = magnitude.toString(16);
    report.octal = magnitude.toString(8);
    report.binary = magnitude.toString(2);
    if (bitLength <= 256 && magnitude !== 1n) {
      const factored = factorintBigInt(integerValue);
      if (factored !== null) report.factorint = factored;
    }
  }
  return report;
}

/**
 * Python tarafındaki `describe_number` karşılığı: değerin sayı raporunu
 * döner. Nesne `__calcReport` ile işaretlenir ve `formatResult` üzerinden
 * "anahtar: değer" satırlarına çevrilir; asıl değer oturumda `ans` olarak
 * saklanır (raporun kendisi saklanmaz).
 */
export function describeNumber(value) {
  let report;
  if (typeof value === "string") {
    report = { value, type: "string" };
  } else if (typeof value === "bigint") {
    report = numericReport(value, "int", value, true);
  } else if (typeof value === "number") {
    const integerValue = Number.isInteger(value) ? BigInt(value) : null;
    report = numericReport(value, "float", integerValue, Number.isFinite(value));
  } else if (value !== null && typeof value === "object" && value.kind === "decimal") {
    const text = value.toCalcText();
    const finite = !/infinity|nan/i.test(text);
    const integerValue = finite ? parseDecimalIntegerText(text) : null;
    report = numericReport(value, "decimal", integerValue, finite);
  } else {
    report = { value: formatResult(value), type: "string" };
  }
  Object.defineProperty(report, "__calcReport", { value: true, enumerable: false });
  return report;
}

/** Sayı raporunu Python CLI çıktısındaki gibi satır satır metne çevirir. */
export function formatReportLines(report) {
  return Object.entries(report)
    .map(([key, value]) => {
      let text;
      if (key === "factorint" && value !== null && typeof value === "object") {
        text = `{${Object.entries(value)
          .map(([prime, exp]) => `${prime}: ${exp}`)
          .join(", ")}}`;
      } else if (typeof value === "boolean") {
        text = value ? "True" : "False";
      } else if (typeof value === "bigint") {
        text = value.toString();
      } else if (typeof value === "string") {
        text = value;
      } else {
        text = formatResult(value);
      }
      return `${key}: ${text}`;
    })
    .join("\n");
}

// ---------------------------------------------------------------------------
// Aritmetik ve fonksiyonlar (functions/__init__.py, trig.py, stats.py)
// ---------------------------------------------------------------------------

const isZero = (v) => (typeof v === "bigint" ? v === 0n : v === 0);
const isBigInt = (v) => typeof v === "bigint";

function checked(value) {
  if (isBigInt(value) || typeof value === "string") return value;
  if (!Number.isFinite(value)) fail("overflow");
  return value;
}

function toBigInt(value) {
  if (isBigInt(value)) return value;
  if (!Number.isFinite(value)) fail("overflow");
  if (!Number.isInteger(value)) fail("integer_expected");
  return BigInt(value);
}

function asNumber(value) {
  return isBigInt(value) ? Number(value) : value;
}

function integerBigIntOrNull(value) {
  if (isBigInt(value)) return value;
  if (typeof value === "number" && Number.isInteger(value)) return BigInt(value);
  return null;
}

/** |value| değerinin ikili basamak (bit) sayısı. */
function bigIntBitLength(value) {
  const magnitude = value < 0n ? -value : value;
  return magnitude === 0n ? 0 : magnitude.toString(2).length;
}

function compareBigInts(a, b) {
  return a < b ? -1 : a > b ? 1 : 0;
}

/** BigInt/number karışık karşılaştırması; Number(bigint) sonsuza taşmadan. */
function compareNumeric(a, b) {
  if (isBigInt(a) || isBigInt(b)) {
    const aInt = integerBigIntOrNull(a);
    const bInt = integerBigIntOrNull(b);
    if (aInt !== null && bInt !== null) return compareBigInts(aInt, bInt);
    const bigIsA = isBigInt(a);
    const big = bigIsA ? a : b;
    const num = bigIsA ? b : a;
    let cmp;
    if (big >= 0n) {
      if (num < 0) cmp = 1;
      else if (num === 0) cmp = big === 0n ? 0 : 1;
      else if (big > MAX_FLOAT_INT_BIGINT) cmp = 1;
      else cmp = compareNumeric(Number(big), num);
    } else if (num > 0) cmp = -1;
    else if (num === 0) cmp = -1;
    else if (big < -MAX_FLOAT_INT_BIGINT) cmp = -1;
    else cmp = compareNumeric(Number(big), num);
    return bigIsA ? cmp : -cmp;
  }
  return a < b ? -1 : a > b ? 1 : 0;
}

/**
 * Sonlu bir float'ı `coeff * 10**exp10` rasyoneli olarak yazar. Python'un
 * Decimal terfisinde `_to_decimal` aynı şekilde `str(float)` kullanır; bu
 * sayede karışık BigInt/float işlemleri ondalık anlamı korur.
 */
function decimalRationalFromNumber(value) {
  if (typeof value !== "number" || !Number.isFinite(value)) fail("overflow");
  if (value === 0) return { coeff: 0n, exp10: 0 };
  const match = /^(-?)(\d+)(?:\.(\d+))?(?:e([+-]?\d+))?$/.exec(String(value));
  if (!match) fail("overflow");
  const [, sign, intPart, fracPart = "", expPart] = match;
  const digits = `${sign}${intPart}${fracPart}`.replace(/^-?0+(?=\d)/, (m) => (sign ? "-" : ""));
  return {
    coeff: BigInt(digits === "" || digits === "-" ? "0" : digits),
    exp10: (expPart ? Number(expPart) : 0) - fracPart.length,
  };
}

/** BigInt ya da number operandını `coeff * 10**exp10` biçimine çevirir. */
function rationalOperand(value) {
  if (isBigInt(value)) return { coeff: value, exp10: 0 };
  const intValue = integerBigIntOrNull(value);
  if (intValue !== null) return { coeff: intValue, exp10: 0 };
  return decimalRationalFromNumber(value);
}

/** `num / den` (den > 0) oranını taşmadan yaklaşık number olarak döner. */
function ratioToNumber(num, den) {
  if (num === 0n) return 0;
  const negative = num < 0n;
  const aNum = negative ? -num : num;
  let exponent = bigIntBitLength(aNum) - bigIntBitLength(den);
  if (exponent > 1025) return negative ? -Infinity : Infinity;
  if (exponent < -1200) return negative ? -0 : 0;
  const cmpPow = exponent >= 0
    ? compareBigInts(aNum, den << BigInt(exponent))
    : compareBigInts(aNum << BigInt(-exponent), den);
  if (cmpPow < 0) exponent -= 1;
  if (exponent > 1024) return negative ? -Infinity : Infinity;
  const shift = 70 - exponent;
  const mantissa = shift >= 0
    ? (aNum << BigInt(shift)) / den
    : aNum / (den << BigInt(-shift));
  let result = Number(mantissa) * Math.pow(2, exponent - 70);
  if (result === 0 && exponent >= -1100) {
    result = Number(mantissa) * Math.pow(2, -35) * Math.pow(2, exponent - 35);
  }
  return negative ? -result : result;
}

/**
 * `num / den * 10**exp10` değerini döndürür: tam sayıysa BigInt, float
 * aralığındaysa number; aralıktan büyükse kesirli kısmı atılmış BigInt.
 */
function convertRational(num, den, exp10) {
  if (num === 0n) return 0;
  if (exp10 >= 0) {
    const scaled = num * (10n ** BigInt(exp10));
    if (den === 1n) return scaled;
    if (scaled % den === 0n) return scaled / den;
    const approx = ratioToNumber(scaled, den);
    return Number.isFinite(approx) ? approx : scaled / den;
  }
  const totalDen = den * (10n ** BigInt(-exp10));
  if (num % totalDen === 0n) return num / totalDen;
  const approx = ratioToNumber(num, totalDen);
  return Number.isFinite(approx) ? approx : num / totalDen;
}

/**
 * BigInt(number) karışımını yükseltir: iki tamsayı BigInt kesinliğiyle,
 * tamsayı olmayan float ondalık rasyonel yoluyla hesaplanır. Böylece
 * `171! + 1`, `171! / 2` gibi ifadeler TypeError yerine değer üretir.
 */
function arithmeticNumeric(a, b, op) {
  if (op === "/" && isZero(b)) fail("division_zero");
  if (!isBigInt(a) && !isBigInt(b)) {
    let result;
    if (op === "+") result = a + b;
    else if (op === "-") result = a - b;
    else if (op === "*") result = a * b;
    else result = a / b;
    return checked(result);
  }
  const aInt = integerBigIntOrNull(a);
  const bInt = integerBigIntOrNull(b);
  if (aInt !== null && bInt !== null) {
    if (op === "/") {
      if (bInt === 0n) fail("division_zero");
      const quotient = aInt / bInt;
      if (aInt % bInt === 0n) return quotient;
      const numA = Number(aInt);
      const numB = Number(bInt);
      if (Number.isFinite(numA) && Number.isFinite(numB)) return checked(numA / numB);
      // Bölüm float aralığındaysa (örn. 1/171!) yaklaşık float, değilse
      // 1'den küçük kesirli kısmı atılmış BigInt bölüm döner.
      const approx = ratioToNumber(aInt, bInt);
      return Number.isFinite(approx) ? approx : quotient;
    }
    if (op === "*" &&
        bigIntBitLength(aInt) + bigIntBitLength(bInt) > MAX_BIGINT_RESULT_BITS) {
      fail("overflow");
    }
    if (op === "+") return aInt + bInt;
    if (op === "-") return aInt - bInt;
    return aInt * bInt;
  }
  const ra = rationalOperand(a);
  const rb = rationalOperand(b);
  if (op === "+" || op === "-") {
    const exp10 = Math.min(ra.exp10, rb.exp10);
    const ca = ra.coeff * (10n ** BigInt(ra.exp10 - exp10));
    const cb = rb.coeff * (10n ** BigInt(rb.exp10 - exp10));
    return convertRational(op === "+" ? ca + cb : ca - cb, 1n, exp10);
  }
  if (op === "*") {
    return convertRational(ra.coeff * rb.coeff, 1n, ra.exp10 + rb.exp10);
  }
  let numerator = ra.coeff;
  let denominator = rb.coeff;
  if (denominator === 0n) fail("division_zero");
  if (denominator < 0n) {
    denominator = -denominator;
    numerator = -numerator;
  }
  return convertRational(numerator, denominator, ra.exp10 - rb.exp10);
}

/** Tamsayı çiftinde Python tarzı (aşağı yuvarlanan) bölme. */
function floorDivisionBigInt(x, y) {
  const quotient = x / y;
  const remainder = x % y;
  return remainder !== 0n && (x < 0n) !== (y < 0n) ? quotient - 1n : quotient;
}

/** Tamsayı çiftinde işareti böleni izleyen Python modülosu. */
function pythonModuloBigInt(x, y) {
  const remainder = x % y;
  return remainder !== 0n && (remainder < 0n) !== (y < 0n) ? remainder + y : remainder;
}

/** İki operandı ortak onluk ölçeğe getirir; oran ve kalan ölçekten bağımsızdır. */
function scaledRationalIntegers(a, b) {
  const ra = rationalOperand(a);
  const rb = rationalOperand(b);
  const exp10 = Math.min(ra.exp10, rb.exp10);
  return {
    aInt: ra.coeff * (10n ** BigInt(ra.exp10 - exp10)),
    bInt: rb.coeff * (10n ** BigInt(rb.exp10 - exp10)),
    exp10,
  };
}

/** Pozitif BigInt'in log2'sini yaklaşık number olarak döner (`171!` için de). */
function bigIntLog2(value) {
  const bits = bigIntBitLength(value);
  const shift = Math.max(0, bits - 53);
  const top = Number(value >> BigInt(shift));
  return shift + Math.log2(top);
}

function bigIntLn(value) {
  return bigIntLog2(value) * Math.LN2;
}

/** Negatif olmayan BigInt'in karekökünü yaklaşık number olarak döner. */
function approxSqrtBigInt(value) {
  if (value === 0n) return 0;
  let shift = Math.max(0, bigIntBitLength(value) - 53);
  if (shift % 2 !== 0) shift -= 1;
  if (shift < 0) shift = 0;
  const top = Number(value >> BigInt(shift));
  return Math.sqrt(top) * Math.pow(2, shift / 2);
}

/** BigInt'in küpkökünü yaklaşık number olarak döner. */
function approxCbrtBigInt(value) {
  if (value === 0n) return 0;
  if (value < 0n) return -approxCbrtBigInt(-value);
  let shift = Math.max(0, bigIntBitLength(value) - 53);
  shift -= shift % 3;
  const top = Number(value >> BigInt(shift));
  return Math.cbrt(top) * Math.pow(2, shift / 3);
}

/** `absA / absB` oranını (ikisi de negatif olmayan değerler) yaklaşık döner. */
function approxRatio(absA, absB) {
  if (isZero(absA)) return 0;
  const ra = rationalOperand(absA);
  const rb = rationalOperand(absB);
  const diff = ra.exp10 - rb.exp10;
  if (diff >= 0) return ratioToNumber(ra.coeff * (10n ** BigInt(diff)), rb.coeff);
  return ratioToNumber(ra.coeff, rb.coeff * (10n ** BigInt(-diff)));
}


function gcdBigInt(a, b) {
  let x = a < 0n ? -a : a;
  let y = b < 0n ? -b : b;
  while (y) {
    const t = x % y;
    x = y;
    y = t;
  }
  return x;
}

function factorialBigInt(n) {
  let result = 1n;
  for (let k = 2n; k <= n; k += 1n) result *= k;
  return result;
}

function ncrBigInt(n, r) {
  if (r > n) return 0n;
  const k = r < n - r ? r : n - r;
  let result = 1n;
  for (let i = 1n; i <= k; i += 1n) {
    result = (result * (n - k + i)) / i;
  }
  return result;
}

function nprBigInt(n, r) {
  if (r > n) return 0n;
  let result = 1n;
  for (let i = 0n; i < r; i += 1n) result *= n - i;
  return result;
}

function ulpApprox(x) {
  return Math.abs(x) * Number.EPSILON;
}

function checkAngle(a, degrees) {
  const angle = degrees ? (a * Math.PI) / 180 : a;
  if (ulpApprox(angle) >= Math.PI) fail("trig_precision");
  return angle;
}

function displayTrig(name, argument, value, degrees) {
  const quarter = degrees ? 90 : Math.PI / 2;
  const quarterTurns = Math.round(argument / quarter);
  if (
    name === "tan" && Math.abs(quarterTurns) <= MAX_EXACT_TRIG_MULTIPLE &&
    quarterTurns % 2 !== 0 && argument === quarterTurns * quarter
  ) {
    fail("tan_pole");
  }
  const unit = name === "cos" ? quarter : 2 * quarter;
  const multiple = Math.round(argument / unit);
  if (
    Math.abs(multiple) <= MAX_EXACT_TRIG_MULTIPLE &&
    argument === multiple * unit && (name !== "cos" || multiple % 2 !== 0)
  ) {
    return 0;
  }
  return value;
}

function meanNumber(values) {
  // Neumaier telafi toplamı (math.fsum benzeri).
  let total = 0;
  let compensation = 0;
  for (const value of values) {
    const t = total + value;
    if (Math.abs(total) >= Math.abs(value)) compensation += (total - t) + value;
    else compensation += (value - t) + total;
    total = t;
  }
  return (total + compensation) / values.length;
}

function varianceNumber(values) {
  const mean = meanNumber(values);
  let total = 0;
  let compensation = 0;
  for (const value of values) {
    const d = value - mean;
    const term = d * d;
    const t = total + term;
    compensation += Math.abs(total) >= Math.abs(term) ? (total - t) + term : (term - t) + total;
    total = t;
  }
  return (total + compensation) / (values.length - 1);
}

function roundHalfEven(value) {
  const floor = Math.floor(value);
  const diff = value - floor;
  if (diff > 0.5) return floor + 1;
  if (diff < 0.5) return floor;
  return floor % 2 === 0 ? floor : floor + 1;
}

function pythonModulo(a, b) {
  const r = a % b;
  if (r !== 0 && (r < 0) !== (b < 0)) return r + b;
  return r;
}

/**
 * Negatif olmayan tam üs için BigInt kuvveti. Sonuç boyutu, üs ile tabanın
 * bit uzunluğu çarpılarak tahmini üst sınırdan önce denetlenir; böylece
 * `2**1000!` gibi ifadeler devasa sayılar ayırmadan taşma hatası verir
 * (Python tarafındaki `_decimal_power_work` bütçesinin karşılığı).
 */
function bigintPower(base, exponent) {
  if (exponent === 0n) return 1n;
  if (base === 0n) return 0n;
  if (base === 1n) return 1n;
  if (base === -1n) return exponent & 1n ? -1n : 1n;
  const absBase = base < 0n ? -base : base;
  const estimatedBits = Number(exponent) * bigIntLog2(absBase);
  if (!Number.isFinite(estimatedBits) || estimatedBits > MAX_BIGINT_RESULT_BITS) {
    fail("overflow");
  }
  let result = 1n;
  let base2 = base;
  let exp = exponent;
  try {
    while (exp > 0n) {
      if (exp & 1n) result *= base2;
      exp >>= 1n;
      if (exp > 0n) base2 *= base2;
    }
  } catch (error) {
    if (error instanceof RangeError) fail("overflow");
    throw error;
  }
  return result;
}

function power(a, b) {
  if (isZero(a) && (isBigInt(b) ? b < 0n : b < 0)) fail("zero_power");
  const aInt = integerBigIntOrNull(a);
  const bInt = integerBigIntOrNull(b);
  if ((isBigInt(a) || isBigInt(b)) && aInt !== null && bInt !== null) {
    if (bInt >= 0n) return bigintPower(aInt, bInt);
    // Negatif tam üs kesirli sonuç üretir; büyüklük logaritmayla bulunur.
    if (aInt === 1n) return 1;
    if (aInt === -1n) return bInt & 1n ? -1 : 1;
    if (aInt === 0n) fail("zero_power");
    const logAbs = bigIntLn(aInt < 0n ? -aInt : aInt);
    const magnitude = Math.exp(Number(bInt) * logAbs);
    return aInt < 0n && (bInt & 1n) ? -magnitude : magnitude;
  }
  if (isBigInt(a) || isBigInt(b)) {
    if (a < 0 && bInt === null) fail("complex_power");
    if (bInt !== null) {
      // Taban tamsayı olmayan number, üs BigInt tam sayı.
      if (bInt === 0n) return 1;
      const exponentNumber = Number(bInt);
      if (!Number.isFinite(exponentNumber)) {
        if (a === 0) return 0;
        const magnitude = Math.abs(a);
        if (magnitude === 1) return a < 0 && (bInt & 1n) ? -1 : 1;
        if (magnitude > 1) {
          if (bInt > 0n) fail("overflow");
          return 0;
        }
        if (bInt > 0n) return 0;
        fail("overflow");
      }
      const result = a ** exponentNumber;
      if (Number.isNaN(result)) fail("complex_power");
      if (!Number.isFinite(result)) fail("overflow");
      return result;
    }
    // Taban BigInt, üs tamsayı olmayan number.
    if (typeof b !== "number" || !Number.isFinite(b)) fail("overflow");
    if (a === 0n) return 0;
    if (a === 1n) return 1;
    if (a < 0n) fail("complex_power");
    const logResult = b * bigIntLn(a);
    if (logResult > Math.log(MAX_FLOAT_INT)) fail("overflow");
    if (logResult < -745) return 0;
    return Math.exp(logResult);
  }
  if (a < 0 && !Number.isInteger(b)) fail("complex_power");
  const result = a ** b;
  if (Number.isNaN(result)) fail("complex_power");
  if (!Number.isFinite(result)) fail("overflow");
  return result;
}

function intDivision(a, b) {
  if (isZero(b)) fail("division_zero");
  if (isBigInt(a) || isBigInt(b)) {
    const aInt = integerBigIntOrNull(a);
    const bInt = integerBigIntOrNull(b);
    if (aInt !== null && bInt !== null) return floorDivisionBigInt(aInt, bInt);
    const scaled = scaledRationalIntegers(a, b);
    return floorDivisionBigInt(scaled.aInt, scaled.bInt);
  }
  const quotient = a / b;
  if (!Number.isFinite(quotient)) fail("overflow");
  return Math.floor(quotient);
}

function modulo(a, b) {
  if (isZero(b)) fail("division_zero");
  if (isBigInt(a) || isBigInt(b)) {
    const aInt = integerBigIntOrNull(a);
    const bInt = integerBigIntOrNull(b);
    if (aInt !== null && bInt !== null) return pythonModuloBigInt(aInt, bInt);
    const scaled = scaledRationalIntegers(a, b);
    return convertRational(pythonModuloBigInt(scaled.aInt, scaled.bInt), 1n, scaled.exp10);
  }
  return checked(pythonModulo(a, b));
}

function bitwise(op) {
  return (...args) => {
    const values = args.map(toBigInt);
    let result;
    if (op === "not") result = ~values[0];
    else if (op === "and") result = values.reduce((acc, v) => acc & v);
    else if (op === "or") result = values.reduce((acc, v) => acc | v);
    else if (op === "xor") result = values.reduce((acc, v) => acc ^ v);
    else if (op === "shl" || op === "shr") {
      const shift = values[1];
      if (shift < 0n) fail("domain");
      // Python `_shift_count` sınırı: 1023'ü aşan kaydırma sessizce kesilmez.
      if (shift > MAX_SHIFT) fail("overflow");
      result = op === "shl" ? values[0] << shift : values[0] >> shift;
    } else fail("invalid_expression");
    if (result > MAX_FLOAT_INT_BIGINT || result < -MAX_FLOAT_INT_BIGINT) fail("overflow");
    return Number(result);
  };
}

function toSigned(value, width) {
  const n = toBigInt(value);
  const w = Number(toBigInt(width));
  if (!Number.isInteger(w) || w < 1 || w > 1024) fail("domain");
  const modulus = 1n << BigInt(w);
  let masked = n & (modulus - 1n);
  if (masked >= modulus / 2n) masked -= modulus;
  return Number(masked);
}

function twosComplement(value, width) {
  const n = toBigInt(value);
  const w = Number(toBigInt(width));
  if (!Number.isInteger(w) || w < 1 || w > 1024) fail("domain");
  const modulus = 1n << BigInt(w);
  return Number((-n) & (modulus - 1n));
}

function factorial(a) {
  if (isBigInt(a)) {
    if (a < 0n || a > BigInt(MAX_FACTORIAL)) {
      if (a < 0n) fail("domain");
      fail("overflow");
    }
    return factorialBigInt(a);
  }
  if (!Number.isFinite(a) || !Number.isInteger(a)) fail("domain");
  if (a < 0) fail("domain");
  if (a > MAX_FACTORIAL) fail("overflow");
  if (a <= 170) {
    let result = 1;
    for (let k = 2; k <= a; k += 1) result *= k;
    return result;
  }
  return factorialBigInt(BigInt(a));
}

function combination(n, r, ordered) {
  const nInt = isBigInt(n) ? n : (Number.isInteger(n) ? BigInt(n) : fail("domain"));
  const rInt = isBigInt(r) ? r : (Number.isInteger(r) ? BigInt(r) : fail("domain"));
  if (nInt < 0n || rInt < 0n) fail("domain");
  if (nInt > BigInt(MAX_FACTORIAL)) fail("overflow");
  const result = ordered ? nprBigInt(nInt, rInt) : ncrBigInt(nInt, rInt);
  if (result <= BigInt(MAX_FLOAT_INT)) return Number(result);
  return result;
}

function integerAggregate(values, lcm) {
  const integers = values.map((v) => {
    const intValue = integerBigIntOrNull(v);
    if (intValue === null) fail("domain");
    return intValue;
  });
  let result = lcm ? 1n : 0n;
  if (lcm && integers.includes(0n)) return 0;
  for (const value of integers) {
    if (lcm) {
      const magnitude = value < 0n ? -value : value;
      result = (result / gcdBigInt(result, value)) * magnitude;
    } else {
      result = gcdBigInt(result, value);
    }
    if (result >= INTEGER_AGGREGATE_LIMIT || result <= -INTEGER_AGGREGATE_LIMIT) {
      fail("overflow");
    }
  }
  if (result <= BigInt(Number.MAX_SAFE_INTEGER)) return Number(result);
  return result;
}

function popcount(value) {
  let n = toBigInt(value);
  if (n < 0n) n = -n;
  let count = 0;
  while (n) {
    count += Number(n & 1n);
    n >>= 1n;
  }
  return count;
}

function trailingZeros(value) {
  let n = toBigInt(value);
  if (n === 0n) return 0;
  if (n < 0n) n = -n;
  let count = 0;
  while ((n & 1n) === 0n) {
    count += 1;
    n >>= 1n;
  }
  return count;
}

function bin2int(value) {
  const n = toBigInt(value);
  if (n < 0n) fail("domain");
  if (/[^01]/.test(n.toString())) fail("domain");
  return Number(BigInt(`0b${n}`));
}

function bytesToHex(value) {
  const n = toBigInt(value);
  if (n < 0n) fail("domain");
  return n.toString(16).padStart(Math.max(1, Math.ceil(n.toString(2).length / 8)) * 2, "0");
}

function toDisplay(value, fn) {
  const text = fn(toBigInt(value));
  return text;
}

/** Python `to_binary`/`to_hex`/`to_octal` biçimi: işaret önekten önce gelir. */
function signedBaseDisplay(value, radix, prefix) {
  const negative = value < 0n;
  const magnitude = negative ? -value : value;
  return `${negative ? "-" : ""}${prefix}${magnitude.toString(radix)}`;
}

const absNumeric = (v) => (isBigInt(v) ? (v < 0n ? -v : v) : Math.abs(v));

/** BigInt içeren ortalama; tamsayılar ve ondalık float'lar rasyonel toplamla. */
function meanValues(values) {
  if (!values.some(isBigInt)) return meanNumber(values.map(asNumber));
  const rationals = values.map(rationalOperand);
  let exp10 = rationals[0].exp10;
  for (const rational of rationals) exp10 = Math.min(exp10, rational.exp10);
  let total = 0n;
  for (const rational of rationals) {
    total += rational.coeff * (10n ** BigInt(rational.exp10 - exp10));
  }
  return convertRational(total, BigInt(values.length), exp10);
}

function medianValues(values) {
  if (!values.some(isBigInt)) {
    const sample = values.map(asNumber).sort((x, y) => x - y);
    const middle = Math.floor(sample.length / 2);
    if (sample.length % 2) return sample[middle];
    return (sample[middle - 1] + sample[middle]) / 2;
  }
  const sample = [...values].sort(compareNumeric);
  const middle = Math.floor(sample.length / 2);
  if (sample.length % 2) return sample[middle];
  return arithmeticNumeric(
    arithmeticNumeric(sample[middle - 1], sample[middle], "+"),
    2,
    "/",
  );
}

/** Hipotenüs; en büyük bileşen float aralığındaysa doğrudan, değilse ölçekli. */
function hypotValues(values) {
  const numbers = values.map(asNumber);
  if (numbers.every(Number.isFinite)) return Math.hypot(...numbers);
  let largest = absNumeric(values[0]);
  for (const value of values.slice(1)) {
    const magnitude = absNumeric(value);
    if (compareNumeric(magnitude, largest) > 0) largest = magnitude;
  }
  let sumSquares = 0;
  for (const value of values) {
    const ratio = approxRatio(absNumeric(value), largest);
    sumSquares += ratio * ratio;
  }
  return arithmeticNumeric(largest, Math.sqrt(sumSquares), "*");
}

// ---------------------------------------------------------------------------
// Fonksiyon kaydı
// ---------------------------------------------------------------------------

export const FUNCTION_ARITIES = nullDict();
const FUNCTION_DEFS = nullDict({
  sqrt: { arity: [1, 1], fn: (a) => {
    if (a < 0) fail("sqrt_domain");
    return isBigInt(a) ? approxSqrtBigInt(a) : Math.sqrt(a);
  } },
  cbrt: { arity: [1, 1], fn: (a) => (isBigInt(a) ? approxCbrtBigInt(a) : Math.cbrt(a)) },
  sin: { arity: [1, 1], fn: null },
  cos: { arity: [1, 1], fn: null },
  tan: { arity: [1, 1], fn: null },
  asin: { arity: [1, 1], fn: (a) => {
    const x = asNumber(a);
    if (!(x >= -1 && x <= 1)) fail("domain");
    return Math.asin(x);
  } },
  acos: { arity: [1, 1], fn: (a) => {
    const x = asNumber(a);
    if (!(x >= -1 && x <= 1)) fail("domain");
    return Math.acos(x);
  } },
  atan: { arity: [1, 1], fn: (a) => Math.atan(asNumber(a)) },
  atan2: { arity: [2, 2], fn: (y, x) => Math.atan2(asNumber(y), asNumber(x)) },
  log: { arity: [1, 2], fn: null },
  log2: { arity: [1, 1], fn: (a) => {
    if (a <= 0) fail("log_domain");
    return isBigInt(a) ? bigIntLog2(a) : Math.log2(a);
  } },
  ln: { arity: [1, 1], fn: (a) => {
    if (a <= 0) fail("ln_domain");
    return isBigInt(a) ? bigIntLn(a) : Math.log(a);
  } },
  abs: { arity: [1, 1], fn: (a) => (isBigInt(a) ? (a < 0n ? -a : a) : Math.abs(a)) },
  factorial: { arity: [1, 1], fn: factorial },
  exp: { arity: [1, 1], fn: (a) => Math.exp(asNumber(a)) },
  floor: { arity: [1, 1], fn: (a) => (isBigInt(a) ? a : Math.floor(a)) },
  ceil: { arity: [1, 1], fn: (a) => (isBigInt(a) ? a : Math.ceil(a)) },
  round: { arity: [1, 1], fn: (a) => (isBigInt(a) ? a : roundHalfEven(a)) },
  trunc: { arity: [1, 1], fn: (a) => (isBigInt(a) ? a : Math.trunc(a)) },
  chop: { arity: [1, 2], fn: (a, epsilon) => {
    const limit = epsilon === undefined ? 1e-10 : epsilon;
    if (isBigInt(a) || isBigInt(limit)) {
      return compareNumeric(absNumeric(a), limit) < 0 ? 0 : a;
    }
    return Math.abs(a) < limit ? 0 : a;
  } },
  min: { arity: [2, null], fn: (...values) => values.reduce((best, v) => (compareNumeric(v, best) < 0 ? v : best)) },
  max: { arity: [2, null], fn: (...values) => values.reduce((best, v) => (compareNumeric(v, best) > 0 ? v : best)) },
  hypot: { arity: [2, null], fn: (...values) => hypotValues(values) },
  mean: { arity: [2, null], fn: (...values) => meanValues(values) },
  median: { arity: [2, null], fn: (...values) => medianValues(values) },
  variance: { arity: [2, null], fn: (...values) => varianceNumber(values.map(asNumber)) },
  stdev: { arity: [2, null], fn: (...values) => Math.sqrt(varianceNumber(values.map(asNumber))) },
  ncr: { arity: [2, 2], fn: (n, r) => combination(n, r, false) },
  choose: { arity: [2, 2], fn: (n, r) => combination(n, r, false) },
  npr: { arity: [2, 2], fn: (n, r) => combination(n, r, true) },
  gcd: { arity: [2, null], fn: (...values) => integerAggregate(values, false) },
  lcm: { arity: [2, null], fn: (...values) => integerAggregate(values, true) },
  sum: { arity: [1, null], fn: (...values) => values.reduce((acc, v) => arithmeticNumeric(acc, v, "+")) },
  product: { arity: [1, null], fn: (...values) => values.reduce((acc, v) => arithmeticNumeric(acc, v, "*"), 1) },
  popcount: { arity: [1, 1], fn: popcount },
  trailing_zeros: { arity: [1, 1], fn: trailingZeros },
  ctz: { arity: [1, 1], fn: trailingZeros },
  xor: { arity: [2, 2], fn: bitwise("xor") },
  bin2int: { arity: [1, 1], fn: bin2int },
  to_signed: { arity: [2, 2], fn: toSigned },
  twos_complement: { arity: [2, 2], fn: twosComplement },
  to_binary: { arity: [1, 1], fn: (a) => toDisplay(a, (n) => signedBaseDisplay(n, 2, "0b")) },
  to_hex: { arity: [1, 1], fn: (a) => toDisplay(a, (n) => signedBaseDisplay(n, 16, "0x")) },
  to_octal: { arity: [1, 1], fn: (a) => toDisplay(a, (n) => signedBaseDisplay(n, 8, "0o")) },
  bytes_to_hex: { arity: [1, 1], fn: bytesToHex },
});

export const FUNCTIONS = nullDict();
for (const [name, def] of Object.entries(FUNCTION_DEFS)) {
  FUNCTION_ARITIES[name] = def.arity;
  FUNCTIONS[name] = def.fn;
}

const TRIG_NAMES = new Set(["sin", "cos", "tan"]);
const INVERSE_TRIG_NAMES = new Set(["asin", "acos", "atan", "atan2"]);

function checkFunctionArity(name, actual, position) {
  const bounds = hasOwn(FUNCTION_ARITIES, name) ? FUNCTION_ARITIES[name] : null;
  if (!bounds) fail("unknown_name", { name, position });
  const [minimum, maximum] = bounds;
  if (actual < minimum || (maximum !== null && actual > maximum)) {
    fail("function_arity", { name, minimum, maximum: maximum ?? "∞", actual });
  }
}

function log10Value(a) {
  if (a <= 0) fail("log_domain");
  return isBigInt(a) ? bigIntLn(a) / Math.LN10 : Math.log10(a);
}

function logBaseValue(value, base) {
  if (value <= 0 || base <= 0 || compareNumeric(base, 1) === 0) fail("domain");
  const lnValue = isBigInt(value) ? bigIntLn(value) : Math.log(value);
  const lnBase = isBigInt(base) ? bigIntLn(base) : Math.log(base);
  return lnValue / lnBase;
}

function applyFunction(name, args, { angleUnit = "radians", displayRoots = true } = {}) {
  const degrees = angleUnit === "degrees";
  if (name === "log" && args.length === 2) return checked(logBaseValue(args[0], args[1]));
  if (name === "log") return checked(log10Value(args[0]));
  if (TRIG_NAMES.has(name)) {
    const angle = checkAngle(asNumber(args[0]), degrees);
    let value = name === "sin" ? Math.sin(angle)
      : name === "cos" ? Math.cos(angle)
      : Math.tan(angle);
    if (displayRoots) value = displayTrig(name, asNumber(args[0]), value, degrees);
    return checked(value);
  }
  if (name === "atan2") {
    const value = Math.atan2(asNumber(args[0]), asNumber(args[1]));
    return checked(degrees ? (value * 180) / Math.PI : value);
  }
  if (INVERSE_TRIG_NAMES.has(name)) {
    const value = FUNCTIONS[name](asNumber(args[0]));
    return checked(degrees ? (value * 180) / Math.PI : value);
  }
  if (!hasOwn(FUNCTIONS, name)) fail("unknown_name", { name });
  return checked(FUNCTIONS[name](...args));
}

// ---------------------------------------------------------------------------
// RPN değerlendirme (evaluator.py _eval_rpn)
// ---------------------------------------------------------------------------

class Percentage {
  constructor(value) {
    this.value = value;
  }
}

function numericOperand(value) {
  if (typeof value === "string") fail("integer_expected");
  return value instanceof Percentage ? value.value : value;
}

const OPERATORS = nullDict({
  "+": (a, b) => arithmeticNumeric(a, b, "+"),
  "-": (a, b) => arithmeticNumeric(a, b, "-"),
  "*": (a, b) => arithmeticNumeric(a, b, "*"),
  "/": (a, b) => arithmeticNumeric(a, b, "/"),
  "//": intDivision,
  "%": modulo,
  "**": power,
  "&": bitwise("and"),
  "|": bitwise("or"),
  "^^": bitwise("xor"),
  "<<": bitwise("shl"),
  ">>": bitwise("shr"),
});

export function evalRpn(rpn, { angleUnit = "radians", displayRoots = true } = {}) {
  const stack = [];
  for (const token of rpn) {
    if (typeof token === "number" || typeof token === "bigint") {
      stack.push(token);
      continue;
    }
    if (typeof token !== "string") fail("invalid_expression");
    if (["u-", "u+", "bnot", "percent", "degree"].includes(token)) {
      if (!stack.length) fail("invalid_expression");
      const operand = stack.pop();
      const a = numericOperand(operand);
      const wasPercent = operand instanceof Percentage;
      let value;
      if (token === "percent") {
        stack.push(new Percentage(arithmeticNumeric(a, 100, "/")));
        continue;
      }
      if (token === "degree") {
        const converted = arithmeticNumeric(a, Math.PI / 180, "*");
        stack.push(wasPercent ? new Percentage(converted) : converted);
        continue;
      }
      if (token === "bnot") {
        value = bitwise("not")(a);
      } else {
        value = token === "u-" ? -a : a;
      }
      stack.push(wasPercent ? new Percentage(checked(value)) : checked(value));
      continue;
    }
    if (hasOwn(FUNCTIONS, token) || token.includes("#")) {
      let name;
      let arity;
      if (hasOwn(FUNCTIONS, token)) {
        name = token;
        arity = 1;
      } else {
        const [base, arityText] = token.split("#");
        if (!arityText || !/^\d+$/.test(arityText) || !hasOwn(FUNCTIONS, base)) {
          fail("invalid_expression");
        }
        name = base;
        arity = Number(arityText);
      }
      checkFunctionArity(name, arity, null);
      if (stack.length < arity) fail("invalid_expression");
      const args = stack.slice(stack.length - arity).map(numericOperand);
      stack.length -= arity;
      stack.push(applyFunction(name, args, { angleUnit, displayRoots }));
      continue;
    }
    if (hasOwn(OPERATORS, token) || token === "*u") {
      if (stack.length < 2) fail("invalid_expression");
      const right = stack.pop();
      const a = numericOperand(stack.pop());
      const b = numericOperand(right);
      let second = b;
      if ((token === "+" || token === "-") && right instanceof Percentage) {
        second = arithmeticNumeric(a, b, "*");
      }
      // "*u" yalnızca örtük birim çarpımı gruplaması içindir; değerlendirme
      // sırasında sıradan çarpmadır (Python evaluator.py'deki gibi).
      const op = token === "*u" ? "*" : token;
      stack.push(OPERATORS[op](a, second));
      continue;
    }
    fail("invalid_expression");
  }
  if (stack.length !== 1) fail("invalid_expression");
  if (typeof stack[0] === "string") return stack[0];
  const result = numericOperand(stack[0]);
  if (typeof result === "bigint") return result;
  if (result === 0) return 0;
  return result;
}

// ---------------------------------------------------------------------------
// İfade değerlendirme ve oturum
// ---------------------------------------------------------------------------

/**
 * Ondalık hassasiyet ayarı (Python `--precision`): 2–1000 anlamlı basamak.
 * `null`/tanımsız varsayılan ikili64 yolunu korur.
 */
export function validatePrecisionOption(precision) {
  if (precision === null || precision === undefined) return null;
  if (
    typeof precision !== "number" ||
    !Number.isInteger(precision) ||
    precision < 2 ||
    precision > 1000
  ) {
    fail("precision_range", { minimum: 2, maximum: 1000 });
  }
  return precision;
}

export function evaluateExpression(
  expr,
  { names = null, angleUnit = "radians", displayRoots = true, precision = null, complex = false, numberStyle = "point" } = {},
) {
  if (!expr || !expr.trim()) fail("empty_expression");
  const style = validateNumberStyle(numberStyle);
  if (complex) return evaluateComplexExpression(expr, { names, numberStyle: style });
  const digits = validatePrecisionOption(precision);
  if (digits !== null) {
    return evaluateDecimalExpression(expr, {
      names,
      precision: digits,
      angleUnit,
      displayRoots,
      numberStyle: style,
    });
  }
  const tokens = insertImplicitMultiplication(tokenize(expr, { names, numberStyle: style }));
  validateTokens(tokens);
  const rpn = toRpn(tokens, { names });
  return evalRpn(rpn, { angleUnit, displayRoots });
}

function normalizeAssignmentTarget(target) {
  if (!target || !/^[A-Za-zÀ-ɏµμΜ]/.test(target)) return null;
  let end = 1;
  while (end < target.length && (/[A-Za-zÀ-ɏµμΜ0-9]/.test(target[end]) || target[end] === "̇")) end += 1;
  if (end !== target.length) return null;
  return normalizeWord(target);
}

/**
 * "5 km to mi" / "1 m → ft" gibi birim dönüşümü ifadelerini tanır.
 * Sağ taraf bilinen bir birimse ve sol taraf "değer + birim" biçimindeyse
 * `{ expression, source, target }` döner; aksi halde `null`.
 */
function parseUnitConversion(text) {
  const match = /^([\s\S]+?)\s+(?:to|→|->)\s+([\s\S]+)$/.exec(text);
  if (!match) return null;
  const left = match[1].trim();
  const targetText = match[2].trim();
  if (!left || !targetText) return null;
  try {
    resolveUnit(targetText);
  } catch {
    return null;
  }
  // Sol taraftan birim soneki: en uzun eşleşen birim adı kazanır
  // ("fl oz" gibi boşluklu birimler için).
  const parts = left.split(/\s+/);
  for (let index = 1; index < parts.length; index += 1) {
    const unitText = parts.slice(index).join(" ");
    const valueText = parts.slice(0, index).join(" ");
    if (!valueText) continue;
    try {
      resolveUnit(unitText);
    } catch {
      continue;
    }
    return { expression: valueText, source: unitText, target: targetText };
  }
  return null;
}

/** "ad = ifade" biçimindeki en dış atamayı ayırır; geçerli değilse null. */
function splitTopLevelAssignment(text) {
  const equals = text.indexOf("=");
  if (equals < 0 || text.indexOf("=", equals + 1) >= 0) return null;
  const right = text.slice(equals + 1);
  if (!right.trim()) return null;
  const name = normalizeAssignmentTarget(text.slice(0, equals).trim());
  if (!name || reservedNames().has(name)) return null;
  return { name, right };
}

export class Session {
  constructor({ angleUnit = "radians", precision = null, complex = false, cas = false, numberStyle = "point" } = {}) {
    this.angleUnit = angleUnit === "degrees" ? "degrees" : "radians";
    this.numberStyle = validateNumberStyle(numberStyle);
    this.precision = validatePrecisionOption(precision);
    this.complex = Boolean(complex);
    this.cas = Boolean(cas);
    this.variables = new Map();
    this.ans = null;
    this.history = [];
    this.lastAssignment = null;
    this.lastInfo = false;
  }

  /** Etkin moda göre ifade değerlendirme seçenekleri. */
  modeOptions(names) {
    return {
      names,
      angleUnit: this.angleUnit,
      precision: this.precision,
      complex: this.complex,
      numberStyle: this.numberStyle,
    };
  }

  names() {
    const names = nullDict();
    // Ondalık kip dışında Decimal değerler (ör. birim dönüşümü sonucu)
    // binary64'e indirgenir; ondalık kipte tam basamaklar korunur.
    const keepDecimal = this.precision !== null;
    const put = (key, value) => {
      if (!keepDecimal && value && typeof value === "object" && value.kind === "decimal") {
        try {
          names[key] = value.toNumber();
          return;
        } catch {
          // binary64 aralığı dışı: Decimal olduğu gibi kalır, motor
          // anlamlı bir hata verir.
        }
      }
      names[key] = value;
    };
    for (const [key, value] of this.variables) put(key, value);
    if (this.ans !== null) put("ans", this.ans);
    this.history.forEach((value, index) => {
      put(`_${index + 1}`, value);
    });
    if (this.history.length) put("_", this.history[this.history.length - 1]);
    return names;
  }

  commit(value) {
    this.ans = value;
    this.history.push(value);
    if (this.history.length > MAX_HISTORY_ENTRIES) {
      this.history.splice(0, this.history.length - MAX_HISTORY_ENTRIES);
    }
    return value;
  }

  reset() {
    this.variables.clear();
    this.ans = null;
    this.history = [];
    this.lastAssignment = null;
    this.lastInfo = false;
  }

  delete(name) {
    const normalized = normalizeWord(name);
    if (normalized === "ans") {
      if (this.ans === null) fail("unknown_name", { name: normalized });
      const removed = this.ans;
      this.ans = null;
      return removed;
    }
    if (!this.variables.has(normalized)) fail("unknown_name", { name: normalized });
    const removed = this.variables.get(normalized);
    this.variables.delete(normalized);
    return removed;
  }

  evaluate(expression) {
    const text = String(expression);
    if (text.length > MAX_EXPRESSION_LENGTH) {
      fail("expression_too_long", { limit: MAX_EXPRESSION_LENGTH });
    }
    const statement = text.trim();
    const words = statement.split(/\s+/);
    if (words.length === 2 && normalizeWord(words[0]) === "del") {
      this.lastAssignment = null;
      this.lastInfo = false;
      const queried = words[1].endsWith("?");
      const removed = this.delete(queried ? words[1].slice(0, -1) : words[1]);
      // Python'da "del x?" silinen değeri ans'e de yazar.
      return queried ? this.commit(removed) : removed;
    }
    const bareStatement = statement.endsWith("?") ? statement.slice(0, -1).trim() : statement;
    if (["who", "who_ls"].includes(normalizeWord(bareStatement))) {
      // who/who_ls bir bilgi sorgusudur: Python'da _commit çağrılmadığı için
      // ans ve geçmiş değişmez. Arayüz bu sonucu zincirlemez veya geçmişe
      // yazmaz; bunu lastInfo ile ayırt eder.
      this.lastAssignment = null;
      this.lastInfo = true;
      const listed = [...this.variables.keys()].sort();
      if (this.ans !== null) listed.push("ans");
      return listed.join(", ");
    }
    if (this.cas) {
      // Sembolik CAS kipi: denklemler, semboller, sadeleştirme/türev/çözüm.
      // Sondaki '?' sorgusu CAS tarafında ayrıca işlenir.
      return evaluateCasStatement(this, text);
    }
    let query = false;
    let core = text;
    if (!this.complex) {
      const trimmed = text.trim();
      if (trimmed.endsWith("?")) {
        query = true;
        core = trimmed.slice(0, -1);
      }
    }
    const value = this.evaluateCore(core);
    if (query) {
      // Python'da '?' sorgusu değeri ans'e yazar; raporun kendisi saklanmaz.
      this.lastInfo = true;
      return describeNumber(value);
    }
    return value;
  }

  /** Birim dönüşümü, atama ve denklem çözümü dahil ana değerlendirme yolu. */
  evaluateCore(text) {
    this.lastInfo = false;
    if (!this.cas) {
      // Birim dönüşümü: "5 km to mi", "1 m → ft", "32 F to C".
      const conversion = parseUnitConversion(text);
      if (conversion) {
        // "x = 5 km to mi" hem atama hem dönüşümdür.
        const assignment = splitTopLevelAssignment(conversion.expression);
        const source = assignment ? assignment.right : conversion.expression;
        const value = evaluateExpression(source, this.modeOptions(this.names()));
        const converted = convertUnits(value, conversion.source, conversion.target);
        if (assignment) {
          this.variables.set(assignment.name, converted);
          this.lastAssignment = assignment.name;
        } else {
          this.lastAssignment = null;
        }
        return this.commit(converted);
      }
    }

    const equals = text.indexOf("=");
    const names = this.names();
    const options = this.modeOptions(names);
    if (equals < 0) {
      this.lastAssignment = null;
      return this.commit(evaluateExpression(text, options));
    }
    if (text.indexOf("=", equals + 1) >= 0) fail("invalid_assignment");
    const target = text.slice(0, equals).trim();
    const name = normalizeAssignmentTarget(target);
    if (!name) {
      // Atama hedefi olmayan '=' ifadeleri denklem olarak çözülür
      // (Python tarafındaki _solve_equation). Karmaşık kipte desteklenmez;
      // orada '=' alışılmış sözdizimi hatasını verir.
      const rightSide = text.slice(equals + 1);
      if (!this.complex && target && rightSide.trim()) {
        const solved = solveEquationForNumeric(text, names);
        if (solved !== null) {
          this.lastAssignment = null;
          this.lastInfo = false;
          return this.commit(solved);
        }
      }
      this.lastAssignment = null;
      return this.commit(evaluateExpression(text, options));
    }
    if (reservedNames().has(name)) fail("reserved_name", { name });
    const right = text.slice(equals + 1);
    if (!right.trim()) fail("missing_operand");
    const value = evaluateExpression(right, options);
    this.variables.set(name, value);
    this.lastAssignment = name;
    return this.commit(value);
  }
}
