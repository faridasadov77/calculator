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

export const MAX_EXPRESSION_LENGTH = 100000;
export const MAX_FACTORIAL = 10000;
export const MAX_HISTORY_ENTRIES = 10000;
const MAX_EXACT_TRIG_MULTIPLE = 1000000;
const INTEGER_AGGREGATE_LIMIT = 10n ** 1000n;
const MAX_FLOAT_INT = Number.MAX_VALUE;

// ---------------------------------------------------------------------------
// Hata türü ve yerelleştirilmiş iletiler (errors.py ile aynı kodlar)
// ---------------------------------------------------------------------------

export const MESSAGES = {
  expression_too_long: "İfade çok uzun (en fazla {limit} karakter)",
  empty_expression: "Boş ifade",
  invalid_number: "Geçersiz sayı formatı: '{literal}'",
  separator: "Geçersiz sayı formatı: '{literal}' — onaylanmayan ayırıcı '{separator}'; binlik ayırıcı desteklenmez (bu biçimde); {hint}",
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
};

export class CalcError extends Error {
  constructor(code, details = {}) {
    const template = MESSAGES[code] ?? code;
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

const SUPERSCRIPT_DIGITS = {
  "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4",
  "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9",
};

const OPERATOR_ALIASES = {
  "×": "*", "·": "*", "⋅": "*", "∙": "*", "•": "*", "÷": "/",
};

/** Unicode ondalık haneleri ve eksi işaretlerini ASCII'ye çevirir. */
function normalizeNumberText(value) {
  let out = "";
  for (const ch of value) {
    if (/\p{Nd}/u.test(ch)) {
      out += String(Number(ch));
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

export const CONSTANTS = {
  pi: Math.PI,
  e: Math.E,
  tau: Math.PI * 2,
};

const SIZE_ABBREVIATIONS = {
  KB: 1024,
  MB: 1024 ** 2,
  GB: 1024 ** 3,
  TB: 1024 ** 4,
};

const ENGINEERING_PREFIXES = {
  k: 1e3, M: 1e6, G: 1e9, m: 1e-3, u: 1e-6, "µ": 1e-6, μ: 1e-6,
  n: 1e-9, p: 1e-12,
};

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
  if (!Number.isFinite(value)) fail("overflow");
  if (value === 0 && /[1-9]/.test(cleaned.split(/[eE]/)[0])) fail("underflow");
  return value;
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
export function tokenize(expr, { names = null } = {}) {
  if (typeof expr !== "string") throw new TypeError("expression must be a string");
  if (expr.length > MAX_EXPRESSION_LENGTH) {
    fail("expression_too_long", { limit: MAX_EXPRESSION_LENGTH });
  }
  const source = normalizeNumberText(expr);
  const tokens = [];
  const functionCallParens = [];
  let i = 0;

  const push = (type, value, position) => tokens.push({ type, value, position });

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
    if ("+-*/%&|()".includes(ch) || ch in OPERATOR_ALIASES) {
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
    if ((ch === "," || ch === ";") && functionCallParens.length && functionCallParens[functionCallParens.length - 1]) {
      push(TokenType.ARGSEP, ch, i);
      i += 1;
      continue;
    }
    if (ch === ",") {
      // Fonksiyon çağrısı dışında virgül ondalık/binlik ayırıcı denemesidir.
      let start = i;
      while (start > 0 && /[0-9._]/.test(source[start - 1])) start -= 1;
      let end = i + 1;
      while (end < source.length && /[0-9._]/.test(source[end])) end += 1;
      fail("separator", {
        literal: source.slice(start, end),
        separator: ",",
        hint: "ondalık ayırıcı olarak '.' kullanın",
        position: i,
      });
    }
    if (/[0-9.]/.test(ch)) {
      // Ön ekli tam sayı: 0b / 0x / 0o
      if (ch === "0" && i + 2 < source.length && "bBxXoO".includes(source[i + 1])) {
        const prefix = source[i + 1].toLowerCase();
        const allowed = prefix === "b" ? "01" : prefix === "x" ? "0123456789abcdefABCDEF" : "01234567";
        let j = i + 2;
        while (j < source.length && (allowed.includes(source[j]) || source[j] === "_")) j += 1;
        if (j > i + 2) {
          push(TokenType.NUMBER, parseNumberLiteral(source.slice(i, j)), i);
          i = j;
          continue;
        }
      }
      let j = i;
      let mantissa = "";
      while (j < source.length && /[0-9._]/.test(source[j])) {
        mantissa += source[j];
        j += 1;
      }
      const exponentStart = j;
      if (j < source.length && "eE".includes(source[j])) {
        let k = j + 1;
        if (k < source.length && "+-".includes(source[k])) k += 1;
        if (k < source.length && /[0-9_]/.test(source[k])) {
          while (k < source.length && /[0-9_]/.test(source[k])) k += 1;
          j = k;
        }
      }
      const raw = source.slice(i, exponentStart) + source.slice(exponentStart, j);
      push(TokenType.NUMBER, parseNumberLiteral(raw), i);
      i = j;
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
    if (ch in SUPERSCRIPT_DIGITS || ch === "⁻") {
      const start = i;
      let negative = false;
      if (ch === "⁻") {
        negative = true;
        i += 1;
        if (!(source[i] in SUPERSCRIPT_DIGITS)) {
          fail("invalid_character", { character: "⁻", position: start });
        }
      }
      let exponent = 0;
      while (source[i] in SUPERSCRIPT_DIGITS) {
        exponent = exponent * 10 + Number(SUPERSCRIPT_DIGITS[source[i]]);
        i += 1;
      }
      push(TokenType.OPERATOR, "**", start);
      if (negative) push(TokenType.UNARY_MINUS, "-", start);
      push(TokenType.NUMBER, exponent, start);
      continue;
    }
    if (ch === "_") {
      let j = i + 1;
      while (j < source.length && /[0-9]/.test(source[j])) j += 1;
      const candidate = source.slice(i, j);
      if (names && candidate in names) {
        push(TokenType.CONSTANT, candidate, i);
      } else if (names) {
        fail("unknown_name", { name: candidate, position: i });
      } else {
        fail("invalid_character", { character: ch, position: i });
      }
      i = j;
      continue;
    }
    if (/[A-Za-zÀ-ɏ]/.test(ch) || ch === "π") {
      let j = i;
      while (j < source.length && (/[A-Za-zÀ-ɏ]/.test(source[j]) || source[j] === "̇")) j += 1;
      // log2, to_binary gibi uzun fonksiyon adları için uzat.
      if (j < source.length && source[j] === "_") {
        let k = j;
        while (k < source.length && /[A-Za-z0-9_̇]/.test(source[k])) k += 1;
        const extended = normalizeWord(source.slice(i, k));
        if (extended in FUNCTIONS) j = k;
      }
      // Rakam içeren adlar: atan2, log2, bin2int. Bütün alfanümerik koşu bir
      // fonksiyon adıysa onu al; değilse harf+rakam koşusunu (örn. log2)
      // yalnızca bilinen bir ad ise al.
      if (j < source.length && /[0-9]/.test(source[j])) {
        let k = j;
        while (k < source.length && /[0-9]/.test(source[k])) k += 1;
        let runEnd = k;
        while (runEnd < source.length && /[A-Za-zÀ-ɏ0-9̇]/.test(source[runEnd])) runEnd += 1;
        const runCandidate = normalizeWord(source.slice(i, runEnd));
        if (runCandidate in FUNCTIONS) {
          j = runEnd;
        } else {
          const candidate = normalizeWord(source.slice(i, k));
          if (candidate in FUNCTIONS || (names && candidate in names)) j = k;
        }
      }
      let word = normalizeWord(source.slice(i, j));
      const raw = source.slice(i, j);
      if (raw === "π") word = "pi";
      if (word in FUNCTIONS) {
        push(TokenType.FUNCTION, word, i);
      } else if (word in CONSTANTS || (names && word in names)) {
        push(TokenType.CONSTANT, word, i);
      } else if (raw === "deg") {
        push(TokenType.CONSTANT, raw, i);
      } else if (raw in ENGINEERING_PREFIXES && !(names && word in names)) {
        // Mühendislik öneki (1k, 2M, 3.2n): bağlanmış değişken adı kazanır.
        push(TokenType.CONSTANT, raw, i);
      } else if (raw in SIZE_ABBREVIATIONS) {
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

export function insertImplicitMultiplication(tokens) {
  const result = [];
  for (const token of tokens) {
    const prev = result[result.length - 1];
    if (
      prev && OPERAND_END.has(prev.type) && OPERAND_START.has(token.type) &&
      !(prev.type === TokenType.NUMBER && token.type === TokenType.NUMBER)
    ) {
      result.push({ type: TokenType.OPERATOR, value: "*", position: token.position });
    }
    result.push(token);
  }
  return result;
}

function validateTokens(tokens) {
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
      if (!openParens.length || !openParens[openParens.length - 1].isCall) {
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
    if (!(token.type in allowedPredecessors)) fail("invalid_expression", { position: token.position });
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

const PRECEDENCE = {
  "|": 1, "^^": 2, "&": 3, "<<": 4, ">>": 4, "+": 5, "-": 5,
  "*": 6, "/": 6, "//": 6, "%": 6, "u-": 7, "u+": 7, "bnot": 7,
  "**": 8, sqrt: 9,
};

function functionToken(name, arity) {
  return arity === 1 ? name : `${name}#${arity}`;
}

export function toRpn(tokens, { names = null } = {}) {
  const output = [];
  const operators = [];
  const argumentCounts = [];

  const constantValue = (name) => {
    if (name in CONSTANTS) return CONSTANTS[name];
    if (names && name in names) return names[name];
    if (name in SIZE_ABBREVIATIONS) return SIZE_ABBREVIATIONS[name];
    if (name in ENGINEERING_PREFIXES) return ENGINEERING_PREFIXES[name];
    if (name === "deg") return Math.PI / 180;
    fail("unknown_constant", { name });
  };

  for (let i = 0; i < tokens.length; i += 1) {
    const token = tokens[i];
    switch (token.type) {
      case TokenType.NUMBER:
        output.push(token.value);
        break;
      case TokenType.CONSTANT:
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
        if (operators.length && operators[operators.length - 1] in FUNCTIONS) {
          const name = operators.pop();
          const actual = i > 0 && tokens[i - 1].type === TokenType.LPAREN ? 0 : (separators || 0) + 1;
          checkFunctionArity(name, actual, token.position);
          output.push(functionToken(name, actual));
        }
        break;
      }
      case TokenType.FUNCTION: {
        const name = String(token.value);
        if (!(name in FUNCTIONS)) fail("unknown_name", { name, position: token.position });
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
        if (!(op in PRECEDENCE)) fail("invalid_expression", { position: token.position });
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
  if (!Number.isFinite(value)) fail("overflow");
  if (value === 0) return "0";
  const { sign, digits, exponent } = digitsFromExponential(value.toExponential());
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
  return formatNumber(value);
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

function power(a, b) {
  if (isZero(a) && b < 0) fail("zero_power");
  if (isBigInt(a) || isBigInt(b)) {
    const base = toBigInt(a);
    const exponent = toBigInt(b);
    if (exponent < 0n) {
      return power(Number(base), Number(exponent));
    }
    let result = 1n;
    let base2 = base;
    let exp = exponent;
    while (exp > 0n) {
      if (exp & 1n) result *= base2;
      base2 *= base2;
      exp >>= 1n;
    }
    return result;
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
    const x = toBigInt(a);
    const y = toBigInt(b);
    const q = x / y;
    const r = x % y;
    return r !== 0n && (r < 0n) !== (y < 0n) ? q + 1n : q;
  }
  const quotient = a / b;
  if (!Number.isFinite(quotient)) fail("overflow");
  return Math.floor(quotient);
}

function modulo(a, b) {
  if (isZero(b)) fail("division_zero");
  if (isBigInt(a) || isBigInt(b)) {
    const x = toBigInt(a);
    const y = toBigInt(b);
    const r = x % y;
    return r !== 0n && (r < 0n) !== (y < 0n) ? r + y : r;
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
      const shift = Number(values[1]);
      if (shift < 0) fail("domain");
      result = op === "shl" ? values[0] << BigInt(Math.min(shift, 1024)) : values[0] >> BigInt(Math.min(shift, 1024));
      if (op === "shl" && (result > BigInt(MAX_FLOAT_INT) || result < -BigInt(MAX_FLOAT_INT))) fail("overflow");
    } else fail("invalid_expression");
    if (result > BigInt(MAX_FLOAT_INT) || result < -BigInt(MAX_FLOAT_INT)) fail("overflow");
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
    if (!Number.isFinite(v) || !Number.isInteger(v)) fail("domain");
    return BigInt(v);
  });
  let result = lcm ? 1n : 0n;
  if (lcm && integers.includes(0n)) return 0;
  for (const value of integers) {
    if (lcm) result = (result / gcdBigInt(result, value)) * value;
    else result = gcdBigInt(result, value);
    if (result >= INTEGER_AGGREGATE_LIMIT) fail("overflow");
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

// ---------------------------------------------------------------------------
// Fonksiyon kaydı
// ---------------------------------------------------------------------------

export const FUNCTION_ARITIES = {};
const FUNCTION_DEFS = {
  sqrt: { arity: [1, 1], fn: (a) => (a < 0 ? fail("sqrt_domain") : Math.sqrt(a)) },
  cbrt: { arity: [1, 1], fn: (a) => Math.cbrt(a) },
  sin: { arity: [1, 1], fn: null },
  cos: { arity: [1, 1], fn: null },
  tan: { arity: [1, 1], fn: null },
  asin: { arity: [1, 1], fn: (a) => Math.asin(a) },
  acos: { arity: [1, 1], fn: (a) => Math.acos(a) },
  atan: { arity: [1, 1], fn: (a) => Math.atan(a) },
  atan2: { arity: [2, 2], fn: (y, x) => Math.atan2(y, x) },
  log: { arity: [1, 2], fn: null },
  log2: { arity: [1, 1], fn: (a) => (a <= 0 ? fail("log_domain") : Math.log2(a)) },
  ln: { arity: [1, 1], fn: (a) => (a <= 0 ? fail("ln_domain") : Math.log(a)) },
  abs: { arity: [1, 1], fn: (a) => Math.abs(a) },
  factorial: { arity: [1, 1], fn: factorial },
  exp: { arity: [1, 1], fn: (a) => Math.exp(a) },
  floor: { arity: [1, 1], fn: (a) => (isBigInt(a) ? a : Math.floor(a)) },
  ceil: { arity: [1, 1], fn: (a) => (isBigInt(a) ? a : Math.ceil(a)) },
  round: { arity: [1, 1], fn: (a) => (isBigInt(a) ? a : roundHalfEven(a)) },
  trunc: { arity: [1, 1], fn: (a) => (isBigInt(a) ? a : Math.trunc(a)) },
  chop: { arity: [1, 2], fn: (a, epsilon) => {
    const limit = epsilon === undefined ? 1e-10 : epsilon;
    return Math.abs(a) < limit ? 0 : a;
  } },
  min: { arity: [2, null], fn: (...values) => Math.min(...values.map(asNumber)) },
  max: { arity: [2, null], fn: (...values) => Math.max(...values.map(asNumber)) },
  hypot: { arity: [2, null], fn: (...values) => Math.hypot(...values.map(asNumber)) },
  mean: { arity: [2, null], fn: (...values) => meanNumber(values.map(asNumber)) },
  median: { arity: [2, null], fn: (...values) => {
    const sample = values.map(asNumber).sort((x, y) => x - y);
    const middle = Math.floor(sample.length / 2);
    if (sample.length % 2) return sample[middle];
    return (sample[middle - 1] + sample[middle]) / 2;
  } },
  variance: { arity: [2, null], fn: (...values) => varianceNumber(values.map(asNumber)) },
  stdev: { arity: [2, null], fn: (...values) => Math.sqrt(varianceNumber(values.map(asNumber))) },
  ncr: { arity: [2, 2], fn: (n, r) => combination(n, r, false) },
  choose: { arity: [2, 2], fn: (n, r) => combination(n, r, false) },
  npr: { arity: [2, 2], fn: (n, r) => combination(n, r, true) },
  gcd: { arity: [2, null], fn: (...values) => integerAggregate(values, false) },
  lcm: { arity: [2, null], fn: (...values) => integerAggregate(values, true) },
  sum: { arity: [1, null], fn: (...values) => values.reduce((acc, v) => checked(asNumber(acc) + asNumber(v))) },
  product: { arity: [1, null], fn: (...values) => values.reduce((acc, v) => checked(asNumber(acc) * asNumber(v)), 1) },
  popcount: { arity: [1, 1], fn: popcount },
  trailing_zeros: { arity: [1, 1], fn: trailingZeros },
  ctz: { arity: [1, 1], fn: trailingZeros },
  xor: { arity: [2, 2], fn: bitwise("xor") },
  bin2int: { arity: [1, 1], fn: bin2int },
  to_signed: { arity: [2, 2], fn: toSigned },
  twos_complement: { arity: [2, 2], fn: twosComplement },
  to_binary: { arity: [1, 1], fn: (a) => toDisplay(a, (n) => `0b${n.toString(2)}`) },
  to_hex: { arity: [1, 1], fn: (a) => toDisplay(a, (n) => `0x${n.toString(16)}`) },
  to_octal: { arity: [1, 1], fn: (a) => toDisplay(a, (n) => `0o${n.toString(8)}`) },
  bytes_to_hex: { arity: [1, 1], fn: bytesToHex },
};

export const FUNCTIONS = {};
for (const [name, def] of Object.entries(FUNCTION_DEFS)) {
  FUNCTION_ARITIES[name] = def.arity;
  FUNCTIONS[name] = def.fn;
}

const TRIG_NAMES = new Set(["sin", "cos", "tan"]);
const INVERSE_TRIG_NAMES = new Set(["asin", "acos", "atan", "atan2"]);

function checkFunctionArity(name, actual, position) {
  const bounds = FUNCTION_ARITIES[name];
  if (!bounds) fail("unknown_name", { name, position });
  const [minimum, maximum] = bounds;
  if (actual < minimum || (maximum !== null && actual > maximum)) {
    fail("function_arity", { name, minimum, maximum: maximum ?? "∞", actual });
  }
}

function log10(a) {
  if (a <= 0) fail("log_domain");
  return Math.log10(a);
}

function logBase(value, base) {
  if (value <= 0 || base <= 0 || base === 1) fail("domain");
  return Math.log(value) / Math.log(base);
}

function applyFunction(name, args, { angleUnit = "radians", displayRoots = true } = {}) {
  const degrees = angleUnit === "degrees";
  if (name === "log" && args.length === 2) return logBase(args[0], args[1]);
  if (name === "log") return log10(args[0]);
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
  const fn = FUNCTIONS[name];
  if (!fn) fail("unknown_name", { name });
  return checked(fn(...args));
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

const OPERATORS = {
  "+": (a, b) => checked(a + b),
  "-": (a, b) => checked(a - b),
  "*": (a, b) => checked(a * b),
  "/": (a, b) => {
    if (isZero(b)) fail("division_zero");
    return checked(a / b);
  },
  "//": intDivision,
  "%": modulo,
  "**": power,
  "&": bitwise("and"),
  "|": bitwise("or"),
  "^^": bitwise("xor"),
  "<<": bitwise("shl"),
  ">>": bitwise("shr"),
};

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
        stack.push(new Percentage(a / 100));
        continue;
      }
      if (token === "degree") {
        const converted = a * (Math.PI / 180);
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
    if (token in FUNCTIONS || token.includes("#")) {
      let name;
      let arity;
      if (token in FUNCTIONS) {
        name = token;
        arity = 1;
      } else {
        const [base, arityText] = token.split("#");
        if (!arityText || !/^\d+$/.test(arityText) || !(base in FUNCTIONS)) {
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
    if (token in OPERATORS) {
      if (stack.length < 2) fail("invalid_expression");
      const right = stack.pop();
      const a = numericOperand(stack.pop());
      const b = numericOperand(right);
      let second = b;
      if ((token === "+" || token === "-") && right instanceof Percentage) {
        second = a * b;
      }
      stack.push(OPERATORS[token](a, second));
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

export function evaluateExpression(expr, { names = null, angleUnit = "radians", displayRoots = true } = {}) {
  if (!expr || !expr.trim()) fail("empty_expression");
  const tokens = insertImplicitMultiplication(tokenize(expr, { names }));
  validateTokens(tokens);
  const rpn = toRpn(tokens, { names });
  return evalRpn(rpn, { angleUnit, displayRoots });
}

function normalizeAssignmentTarget(target) {
  if (!target || !/^[A-Za-zÀ-ɏ]/.test(target)) return null;
  let end = 1;
  while (end < target.length && (/[A-Za-zÀ-ɏ0-9]/.test(target[end]) || target[end] === "̇")) end += 1;
  if (end !== target.length) return null;
  return normalizeWord(target);
}

export class Session {
  constructor({ angleUnit = "radians" } = {}) {
    this.angleUnit = angleUnit === "degrees" ? "degrees" : "radians";
    this.variables = new Map();
    this.ans = null;
    this.history = [];
    this.lastAssignment = null;
  }

  names() {
    const names = {};
    for (const [key, value] of this.variables) names[key] = value;
    if (this.ans !== null) names.ans = this.ans;
    this.history.forEach((value, index) => {
      names[`_${index + 1}`] = value;
    });
    if (this.history.length) names._ = this.history[this.history.length - 1];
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
    return this.variables.delete(normalized);
  }

  evaluate(expression) {
    const text = String(expression);
    if (text.length > MAX_EXPRESSION_LENGTH) {
      fail("expression_too_long", { limit: MAX_EXPRESSION_LENGTH });
    }
    const statement = text.trim();
    const words = statement.split(/\s+/);
    if (words.length === 2 && normalizeWord(words[0]) === "del") {
      return this.delete(words[1]);
    }
    if (["who", "who_ls"].includes(normalizeWord(statement))) {
      const listed = [...this.variables.keys()].sort();
      if (this.ans !== null) listed.push("ans");
      return listed.join(", ");
    }

    const equals = text.indexOf("=");
    const names = this.names();
    if (equals < 0) {
      this.lastAssignment = null;
      return this.commit(evaluateExpression(text, { names, angleUnit: this.angleUnit }));
    }
    if (text.indexOf("=", equals + 1) >= 0) fail("invalid_assignment");
    const target = text.slice(0, equals).trim();
    const name = normalizeAssignmentTarget(target);
    if (!name) {
      // Denklem çözümü web sürümünde desteklenmiyor; ifade olarak değerlendir.
      this.lastAssignment = null;
      return this.commit(evaluateExpression(text, { names, angleUnit: this.angleUnit }));
    }
    if (reservedNames().has(name)) fail("reserved_name", { name });
    const right = text.slice(equals + 1);
    if (!right.trim()) fail("missing_operand");
    const value = evaluateExpression(right, { names, angleUnit: this.angleUnit });
    this.variables.set(name, value);
    this.lastAssignment = name;
    return this.commit(value);
  }
}
