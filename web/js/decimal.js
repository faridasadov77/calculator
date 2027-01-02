/**
 * Keyfi hassasiyetli ondalık aritmetik ve ondalık kip ifade değerlendirici.
 *
 * Python tarafındaki `decimal` modülü tabanlı `--precision` yolunun web
 * portudur: 2–1000 anlamlı basamak, her işlemde bağlama göre yuvarlama
 * (varsayılan ROUND_HALF_EVEN), yüksek hassasiyetli pi/e sabitleri ve
 * seri tabanlı aşkın fonksiyonlar (exp, ln, sin, cos, tan, asin, acos, atan).
 *
 * Sayı gösterimi `{ coeff: BigInt, exp: number }` = coeff × 10^exp biçimindedir;
 * sıfır dışındaki katsayıların sondaki sıfırları atılır. Python'un
 * `_format_decimal` biçimiyle aynı eşikler (adjusted >= 16 veya <= -5 için
 * bilimsel gösterim) kullanılır.
 */
import {
  CalcError,
  ENGINEERING_PREFIXES,
  SIZE_ABBREVIATIONS,
  TokenType,
  insertImplicitMultiplication,
  tokenize,
  toRpn,
  validateTokens,
} from "./engine.js";

export const MIN_DECIMAL_PRECISION = 2;
export const MAX_DECIMAL_PRECISION = 1000;

const EMAX = 999999999;
const EMIN = -999999999;
const GUARD_DIGITS = 20;
const MAX_FACTORIAL = 10000;
const MAX_INTEGER_DIGITS = 20000;

const fail = (code, details) => {
  throw new CalcError(code, details);
};

// ---------------------------------------------------------------------------
// BigInt yardımcıları
// ---------------------------------------------------------------------------

function absBig(value) {
  return value < 0n ? -value : value;
}

function pow10(exponent) {
  if (exponent < 0 || !Number.isInteger(exponent)) {
    throw new RangeError("pow10: negatif veya tam olmayan üs");
  }
  return 10n ** BigInt(exponent);
}

function bigGcd(a, b) {
  let x = absBig(a);
  let y = absBig(b);
  while (y) {
    const t = x % y;
    x = y;
    y = t;
  }
  return x;
}

function digitCount(value) {
  const magnitude = absBig(value);
  return magnitude === 0n ? 1 : magnitude.toString().length;
}

function bigSqrt(value) {
  if (value < 0n) fail("sqrt_domain");
  if (value < 2n) return value;
  let x = 1n << BigInt((value.toString(2).length + 1) >> 1);
  for (;;) {
    const y = (x + value / x) >> 1n;
    if (y >= x) return x;
    x = y;
  }
}

/** Python tarzı (aşağı yuvarlayan) tam sayı bölmesi. */
function floorDivBigInt(x, y) {
  const quotient = x / y;
  const remainder = x % y;
  return remainder !== 0n && (x < 0n) !== (y < 0n) ? quotient - 1n : quotient;
}

/** Python tarzı (bölenin işaretini izleyen) tam sayı modülosu. */
function pythonModuloBigInt(x, y) {
  const remainder = x % y;
  return remainder !== 0n && (remainder < 0n) !== (y < 0n) ? remainder + y : remainder;
}

function integerFromDecimal(dec, { code = "integer_expected", parameter = null } = {}) {
  if (dec.coeff === 0n) return 0n;
  if (dec.exp >= 0) return dec.coeff * pow10(dec.exp);
  const scale = pow10(-dec.exp);
  if (dec.coeff % scale !== 0n) fail(code, parameter ? { parameter } : undefined);
  return dec.coeff / scale;
}

function isIntegerDecimal(dec) {
  if (dec.coeff === 0n || dec.exp >= 0) return true;
  return dec.coeff % pow10(-dec.exp) === 0n;
}

// ---------------------------------------------------------------------------
// Decimal türü
// ---------------------------------------------------------------------------

export class Decimal {
  constructor(coeff, exp = 0) {
    if (typeof coeff !== "bigint") throw new TypeError("Decimal katsayısı BigInt olmalıdır");
    if (!Number.isInteger(exp)) throw new TypeError("Decimal üssü tam sayı olmalıdır");
    this.kind = "decimal";
    if (coeff === 0n) {
      this.coeff = 0n;
      this.exp = 0;
      return;
    }
    let c = coeff;
    let e = exp;
    while (c % 10n === 0n) {
      c /= 10n;
      e += 1;
    }
    this.coeff = c;
    this.exp = e;
  }

  static fromBigInt(value) {
    return new Decimal(value, 0);
  }

  static fromNumber(value) {
    if (typeof value === "bigint") return new Decimal(value, 0);
    if (typeof value !== "number" || !Number.isFinite(value)) fail("overflow");
    return Decimal.fromString(String(value));
  }

  /**
   * Doğrulanmış bir sayı sabitini tam ondalık olarak ayrıştırır
   * (`1.5`, `.5`, `5.`, `1e-3`, `1_000`, `0x1f`, `0b101`, `0o17`).
   */
  static fromString(text) {
    let cleaned = String(text).trim().replace(/_/g, "");
    if (!cleaned) fail("empty_number");
    let sign = 1n;
    if (cleaned[0] === "+" || cleaned[0] === "-") {
      if (cleaned[0] === "-") sign = -1n;
      cleaned = cleaned.slice(1);
    }
    if (/^0[bB][01]+$/.test(cleaned)) return new Decimal(sign * BigInt(`0b${cleaned.slice(2)}`), 0);
    if (/^0[oO][0-7]+$/.test(cleaned)) return new Decimal(sign * BigInt(`0o${cleaned.slice(2)}`), 0);
    if (/^0[xX][0-9a-fA-F]+$/.test(cleaned)) return new Decimal(sign * BigInt(`0x${cleaned.slice(2)}`), 0);
    const match = /^(\d*)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$/.exec(cleaned);
    if (!match || (match[1] === "" && (match[2] === undefined || match[2] === ""))) {
      fail("invalid_number", { literal: text });
    }
    const [, intPart, fracPart = "", expPart] = match;
    const digits = `${intPart}${fracPart}`.replace(/^0+/, "") || "0";
    const exponent = (expPart ? Number(expPart) : 0) - fracPart.length;
    if (!Number.isFinite(exponent) || Math.abs(exponent) > EMAX) {
      fail(exponent < 0 ? "underflow" : "overflow");
    }
    if (digits.length > MAX_EXPRESSION_DIGITS) fail("overflow");
    return new Decimal(sign * BigInt(digits), exponent);
  }

  isZero() {
    return this.coeff === 0n;
  }

  sign() {
    return this.coeff === 0n ? 0 : this.coeff < 0n ? -1 : 1;
  }

  negated() {
    return new Decimal(-this.coeff, this.exp);
  }

  abs() {
    return this.coeff < 0n ? new Decimal(-this.coeff, this.exp) : this;
  }

  /** Sayısal karşılaştırma: -1, 0 veya 1. */
  compare(other) {
    if (!(other instanceof Decimal)) other = Decimal.fromNumber(other);
    if (this.coeff === 0n) return other.coeff === 0n ? 0 : other.coeff < 0n ? 1 : -1;
    if (other.coeff === 0n) return this.coeff < 0n ? -1 : 1;
    const signA = this.coeff < 0n ? -1 : 1;
    const signB = other.coeff < 0n ? -1 : 1;
    if (signA !== signB) return signA < signB ? -1 : 1;
    const adjA = digitCount(this.coeff) + this.exp;
    const adjB = digitCount(other.coeff) + other.exp;
    if (adjA !== adjB) return (adjA < adjB ? -1 : 1) * signA;
    const digitsA = absBig(this.coeff).toString();
    const digitsB = absBig(other.coeff).toString();
    const length = Math.max(digitsA.length, digitsB.length);
    const paddedA = digitsA.padEnd(length, "0");
    const paddedB = digitsB.padEnd(length, "0");
    if (paddedA === paddedB) return 0;
    return (paddedA < paddedB ? -1 : 1) * signA;
  }

  equals(other) {
    return this.compare(other) === 0;
  }

  /** Yaklaşık binary64 değeri (gösterim ve arayüz için). */
  toNumber() {
    const text = formatDecimal(this);
    const value = Number(text);
    if (!Number.isFinite(value)) fail("overflow");
    return value;
  }

  /** Kalıcılık için yoğun metin: `"<coeff>e<exp>"`. */
  toStorage() {
    return `${this.coeff}e${this.exp}`;
  }

  static fromStorage(text) {
    const match = /^(-?\d+)e(-?\d+)$/.exec(String(text));
    if (!match) fail("invalid_expression");
    const coeffText = match[1];
    if (coeffText.replace("-", "").length > MAX_STORED_DECIMAL_DIGITS) fail("display_limit", { limit: MAX_STORED_DECIMAL_DIGITS });
    const exp = Number(match[2]);
    if (!Number.isSafeInteger(exp) || Math.abs(exp) > EMAX) fail("invalid_expression");
    return new Decimal(BigInt(coeffText), exp);
  }

  toCalcText() {
    return formatDecimal(this);
  }

  toString() {
    return formatDecimal(this);
  }
}

const MAX_EXPRESSION_DIGITS = 100000;
const MAX_STORED_DECIMAL_DIGITS = 400000;

export function validatePrecision(precision) {
  if (precision === null || precision === undefined) return null;
  if (
    typeof precision !== "number" ||
    !Number.isInteger(precision) ||
    precision < MIN_DECIMAL_PRECISION ||
    precision > MAX_DECIMAL_PRECISION
  ) {
    fail("precision_range", { minimum: MIN_DECIMAL_PRECISION, maximum: MAX_DECIMAL_PRECISION });
  }
  return precision;
}

// ---------------------------------------------------------------------------
// Yuvarlama ve biçimlendirme
// ---------------------------------------------------------------------------

/**
 * `digits` basamaklı büyüklüğü `prec` anlamlı basamağa yuvarlar.
 * `sticky`: +1 → basamakların ötesinde sıfırdan farklı basamaklar var
 * (büyüklük biraz daha fazla), -1 → biraz daha az, 0 → tam.
 */
function roundMagnitude(digits, exp, sign, prec, rounding, sticky) {
  if (digits.length <= prec) return new Decimal(sign * BigInt(digits), exp);
  const keep = digits.slice(0, prec);
  const rest = digits.slice(prec);
  const first = rest.charCodeAt(0) - 48;
  const restNonZero = /[1-9]/.test(rest.slice(1));
  let roundUp;
  if (rounding === "half-up") {
    roundUp = first >= 5;
  } else if (first > 5) {
    roundUp = true;
  } else if (first < 5) {
    roundUp = false;
  } else if (restNonZero || sticky > 0) {
    roundUp = true;
  } else if (sticky < 0) {
    roundUp = false;
  } else {
    roundUp = (keep.charCodeAt(keep.length - 1) - 48) % 2 === 1;
  }
  let kept = BigInt(keep);
  if (roundUp) kept += 1n;
  return new Decimal(sign * kept, exp + rest.length);
}

export function roundToPrecision(dec, prec, rounding = "half-even") {
  if (dec.coeff === 0n) return dec;
  return roundMagnitude(absBig(dec.coeff).toString(), dec.exp, dec.coeff < 0n ? -1n : 1n, prec, rounding, 0);
}

function roundWithSticky(dec, prec, rounding, sticky) {
  if (dec.coeff === 0n) return dec;
  return roundMagnitude(absBig(dec.coeff).toString(), dec.exp, dec.coeff < 0n ? -1n : 1n, prec, rounding, sticky);
}

/** `10^quantumExp` katına yuvarlar (para birimi için ROUND_HALF_UP). */
export function quantizeDecimal(dec, quantumExp, rounding = "half-up") {
  if (dec.coeff === 0n) return new Decimal(0n, 0);
  const shift = dec.exp - quantumExp;
  if (shift >= 0) return dec;
  const scale = pow10(-shift);
  const quotient = dec.coeff / scale;
  const remainder = dec.coeff % scale;
  if (remainder === 0n) return new Decimal(quotient, quantumExp);
  const twice = absBig(remainder) * 2n;
  let roundUp;
  if (rounding === "half-up") {
    roundUp = twice >= scale;
  } else if (twice > scale) {
    roundUp = true;
  } else if (twice < scale) {
    roundUp = false;
  } else {
    roundUp = absBig(quotient) % 2n === 1n;
  }
  const magnitude = absBig(quotient) + (roundUp ? 1n : 0n);
  return new Decimal((dec.coeff < 0n ? -1n : 1n) * magnitude, quantumExp);
}

/** Python `_format_decimal`: float repr eşikleriyle ondalık metin. */
export function formatDecimal(dec) {
  if (!(dec instanceof Decimal)) fail("invalid_expression");
  if (dec.coeff === 0n) return "0";
  const digits = absBig(dec.coeff).toString();
  const adjusted = digits.length + dec.exp - 1;
  const sign = dec.coeff < 0n ? "-" : "";
  if (adjusted >= 16 || adjusted <= -5) {
    const mantissa = digits.length > 1 ? `${digits[0]}.${digits.slice(1)}` : digits;
    const expSign = adjusted < 0 ? "-" : "+";
    return `${sign}${mantissa}e${expSign}${String(Math.abs(adjusted)).padStart(2, "0")}`;
  }
  const point = digits.length + dec.exp;
  let body;
  if (point <= 0) body = "0." + "0".repeat(-point) + digits;
  else if (point >= digits.length) body = digits + "0".repeat(point - digits.length);
  else body = `${digits.slice(0, point)}.${digits.slice(point)}`;
  return sign + body;
}

// ---------------------------------------------------------------------------
// Temel aritmetik
// ---------------------------------------------------------------------------

function checkExponent(dec) {
  if (dec.coeff === 0n) return;
  const adjusted = digitCount(dec.coeff) + dec.exp - 1;
  if (adjusted > EMAX) fail("overflow");
  if (adjusted < EMIN) fail("underflow");
}

export function decAdd(a, b, ctx) {
  const rounding = ctx.rounding ?? "half-even";
  if (a.coeff === 0n) return roundToPrecision(b, ctx.prec, rounding);
  if (b.coeff === 0n) return roundToPrecision(a, ctx.prec, rounding);
  const adjA = digitCount(a.coeff) + a.exp;
  const adjB = digitCount(b.coeff) + b.exp;
  if (Math.abs(adjA - adjB) > ctx.prec + 10) {
    // Küçük terim, büyük terimin yuvarlama eşiğinin çok altında: büyük
    // terimi yapışkan basamak bilgisiyle yuvarla.
    const big = adjA >= adjB ? a : b;
    const small = adjA >= adjB ? b : a;
    const sticky = (big.coeff < 0n) === (small.coeff < 0n) ? 1 : -1;
    return roundWithSticky(big, ctx.prec, rounding, sticky);
  }
  const exp = Math.min(a.exp, b.exp);
  const coeff = a.coeff * pow10(a.exp - exp) + b.coeff * pow10(b.exp - exp);
  const result = roundToPrecision(new Decimal(coeff, exp), ctx.prec, rounding);
  checkExponent(result);
  return result;
}

export function decSub(a, b, ctx) {
  return decAdd(a, b.negated(), ctx);
}

export function decMul(a, b, ctx) {
  if (a.coeff === 0n || b.coeff === 0n) return new Decimal(0n, 0);
  const result = roundToPrecision(new Decimal(a.coeff * b.coeff, a.exp + b.exp), ctx.prec, ctx.rounding ?? "half-even");
  checkExponent(result);
  return result;
}

export function decDiv(a, b, ctx) {
  if (b.coeff === 0n) fail("division_zero");
  if (a.coeff === 0n) return new Decimal(0n, 0);
  const prec = ctx.prec;
  const rounding = ctx.rounding ?? "half-even";
  const sign = (a.coeff < 0n) !== (b.coeff < 0n) ? -1n : 1n;
  const numerator = absBig(a.coeff);
  const denominator = absBig(b.coeff);
  const digitsA = numerator.toString().length;
  const digitsB = denominator.toString().length;
  const targetDigits = prec + 3;
  const shift = targetDigits + digitsB - digitsA;
  let scaledNumerator;
  let scaledDenominator;
  if (shift >= 0) {
    scaledNumerator = numerator * pow10(shift);
    scaledDenominator = denominator;
  } else {
    scaledNumerator = numerator;
    scaledDenominator = denominator * pow10(-shift);
  }
  const quotient = scaledNumerator / scaledDenominator;
  const remainder = scaledNumerator % scaledDenominator;
  const exp = -shift + a.exp - b.exp;
  const result = roundWithSticky(new Decimal(sign * quotient, exp), prec, rounding, remainder !== 0n ? 1 : 0);
  checkExponent(result);
  return result;
}

function decimalToBigIntExact(dec) {
  return integerFromDecimal(dec);
}

/** Tam sayı üs: `|n|` küçükse tam BigInt kuvveti, değilse exp(n·ln a). */
function integerPower(a, n, ctx) {
  const magnitude = absBig(n);
  const digitEstimate = Number(magnitude) * Math.max(1, digitCount(a.coeff) + Math.max(0, a.exp));
  if (magnitude > 1000000n || !Number.isFinite(digitEstimate) || digitEstimate > MAX_INTEGER_DIGITS) {
    // Çok büyük üs: logaritmik yol (bağlam hassasiyetinde doğru sonuç).
    const gctx = { prec: ctx.prec + GUARD_DIGITS, rounding: "half-even" };
    const lnA = decLn(a, gctx);
    const scaled = decMul(new Decimal(n, 0), lnA, gctx);
    const value = decExp(scaled, gctx);
    return roundToPrecision(value, ctx.prec, ctx.rounding ?? "half-even");
  }
  let result = 1n;
  let base = a.coeff;
  let exponent = magnitude;
  let exp = a.exp;
  let resultExp = 0;
  while (exponent > 0n) {
    if (exponent & 1n) {
      result *= base;
      resultExp += exp;
    }
    exponent >>= 1n;
    if (exponent > 0n) {
      base *= base;
      exp *= 2;
    }
  }
  let value = new Decimal(result, resultExp);
  if (n < 0n) {
    if (value.coeff === 0n) fail("zero_power");
    const gctx = { prec: ctx.prec + GUARD_DIGITS, rounding: "half-even" };
    value = decDiv(Decimal.fromBigInt(1n), value, gctx);
  }
  return roundToPrecision(value, ctx.prec, ctx.rounding ?? "half-even");
}

export function decPow(a, b, ctx) {
  if (b.coeff === 0n) return Decimal.fromBigInt(1n); // 0^0 = 1
  if (isIntegerDecimal(b)) {
    const n = decimalToBigIntExact(b);
    if (n === 0n) return Decimal.fromBigInt(1n);
    if (a.coeff === 0n) {
      if (n < 0n) fail("zero_power");
      return new Decimal(0n, 0);
    }
    return integerPower(a, n, ctx);
  }
  if (a.coeff === 0n) {
    if (b.sign() > 0) return new Decimal(0n, 0);
    fail("zero_power");
  }
  if (a.sign() < 0) fail("complex_power");
  const gctx = { prec: ctx.prec + GUARD_DIGITS, rounding: "half-even" };
  const lnA = decLn(a, gctx);
  const scaled = decMul(b, lnA, gctx);
  const value = decExp(scaled, gctx);
  return roundToPrecision(value, ctx.prec, ctx.rounding ?? "half-even");
}

export function decSqrt(a, ctx) {
  if (a.sign() < 0) fail("sqrt_domain");
  if (a.coeff === 0n) return new Decimal(0n, 0);
  const digits = ctx.prec + GUARD_DIGITS;
  let scaled;
  let outExp;
  if (a.exp % 2 === 0) {
    scaled = a.coeff * pow10(2 * digits);
    outExp = a.exp / 2 - digits;
  } else {
    scaled = a.coeff * 10n * pow10(2 * digits);
    outExp = (a.exp - 1) / 2 - digits;
  }
  const root = bigSqrt(scaled);
  return roundToPrecision(new Decimal(root, outExp), ctx.prec, ctx.rounding ?? "half-even");
}

/** Tam sayıya en yakın Decimal değerini BigInt'e yuvarlar. */
export function roundDecimalToInteger(dec, rounding = "half-even") {
  if (dec.exp >= 0) return dec.coeff * pow10(dec.exp);
  const scale = pow10(-dec.exp);
  const quotient = dec.coeff / scale;
  const remainder = dec.coeff % scale;
  if (remainder === 0n) return quotient;
  const twice = absBig(remainder) * 2n;
  let roundUp;
  if (rounding === "half-up") roundUp = twice >= scale;
  else if (twice > scale) roundUp = true;
  else if (twice < scale) roundUp = false;
  else roundUp = absBig(quotient) % 2n === 1n;
  const magnitude = absBig(quotient) + (roundUp ? 1n : 0n);
  return (dec.coeff < 0n ? -1n : 1n) * magnitude;
}

function floorDecimal(a) {
  if (a.exp >= 0) return new Decimal(a.coeff, a.exp);
  const scale = pow10(-a.exp);
  const quotient = a.coeff / scale;
  const remainder = a.coeff % scale;
  const floored = remainder !== 0n && a.coeff < 0n ? quotient - 1n : quotient;
  return new Decimal(floored, 0);
}

function ceilDecimal(a) {
  if (a.exp >= 0) return new Decimal(a.coeff, a.exp);
  const scale = pow10(-a.exp);
  const quotient = a.coeff / scale;
  const remainder = a.coeff % scale;
  const ceiled = remainder !== 0n && a.coeff > 0n ? quotient + 1n : quotient;
  return new Decimal(ceiled, 0);
}

function truncDecimal(a) {
  if (a.exp >= 0) return new Decimal(a.coeff, a.exp);
  return new Decimal(a.coeff / pow10(-a.exp), 0);
}

function roundHalfEvenDecimal(a) {
  return new Decimal(roundDecimalToInteger(a, "half-even"), 0);
}

// ---------------------------------------------------------------------------
// Sabitler ve aşkın fonksiyonlar
// ---------------------------------------------------------------------------

const piCache = new Map();
const lnCache = new Map();
const eCache = new Map();

function atanInverseSeries(n, scale) {
  // atan(1/n) * scale, tam sayı sabit nokta aritmetiğiyle.
  const nBig = BigInt(n);
  const nSquared = nBig * nBig;
  let power = scale / nBig;
  let sum = power;
  let divisor = 3n;
  let sign = -1n;
  while (power !== 0n) {
    power /= nSquared;
    if (power === 0n) break;
    const term = power / divisor;
    sum += sign * term;
    sign = -sign;
    divisor += 2n;
  }
  return sum;
}

function piScaled(digits) {
  const key = digits;
  if (piCache.has(key)) return piCache.get(key);
  const guard = 12;
  const scale = pow10(digits + guard);
  const atan5 = atanInverseSeries(5, scale);
  const atan239 = atanInverseSeries(239, scale);
  const value = (16n * atan5 - 4n * atan239) / pow10(guard);
  if (piCache.size > 32) piCache.clear();
  piCache.set(key, value);
  return value;
}

/** `prec` anlamlı basamaklı pi (yuvarlanmış Decimal). */
export function decPiAt(prec) {
  const digits = prec + GUARD_DIGITS + 4;
  return roundToPrecision(new Decimal(piScaled(digits), -digits), prec, "half-even");
}

function eScaled(digits) {
  const key = digits;
  if (eCache.has(key)) return eCache.get(key);
  const scale = pow10(digits + 12);
  let term = scale;
  let sum = scale;
  let k = 1n;
  while (term !== 0n) {
    term /= k;
    sum += term;
    k += 1n;
    if (k > 1000000n) break;
  }
  const value = sum / pow10(12);
  if (eCache.size > 16) eCache.clear();
  eCache.set(key, value);
  return value;
}

export function decEAt(prec) {
  const digits = prec + GUARD_DIGITS + 4;
  return roundToPrecision(new Decimal(eScaled(digits), -digits), prec, "half-even");
}

function atanhSeries(z, ctx) {
  const zSquared = decMul(z, z, ctx);
  let term = z;
  let sum = z;
  const epsilon = new Decimal(1n, -(ctx.prec + 2));
  for (let n = 1; n < 200000; n += 1) {
    term = decMul(term, zSquared, ctx);
    const add = decDiv(term, new Decimal(2n * BigInt(n) + 1n, 0), ctx);
    sum = decAdd(sum, add, ctx);
    if (add.abs().compare(epsilon) <= 0) break;
  }
  return sum;
}

function lnConstants(prec) {
  if (lnCache.has(prec)) return lnCache.get(prec);
  const ctx = { prec, rounding: "half-even" };
  const oneThird = decDiv(Decimal.fromBigInt(1n), Decimal.fromBigInt(3n), ctx);
  const ln2 = decMul(atanhSeries(oneThird, ctx), Decimal.fromBigInt(2n), ctx);
  const oneNinth = decDiv(Decimal.fromBigInt(1n), Decimal.fromBigInt(9n), ctx);
  const ln5Over4 = decMul(atanhSeries(oneNinth, ctx), Decimal.fromBigInt(2n), ctx);
  const ln10 = decAdd(ln5Over4, decMul(Decimal.fromBigInt(3n), ln2, ctx), ctx);
  const entry = { ln2, ln10 };
  if (lnCache.size > 16) lnCache.clear();
  lnCache.set(prec, entry);
  return entry;
}

export function decLn(a, ctx) {
  if (a.sign() <= 0) fail("ln_domain");
  if (a.coeff === 1n && a.exp === 0) return new Decimal(0n, 0);
  const guard = ctx.prec + GUARD_DIGITS;
  const gctx = { prec: guard, rounding: "half-even" };
  const digits = absBig(a.coeff).toString();
  const adjusted = a.exp + digits.length - 1;
  let m = new Decimal(a.coeff, a.exp - adjusted); // [1, 10)
  let halvings = 0;
  const limit = new Decimal(15n, -1);
  while (m.compare(limit) > 0 && halvings < 8) {
    m = decDiv(m, Decimal.fromBigInt(2n), gctx);
    halvings += 1;
  }
  const z = decDiv(
    decSub(m, Decimal.fromBigInt(1n), gctx),
    decAdd(m, Decimal.fromBigInt(1n), gctx),
    gctx,
  );
  let result = decMul(atanhSeries(z, gctx), Decimal.fromBigInt(2n), gctx);
  const constants = lnConstants(guard);
  if (halvings) {
    result = decAdd(result, decMul(Decimal.fromBigInt(BigInt(halvings)), constants.ln2, gctx), gctx);
  }
  result = decAdd(result, decMul(Decimal.fromBigInt(BigInt(adjusted)), constants.ln10, gctx), gctx);
  return roundToPrecision(result, ctx.prec, ctx.rounding ?? "half-even");
}

export function decLog10(a, ctx) {
  if (a.sign() <= 0) fail("log_domain");
  const gctx = { prec: ctx.prec + GUARD_DIGITS, rounding: "half-even" };
  const numerator = decLn(a, gctx);
  const denominator = lnConstants(gctx.prec).ln10;
  return roundToPrecision(decDiv(numerator, denominator, gctx), ctx.prec, ctx.rounding ?? "half-even");
}

export function decLogBase(a, base, ctx) {
  if (a.sign() <= 0 || base.sign() <= 0) fail("domain");
  if (base.coeff === 1n && base.exp === 0) fail("domain");
  const gctx = { prec: ctx.prec + GUARD_DIGITS, rounding: "half-even" };
  const numerator = decLn(a, gctx);
  const denominator = decLn(base, gctx);
  return roundToPrecision(decDiv(numerator, denominator, gctx), ctx.prec, ctx.rounding ?? "half-even");
}

export function decExp(a, ctx) {
  if (a.coeff === 0n) return Decimal.fromBigInt(1n);
  const approx = Number(formatDecimal(a));
  if (!Number.isFinite(approx) || Math.abs(approx) > 1e7) {
    if (a.sign() > 0) fail("overflow");
    fail("underflow");
  }
  const gctx = { prec: ctx.prec + GUARD_DIGITS, rounding: "half-even" };
  const negative = a.sign() < 0;
  let x = negative ? a.abs() : a;
  const half = new Decimal(1n, -1);
  let squarings = 0;
  while (x.compare(half) > 0 && squarings < 40) {
    x = decDiv(x, Decimal.fromBigInt(2n), gctx);
    squarings += 1;
  }
  let term = Decimal.fromBigInt(1n);
  let sum = Decimal.fromBigInt(1n);
  const epsilon = new Decimal(1n, -(gctx.prec + 2));
  for (let k = 1; k < 100000; k += 1) {
    term = decDiv(decMul(term, x, gctx), Decimal.fromBigInt(BigInt(k)), gctx);
    sum = decAdd(sum, term, gctx);
    if (term.abs().compare(epsilon) <= 0) break;
  }
  for (let i = 0; i < squarings; i += 1) sum = decMul(sum, sum, gctx);
  if (negative) sum = decDiv(Decimal.fromBigInt(1n), sum, gctx);
  return roundToPrecision(sum, ctx.prec, ctx.rounding ?? "half-even");
}

// ---------------------------------------------------------------------------
// Trigonometri
// ---------------------------------------------------------------------------

function exactPiMultiple(x, ctx) {
  const gctx = { prec: ctx.prec + GUARD_DIGITS, rounding: "half-even" };
  const half = decDiv(decPiAt(gctx.prec), Decimal.fromBigInt(2n), gctx);
  if (half.coeff === 0n) return null;
  const ratio = decDiv(x, half, gctx);
  const k = roundDecimalToInteger(ratio, "half-even");
  if (absBig(k) > 1000000n) return null;
  const candidate = roundToPrecision(decMul(new Decimal(k, 0), half, gctx), ctx.prec, ctx.rounding ?? "half-even");
  return candidate.equals(x) ? k : null;
}

function sinCosGeneral(x, ctx) {
  const digits = absBig(x.coeff).toString();
  const adjusted = x.exp + digits.length - 1;
  const magnitudeDigits = Math.max(0, adjusted + 1);
  if (magnitudeDigits > 100000) fail("trig_precision");
  const workPrec = ctx.prec + GUARD_DIGITS + magnitudeDigits + 12;
  const wctx = { prec: workPrec, rounding: "half-even" };
  const pi = decPiAt(workPrec);
  const halfPi = decDiv(pi, Decimal.fromBigInt(2n), wctx);
  const ratio = decDiv(x, halfPi, wctx);
  const q = roundDecimalToInteger(ratio, "half-even");
  const r = decSub(x, decMul(new Decimal(q, 0), halfPi, wctx), wctx);
  const quadrant = Number(((q % 4n) + 4n) % 4n);
  const rSquared = decMul(r, r, wctx);
  let sinTerm = r;
  let sinSum = r;
  let cosTerm = Decimal.fromBigInt(1n);
  let cosSum = Decimal.fromBigInt(1n);
  const epsilon = new Decimal(1n, -(workPrec + 2));
  for (let n = 1; n < 200000; n += 1) {
    const bigN = BigInt(n);
    sinTerm = decDiv(decMul(sinTerm, rSquared, wctx), new Decimal(2n * bigN * (2n * bigN + 1n), 0), wctx).negated();
    sinSum = decAdd(sinSum, sinTerm, wctx);
    cosTerm = decDiv(decMul(cosTerm, rSquared, wctx), new Decimal((2n * bigN - 1n) * (2n * bigN), 0), wctx).negated();
    cosSum = decAdd(cosSum, cosTerm, wctx);
    if (sinTerm.abs().compare(epsilon) <= 0 && cosTerm.abs().compare(epsilon) <= 0) break;
  }
  let sinValue = sinSum;
  let cosValue = cosSum;
  if (quadrant === 1) {
    const t = sinValue;
    sinValue = cosValue;
    cosValue = t.negated();
  } else if (quadrant === 2) {
    sinValue = sinValue.negated();
    cosValue = cosValue.negated();
  } else if (quadrant === 3) {
    const t = sinValue;
    sinValue = cosValue.negated();
    cosValue = t;
  }
  return {
    sin: roundToPrecision(sinValue, ctx.prec, ctx.rounding ?? "half-even"),
    cos: roundToPrecision(cosValue, ctx.prec, ctx.rounding ?? "half-even"),
  };
}

const QUADRANT_SIN = [0n, 1n, 0n, -1n];
const QUADRANT_COS = [1n, 0n, -1n, 0n];

function quadrantOf(k) {
  return Number(((k % 4n) + 4n) % 4n);
}

export function decSin(x, ctx) {
  const multiple = exactPiMultiple(x, ctx);
  if (multiple !== null) return Decimal.fromBigInt(QUADRANT_SIN[quadrantOf(multiple)]);
  return sinCosGeneral(x, ctx).sin;
}

export function decCos(x, ctx) {
  const multiple = exactPiMultiple(x, ctx);
  if (multiple !== null) return Decimal.fromBigInt(QUADRANT_COS[quadrantOf(multiple)]);
  return sinCosGeneral(x, ctx).cos;
}

export function decTan(x, ctx) {
  const multiple = exactPiMultiple(x, ctx);
  if (multiple !== null) {
    if (quadrantOf(multiple) % 2 === 1) fail("tan_pole");
    return new Decimal(0n, 0);
  }
  const gctx = { prec: ctx.prec + GUARD_DIGITS, rounding: "half-even" };
  const pair = sinCosGeneral(x, gctx);
  if (pair.cos.coeff === 0n) fail("tan_pole");
  return roundToPrecision(decDiv(pair.sin, pair.cos, gctx), ctx.prec, ctx.rounding ?? "half-even");
}

function atanPositive(x, ctx) {
  let value = x;
  let reciprocal = false;
  if (value.compare(Decimal.fromBigInt(1n)) > 0) {
    value = decDiv(Decimal.fromBigInt(1n), value, ctx);
    reciprocal = true;
  }
  const threshold = new Decimal(1n, -1);
  let halvings = 0;
  while (value.compare(threshold) > 0 && halvings < 60) {
    const root = decSqrt(decAdd(Decimal.fromBigInt(1n), decMul(value, value, ctx), ctx), ctx);
    value = decDiv(value, decAdd(Decimal.fromBigInt(1n), root, ctx), ctx);
    halvings += 1;
  }
  const valueSquared = decMul(value, value, ctx);
  let term = value;
  let sum = value;
  const epsilon = new Decimal(1n, -(ctx.prec + 2));
  for (let n = 1; n < 200000; n += 1) {
    term = decMul(term, valueSquared, ctx).negated();
    const add = decDiv(term, new Decimal(2n * BigInt(n) + 1n, 0), ctx);
    sum = decAdd(sum, add, ctx);
    if (add.abs().compare(epsilon) <= 0) break;
  }
  for (let i = 0; i < halvings; i += 1) sum = decMul(sum, Decimal.fromBigInt(2n), ctx);
  if (reciprocal) {
    const halfPi = decDiv(decPiAt(ctx.prec), Decimal.fromBigInt(2n), ctx);
    sum = decSub(halfPi, sum, ctx);
  }
  return sum;
}

export function decAtan(x, ctx) {
  const gctx = { prec: ctx.prec + GUARD_DIGITS, rounding: "half-even" };
  const value = x.sign() < 0 ? atanPositive(x.abs(), gctx).negated() : atanPositive(x, gctx);
  return roundToPrecision(value, ctx.prec, ctx.rounding ?? "half-even");
}

export function decAsin(x, ctx) {
  if (x.compare(Decimal.fromBigInt(1n)) > 0 || x.compare(Decimal.fromBigInt(-1n)) < 0) fail("domain");
  const gctx = { prec: ctx.prec + GUARD_DIGITS, rounding: "half-even" };
  const one = Decimal.fromBigInt(1n);
  if (x.equals(one)) return roundToPrecision(decDiv(decPiAt(gctx.prec), Decimal.fromBigInt(2n), gctx), ctx.prec, ctx.rounding ?? "half-even");
  if (x.equals(one.negated())) {
    return roundToPrecision(decDiv(decPiAt(gctx.prec), Decimal.fromBigInt(2n), gctx).negated(), ctx.prec, ctx.rounding ?? "half-even");
  }
  const root = decSqrt(decSub(one, decMul(x, x, gctx), gctx), gctx);
  const ratio = decDiv(x, root, gctx);
  const value = x.sign() < 0 ? atanPositive(ratio.abs(), gctx).negated() : atanPositive(ratio, gctx);
  return roundToPrecision(value, ctx.prec, ctx.rounding ?? "half-even");
}

export function decAcos(x, ctx) {
  if (x.compare(Decimal.fromBigInt(1n)) > 0 || x.compare(Decimal.fromBigInt(-1n)) < 0) fail("domain");
  const gctx = { prec: ctx.prec + GUARD_DIGITS, rounding: "half-even" };
  const halfPi = decDiv(decPiAt(gctx.prec), Decimal.fromBigInt(2n), gctx);
  const asinValue = decAsin(x, gctx);
  return roundToPrecision(decSub(halfPi, asinValue, gctx), ctx.prec, ctx.rounding ?? "half-even");
}

export function decAtan2(y, x, ctx) {
  const gctx = { prec: ctx.prec + GUARD_DIGITS, rounding: "half-even" };
  const pi = decPiAt(gctx.prec);
  let value;
  if (x.sign() > 0) {
    value = decAtan(decDiv(y, x, gctx), gctx);
  } else if (x.sign() < 0) {
    const base = decAtan(decDiv(y, x, gctx), gctx);
    value = y.sign() >= 0 ? decAdd(base, pi, gctx) : decSub(base, pi, gctx);
  } else if (y.sign() > 0) {
    value = decDiv(pi, Decimal.fromBigInt(2n), gctx);
  } else if (y.sign() < 0) {
    value = decDiv(pi, Decimal.fromBigInt(2n), gctx).negated();
  } else {
    value = new Decimal(0n, 0);
  }
  return roundToPrecision(value, ctx.prec, ctx.rounding ?? "half-even");
}

// ---------------------------------------------------------------------------
// Ondalık kip fonksiyonları ve RPN değerlendirici
// ---------------------------------------------------------------------------

function decimalOperand(value) {
  if (value instanceof Decimal) return value;
  if (typeof value === "number" || typeof value === "bigint") return Decimal.fromNumber(value);
  fail("invalid_expression");
}

function toIntegerOperand(value, parameter = null) {
  const dec = decimalOperand(value);
  return integerFromDecimal(dec, { code: "integer_expected", parameter });
}

function factorialDecimal(n) {
  if (n < 0n) fail("domain");
  if (n > BigInt(MAX_FACTORIAL)) fail("overflow");
  let result = 1n;
  for (let k = 2n; k <= n; k += 1n) result *= k;
  return result;
}

function combinationBigInt(n, r, ordered) {
  if (n < 0n || r < 0n) fail("domain");
  if (n > BigInt(MAX_FACTORIAL)) fail("overflow");
  if (ordered) {
    if (r > n) return 0n;
    let result = 1n;
    for (let i = 0n; i < r; i += 1n) result *= n - i;
    return result;
  }
  if (r > n) return 0n;
  const k = r < n - r ? r : n - r;
  let result = 1n;
  for (let i = 1n; i <= k; i += 1n) result = (result * (n - k + i)) / i;
  return result;
}

function integerAggregateDecimal(values, lcm) {
  const integers = values.map((value) => toIntegerOperand(value));
  let result = lcm ? 1n : 0n;
  if (lcm && integers.includes(0n)) return new Decimal(0n, 0);
  for (const value of integers) {
    if (lcm) {
      const magnitude = absBig(value);
      result = (result / bigGcd(result, value)) * magnitude;
    } else {
      result = bigGcd(result, value);
    }
  }
  return Decimal.fromBigInt(result);
}

function bitwiseDecimal(op, args) {
  const values = args.map((value) => toIntegerOperand(value));
  let result;
  if (op === "not") result = ~values[0];
  else if (op === "and") result = values.reduce((a, b) => a & b);
  else if (op === "or") result = values.reduce((a, b) => a | b);
  else if (op === "xor") result = values.reduce((a, b) => a ^ b);
  else if (op === "shl" || op === "shr") {
    const shift = values[1];
    if (shift < 0n) fail("domain");
    if (shift > 1023n) fail("overflow");
    result = op === "shl" ? values[0] << shift : values[0] >> shift;
  } else fail("invalid_expression");
  const limit = BigInt(Number.MAX_VALUE);
  if (result > limit || result < -limit) fail("overflow");
  return Number(result);
}

function signedBaseDisplay(value, radix, prefix) {
  const negative = value < 0n;
  const magnitude = negative ? -value : value;
  return `${negative ? "-" : ""}${prefix}${magnitude.toString(radix)}`;
}

function decimalMean(values, ctx) {
  const gctx = { prec: ctx.prec + GUARD_DIGITS, rounding: "half-even" };
  let total = new Decimal(0n, 0);
  for (const value of values) total = decAdd(total, value, gctx);
  return roundToPrecision(decDiv(total, Decimal.fromBigInt(BigInt(values.length)), gctx), ctx.prec, ctx.rounding ?? "half-even");
}

function decimalMedian(values, ctx) {
  const sorted = [...values].sort((a, b) => a.compare(b));
  const middle = Math.floor(sorted.length / 2);
  if (sorted.length % 2) return roundToPrecision(sorted[middle], ctx.prec, ctx.rounding ?? "half-even");
  const gctx = { prec: ctx.prec + GUARD_DIGITS, rounding: "half-even" };
  const sum = decAdd(sorted[middle - 1], sorted[middle], gctx);
  return roundToPrecision(decDiv(sum, Decimal.fromBigInt(2n), gctx), ctx.prec, ctx.rounding ?? "half-even");
}

function decimalVariance(values, ctx) {
  const gctx = { prec: ctx.prec + GUARD_DIGITS, rounding: "half-even" };
  const mean = decimalMean(values, gctx);
  let total = new Decimal(0n, 0);
  for (const value of values) {
    const diff = decSub(value, mean, gctx);
    total = decAdd(total, decMul(diff, diff, gctx), gctx);
  }
  return roundToPrecision(decDiv(total, Decimal.fromBigInt(BigInt(values.length - 1)), gctx), ctx.prec, ctx.rounding ?? "half-even");
}

function decimalHypot(values, ctx) {
  const gctx = { prec: ctx.prec + GUARD_DIGITS, rounding: "half-even" };
  let total = new Decimal(0n, 0);
  for (const value of values) total = decAdd(total, decMul(value, value, gctx), gctx);
  return roundToPrecision(decSqrt(total, gctx), ctx.prec, ctx.rounding ?? "half-even");
}

function trigArgument(value, angleUnit, ctx) {
  if (angleUnit !== "degrees") return { value, exact: false };
  const gctx = { prec: ctx.prec + GUARD_DIGITS, rounding: "half-even" };
  const degrees = value;
  const quotient = roundDecimalToInteger(decDiv(degrees, Decimal.fromBigInt(90n), gctx), "half-even");
  if (decMul(new Decimal(quotient, 0), Decimal.fromBigInt(90n), gctx).equals(degrees)) {
    // Tam 90° katı: radyan dönüşümü yuvarlama hatası taşımadan.
    return { quadrant: Number(((quotient % 4n) + 4n) % 4n), exact: true };
  }
  const radians = decMul(degrees, decDiv(decPiAt(gctx.prec), Decimal.fromBigInt(180n), gctx), gctx);
  return { value: roundToPrecision(radians, ctx.prec + GUARD_DIGITS, "half-even"), exact: false };
}

const DECIMAL_FUNCTIONS = {
  sqrt: { arity: [1, 1], fn: (args, ctx) => decSqrt(args[0], ctx) },
  cbrt: { arity: [1, 1], fn: (args, ctx) => {
    const a = args[0];
    if (a.coeff === 0n) return new Decimal(0n, 0);
    const gctx = { prec: ctx.prec + GUARD_DIGITS, rounding: "half-even" };
    const positive = a.abs();
    const value = decExp(decDiv(decLn(positive, gctx), Decimal.fromBigInt(3n), gctx), gctx);
    const signed = a.sign() < 0 ? value.negated() : value;
    return roundToPrecision(signed, ctx.prec, ctx.rounding ?? "half-even");
  } },
  sin: { arity: [1, 1], fn: (args, ctx, options) => {
    const arg = trigArgument(args[0], options.angleUnit, ctx);
    if (arg.exact) return Decimal.fromBigInt(QUADRANT_SIN[arg.quadrant]);
    return decSin(arg.value ?? args[0], ctx);
  } },
  cos: { arity: [1, 1], fn: (args, ctx, options) => {
    const arg = trigArgument(args[0], options.angleUnit, ctx);
    if (arg.exact) return Decimal.fromBigInt(QUADRANT_COS[arg.quadrant]);
    return decCos(arg.value ?? args[0], ctx);
  } },
  tan: { arity: [1, 1], fn: (args, ctx, options) => {
    const arg = trigArgument(args[0], options.angleUnit, ctx);
    if (arg.exact) {
      if (arg.quadrant % 2 === 1) fail("tan_pole");
      return new Decimal(0n, 0);
    }
    return decTan(arg.value ?? args[0], ctx);
  } },
  asin: { arity: [1, 1], fn: (args, ctx, options) => {
    const value = decAsin(args[0], ctx);
    return options.angleUnit === "degrees" ? degreesFromRadians(value, ctx) : value;
  } },
  acos: { arity: [1, 1], fn: (args, ctx, options) => {
    const value = decAcos(args[0], ctx);
    return options.angleUnit === "degrees" ? degreesFromRadians(value, ctx) : value;
  } },
  atan: { arity: [1, 1], fn: (args, ctx, options) => {
    const value = decAtan(args[0], ctx);
    return options.angleUnit === "degrees" ? degreesFromRadians(value, ctx) : value;
  } },
  atan2: { arity: [2, 2], fn: (args, ctx, options) => {
    const value = decAtan2(args[0], args[1], ctx);
    return options.angleUnit === "degrees" ? degreesFromRadians(value, ctx) : value;
  } },
  log: { arity: [1, 2], fn: (args, ctx) => (args.length === 2 ? decLogBase(args[0], args[1], ctx) : decLog10(args[0], ctx)) },
  log2: { arity: [1, 1], fn: (args, ctx) => {
    const gctx = { prec: ctx.prec + GUARD_DIGITS, rounding: "half-even" };
    const value = decDiv(decLn(args[0], gctx), lnConstants(gctx.prec).ln2, gctx);
    return roundToPrecision(value, ctx.prec, ctx.rounding ?? "half-even");
  } },
  ln: { arity: [1, 1], fn: (args, ctx) => decLn(args[0], ctx) },
  exp: { arity: [1, 1], fn: (args, ctx) => decExp(args[0], ctx) },
  abs: { arity: [1, 1], fn: (args) => args[0].abs() },
  factorial: { arity: [1, 1], fn: (args, ctx) => {
    const n = toIntegerOperand(args[0]);
    return roundToPrecision(Decimal.fromBigInt(factorialDecimal(n)), ctx.prec, ctx.rounding ?? "half-even");
  } },
  floor: { arity: [1, 1], fn: (args) => floorDecimal(args[0]) },
  ceil: { arity: [1, 1], fn: (args) => ceilDecimal(args[0]) },
  round: { arity: [1, 1], fn: (args) => roundHalfEvenDecimal(args[0]) },
  trunc: { arity: [1, 1], fn: (args) => truncDecimal(args[0]) },
  chop: { arity: [1, 2], fn: (args, ctx) => {
    const limit = args.length === 2 ? args[1] : new Decimal(1n, -10);
    return args[0].abs().compare(limit) < 0 ? new Decimal(0n, 0) : args[0];
  } },
  min: { arity: [2, null], fn: (args) => args.reduce((best, value) => (value.compare(best) < 0 ? value : best)) },
  max: { arity: [2, null], fn: (args) => args.reduce((best, value) => (value.compare(best) > 0 ? value : best)) },
  hypot: { arity: [2, null], fn: (args, ctx) => decimalHypot(args, ctx) },
  mean: { arity: [2, null], fn: (args, ctx) => decimalMean(args, ctx) },
  median: { arity: [2, null], fn: (args, ctx) => decimalMedian(args, ctx) },
  variance: { arity: [2, null], fn: (args, ctx) => decimalVariance(args, ctx) },
  stdev: { arity: [2, null], fn: (args, ctx) => {
    const gctx = { prec: ctx.prec + GUARD_DIGITS, rounding: "half-even" };
    const variance = decimalVariance(args, gctx);
    return roundToPrecision(decSqrt(variance, gctx), ctx.prec, ctx.rounding ?? "half-even");
  } },
  ncr: { arity: [2, 2], fn: (args) => Decimal.fromBigInt(combinationBigInt(toIntegerOperand(args[0]), toIntegerOperand(args[1]), false)) },
  choose: { arity: [2, 2], fn: (args) => Decimal.fromBigInt(combinationBigInt(toIntegerOperand(args[0]), toIntegerOperand(args[1]), false)) },
  npr: { arity: [2, 2], fn: (args) => Decimal.fromBigInt(combinationBigInt(toIntegerOperand(args[0]), toIntegerOperand(args[1]), true)) },
  gcd: { arity: [2, null], fn: (args) => integerAggregateDecimal(args, false) },
  lcm: { arity: [2, null], fn: (args) => integerAggregateDecimal(args, true) },
  sum: { arity: [1, null], fn: (args, ctx) => args.reduce((acc, value) => decAdd(acc, value, ctx), new Decimal(0n, 0)) },
  product: { arity: [1, null], fn: (args, ctx) => args.reduce((acc, value) => decMul(acc, value, ctx), Decimal.fromBigInt(1n)) },
  popcount: { arity: [1, 1], fn: (args) => {
    let n = absBig(toIntegerOperand(args[0]));
    let count = 0;
    while (n) { count += Number(n & 1n); n >>= 1n; }
    return count;
  } },
  trailing_zeros: { arity: [1, 1], fn: (args) => {
    let n = absBig(toIntegerOperand(args[0]));
    if (n === 0n) return 0;
    let count = 0;
    while ((n & 1n) === 0n) { count += 1; n >>= 1n; }
    return count;
  } },
  ctz: { arity: [1, 1], fn: (args) => {
    let n = absBig(toIntegerOperand(args[0]));
    if (n === 0n) return 0;
    let count = 0;
    while ((n & 1n) === 0n) { count += 1; n >>= 1n; }
    return count;
  } },
  xor: { arity: [2, 2], fn: (args) => bitwiseDecimal("xor", args) },
  bin2int: { arity: [1, 1], fn: (args) => {
    const n = toIntegerOperand(args[0]);
    if (n < 0n) fail("domain");
    if (/[^01]/.test(n.toString())) fail("domain");
    return Decimal.fromBigInt(BigInt(`0b${n}`));
  } },
  to_signed: { arity: [2, 2], fn: (args) => {
    const n = toIntegerOperand(args[0]);
    const width = Number(toIntegerOperand(args[1]));
    if (!Number.isInteger(width) || width < 1 || width > 1024) fail("domain");
    const modulus = 1n << BigInt(width);
    let masked = n & (modulus - 1n);
    if (masked >= modulus / 2n) masked -= modulus;
    return Decimal.fromBigInt(masked);
  } },
  twos_complement: { arity: [2, 2], fn: (args) => {
    const n = toIntegerOperand(args[0]);
    const width = Number(toIntegerOperand(args[1]));
    if (!Number.isInteger(width) || width < 1 || width > 1024) fail("domain");
    const modulus = 1n << BigInt(width);
    return Decimal.fromBigInt((-n) & (modulus - 1n));
  } },
  to_binary: { arity: [1, 1], fn: (args) => signedBaseDisplay(toIntegerOperand(args[0]), 2, "0b") },
  to_hex: { arity: [1, 1], fn: (args) => signedBaseDisplay(toIntegerOperand(args[0]), 16, "0x") },
  to_octal: { arity: [1, 1], fn: (args) => signedBaseDisplay(toIntegerOperand(args[0]), 8, "0o") },
  bytes_to_hex: { arity: [1, 1], fn: (args) => {
    const n = toIntegerOperand(args[0]);
    if (n < 0n) fail("domain");
    return n.toString(16).padStart(Math.max(1, Math.ceil(n.toString(2).length / 8)) * 2, "0");
  } },
};

function degreesFromRadians(value, ctx) {
  const gctx = { prec: ctx.prec + GUARD_DIGITS, rounding: "half-even" };
  const factor = decDiv(Decimal.fromBigInt(180n), decPiAt(gctx.prec), gctx);
  return roundToPrecision(decMul(value, factor, gctx), ctx.prec, ctx.rounding ?? "half-even");
}

class DecimalPercent {
  constructor(value) {
    this.value = value;
  }
}

function unwrapOperand(value) {
  return value instanceof DecimalPercent ? value.value : decimalOperand(value);
}

const DECIMAL_BINARY = {
  "+": (a, b, ctx) => decAdd(a, b, ctx),
  "-": (a, b, ctx) => decSub(a, b, ctx),
  "*": (a, b, ctx) => decMul(a, b, ctx),
  "/": (a, b, ctx) => decDiv(a, b, ctx),
  "**": (a, b, ctx) => decPow(a, b, ctx),
  "//": (a, b) => {
    if (b.coeff === 0n) fail("division_zero");
    const exp = Math.min(a.exp, b.exp);
    const numerator = a.coeff * pow10(a.exp - exp);
    const denominator = b.coeff * pow10(b.exp - exp);
    return new Decimal(floorDivBigInt(numerator, denominator), 0);
  },
  "%": (a, b) => {
    if (b.coeff === 0n) fail("division_zero");
    const exp = Math.min(a.exp, b.exp);
    const numerator = a.coeff * pow10(a.exp - exp);
    const denominator = b.coeff * pow10(b.exp - exp);
    return new Decimal(pythonModuloBigInt(numerator, denominator), exp);
  },
};

export function evalDecimalRpn(rpn, { ctx, angleUnit = "radians", displayRoots = true } = {}) {
  const stack = [];
  const options = { angleUnit, displayRoots };
  const applyFunction = (name, args) => {
    const definition = DECIMAL_FUNCTIONS[name];
    if (!definition) fail("unknown_name", { name });
    const [minimum, maximum] = definition.arity;
    if (args.length < minimum || (maximum !== null && args.length > maximum)) {
      fail("function_arity", { name, minimum, maximum: maximum ?? "∞", actual: args.length });
    }
    const result = definition.fn(args, ctx, options);
    if (typeof result === "string") return result;
    return result instanceof Decimal ? result : decimalOperand(result);
  };

  for (const token of rpn) {
    if (token instanceof Decimal) {
      stack.push(token);
      continue;
    }
    if (typeof token === "number" || typeof token === "bigint") {
      stack.push(Decimal.fromNumber(token));
      continue;
    }
    if (typeof token !== "string") fail("invalid_expression");
    if (token === "u-" || token === "u+") {
      if (!stack.length) fail("invalid_expression");
      const operand = stack.pop();
      const value = unwrapOperand(operand);
      const result = token === "u-" ? value.negated() : value;
      stack.push(operand instanceof DecimalPercent ? new DecimalPercent(result) : result);
      continue;
    }
    if (token === "percent") {
      if (!stack.length) fail("invalid_expression");
      const value = unwrapOperand(stack.pop());
      stack.push(new DecimalPercent(decDiv(value, Decimal.fromBigInt(100n), ctx)));
      continue;
    }
    if (token === "degree") {
      if (!stack.length) fail("invalid_expression");
      const operand = stack.pop();
      const value = unwrapOperand(operand);
      const gctx = { prec: ctx.prec + GUARD_DIGITS, rounding: "half-even" };
      const converted = roundToPrecision(decMul(value, decDiv(decPiAt(gctx.prec), Decimal.fromBigInt(180n), gctx), gctx), ctx.prec, ctx.rounding ?? "half-even");
      stack.push(operand instanceof DecimalPercent ? new DecimalPercent(converted) : converted);
      continue;
    }
    if (token === "bnot") {
      if (!stack.length) fail("invalid_expression");
      stack.push(bitwiseDecimal("not", [unwrapOperand(stack.pop())]));
      continue;
    }
    if (token === "sqrt") {
      if (!stack.length) fail("invalid_expression");
      stack.push(decSqrt(unwrapOperand(stack.pop()), ctx));
      continue;
    }
    if (token === "factorial") {
      if (!stack.length) fail("invalid_expression");
      const n = toIntegerOperand(unwrapOperand(stack.pop()));
      stack.push(roundToPrecision(Decimal.fromBigInt(factorialDecimal(n)), ctx.prec, ctx.rounding ?? "half-even"));
      continue;
    }
    if (token.includes("#")) {
      const [base, arityText] = token.split("#");
      if (!/^\d+$/.test(arityText) || !DECIMAL_FUNCTIONS[base]) fail("invalid_expression");
      const arity = Number(arityText);
      if (stack.length < arity) fail("invalid_expression");
      const args = stack.slice(stack.length - arity).map(unwrapOperand);
      stack.length -= arity;
      stack.push(applyFunction(base, args));
      continue;
    }
    if (Object.hasOwn(DECIMAL_FUNCTIONS, token)) {
      if (stack.length < 1) fail("invalid_expression");
      const args = [unwrapOperand(stack.pop())];
      stack.push(applyFunction(token, args));
      continue;
    }
    if (Object.hasOwn(DECIMAL_BINARY, token) || token === "*u") {
      if (stack.length < 2) fail("invalid_expression");
      const right = stack.pop();
      const left = stack.pop();
      const a = unwrapOperand(left);
      const bRaw = unwrapOperand(right);
      let b = bRaw;
      if ((token === "+" || token === "-") && right instanceof DecimalPercent) {
        b = decMul(a, bRaw, ctx);
      }
      const op = token === "*u" ? "*" : token;
      stack.push(DECIMAL_BINARY[op](a, b, ctx));
      continue;
    }
    if (token === "&" || token === "|" || token === "^^" || token === "<<" || token === ">>") {
      if (stack.length < 2) fail("invalid_expression");
      const right = unwrapOperand(stack.pop());
      const left = unwrapOperand(stack.pop());
      const op = token === "&" ? "and" : token === "|" ? "or" : token === "^^" ? "xor" : token === "<<" ? "shl" : "shr";
      stack.push(bitwiseDecimal(op, [left, right]));
      continue;
    }
    fail("invalid_expression");
  }
  if (stack.length !== 1) fail("invalid_expression");
  const result = stack[0];
  if (typeof result === "string") return result;
  if (result instanceof DecimalPercent) return result.value;
  const value = unwrapOperand(result);
  if (value.coeff === 0n) return new Decimal(0n, 0);
  return value;
}

/**
 * Ondalık hassasiyet kipinde ifade değerlendirir (Python `--precision`).
 * Sabitler ve oturum değişkenleri Decimal'e çevrilir; tüm aritmetik
 * `precision` anlamlı basamakla yuvarlanır.
 */
export function evaluateDecimalExpression(
  expr,
  { names = null, precision = null, angleUnit = "radians", displayRoots = true, numberStyle = "point" } = {},
) {
  const digits = validatePrecision(precision);
  if (digits === null) fail("precision_range", { minimum: MIN_DECIMAL_PRECISION, maximum: MAX_DECIMAL_PRECISION });
  if (!expr || !expr.trim()) fail("empty_expression");
  const ctx = { prec: digits, rounding: "half-even" };
  const values = Object.create(null);
  const gctx = { prec: digits + GUARD_DIGITS, rounding: "half-even" };
  const pi = decPiAt(digits);
  values.pi = pi;
  values.e = decEAt(digits);
  values.tau = decMul(Decimal.fromBigInt(2n), pi, ctx);
  values.deg = roundToPrecision(decDiv(pi, Decimal.fromBigInt(180n), gctx), digits, "half-even");
  for (const [name, raw] of Object.entries(SIZE_ABBREVIATIONS)) values[name] = Decimal.fromNumber(raw);
  for (const [name, raw] of Object.entries(ENGINEERING_PREFIXES)) values[name] = Decimal.fromNumber(raw);
  for (const [name, raw] of Object.entries(names ?? {})) {
    if (raw instanceof Decimal) values[name] = raw;
    else if (typeof raw === "bigint") values[name] = Decimal.fromBigInt(raw);
    else if (typeof raw === "number" && Number.isFinite(raw)) values[name] = Decimal.fromNumber(raw);
    else fail("invalid_name_value", { name });
  }
  const presence = Object.create(null);
  for (const name of Object.keys(values)) presence[name] = 0;
  const tokens = insertImplicitMultiplication(tokenize(expr, { names: presence, rawNumbers: true, numberStyle }));
  validateTokens(tokens);
  const rpn = toRpn(tokens, {
    values,
    numberParser: (literal) => Decimal.fromString(String(literal)),
  });
  return evalDecimalRpn(rpn, { ctx, angleUnit, displayRoots });
}