/**
 * Karmaşık sayı kipi: Python `complex_numbers.evaluate_complex` modülünün
 * web portu. `i` sanal birimi, aritmetik ve principal dallı unary
 * fonksiyonlar (radyan) desteklenir; gerçek-sayıya özgü fonksiyonlar,
 * yüzde, mod alma ve bit işlemleri desteklenmez (`complex_unsupported`).
 *
 * Bileşenler binary64'tür; her işlemden sonra `cmath.isfinite` benzeri bir
 * sonluluk denetimi yapılır ve taşma `overflow` hatası verir.
 */
import { CalcError, formatNumber, insertImplicitMultiplication, tokenize, toRpn, validateTokens } from "./engine.js";

const fail = (code, details) => {
  throw new CalcError(code, details);
};

const LN10 = Math.LN10;

function finite(value) {
  return Number.isFinite(value);
}

export class Complex {
  constructor(re, im = 0) {
    this.kind = "complex";
    // Python `complex(value.real or 0.0, value.imag or 0.0)`: -0.0 → 0.0.
    this.re = re === 0 ? 0 : re;
    this.im = im === 0 ? 0 : im;
  }

  static from(value) {
    if (value instanceof Complex) return value;
    if (typeof value === "bigint") {
      const asNumber = Number(value);
      if (!Number.isFinite(asNumber)) fail("overflow");
      return new Complex(asNumber, 0);
    }
    if (typeof value === "number") {
      if (!Number.isFinite(value)) fail("overflow");
      return new Complex(value, 0);
    }
    fail("invalid_name_value", { name: String(value) });
  }

  toCalcText() {
    const real = formatComplexPart(this.re);
    const imag = formatComplexPart(Math.abs(this.im));
    const sign = this.im < 0 ? "-" : "+";
    return `${real}${sign}${imag}i`;
  }

  toString() {
    return this.toCalcText();
  }
}

function formatComplexPart(value) {
  if (!Number.isFinite(value)) fail("overflow");
  return formatNumber(value);
}

function checkedComplex(value) {
  if (!(value instanceof Complex)) fail("invalid_expression");
  if (!finite(value.re) || !finite(value.im)) fail("overflow");
  return new Complex(value.re, value.im);
}

function complexAdd(a, b) {
  return checkedComplex(new Complex(a.re + b.re, a.im + b.im));
}

function complexSub(a, b) {
  return checkedComplex(new Complex(a.re - b.re, a.im - b.im));
}

function complexMul(a, b) {
  return checkedComplex(new Complex(a.re * b.re - a.im * b.im, a.re * b.im + a.im * b.re));
}

function complexDiv(a, b) {
  if (b.re === 0 && b.im === 0) fail("division_zero");
  // Python complex bölmesi: payda/payda büyüklüğü ile ölçekleyerek.
  if (Math.abs(b.re) >= Math.abs(b.im)) {
    const ratio = b.im / b.re;
    const denominator = b.re + b.im * ratio;
    return checkedComplex(new Complex((a.re + a.im * ratio) / denominator, (a.im - a.re * ratio) / denominator));
  }
  const ratio = b.re / b.im;
  const denominator = b.re * ratio + b.im;
  return checkedComplex(new Complex((a.re * ratio + a.im) / denominator, (a.im * ratio - a.re) / denominator));
}

function complexAbs(z) {
  return Math.hypot(z.re, z.im);
}

function complexSqrt(z) {
  if (z.im === 0) {
    if (z.re >= 0) return new Complex(Math.sqrt(z.re), 0);
    return new Complex(0, Math.sqrt(-z.re));
  }
  const magnitude = complexAbs(z);
  const realPart = Math.sqrt((magnitude + z.re) / 2);
  const imagPart = (z.im < 0 ? -1 : 1) * Math.sqrt((magnitude - z.re) / 2);
  return checkedComplex(new Complex(realPart, imagPart));
}

function complexExp(z) {
  const scale = Math.exp(z.re);
  if (!Number.isFinite(scale)) fail("overflow");
  if (scale === 0) return new Complex(0, 0);
  return checkedComplex(new Complex(scale * Math.cos(z.im), scale * Math.sin(z.im)));
}

function complexLn(z) {
  if (z.re === 0 && z.im === 0) fail("domain");
  return checkedComplex(new Complex(Math.log(complexAbs(z)), Math.atan2(z.im, z.re)));
}

function complexLog10(z) {
  const value = complexLn(z);
  return checkedComplex(new Complex(value.re / LN10, value.im / LN10));
}

function complexSin(z) {
  return checkedComplex(new Complex(
    Math.sin(z.re) * Math.cosh(z.im),
    Math.cos(z.re) * Math.sinh(z.im),
  ));
}

function complexCos(z) {
  return checkedComplex(new Complex(
    Math.cos(z.re) * Math.cosh(z.im),
    -Math.sin(z.re) * Math.sinh(z.im),
  ));
}

function complexTan(z) {
  return complexDiv(complexSin(z), complexCos(z));
}

function complexAsin(z) {
  // asin(z) = -i * ln(i*z + sqrt(1 - z^2))
  const one = new Complex(1, 0);
  const i = new Complex(0, 1);
  const zSquared = complexMul(z, z);
  const root = complexSqrt(complexSub(one, zSquared));
  const inside = complexAdd(complexMul(i, z), root);
  const logarithm = complexLn(inside);
  return checkedComplex(new Complex(logarithm.im, -logarithm.re));
}

function complexAcos(z) {
  const halfPi = new Complex(Math.PI / 2, 0);
  return complexSub(halfPi, complexAsin(z));
}

function complexAtan(z) {
  // atan(z) = (i/2) * (ln(1 - i*z) - ln(1 + i*z))
  const one = new Complex(1, 0);
  const i = new Complex(0, 1);
  const iz = complexMul(i, z);
  const first = complexLn(complexSub(one, iz));
  const second = complexLn(complexAdd(one, iz));
  const difference = complexSub(first, second);
  return checkedComplex(new Complex(-difference.im / 2, difference.re / 2));
}

function integerExponentPower(base, exponent) {
  let result = new Complex(1, 0);
  let factor = base;
  let n = Math.abs(exponent);
  const negative = exponent < 0;
  if (negative && base.re === 0 && base.im === 0) fail("division_zero");
  while (n > 0) {
    if (n % 2 === 1) result = complexMul(result, factor);
    n = Math.floor(n / 2);
    if (n > 0) factor = complexMul(factor, factor);
  }
  if (negative) return complexDiv(new Complex(1, 0), result);
  return result;
}

function complexPow(base, exponent) {
  if (exponent.im === 0 && Number.isInteger(exponent.re) && Math.abs(exponent.re) <= 4096) {
    if (exponent.re === 0) return new Complex(1, 0);
    if (base.re === 0 && base.im === 0) {
      if (exponent.re < 0) fail("division_zero");
      return new Complex(0, 0);
    }
    return integerExponentPower(base, exponent.re);
  }
  if (base.re === 0 && base.im === 0) {
    if (exponent.re > 0 || (exponent.re === 0 && exponent.im > 0)) return new Complex(0, 0);
    fail("division_zero");
  }
  const logarithm = complexLn(base);
  const product = complexMul(exponent, logarithm);
  return complexExp(product);
}

const COMPLEX_BINARY = {
  "+": complexAdd,
  "-": complexSub,
  "*": complexMul,
  "*u": complexMul,
  "/": complexDiv,
  "**": complexPow,
};

const COMPLEX_UNARY = {
  "u+": (z) => z,
  "u-": (z) => checkedComplex(new Complex(-z.re, -z.im)),
  sqrt: complexSqrt,
  exp: complexExp,
  ln: complexLn,
  log: complexLog10,
  sin: complexSin,
  cos: complexCos,
  tan: complexTan,
  asin: complexAsin,
  acos: complexAcos,
  atan: complexAtan,
  abs: (z) => new Complex(complexAbs(z), 0),
};

export function evalComplexRpn(rpn) {
  const stack = [];
  for (const token of rpn) {
    if (token instanceof Complex) {
      stack.push(token);
      continue;
    }
    if (typeof token === "number" || typeof token === "bigint") {
      const value = Complex.from(token);
      stack.push(value);
      continue;
    }
    if (typeof token !== "string") fail("invalid_expression");
    if (Object.hasOwn(COMPLEX_UNARY, token)) {
      if (!stack.length) fail("invalid_expression");
      stack.push(COMPLEX_UNARY[token](stack.pop()));
      continue;
    }
    if (Object.hasOwn(COMPLEX_BINARY, token)) {
      if (stack.length < 2) fail("invalid_expression");
      const right = stack.pop();
      const left = stack.pop();
      stack.push(COMPLEX_BINARY[token](left, right));
      continue;
    }
    // Fonksiyon/operatör adı: `log#2` gibi argüman sayılı biçimlerde ad
    // ayrılır (Python `_apply_complex` aynı kuralı kullanır).
    const name = token.split("#", 1)[0];
    fail("complex_unsupported", { name });
  }
  if (stack.length !== 1) fail("invalid_expression");
  return stack[0];
}

/**
 * Karmaşık kipte ifade değerlendirir. `names` oturum değişkenlerini
 * (sayı/BigInt/Complex) taşır; `i` her zaman sanal birimdir.
 */
export function evaluateComplexExpression(expr, { names = null, numberStyle = "point" } = {}) {
  if (!expr || !expr.trim()) fail("empty_expression");
  const values = Object.create(null);
  values.i = new Complex(0, 1);
  for (const [name, raw] of Object.entries(names ?? {})) {
    if (raw instanceof Complex) values[name] = raw;
    else if (typeof raw === "bigint" || typeof raw === "number") values[name] = Complex.from(raw);
    else fail("invalid_name_value", { name });
  }
  const presence = Object.create(null);
  for (const name of Object.keys(values)) presence[name] = 0;
  const tokens = insertImplicitMultiplication(tokenize(expr, { names: presence, numberStyle }));
  validateTokens(tokens);
  const rpn = toRpn(tokens, { values });
  return evalComplexRpn(rpn);
}