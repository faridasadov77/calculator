/**
 * Sembolik CAS ve denklem çözme (web sürümü).
 *
 * Python tarafındaki SymPy tabanlı `cas.py` modülünün bağımlılıksız,
 * sınırlı bir portudur: tam rasyonel katsayılı çok değişkenli polinom
 * cebiri, rasyonel fonksiyon sadeleştirme, açma/çarpanlara ayırma,
 * türev, temel integraller, tek değişkenli denklem çözümü (rasyonel kökler,
 * ikinci dereceden tam köklü ve x^n = c biçimleri), Taylor serisi, limit ve
 * analiz raporu. Matrisler, ileri SymPy fonksiyonları ve genel yüksek
 * dereceli radikaller desteklenmez; desteklenmeyen durumlar
 * `cas_operation_error` ile bildirilir.
 *
 * Oturum değerleri (değişkenler, `ans`, `_n`) kanonik metin olarak saklanır
 * ve yeniden ayrıştırılarak sembolik olarak kullanılır.
 */
import {
  CalcError,
  CONSTANTS,
  FUNCTIONS,
  TokenType,
  insertImplicitMultiplication,
  tokenize,
  validateTokens,
} from "./engine.js";

const fail = (code, details) => {
  throw new CalcError(code, details);
};

export const MAX_CAS_EXPRESSION_LENGTH = 4096;
export const MAX_CAS_OPERATIONS = 512;
export const MAX_CAS_SYMBOLS = 64;
export const MAX_CAS_DEGREE = 64;
export const MAX_CAS_EXPANSION_POWER = 64;
export const MAX_CAS_RESULT_LENGTH = 20000;
export const MAX_CAS_SERIES_ORDER = 32;
const MAX_CAS_FACTORIAL = 5000;
const MAX_CAS_ROOT_CANDIDATES = 4000;
const MAX_CAS_DIVISOR = 1000000000000n;

const ZERO_RAT = { n: 0n, d: 1n };
const ONE_RAT = { n: 1n, d: 1n };

// ---------------------------------------------------------------------------
// Rasyonel sayı yardımcıları
// ---------------------------------------------------------------------------

function bigGcd(a, b) {
  let x = a < 0n ? -a : a;
  let y = b < 0n ? -b : b;
  while (y) {
    const t = x % y;
    x = y;
    y = t;
  }
  return x;
}

function rat(n, d = 1n) {
  // Sayı (Number) verilirse BigInt'e çevir; R(...) çağrıları derece gibi
  // Number değerler de taşır.
  if (typeof n !== "bigint") n = BigInt(n);
  if (typeof d !== "bigint") d = BigInt(d);
  if (d === 0n) fail("division_zero");
  if (d < 0n) {
    n = -n;
    d = -d;
  }
  if (n === 0n) return { n: 0n, d: 1n };
  const g = bigGcd(n, d);
  return { n: n / g, d: d / g };
}

const ratIsZero = (r) => r.n === 0n;
const ratIsOne = (r) => r.n === 1n && r.d === 1n;
const ratIsInteger = (r) => r.d === 1n;
const ratNeg = (r) => ({ n: -r.n, d: r.d });
const ratAbs = (r) => ({ n: r.n < 0n ? -r.n : r.n, d: r.d });
const ratAdd = (a, b) => rat(a.n * b.d + b.n * a.d, a.d * b.d);
const ratSub = (a, b) => rat(a.n * b.d - b.n * a.d, a.d * b.d);
const ratMul = (a, b) => rat(a.n * b.n, a.d * b.d);
const ratDiv = (a, b) => {
  if (b.n === 0n) fail("division_zero");
  return rat(a.n * b.d, a.d * b.n);
};
const ratPowInt = (a, exponent) => {
  if (exponent === 0n) return { n: 1n, d: 1n };
  const negative = exponent < 0n;
  const e = negative ? -exponent : exponent;
  let num = a.n ** e;
  let den = a.d ** e;
  if (negative) {
    if (num === 0n) fail("zero_power");
    [num, den] = [den, num];
  }
  return rat(num, den);
};
function ratCompare(a, b) {
  const left = a.n * b.d;
  const right = b.n * a.d;
  return left < right ? -1 : left > right ? 1 : 0;
}
function ratToString(r) {
  return r.d === 1n ? r.n.toString() : `${r.n}/${r.d}`;
}
function ratFloor(r) {
  const q = r.n / r.d;
  return r.n % r.d !== 0n && r.n < 0n ? q - 1n : q;
}
function ratCeil(r) {
  const q = r.n / r.d;
  return r.n % r.d !== 0n && r.n > 0n ? q + 1n : q;
}
function ratTrunc(r) {
  return r.n / r.d;
}
function ratRoundHalfEven(r) {
  const q = r.n / r.d;
  const rem = r.n % r.d;
  if (rem === 0n) return q;
  const twice = (rem < 0n ? -rem : rem) * 2n;
  let roundUp;
  if (twice > r.d) roundUp = true;
  else if (twice < r.d) roundUp = false;
  else roundUp = (q < 0n ? -q : q) % 2n === 1n;
  if (!roundUp) return q;
  return r.n < 0n ? q - 1n : q + 1n;
}
function ratFromDecimalString(text) {
  let cleaned = String(text).replace(/_/g, "");
  let sign = 1n;
  if (cleaned[0] === "+" || cleaned[0] === "-") {
    if (cleaned[0] === "-") sign = -1n;
    cleaned = cleaned.slice(1);
  }
  if (/^0[bB][01]+$/.test(cleaned)) return rat(sign * BigInt(`0b${cleaned.slice(2)}`), 1n);
  if (/^0[oO][0-7]+$/.test(cleaned)) return rat(sign * BigInt(`0o${cleaned.slice(2)}`), 1n);
  if (/^0[xX][0-9a-fA-F]+$/.test(cleaned)) return rat(sign * BigInt(`0x${cleaned.slice(2)}`), 1n);
  const match = /^(\d*)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$/.exec(cleaned);
  if (!match || (match[1] === "" && (match[2] === undefined || match[2] === ""))) {
    fail("invalid_number", { literal: text });
  }
  const [, intPart, fracPart = "", expPart] = match;
  const exponent = expPart ? Number(expPart) : 0;
  if (!Number.isSafeInteger(exponent) || Math.abs(exponent) > 5000) {
    fail("cas_limit", { limit: "sayı üssü" });
  }
  const digits = `${intPart}${fracPart}`.replace(/^0+/, "") || "0";
  if (digits.length > 5000) fail("cas_limit", { limit: "sayı basamakları" });
  let numerator = sign * BigInt(digits);
  let denominator = 1n;
  const shift = exponent - fracPart.length;
  if (shift >= 0) numerator *= 10n ** BigInt(shift);
  else denominator = 10n ** BigInt(-shift);
  return rat(numerator, denominator);
}

function perfectRoot(value, degree) {
  // `value` pozitif BigInt'in tam `degree`-inci kökü; tam değilse null.
  if (degree === 1n) return value;
  if (value === 0n) return 0n;
  if (value === 1n) return 1n;
  let low = 0n;
  let high = 1n << BigInt(Math.ceil(value.toString(2).length / Number(degree)) + 1);
  while (low <= high) {
    const mid = (low + high) >> 1n;
    const power = mid ** degree;
    if (power === value) return mid;
    if (power < value) low = mid + 1n;
    else high = mid - 1n;
  }
  return null;
}

// ---------------------------------------------------------------------------
// AST düğümleri ve kurucular
// ---------------------------------------------------------------------------

const R = (n, d = 1n) => {
  const value = rat(n, d);
  return { k: "rat", n: value.n, d: value.d };
};
const S = (name) => ({ k: "sym", name });
const C = (name) => ({ k: "const", name });

function ratOfNode(node) {
  return node && node.k === "rat" ? { n: node.n, d: node.d } : null;
}

function nodeKey(node) {
  return nodeToString(node);
}

function splitCoeff(node) {
  if (node.k === "rat") return { coeff: { n: node.n, d: node.d }, rest: null };
  if (node.k === "mul") {
    let coeff = { n: 1n, d: 1n };
    const rest = [];
    for (const factor of node.factors) {
      if (factor.k === "rat") coeff = ratMul(coeff, { n: factor.n, d: factor.d });
      else rest.push(factor);
    }
    if (rest.length === 0) return { coeff, rest: null };
    return { coeff, rest: rest.length === 1 ? rest[0] : { k: "mul", factors: rest } };
  }
  return { coeff: { n: 1n, d: 1n }, rest: node };
}

function mkAdd(terms) {
  const flat = [];
  for (const term of terms) {
    if (term.k === "add") flat.push(...term.terms);
    else flat.push(term);
  }
  let constant = { n: 0n, d: 1n };
  const groups = new Map();
  for (const term of flat) {
    const { coeff, rest } = splitCoeff(term);
    if (rest === null) {
      constant = ratAdd(constant, coeff);
      continue;
    }
    const key = nodeKey(rest);
    const existing = groups.get(key);
    if (existing) existing.coeff = ratAdd(existing.coeff, coeff);
    else groups.set(key, { coeff, rest });
  }
  const out = [];
  if (constant.n !== 0n) out.push(R(constant.n, constant.d));
  for (const { coeff, rest } of groups.values()) {
    if (coeff.n === 0n) continue;
    out.push(ratIsOne(coeff) ? rest : mkMul([R(coeff.n, coeff.d), rest]));
  }
  if (out.length === 0) return R(0n);
  if (out.length === 1) return out[0];
  out.sort(compareNodes);
  return { k: "add", terms: out };
}

function mkMul(factors) {
  const flat = [];
  for (const factor of factors) {
    if (factor.k === "mul") flat.push(...factor.factors);
    else flat.push(factor);
  }
  let coeff = { n: 1n, d: 1n };
  const bases = new Map();
  for (const factor of flat) {
    if (factor.k === "rat") {
      coeff = ratMul(coeff, { n: factor.n, d: factor.d });
      if (coeff.n === 0n) return R(0n);
      continue;
    }
    let base = factor;
    let exp = ONE_RAT;
    if (factor.k === "pow") {
      const ratExp = ratOfNode(factor.exp);
      if (!ratExp) {
        bases.set(`raw:${nodeKey(factor)}`, { base: factor, exp: null });
        continue;
      }
      base = factor.base;
      exp = ratExp;
    }
    if (base.k === "rat" && base.n === 0n && ratCompare(exp, ZERO_RAT) > 0) return R(0n);
    const key = nodeKey(base);
    const existing = bases.get(key);
    if (existing && existing.exp) existing.exp = ratAdd(existing.exp, exp);
    else if (!existing) bases.set(key, { base, exp });
  }
  const out = [];
  for (const { base, exp } of bases.values()) {
    if (exp === null) {
      out.push(base);
      continue;
    }
    if (ratIsZero(exp)) continue;
    out.push(ratIsOne(exp) ? base : mkPow(base, R(exp.n, exp.d)));
  }
  if (out.length === 0) return R(coeff.n, coeff.d);
  if (!ratIsOne(coeff)) out.unshift(R(coeff.n, coeff.d));
  if (out.length === 1) return out[0];
  out.sort(compareFactors);
  return { k: "mul", factors: out };
}

function mkDiv(a, b) {
  if (b.k === "rat") {
    if (b.n === 0n) fail("division_zero");
    return mkMul([a, R(b.d, b.n)]);
  }
  return mkMul([a, mkPow(b, R(-1n))]);
}

function mkPow(base, expNode) {
  const expRat = ratOfNode(expNode);
  if (expRat) {
    if (ratIsZero(expRat)) return R(1n);
    if (ratIsOne(expRat)) return base;
  }
  if (base.k === "rat") {
    const value = { n: base.n, d: base.d };
    if (value.n === 0n) {
      if (!expRat) return { k: "pow", base, exp: expNode };
      if (ratCompare(expRat, ZERO_RAT) > 0) return R(0n);
      fail("zero_power");
    }
    if (ratIsOne(value)) return R(1n);
    if (expRat) {
      if (ratIsInteger(expRat)) {
        const exponent = expRat.n;
        const magnitude = exponent < 0n ? -exponent : exponent;
        if (magnitude <= 10000n) {
          const digitsEstimate = Number(magnitude) * Math.max(1, value.n.toString().length);
          if (digitsEstimate <= 20000) return R(...Object.values(ratPowInt(value, exponent)));
        }
        return { k: "pow", base, exp: expNode };
      }
      if (value.n > 0n && expRat.d <= 64n) {
        const rootNum = perfectRoot(value.n, expRat.d);
        const rootDen = perfectRoot(value.d, expRat.d);
        if (rootNum !== null && rootDen !== null) {
          const power = ratPowInt({ n: rootNum, d: rootDen }, expRat.n);
          return R(power.n, power.d);
        }
      }
      return { k: "pow", base, exp: expNode };
    }
    return { k: "pow", base, exp: expNode };
  }
  if (base.k === "const" && base.name === "i" && expRat && ratIsInteger(expRat)) {
    const m = ((expRat.n % 4n) + 4n) % 4n;
    if (m === 0n) return R(1n);
    if (m === 1n) return C("i");
    if (m === 2n) return R(-1n);
    return mkMul([R(-1n), C("i")]);
  }
  if (base.k === "pow" && expRat && ratIsInteger(expRat)) {
    const inner = ratOfNode(base.exp);
    if (inner && ratIsInteger(inner)) return mkPow(base.base, R(inner.n * expRat.n));
  }
  if (base.k === "mul" && expRat && ratIsInteger(expRat) && (expRat.n < 0n ? -expRat.n : expRat.n) <= 64n) {
    return mkMul(base.factors.map((factor) => mkPow(factor, expNode)));
  }
  return { k: "pow", base, exp: expNode };
}

function specialTrig(name, arg) {
  const { coeff, rest } = splitCoeff(arg);
  if (!rest || rest.k !== "const" || rest.name !== "pi") return null;
  const scaled = ratMul(coeff, R(12n));
  if (!ratIsInteger(scaled)) return null;
  const k = Number(((scaled.n % 24n) + 24n) % 24n);
  const [sinNode, cosNode] = trigTable(k);
  if (name === "sin") return sinNode;
  if (name === "cos") return cosNode;
  if (cosNode.k === "rat" && cosNode.n === 0n) return null;
  return mkDiv(sinNode, cosNode);
}

function sqrtNode(n) {
  return mkPow(R(n), R(1n, 2n));
}

function trigTable(k) {
  const s2 = sqrtNode(2n);
  const s3 = sqrtNode(3n);
  const s6 = sqrtNode(6n);
  const quarter = (node) => mkDiv(node, R(4n));
  let sinNode;
  let cosNode;
  switch (k % 12) {
    case 0: sinNode = R(0n); cosNode = R(1n); break;
    case 1:
      sinNode = quarter(mkAdd([s6, mkMul([R(-1n), s2])]));
      cosNode = quarter(mkAdd([s6, s2]));
      break;
    case 2: sinNode = R(1n, 2n); cosNode = mkDiv(s3, R(2n)); break;
    case 3: sinNode = mkDiv(s2, R(2n)); cosNode = mkDiv(s2, R(2n)); break;
    case 4: sinNode = mkDiv(s3, R(2n)); cosNode = R(1n, 2n); break;
    case 5:
      sinNode = quarter(mkAdd([s6, s2]));
      cosNode = quarter(mkAdd([s6, mkMul([R(-1n), s2])]));
      break;
    case 6: sinNode = R(1n); cosNode = R(0n); break;
    case 7:
      sinNode = quarter(mkAdd([s6, s2]));
      cosNode = mkMul([R(-1n), quarter(mkAdd([s6, mkMul([R(-1n), s2])]))]);
      break;
    case 8: sinNode = mkDiv(s3, R(2n)); cosNode = R(-1n, 2n); break;
    case 9: sinNode = mkDiv(s2, R(2n)); cosNode = mkMul([R(-1n), mkDiv(s2, R(2n))]); break;
    case 10: sinNode = R(1n, 2n); cosNode = mkMul([R(-1n), mkDiv(s3, R(2n))]); break;
    default:
      sinNode = quarter(mkAdd([s6, mkMul([R(-1n), s2])]));
      cosNode = mkMul([R(-1n), quarter(mkAdd([s6, s2]))]);
      break;
  }
  if (k >= 12) {
    sinNode = mkMul([R(-1n), sinNode]);
    cosNode = mkMul([R(-1n), cosNode]);
  }
  return [sinNode, cosNode];
}

// value = base^(n/d) ise (n,d) döndürür; tam rasyonel logaritma.
function rationalLog(value, base) {
  if (value.n <= 0n || base.n <= 0n) return null;
  if (ratIsOne(base)) return null;
  if (ratIsOne(value)) return ZERO_RAT;
  for (let d = 1n; d <= 12n; d += 1n) {
    const rootNum = perfectRoot(base.n, d);
    const rootDen = perfectRoot(base.d, d);
    if (rootNum === null || rootDen === null) continue;
    let num = rootNum;
    let den = rootDen;
    for (let k = 1n; k <= 64n; k += 1n) {
      if (num === value.n && den === value.d) return rat(k, d);
      num *= rootNum;
      den *= rootDen;
      if (num > value.n * 1000n + 1000n || den > value.d * 1000n + 1000n) break;
    }
  }
  return null;
}

function mkFn(name, args) {
  if (name === "sqrt") return mkPow(args[0], R(1n, 2n));
  if (name === "cbrt") return mkPow(args[0], R(1n, 3n));
  const first = args[0];
  if (first && first.k === "rat") {
    const value = { n: first.n, d: first.d };
    switch (name) {
      case "abs": return R(ratAbs(value).n, ratAbs(value).d);
      case "sign": return R(value.n === 0n ? 0n : value.n < 0n ? -1n : 1n);
      case "floor": return R(ratFloor(value));
      case "ceil": return R(ratCeil(value));
      case "trunc": return R(ratTrunc(value));
      case "round": return R(ratRoundHalfEven(value));
      case "exp": if (ratIsZero(value)) return R(1n); break;
      case "ln": if (ratIsOne(value)) return R(0n); break;
      case "log": {
        if (args.length === 1 && ratIsOne(value)) return R(0n);
        if (args.length === 2 && args[1].k === "rat") {
          const exponent = rationalLog(value, { n: args[1].n, d: args[1].d });
          if (exponent) return R(exponent.n, exponent.d);
        }
        break;
      }
      case "log2": {
        if (ratIsOne(value)) return R(0n);
        const exponent = rationalLog(value, { n: 2n, d: 1n });
        if (exponent) return R(exponent.n, exponent.d);
        break;
      }
      case "sin": case "tan": case "sinh": case "tanh": if (ratIsZero(value)) return R(0n); break;
      case "cos": case "cosh": if (ratIsZero(value)) return R(1n); break;
      case "factorial":
        if (ratIsInteger(value) && value.n >= 0n && value.n <= BigInt(MAX_CAS_FACTORIAL)) {
          let result = 1n;
          for (let k = 2n; k <= value.n; k += 1n) result *= k;
          return R(result);
        }
        break;
      default: break;
    }
    if ((name === "ncr" || name === "npr") && args.length === 2 && args[1].k === "rat" &&
        ratIsInteger(value) && ratIsInteger({ n: args[1].n, d: args[1].d })) {
      const n = value.n;
      const r = args[1].n;
      if (n >= 0n && r >= 0n && n <= 5000n) {
        if (r > n) return R(0n);
        if (name === "npr") {
          let result = 1n;
          for (let i = 0n; i < r; i += 1n) result *= n - i;
          return R(result);
        }
        const k = r < n - r ? r : n - r;
        let result = 1n;
        for (let i = 1n; i <= k; i += 1n) result = (result * (n - k + i)) / i;
        return R(result);
      }
    }
    if ((name === "min" || name === "max") && args.every((a) => a.k === "rat")) {
      let best = args[0];
      for (const arg of args.slice(1)) {
        const cmp = ratCompare({ n: arg.n, d: arg.d }, { n: best.n, d: best.d });
        if ((name === "min" && cmp < 0) || (name === "max" && cmp > 0)) best = arg;
      }
      return best;
    }
    if ((name === "gcd" || name === "lcm") && args.every((a) => a.k === "rat" && ratIsInteger({ n: a.n, d: a.d }))) {
      let result = name === "lcm" ? 1n : 0n;
      for (const arg of args) {
        const v = arg.n;
        if (name === "lcm") {
          if (v === 0n) return R(0n);
          result = (result / bigGcd(result, v)) * (v < 0n ? -v : v);
        } else {
          result = bigGcd(result, v);
        }
      }
      return R(result);
    }
  }
  if (args.length === 1 && (name === "sin" || name === "cos" || name === "tan")) {
    const special = specialTrig(name, first);
    if (special) return special;
  }
  return { k: "fn", name, args };
}

function compareFactors(a, b) {
  const sa = nodeToString(a);
  const sb = nodeToString(b);
  return sa < sb ? -1 : sa > sb ? 1 : 0;
}

function nodeDegree(node) {
  switch (node.k) {
    case "rat": return 0;
    case "sym": return 1;
    case "const": return 0;
    case "add": return node.terms.reduce((max, term) => Math.max(max, nodeDegree(term)), 0);
    case "mul": return node.factors.reduce((sum, factor) => sum + nodeDegree(factor), 0);
    case "pow": {
      const base = nodeDegree(node.base);
      const exp = ratOfNode(node.exp);
      if (!exp) return base + 1;
      const value = Number(exp.n) / Number(exp.d);
      if (!Number.isFinite(value)) return base + 1;
      return Math.max(0, Math.min(10000, Math.round(base * value)));
    }
    case "fn": return node.args.reduce((max, arg) => Math.max(max, nodeDegree(arg)), 0);
    default: return 0;
  }
}

function compareNodes(a, b) {
  const da = nodeDegree(a);
  const db = nodeDegree(b);
  if (da !== db) return db - da;
  const sa = nodeToString(a);
  const sb = nodeToString(b);
  return sa < sb ? -1 : sa > sb ? 1 : 0;
}

function splitSign(node) {
  if (node.k === "rat") {
    return node.n < 0n ? { negative: true, body: R(-node.n, node.d) } : { negative: false, body: node };
  }
  if (node.k === "mul") {
    let coeff = { n: 1n, d: 1n };
    const rest = [];
    for (const factor of node.factors) {
      if (factor.k === "rat") coeff = ratMul(coeff, { n: factor.n, d: factor.d });
      else rest.push(factor);
    }
    if (coeff.n < 0n) {
      const bodyCoeff = { n: -coeff.n, d: coeff.d };
      const factors = ratIsOne(bodyCoeff) ? rest : [R(bodyCoeff.n, bodyCoeff.d), ...rest];
      return { negative: true, body: factors.length === 1 ? factors[0] : { k: "mul", factors } };
    }
  }
  return { negative: false, body: node };
}

function printPowBase(base) {
  if (base.k === "rat") return base.n < 0n ? `(${base.n})` : base.n.toString();
  if (base.k === "add" || base.k === "mul" || base.k === "pow") return `(${nodeToString(base)})`;
  return nodeToString(base);
}

function printPow(node, parentPrec) {
  const exp = ratOfNode(node.exp);
  const baseText = printPowBase(node.base);
  let text;
  if (exp && exp.n === 1n && exp.d === 2n) {
    text = `sqrt(${nodeToString(node.base)})`;
  } else if (exp && exp.n === -1n && exp.d === 2n) {
    text = `1/sqrt(${nodeToString(node.base)})`;
  } else if (exp && ratIsInteger(exp)) {
    text = `${baseText}^${exp.n.toString()}`;
  } else {
    text = `${baseText}^(${nodeToString(node.exp)})`;
  }
  return parentPrec > 3 ? `(${text})` : text;
}

function printMul(node, parentPrec) {
  let coeff = { n: 1n, d: 1n };
  const positive = [];
  const negative = [];
  for (const factor of node.factors) {
    if (factor.k === "rat") {
      coeff = ratMul(coeff, { n: factor.n, d: factor.d });
      continue;
    }
    const exp = factor.k === "pow" ? ratOfNode(factor.exp) : null;
    if (exp && ratCompare(exp, ZERO_RAT) < 0) negative.push(mkPow(factor.base, R(-exp.n, exp.d)));
    else positive.push(factor);
  }
  const isNegative = coeff.n < 0n;
  const absNum = coeff.n < 0n ? -coeff.n : coeff.n;
  const numParts = [];
  if (absNum !== 1n) numParts.push(R(absNum));
  numParts.push(...positive);
  const denParts = [];
  if (coeff.d !== 1n) denParts.push(R(coeff.d));
  denParts.push(...negative);
  const numText = numParts.length ? numParts.map((part) => printNode(part, 3)).join("*") : "1";
  let text = (isNegative ? "-" : "") + numText;
  if (denParts.length) {
    const denText = denParts
      .map((part) => (part.k === "mul" ? `(${nodeToString(part)})` : printNode(part, 3)))
      .join("*");
    // Payda birden fazla çarpandan oluşuyorsa parantez şart: 1/2*(x+1)
    // okunmamalı, 1/(2*(x+1)) okunmalı.
    text += denParts.length > 1 ? `/(${denText})` : `/${denText}`;
  }
  if ((parentPrec >= 2 && denParts.length) || parentPrec > 2) return `(${text})`;
  return text;
}

export function printNode(node, parentPrec = 0) {
  switch (node.k) {
    case "rat":
      return node.d === 1n ? node.n.toString() : `${node.n}/${node.d}`;
    case "sym":
    case "const":
      return node.name;
    case "add": {
      let text = "";
      node.terms.forEach((term, index) => {
        const { negative, body } = splitSign(term);
        const bodyText = printNode(body, 2);
        if (index === 0) text += (negative ? "-" : "") + bodyText;
        else text += (negative ? " - " : " + ") + bodyText;
      });
      return parentPrec > 1 ? `(${text})` : text;
    }
    case "mul":
      return printMul(node, parentPrec);
    case "pow":
      return printPow(node, parentPrec);
    case "fn":
      return `${node.name}(${node.args.map((arg) => printNode(arg, 0)).join(", ")})`;
    case "str":
      return `"${node.value}"`;
    default:
      fail("cas_result_error");
  }
}

export function nodeToString(node) {
  return printNode(node, 0);
}

// ---------------------------------------------------------------------------
// Serbest semboller, yerine koyma
// ---------------------------------------------------------------------------

function freeSymbols(node, into = new Set()) {
  switch (node.k) {
    case "sym": into.add(node.name); break;
    case "add": node.terms.forEach((term) => freeSymbols(term, into)); break;
    case "mul": node.factors.forEach((factor) => freeSymbols(factor, into)); break;
    case "pow": freeSymbols(node.base, into); freeSymbols(node.exp, into); break;
    case "fn": node.args.forEach((arg) => freeSymbols(arg, into)); break;
    default: break;
  }
  return into;
}

function containsSymbol(node, name) {
  return freeSymbols(node).has(name);
}

function subsNode(node, name, replacement) {
  switch (node.k) {
    case "rat": case "const": case "str": return node;
    case "sym": return node.name === name ? replacement : node;
    case "add": return mkAdd(node.terms.map((term) => subsNode(term, name, replacement)));
    case "mul": return mkMul(node.factors.map((factor) => subsNode(factor, name, replacement)));
    case "pow": return mkPow(subsNode(node.base, name, replacement), subsNode(node.exp, name, replacement));
    case "fn": return mkFn(node.name, node.args.map((arg) => subsNode(arg, name, replacement)));
    default: fail("cas_result_error");
  }
}

// ---------------------------------------------------------------------------
// Bütçe
// ---------------------------------------------------------------------------

function makeBudget(limit = MAX_CAS_OPERATIONS) {
  return { count: 0, limit };
}

function tick(budget, amount = 1) {
  if (!budget) return;
  budget.count += amount;
  if (budget.count > budget.limit) fail("cas_limit", { limit: budget.limit });
}

// ---------------------------------------------------------------------------
// Polinomlar (çok değişkenli, tam rasyonel katsayılı)
// ---------------------------------------------------------------------------

function monomialKey(pairs) {
  return [...pairs.entries()]
    .filter(([, exp]) => exp > 0)
    .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
    .map(([name, exp]) => (exp === 1 ? name : `${name}^${exp}`))
    .join("*");
}

function polyConstant(value) {
  return new Map([["", value]]);
}

function polyIsZero(poly) {
  return poly.size === 0;
}

function polyAdd(a, b) {
  const result = new Map(a);
  for (const [key, coeff] of b) {
    const existing = result.get(key);
    if (existing) {
      const sum = ratAdd(existing, coeff);
      if (sum.n === 0n) result.delete(key);
      else result.set(key, sum);
    } else if (coeff.n !== 0n) {
      result.set(key, coeff);
    }
  }
  return result;
}

function polyNeg(a) {
  const result = new Map();
  for (const [key, coeff] of a) result.set(key, ratNeg(coeff));
  return result;
}

function polyScale(a, factor) {
  if (factor.n === 0n) return new Map();
  const result = new Map();
  for (const [key, coeff] of a) result.set(key, ratMul(coeff, factor));
  return result;
}

function parseMonomial(key) {
  const pairs = new Map();
  if (key === "") return pairs;
  for (const part of key.split("*")) {
    const [name, expText] = part.split("^");
    pairs.set(name, expText ? Number(expText) : 1);
  }
  return pairs;
}

function polyMul(a, b, budget = null) {
  if (polyIsZero(a) || polyIsZero(b)) return new Map();
  const result = new Map();
  for (const [keyA, coeffA] of a) {
    const pairsA = parseMonomial(keyA);
    for (const [keyB, coeffB] of b) {
      tick(budget);
      const pairsB = parseMonomial(keyB);
      const pairs = new Map(pairsA);
      for (const [name, exp] of pairsB) pairs.set(name, (pairs.get(name) ?? 0) + exp);
      const degree = [...pairs.values()].reduce((sum, exp) => sum + exp, 0);
      if (degree > MAX_CAS_DEGREE) fail("cas_limit", { limit: `derece ${MAX_CAS_DEGREE}` });
      const key = monomialKey(pairs);
      const coeff = ratMul(coeffA, coeffB);
      const existing = result.get(key);
      if (existing) {
        const sum = ratAdd(existing, coeff);
        if (sum.n === 0n) result.delete(key);
        else result.set(key, sum);
      } else {
        result.set(key, coeff);
      }
    }
  }
  return result;
}

function polyDegree(poly) {
  let degree = 0;
  for (const key of poly.keys()) {
    const pairs = parseMonomial(key);
    const total = [...pairs.values()].reduce((sum, exp) => sum + exp, 0);
    if (total > degree) degree = total;
  }
  return degree;
}

function polyToNode(poly) {
  const terms = [];
  for (const [key, coeff] of poly) {
    const pairs = parseMonomial(key);
    let term = R(coeff.n, coeff.d);
    const factors = [];
    for (const [name, exp] of pairs) factors.push(mkPow(S(name), R(exp)));
    if (factors.length) term = ratIsOne(coeff) ? mkMul(factors) : mkMul([R(coeff.n, coeff.d), ...factors]);
    terms.push(term);
  }
  return mkAdd(terms);
}

function nodeToPoly(node, vars, budget = null) {
  tick(budget);
  const varSet = vars instanceof Set ? vars : new Set(vars);
  switch (node.k) {
    case "rat":
      return polyConstant({ n: node.n, d: node.d });
    case "sym":
      if (!varSet.has(node.name)) return null;
      return new Map([[node.name, ONE_RAT]]);
    case "const":
      return null;
    case "add": {
      let result = new Map();
      for (const term of node.terms) {
        const poly = nodeToPoly(term, varSet, budget);
        if (!poly) return null;
        result = polyAdd(result, poly);
      }
      return result;
    }
    case "mul": {
      let result = polyConstant(ONE_RAT);
      for (const factor of node.factors) {
        const poly = nodeToPoly(factor, varSet, budget);
        if (!poly) return null;
        result = polyMul(result, poly, budget);
      }
      return result;
    }
    case "pow": {
      const exp = ratOfNode(node.exp);
      if (!exp || !ratIsInteger(exp) || exp.n < 0n) return null;
      if (exp.n > BigInt(MAX_CAS_EXPANSION_POWER)) return null;
      const base = nodeToPoly(node.base, varSet, budget);
      if (!base) return null;
      let result = polyConstant(ONE_RAT);
      for (let i = 0n; i < exp.n; i += 1n) result = polyMul(result, base, budget);
      return result;
    }
    default:
      return null;
  }
}

function polyUnivariate(poly, varName) {
  const coefficients = new Map();
  for (const [key, coeff] of poly) {
    const pairs = parseMonomial(key);
    for (const [name, exp] of pairs) {
      if (name !== varName) return null;
    }
    const degree = pairs.get(varName) ?? 0;
    coefficients.set(degree, coeff);
  }
  const degree = coefficients.size ? Math.max(...coefficients.keys()) : 0;
  const array = Array.from({ length: degree + 1 }, (_, index) => coefficients.get(index) ?? ZERO_RAT);
  while (array.length > 1 && array[array.length - 1].n === 0n) array.pop();
  return array;
}

function univariateToNode(coefficients, varName) {
  return polyToNodeFromArray(coefficients, varName);
}

function polyToNodeFromArray(coefficients, varName) {
  const terms = [];
  coefficients.forEach((coeff, degree) => {
    if (coeff.n === 0n) return;
    if (degree === 0) terms.push(R(coeff.n, coeff.d));
    else {
      const power = mkPow(S(varName), R(degree));
      terms.push(ratIsOne(coeff) ? power : mkMul([R(coeff.n, coeff.d), power]));
    }
  });
  return mkAdd(terms);
}

function trimPoly(array) {
  const result = [...array];
  while (result.length > 1 && result[result.length - 1].n === 0n) result.pop();
  // Boş dizi sıfır polinomudur; çağıranlar en az bir katsayı bekler.
  return result.length ? result : [ZERO_RAT];
}

function polyEvalRat(coefficients, value) {
  let result = ZERO_RAT;
  for (let i = coefficients.length - 1; i >= 0; i -= 1) {
    result = ratAdd(ratMul(result, value), coefficients[i]);
  }
  return result;
}

function polyDivideByLinear(coefficients, root) {
  // (a_n x^n + ... + a_0) / (x - root), tam bölünür.
  const quotient = new Array(coefficients.length - 1).fill(ZERO_RAT);
  let carry = coefficients[coefficients.length - 1];
  quotient[coefficients.length - 2] = carry;
  for (let i = coefficients.length - 2; i >= 1; i -= 1) {
    carry = ratAdd(coefficients[i], ratMul(carry, root));
    quotient[i - 1] = carry;
  }
  const remainder = ratAdd(coefficients[0], ratMul(carry, root));
  return { quotient: trimPoly(quotient), remainder };
}

function polyToPrimitiveInteger(coefficients) {
  // Rasyonel katsayılı diziyi, pozitif baş katsayılı ilkel tam sayı
  // polinomuna çevirir; dönen `content` orijinalin bu polinomun kaç katı
  // olduğunu (rasyonel) verir.
  let denominator = 1n;
  for (const coeff of coefficients) {
    if (coeff.n === 0n) continue;
    const g = bigGcd(denominator, coeff.d);
    denominator = (denominator / g) * coeff.d;
  }
  const integers = coefficients.map((coeff) => coeff.n * (denominator / coeff.d));
  let content = 0n;
  for (const value of integers) content = bigGcd(content, value);
  if (content === 0n) return { integers: [0n], content: ZERO_RAT };
  const primitive = integers.map((value) => value / content);
  let sign = 1n;
  if (primitive[primitive.length - 1] < 0n) sign = -1n;
  const normalized = primitive.map((value) => value * sign);
  // c_i = (content * sign / denominator) * normalized_i
  const rationalContent = rat(content * sign, denominator);
  return { integers: normalized, content: rationalContent };
}

function integerPolyFromRat(coefficients) {
  const { integers } = polyToPrimitiveInteger(coefficients);
  return integers;
}

function polyGcdRational(a, b) {
  let x = trimPoly(a);
  let y = trimPoly(b);
  while (!(y.length === 1 && y[0].n === 0n)) {
    const { quotient, remainder } = polyDivideExact(x, y);
    x = y;
    y = trimPoly(remainder);
    if (quotient === null) break;
  }
  if (x.length === 1 && x[0].n === 0n) return [ZERO_RAT];
  const leading = x[x.length - 1];
  return x.map((coeff) => ratDiv(coeff, leading));
}

function polyDivideExact(a, b) {
  const remainder = [...a];
  const divisorDegree = b.length - 1;
  if (b.length === 1 && b[0].n === 0n) fail("cas_operation_error", { operation: "poly_divide" });
  const quotient = new Array(Math.max(1, a.length - divisorDegree)).fill(ZERO_RAT);
  for (let i = a.length - 1; i >= divisorDegree; i -= 1) {
    const coeff = ratDiv(remainder[i], b[divisorDegree]);
    quotient[i - divisorDegree] = coeff;
    if (coeff.n === 0n) continue;
    for (let j = 0; j <= divisorDegree; j += 1) {
      remainder[i - divisorDegree + j] = ratSub(remainder[i - divisorDegree + j], ratMul(coeff, b[j]));
    }
  }
  return { quotient: trimPoly(quotient), remainder: trimPoly(remainder.slice(0, divisorDegree)) };
}

// ---------------------------------------------------------------------------
// Açma, sadeleştirme, çarpanlara ayırma
// ---------------------------------------------------------------------------

function expandNode(node, budget = null) {
  tick(budget);
  switch (node.k) {
    case "rat": case "sym": case "const":
      return node;
    case "add":
      return mkAdd(node.terms.map((term) => expandNode(term, budget)));
    case "mul": {
      const factors = node.factors.map((factor) => expandNode(factor, budget));
      let result = factors[0];
      for (let i = 1; i < factors.length; i += 1) {
        result = distributeProduct(result, factors[i], budget);
      }
      return result;
    }
    case "pow": {
      const exp = ratOfNode(node.exp);
      const base = expandNode(node.base, budget);
      if (exp && ratIsInteger(exp) && exp.n >= 0n && exp.n <= BigInt(MAX_CAS_EXPANSION_POWER)) {
        let result = R(1n);
        for (let i = 0n; i < exp.n; i += 1n) result = distributeProduct(result, base, budget);
        return result;
      }
      return mkPow(base, node.exp);
    }
    case "fn":
      return mkFn(node.name, node.args.map((arg) => expandNode(arg, budget)));
    default:
      fail("cas_result_error");
  }
}

function distributeProduct(a, b, budget = null) {
  tick(budget);
  if (a.k === "add" && b.k === "add") {
    const terms = [];
    for (const left of a.terms) {
      for (const right of b.terms) {
        terms.push(distributeProduct(left, right, budget));
      }
    }
    return mkAdd(terms);
  }
  if (a.k === "add") return mkAdd(a.terms.map((term) => distributeProduct(term, b, budget)));
  if (b.k === "add") return mkAdd(b.terms.map((term) => distributeProduct(a, term, budget)));
  return mkMul([a, b]);
}

function expandNodeSmart(node, budget = null) {
  const symbols = [...freeSymbols(node)];
  const vars = symbols.length <= MAX_CAS_SYMBOLS ? symbols : null;
  if (vars) {
    const poly = nodeToPoly(node, vars, budget);
    if (poly) {
      const expanded = polyToNode(poly);
      if (expanded) return expanded;
    }
  }
  return expandNode(node, budget);
}

function nodeToRational(node, vars, budget = null) {
  tick(budget);
  const varSet = vars instanceof Set ? vars : new Set(vars);
  switch (node.k) {
    case "rat":
      return { num: polyConstant({ n: node.n, d: node.d }), den: polyConstant(ONE_RAT) };
    case "sym": {
      if (!varSet.has(node.name)) return null;
      return { num: new Map([[node.name, ONE_RAT]]), den: polyConstant(ONE_RAT) };
    }
    case "add": {
      let num = new Map();
      let den = polyConstant(ONE_RAT);
      for (const term of node.terms) {
        const rational = nodeToRational(term, varSet, budget);
        if (!rational) return null;
        num = polyAdd(polyMul(num, rational.den, budget), polyMul(rational.num, den, budget), budget);
        den = polyMul(den, rational.den, budget);
      }
      return { num, den };
    }
    case "mul": {
      let num = polyConstant(ONE_RAT);
      let den = polyConstant(ONE_RAT);
      for (const factor of node.factors) {
        const rational = nodeToRational(factor, varSet, budget);
        if (!rational) return null;
        num = polyMul(num, rational.num, budget);
        den = polyMul(den, rational.den, budget);
      }
      return { num, den };
    }
    case "pow": {
      const exp = ratOfNode(node.exp);
      if (!exp || !ratIsInteger(exp)) return null;
      const base = nodeToRational(node.base, varSet, budget);
      if (!base) return null;
      const iterations = exp.n < 0n ? -exp.n : exp.n;
      if (iterations > BigInt(MAX_CAS_EXPANSION_POWER)) return null;
      let num = polyConstant(ONE_RAT);
      let den = polyConstant(ONE_RAT);
      for (let i = 0n; i < iterations; i += 1n) {
        num = polyMul(num, base.num, budget);
        den = polyMul(den, base.den, budget);
      }
      return exp.n < 0n ? { num: den, den: num } : { num, den };
    }
    default:
      return null;
  }
}

function normalizeRational(rational, varName) {
  let { num, den } = rational;
  if (varName) {
    let numArr = polyUnivariate(num, varName);
    let denArr = polyUnivariate(den, varName);
    if (!numArr || !denArr) return null;
    const gcd = polyGcdRational(numArr, denArr);
    if (!(gcd.length === 1 && gcd[0].n === 1n && gcd[0].d === 1n)) {
      numArr = polyDivideExact(numArr, gcd).quotient;
      denArr = polyDivideExact(denArr, gcd).quotient;
    }
    const numPrimitive = polyToPrimitiveInteger(numArr);
    const denPrimitive = polyToPrimitiveInteger(denArr);
    const content = ratDiv(numPrimitive.content, denPrimitive.content);
    num = polyFromIntegerArray(numPrimitive.integers, varName);
    den = polyFromIntegerArray(denPrimitive.integers, varName);
    if (!ratIsOne(content)) num = polyScale(num, content);
  } else {
    // Çok değişkenli: yalnızca ortak rasyonel katsayıyı sadeleştir.
    const allCoeffs = [...num.values(), ...den.values()];
    if (!allCoeffs.length) return null;
    let commonNum = 0n;
    let commonDen = 1n;
    for (const coeff of allCoeffs) {
      commonNum = bigGcd(commonNum, coeff.n);
      const g = bigGcd(commonDen, coeff.d);
      commonDen = (commonDen / g) * coeff.d;
    }
    if (commonNum === 0n) return { num: new Map(), den };
    // Ortak çarpan commonNum/commonDen; hem paydayı hem payı buna böleriz.
    const factor = rat(commonDen, commonNum);
    num = polyScale(num, factor);
    den = polyScale(den, factor);
  }
  return { num, den };
}

function polyFromIntegerArray(integers, varName) {
  const poly = new Map();
  integers.forEach((value, degree) => {
    if (value === 0n) return;
    poly.set(degree === 0 ? "" : monomialKey(new Map([[varName, degree]])), { n: value, d: 1n });
  });
  return poly;
}

function simplifyNode(node, budget = null, allowTrig = true) {
  tick(budget);
  const symbols = [...freeSymbols(node)];
  if (symbols.length <= MAX_CAS_SYMBOLS) {
    const rational = nodeToRational(node, symbols, budget);
    if (rational) {
      const varName = symbols.length === 1 ? symbols[0] : null;
      const normalized = normalizeRational(rational, varName);
      if (normalized) {
        const numNode = polyToNode(normalized.num);
        const denNode = polyToNode(normalized.den);
        if (denNode.k === "rat" && denNode.n === 1n) return simplifyTree(numNode, budget);
        return simplifyTree(mkDiv(numNode, denNode), budget);
      }
    }
  }
  if (allowTrig && hasTrigFunction(node)) {
    // Polinom yolu yoksa (aşkın ifade) Pisagor özdeşliklerini uygula.
    return simplifyNode(rewriteTrig(node), budget, false);
  }
  return simplifyTree(node, budget);
}

function hasTrigFunction(node) {
  switch (node.k) {
    case "rat": case "sym": case "const": case "str": return false;
    case "add": return node.terms.some(hasTrigFunction);
    case "mul": return node.factors.some(hasTrigFunction);
    case "pow": return hasTrigFunction(node.base) || hasTrigFunction(node.exp);
    case "fn":
      if (["sin", "cos", "tan"].includes(node.name)) return true;
      return node.args.some(hasTrigFunction);
    default: return false;
  }
}

function simplifyTree(node, budget = null) {
  tick(budget);
  switch (node.k) {
    case "rat": case "sym": case "const": case "str":
      return node;
    case "add":
      return mkAdd(node.terms.map((term) => simplifyTree(term, budget)));
    case "mul":
      return mkMul(node.factors.map((factor) => simplifyTree(factor, budget)));
    case "pow": {
      const expRat = ratOfNode(node.exp);
      const base = simplifyTree(node.base, budget);
      const exp = simplifyTree(node.exp, budget);
      if (expRat && base.k === "pow") {
        const inner = ratOfNode(base.exp);
        if (inner && ratIsInteger(expRat) && ratIsInteger(inner)) {
          return mkPow(base.base, R(inner.n * expRat.n));
        }
      }
      if (expRat && ratIsInteger(expRat) && base.k === "mul" && (expRat.n < 0n ? -expRat.n : expRat.n) <= 64n) {
        return mkMul(base.factors.map((factor) => mkPow(factor, exp)));
      }
      if (expRat && base.k === "rat" && ratIsOne({ n: base.n, d: base.d })) return R(1n);
      return mkPow(base, exp);
    }
    case "fn": {
      const args = node.args.map((arg) => simplifyTree(arg, budget));
      if (node.name === "sqrt") return mkPow(args[0], R(1n, 2n));
      if (node.name === "cbrt") return mkPow(args[0], R(1n, 3n));
      return mkFn(node.name, args);
    }
    default:
      fail("cas_result_error");
  }
}

function divisors(value) {
  const magnitude = value < 0n ? -value : value;
  if (magnitude === 0n) return [1n];
  if (magnitude > MAX_CAS_DIVISOR) return [];
  const result = [];
  for (let d = 1n; d * d <= magnitude; d += 1n) {
    if (magnitude % d === 0n) {
      result.push(d);
      if (d * d !== magnitude) result.push(magnitude / d);
    }
    if (result.length > 20000) break;
  }
  return result.sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
}

function rationalRootCandidates(coefficients) {
  const primitive = integerPolyFromRat(coefficients);
  const constant = primitive[0];
  const leading = primitive[primitive.length - 1];
  const pDivisors = divisors(constant);
  const qDivisors = divisors(leading);
  if (!pDivisors.length || !qDivisors.length) return [];
  const candidates = [];
  for (const p of pDivisors) {
    for (const q of qDivisors) {
      candidates.push({ n: p, d: q }, { n: -p, d: q });
      if (candidates.length > MAX_CAS_ROOT_CANDIDATES) return [];
    }
  }
  return candidates;
}

function factorNode(node, budget = null) {
  tick(budget);
  const symbols = [...freeSymbols(node)];
  if (symbols.length === 0) return node;
  if (symbols.length === 1) {
    const poly = nodeToPoly(node, symbols, budget);
    if (!poly) return expandNodeSmart(node, budget);
    const coefficients = polyUnivariate(poly, symbols[0]);
    if (!coefficients) return expandNodeSmart(node, budget);
    return factorUnivariate(coefficients, symbols[0], budget);
  }
  const poly = nodeToPoly(node, symbols, budget);
  if (!poly) return expandNodeSmart(node, budget);
  // Çok değişkenli: ortak katsayı ve ortak monomu ayıkla.
  const primitive = polyToPrimitiveInteger([...poly.values()]);
  const commonCoeff = primitive.content;
  const vars = symbols;
  const minExps = new Map(vars.map((name) => [name, Infinity]));
  for (const key of poly.keys()) {
    const pairs = parseMonomial(key);
    for (const name of vars) minExps.set(name, Math.min(minExps.get(name), pairs.get(name) ?? 0));
  }
  const monomialFactors = [];
  const monomialKeyBuilt = new Map();
  for (const name of vars) {
    const exp = minExps.get(name);
    if (exp > 0 && Number.isFinite(exp)) {
      monomialFactors.push(mkPow(S(name), R(exp)));
      monomialKeyBuilt.set(name, exp);
    }
  }
  const remaining = new Map();
  for (const [key, coeff] of poly) {
    const pairs = parseMonomial(key);
    for (const [name, exp] of monomialKeyBuilt) {
      pairs.set(name, (pairs.get(name) ?? 0) - exp);
      if (pairs.get(name) === 0) pairs.delete(name);
    }
    remaining.set(monomialKey(pairs), coeff);
  }
  const factors = [];
  if (!ratIsOne(commonCoeff)) factors.push(R(commonCoeff.n, commonCoeff.d));
  factors.push(...monomialFactors);
  factors.push(polyToNode(remaining));
  return mkMul(factors);
}

function factorUnivariate(coefficients, varName, budget = null) {
  let poly = trimPoly(coefficients);
  if (poly.length === 1) return R(poly[0].n, poly[0].d);
  const primitive = polyToPrimitiveInteger(poly);
  const content = primitive.content;
  let current = primitive.integers.map((value) => ({ n: value, d: 1n }));
  const factors = [];
  if (!ratIsOne(content)) factors.push(R(content.n, content.d));

  // Rasyonel kökleri ayıkla.
  let guard = 0;
  while (current.length > 1 && guard < 64) {
    guard += 1;
    tick(budget);
    if (current[0].n === 0n) {
      factors.push(S(varName));
      current = trimPoly(current.slice(1));
      continue;
    }
    const candidates = rationalRootCandidates(current);
    let found = null;
    for (const candidate of candidates) {
      if (polyEvalRat(current, candidate).n === 0n) {
        found = candidate;
        break;
      }
    }
    if (!found) break;
    const { quotient, remainder } = polyDivideByLinear(current, found);
    if (remainder.n !== 0n) break;
    current = quotient;
    // Doğrusal çarpan: (q*x - p)
    const p = found.n;
    const q = found.d;
    let linearNum = -p;
    let linearDen = q;
    const g = bigGcd(linearNum < 0n ? -linearNum : linearNum, linearDen);
    linearNum /= g;
    linearDen /= g;
    if (linearDen < 0n) {
      linearNum = -linearNum;
      linearDen = -linearDen;
    }
    const linear = mkAdd([
      mkMul([R(linearDen), S(varName)]),
      R(linearNum),
    ]);
    factors.push(linear);
  }

  if (current.length === 2) {
    // Kalan doğrusal çarpan (rasyonel kök arama sınırına takılmış olabilir).
    const root = ratNeg(ratDiv(current[0], current[1]));
    const p = root.n;
    const q = root.d;
    let linearNum = -p;
    let linearDen = q;
    const g = bigGcd(linearNum < 0n ? -linearNum : linearNum, linearDen);
    linearNum /= g;
    linearDen /= g;
    factors.push(mkAdd([mkMul([R(linearDen), S(varName)]), R(linearNum)]));
  } else if (current.length === 3) {
    const [c, b, a] = current;
    const discriminant = ratSub(ratMul(b, b), ratMul(R(4n), ratMul(a, c)));
    if (discriminant.n >= 0n) {
      const rootNum = perfectRoot(discriminant.n, 2n);
      const rootDen = perfectRoot(discriminant.d, 2n);
      if (rootNum !== null && rootDen !== null) {
        const sqrtD = { n: rootNum, d: rootDen };
        const twoA = ratMul(R(2n), a);
        const plus = ratDiv(ratAdd(ratNeg(b), sqrtD), twoA);
        const minus = ratDiv(ratSub(ratNeg(b), sqrtD), twoA);
        for (const root of [plus, minus]) {
          let linearNum = -root.n;
          let linearDen = root.d;
          const g = bigGcd(linearNum < 0n ? -linearNum : linearNum, linearDen);
          linearNum /= g;
          linearDen /= g;
          factors.push(mkAdd([mkMul([R(linearDen), S(varName)]), R(linearNum)]));
        }
      } else {
        factors.push(polyToNodeFromArray(current.map((v) => R(v.n, v.d)), varName));
      }
    } else {
      factors.push(polyToNodeFromArray(current.map((v) => R(v.n, v.d)), varName));
    }
  } else if (current.length > 3) {
    factors.push(polyToNodeFromArray(current.map((v) => R(v.n, v.d)), varName));
  }

  // Aynı çarpanları kuvvet olarak grupla.
  const grouped = new Map();
  const ordered = [];
  for (const factor of factors) {
    const key = nodeKey(factor);
    const existing = grouped.get(key);
    if (existing) existing.count += 1;
    else {
      const entry = { factor, count: 1 };
      grouped.set(key, entry);
      ordered.push(entry);
    }
  }
  const nodes = ordered.map(({ factor, count }) =>
    count === 1 ? factor : mkPow(factor, R(count)),
  );
  return mkMul(nodes);
}

function cancelNode(node, budget = null) {
  return simplifyNode(node, budget);
}

function apartNode(node, budget = null) {
  // Basit (basit) kutuplu rasyonel fonksiyonlar için kısmi kesirler.
  const symbols = [...freeSymbols(node)];
  if (symbols.length !== 1) return cancelNode(node, budget);
  const rational = nodeToRational(node, symbols, budget);
  if (!rational) return cancelNode(node, budget);
  const normalized = normalizeRational(rational, symbols[0]);
  if (!normalized) return cancelNode(node, budget);
  const varName = symbols[0];
  const numArr = polyUnivariate(normalized.num, varName);
  const denArr = polyUnivariate(normalized.den, varName);
  if (!numArr || !denArr || numArr.length >= denArr.length) return cancelNode(node, budget);
  const denFactors = [];
  let remainingDen = integerPolyFromRat(denArr);
  let guard = 0;
  while (remainingDen.length > 1 && guard < 16) {
    guard += 1;
    const candidates = rationalRootCandidates(remainingDen.map((v) => ({ n: v, d: 1n })));
    let root = null;
    for (const candidate of candidates) {
      if (polyEvalRat(remainingDen.map((v) => ({ n: v, d: 1n })), candidate).n === 0n) {
        root = candidate;
        break;
      }
    }
    if (!root) break;
    const { quotient, remainder } = polyDivideByLinear(
      remainingDen.map((v) => ({ n: v, d: 1n })),
      root,
    );
    if (remainder.n !== 0n) break;
    remainingDen = integerPolyFromRat(quotient);
    denFactors.push(root);
  }
  if (denFactors.length < 2 || remainingDen.length !== 1) return cancelNode(node, budget);
  // Basit kutuplar: A/(x - r) + ...
  const terms = [];
  const integerNum = integerPolyFromRat(numArr);
  const originalDen = denArr;
  const evaluatedNum = (value) => polyEvalRat(numArr, value);
  for (const root of denFactors) {
    const others = denFactors.filter((other) => other !== root);
    let denominatorAtRoot = R(1n);
    for (const other of others) {
      const diff = ratSub(root, other);
      denominatorAtRoot = mkMul([denominatorAtRoot, R(diff.n, diff.d)]);
    }
    const residue = ratDiv(evaluatedNum(root), {
      n: 1n,
      d: 1n,
    });
    // Kök katsayısı: N(r) / prod (r - r_j)
    let prod = { n: 1n, d: 1n };
    for (const other of others) prod = ratMul(prod, ratSub(root, other));
    const coefficient = ratDiv(evaluatedNum(root), prod);
    if (coefficient.n !== 0n) {
      terms.push(mkDiv(R(coefficient.n, coefficient.d), mkAdd([S(varName), R(-root.n, root.d)])));
    }
    void denominatorAtRoot;
    void integerNum;
    void originalDen;
  }
  if (!terms.length) return cancelNode(node, budget);
  return mkAdd(terms);
}

// sin(u)^2 / cos(u)^2 çarpanını tanır (Pisagor özdeşliği için).
function squaredTrigBase(rest) {
  if (!rest || rest.k !== "pow") return null;
  const exp = ratOfNode(rest.exp);
  if (!exp || exp.n !== 2n || exp.d !== 1n) return null;
  const base = rest.base;
  if (base.k !== "fn" || base.args.length !== 1) return null;
  if (base.name !== "sin" && base.name !== "cos") return null;
  return { name: base.name, arg: base.args[0] };
}

function trigsimpNode(node, budget = null) {
  // sin^2 + cos^2 → 1 ve tan → sin/cos.
  const rewritten = rewriteTrig(node);
  return simplifyNode(rewritten, budget);
}

function rewriteTrig(node) {
  switch (node.k) {
    case "rat": case "sym": case "const": return node;
    case "add": {
      const terms = node.terms.map(rewriteTrig);
      // sin(u)^2 + cos(u)^2 çiftlerini 1'e indir.
      const parts = terms.map((term) => splitCoeff(term));
      const result = [];
      const used = new Set();
      for (let i = 0; i < terms.length; i += 1) {
        if (used.has(i)) continue;
        const squared = squaredTrigBase(parts[i].rest);
        if (squared) {
          for (let j = i + 1; j < terms.length; j += 1) {
            if (used.has(j)) continue;
            const other = squaredTrigBase(parts[j].rest);
            if (!other || other.name === squared.name) continue;
            if (nodeKey(other.arg) !== nodeKey(squared.arg)) continue;
            used.add(i);
            used.add(j);
            const a = parts[i].coeff;
            const b = parts[j].coeff;
            if (a.n * b.d === b.n * a.d) {
              // a*sin^2 + a*cos^2 = a
              if (a.n !== 0n) result.push(R(a.n, a.d));
            } else {
              // a*sin^2 + b*cos^2 = b + (a - b)*sin^2
              if (b.n !== 0n) result.push(R(b.n, b.d));
              const diff = ratSub(a, b);
              if (diff.n !== 0n) {
                result.push(mkMul([R(diff.n, diff.d), mkPow(mkFn(squared.name, [squared.arg]), R(2n))]));
              }
            }
            break;
          }
          if (used.has(i)) continue;
        }
        result.push(terms[i]);
      }
      return mkAdd(result);
    }
    case "mul": return mkMul(node.factors.map(rewriteTrig));
    case "pow": return mkPow(rewriteTrig(node.base), rewriteTrig(node.exp));
    case "fn": {
      const args = node.args.map(rewriteTrig);
      if (node.name === "tan" && args.length === 1) {
        return mkDiv(mkFn("sin", args), mkFn("cos", args));
      }
      return mkFn(node.name, args);
    }
    default: fail("cas_result_error");
  }
}

// ---------------------------------------------------------------------------
// Türev ve integral
// ---------------------------------------------------------------------------

function diffNode(node, varName, budget = null) {
  tick(budget);
  switch (node.k) {
    case "rat": case "const": return R(0n);
    case "sym": return node.name === varName ? R(1n) : R(0n);
    case "add":
      return mkAdd(node.terms.map((term) => diffNode(term, varName, budget)));
    case "mul": {
      const terms = [];
      node.factors.forEach((factor, index) => {
        const derivative = diffNode(factor, varName, budget);
        if (derivative.k === "rat" && derivative.n === 0n) return;
        const factors = node.factors.map((other, otherIndex) => (otherIndex === index ? derivative : other));
        terms.push(mkMul(factors));
      });
      return mkAdd(terms);
    }
    case "pow": {
      const base = node.base;
      const exp = node.exp;
      const baseFree = !containsSymbol(base, varName);
      const expFree = !containsSymbol(exp, varName);
      if (baseFree && expFree) return R(0n);
      if (expFree) {
        const expRat = ratOfNode(exp);
        const coefficient = expRat ? R(expRat.n, expRat.d) : exp;
        const reducedExp = expRat ? R(expRat.n - expRat.d, expRat.d) : mkAdd([exp, R(-1n)]);
        const power = mkPow(base, reducedExp);
        return mkMul([coefficient, power, diffNode(base, varName, budget)]);
      }
      if (baseFree) {
        // üs değişken: u^v = exp(v * ln(u))
        return mkMul([
          node,
          mkMul([diffNode(exp, varName, budget), mkFn("ln", [base])]),
        ]);
      }
      const logTerm = mkMul([diffNode(exp, varName, budget), mkFn("ln", [base])]);
      const quotient = mkDiv(mkMul([exp, diffNode(base, varName, budget)]), base);
      return mkMul([node, mkAdd([logTerm, quotient])]);
    }
    case "fn": {
      const arg = node.args[0];
      const name = node.name;
      const dArg = diffNode(arg, varName, budget);
      if (dArg.k === "rat" && dArg.n === 0n) return R(0n);
      const chain = (inner) => mkMul([inner, dArg]);
      switch (name) {
        case "sin": return chain(mkFn("cos", [arg]));
        case "cos": return chain(mkMul([R(-1n), mkFn("sin", [arg])]));
        case "tan": return chain(mkAdd([R(1n), mkPow(mkFn("tan", [arg]), R(2n))]));
        case "exp": return chain(mkFn("exp", [arg]));
        case "ln": return chain(mkDiv(R(1n), arg));
        case "log": return chain(mkDiv(R(1n), mkMul([arg, mkFn("ln", [R(10n)])])));
        case "log2": return chain(mkDiv(R(1n), mkMul([arg, mkFn("ln", [R(2n)])])));
        case "sqrt": return chain(mkDiv(R(1n), mkMul([R(2n), mkPow(arg, R(1n, 2n))])));
        case "cbrt": return chain(mkDiv(R(1n), mkMul([R(3n), mkPow(arg, R(2n, 3n))])));
        case "asin": return chain(mkDiv(R(1n), mkPow(mkSub(R(1n), mkPow(arg, R(2n))), R(1n, 2n))));
        case "acos": return chain(mkDiv(R(-1n), mkPow(mkSub(R(1n), mkPow(arg, R(2n))), R(1n, 2n))));
        case "atan": return chain(mkDiv(R(1n), mkAdd([R(1n), mkPow(arg, R(2n))])));
        case "sinh": return chain(mkFn("cosh", [arg]));
        case "cosh": return chain(mkFn("sinh", [arg]));
        case "tanh": return chain(mkSub(R(1n), mkPow(mkFn("tanh", [arg]), R(2n))));
        case "abs": return chain(mkFn("sign", [arg]));
        default: fail("cas_operation_error", { operation: "differentiate" });
      }
    }
    default:
      fail("cas_result_error");
  }
}

function mkSub(a, b) {
  return mkAdd([a, mkMul([R(-1n), b])]);
}

function integrateNode(node, varName, budget = null, depth = 0) {
  tick(budget);
  if (!containsSymbol(node, varName)) return mkMul([node, S(varName)]);
  const symbols = [...freeSymbols(node)];
  const poly = nodeToPoly(node, [varName], budget);
  if (poly) {
    const coefficients = polyUnivariate(poly, varName);
    const integrated = coefficients.map((coeff, degree) => ratDiv(coeff, { n: BigInt(degree + 1), d: 1n }));
    integrated.push(ZERO_RAT);
    return polyToNodeFromArray(trimPoly(integrated), varName);
  }
  if (node.k === "add") {
    return mkAdd(node.terms.map((term) => integrateNode(term, varName, budget, depth)));
  }
  // Doğrusal iç değişkenli temel formlar: exp(a*x+b), sin, cos, 1/(a*x+b).
  const linear = linearIn(node, varName);
  if (linear) {
    // node = fn(linear) veya k/linear
    const { inner, slope, innerNode } = linear;
    if (node.k === "fn") {
      const chain = (outer) => mkDiv(outer, slope);
      switch (node.name) {
        case "exp": return chain(mkFn("exp", [innerNode]));
        case "sin": return chain(mkMul([R(-1n), mkFn("cos", [innerNode])]));
        case "cos": return chain(mkFn("sin", [innerNode]));
        case "tan": return chain(mkMul([R(-1n), mkFn("ln", [mkFn("cos", [innerNode])])]));
        case "sinh": return chain(mkFn("cosh", [innerNode]));
        case "cosh": return chain(mkFn("sinh", [innerNode]));
        case "tanh": return chain(mkFn("ln", [mkFn("cosh", [innerNode])]));
        case "ln": return mkAdd([
          mkMul([innerNode, mkFn("ln", [innerNode])]),
          mkMul([R(-1n), innerNode]),
        ]);
        default: break;
      }
    }
    void inner;
  }
  // k / (a*x + b)
  const reciprocal = reciprocalLinear(node, varName);
  if (reciprocal) {
    const { numerator, slope, innerNode } = reciprocal;
    return mkMul([mkDiv(numerator, slope), mkFn("ln", [innerNode])]);
  }
  // k / (x^2 + a^2)
  const atanCandidate = atanForm(node, varName);
  if (atanCandidate) {
    const { numerator, a } = atanCandidate;
    return mkMul([mkDiv(numerator, a), mkFn("atan", [mkDiv(S(varName), a)])]);
  }
  // c / (a*x + b)^m, m >= 2
  const negPower = negativeLinearPower(node, varName);
  if (negPower) {
    const { coefficient, inner, slope, power } = negPower;
    const exponent = 1n - power;
    return mkMul([
      coefficient,
      mkDiv(R(1n), mkMul([slope, R(exponent)])),
      mkPow(inner, R(exponent)),
    ]);
  }
  // Rasyonel fonksiyon: kısmi kesirlere ayırıp terim terim integre et.
  if (depth < 4) {
    try {
      const partial = apartNode(node, budget);
      const terms = partial.k === "add" ? partial.terms : [partial];
      if (terms.length > 1 || nodeKey(terms[0]) !== nodeKey(node)) {
        return mkAdd(terms.map((term) => integrateNode(term, varName, budget, depth + 1)));
      }
    } catch {
      // Kısmi kesirler işe yaramadıysa aşağıdaki genel hata yolu çalışır.
    }
  }
  // c * exp / sin / cos / ln tabanlı diğer durumlar
  if (node.k === "mul") {
    const factors = node.factors;
    for (let i = 0; i < factors.length; i += 1) {
      const factor = factors[i];
      if (factor.k === "fn" && (factor.name === "exp" || factor.name === "sin" || factor.name === "cos")) {
        const rest = factors.filter((_, index) => index !== i);
        const restNode = rest.length ? mkMul(rest) : R(1n);
        if (!containsSymbol(restNode, varName)) {
          const inner = factor.args[0];
          const slope = linearSlope(inner, varName);
          if (slope) {
            const coefficient = mkDiv(restNode, slope);
            if (factor.name === "exp") return mkMul([coefficient, factor]);
            if (factor.name === "sin") return mkMul([coefficient, mkMul([R(-1n), mkFn("cos", [inner])])]);
            return mkMul([coefficient, mkFn("sin", [inner])]);
          }
        }
      }
    }
  }
  fail("cas_operation_error", { operation: "integrate" });
}

// c * (a*x + b)^(-m) biçimini tanır (m >= 2 tam sayı).
function negativeLinearPower(node, varName) {
  const parts = quotientParts(node);
  if (!parts) return null;
  if (containsSymbol(parts.numerator, varName)) return null;
  const den = parts.denominator;
  if (den.k !== "pow") return null;
  const power = ratOfNode(den.exp);
  if (!power || !ratIsInteger(power) || power.n < 2n || power.n > 64n) return null;
  const slope = linearSlope(den.base, varName);
  if (!slope) return null;
  const poly = polyUnivariate(nodeToPoly(den.base, [varName]), varName);
  if (!poly || poly.length > 2) return null;
  const constant = poly[0];
  const inner = mkAdd([mkMul([slope, S(varName)]), R(constant.n, constant.d)]);
  return { coefficient: parts.numerator, inner, slope, power: power.n };
}

function linearSlope(node, varName) {
  const poly = nodeToPoly(node, [varName]);
  if (!poly) return null;
  const coefficients = polyUnivariate(poly, varName);
  if (!coefficients || coefficients.length > 2) return null;
  const slope = coefficients.length === 2 ? coefficients[1] : ZERO_RAT;
  if (slope.n === 0n) return null;
  return R(slope.n, slope.d);
}

function linearIn(node, varName) {
  if (node.k === "fn" && node.args.length === 1) {
    const innerNode = node.args[0];
    const slope = linearSlope(innerNode, varName);
    if (slope) return { inner: innerNode, slope, innerNode };
  }
  return null;
}

// Bir ifadeyi "pay / payda" biçimine ayırır: negatif üslü çarpanlar paydaya
// gider. Bölme işlemleri mkDiv tarafından mkMul + negatif üs olarak
// normalize edildiği için hem "mul" hem tek başına "pow" biçimi desteklenir.
function quotientParts(node) {
  if (node.k === "pow") {
    const exp = ratOfNode(node.exp);
    if (!exp || !ratIsInteger(exp) || exp.n >= 0n) return null;
    return { numerator: R(1n), denominator: mkPow(node.base, R(-exp.n)) };
  }
  if (node.k !== "mul") return null;
  let numerator = R(1n);
  let denominator = R(1n);
  let hasDenominator = false;
  for (const factor of node.factors) {
    if (factor.k === "rat") {
      numerator = mkMul([numerator, factor]);
      continue;
    }
    if (factor.k === "pow") {
      const exp = ratOfNode(factor.exp);
      if (!exp) return null;
      if (exp.n < 0n) {
        hasDenominator = true;
        denominator = mkMul([denominator, mkPow(factor.base, R(-exp.n, exp.d))]);
      } else {
        numerator = mkMul([numerator, factor]);
      }
      continue;
    }
    numerator = mkMul([numerator, factor]);
  }
  if (!hasDenominator) return null;
  return { numerator, denominator };
}

function reciprocalLinear(node, varName) {
  const parts = quotientParts(node);
  if (!parts) return null;
  const { numerator, denominator } = parts;
  if (containsSymbol(numerator, varName)) return null;
  const slope = linearSlope(denominator, varName);
  if (!slope) return null;
  const innerPoly = polyUnivariate(nodeToPoly(denominator, [varName]), varName);
  if (!innerPoly || innerPoly.length > 2) return null;
  const constant = innerPoly[0];
  const innerNode = mkAdd([mkMul([slope, S(varName)]), R(constant.n, constant.d)]);
  return { numerator, slope, innerNode };
}

function atanForm(node, varName) {
  const parts = quotientParts(node);
  if (!parts) return null;
  const { numerator, denominator } = parts;
  if (containsSymbol(numerator, varName)) return null;
  const poly = polyUnivariate(nodeToPoly(denominator, [varName]), varName);
  if (!poly || poly.length !== 3 || poly[1].n !== 0n) return null;
  const c = poly[0];
  const a = poly[2];
  if (ratCompare(c, ZERO_RAT) <= 0 || ratCompare(a, ZERO_RAT) <= 0) return null;
  const ratio = ratDiv(c, a);
  const sqrtNum = perfectRoot(ratio.n, 2n);
  const sqrtDen = perfectRoot(ratio.d, 2n);
  if (sqrtNum === null || sqrtDen === null) return null;
  return { numerator, a: R(sqrtNum, sqrtDen) };
}

function differentiate(node, varName, order = 1, budget = null) {
  if (!Number.isInteger(order) || order < 1 || order > MAX_CAS_SERIES_ORDER) {
    fail("cas_order_range", { maximum: MAX_CAS_SERIES_ORDER });
  }
  let result = node;
  for (let i = 0; i < order; i += 1) result = diffNode(result, varName, budget);
  return simplifyNode(expandNodeSmart(result, budget), budget);
}

function integrate(node, varName, budget = null) {
  const antiderivative = integrateNode(node, varName, budget);
  return simplifyNode(expandNodeSmart(antiderivative, budget), budget);
}

// ---------------------------------------------------------------------------
// Denklem çözme
// ---------------------------------------------------------------------------

function splitTopLevel(text, separator) {
  const parts = [];
  let depth = 0;
  let start = 0;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (ch === "(" || ch === "[") depth += 1;
    else if (ch === ")" || ch === "]") depth -= 1;
    else if (ch === separator && depth === 0) {
      parts.push({ text: text.slice(start, i), index: i });
      start = i + 1;
    }
  }
  parts.push({ text: text.slice(start), index: start });
  return parts;
}

function findTopLevelEquals(text) {
  const positions = [];
  let depth = 0;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (ch === "(" || ch === "[") depth += 1;
    else if (ch === ")" || ch === "]") depth -= 1;
    else if (ch === "=" && depth === 0) {
      if (text[i + 1] === "=" || text[i - 1] === "=" || text[i - 1] === ":" || text[i - 1] === "!" || text[i - 1] === "<" || text[i - 1] === ">") continue;
      positions.push(i);
    }
  }
  return positions;
}

function solveEquationNodes(lhs, rhs, varName, budget = null) {
  tick(budget);
  const difference = mkSub(lhs, rhs);
  const symbols = [...freeSymbols(difference)].sort();
  let variable = varName;
  if (!variable) {
    if (symbols.length === 0) return [];
    if (symbols.length > 1) fail("cas_operation_error", { operation: "solve" });
    variable = symbols[0];
  }
  if (symbols.some((name) => name !== variable)) {
    fail("cas_operation_error", { operation: "solve" });
  }
  let rational = nodeToRational(difference, [variable], budget);
  if (!rational) {
    // a^(b*x + c) = d biçimindeki üstel denklemler.
    const exponential = solveExponential(difference, variable, budget);
    if (exponential) return exponential;
    fail("cas_operation_error", { operation: "solve" });
  }
  const numArr = polyUnivariate(rational.num, variable);
  const denArr = polyUnivariate(rational.den, variable);
  if (!numArr) fail("cas_operation_error", { operation: "solve" });
  const trimmed = trimPoly(numArr);
  if (trimmed.length === 1 && trimmed[0].n === 0n) return []; // özdeşlik
  if (trimmed.length === 1) return []; // çelişki
  const roots = [];
  const seen = new Set();
  const addRoot = (node) => {
    const key = nodeKey(node);
    if (seen.has(key)) return;
    if (denArr && denArr.length > 1) {
      const denValue = polyEvalRat(denArr, rootRatValue(node));
      if (denValue && denValue.n === 0n) return;
    }
    seen.add(key);
    roots.push(node);
  };
  const remaining = solvePolynomial(trimmed, variable, budget, addRoot);
  void remaining;
  if (!roots.length) return [];
  // Sıralama: gerçek kökler küçükten büyüğe, sonra pozitif sanal kısımlı
  // karmaşık kökler, en son negatif sanal kısımlı kökler.
  const withInfo = roots.map((node) => ({ node, info: classifyRoot(node) }));
  withInfo.sort((a, b) => {
    if (a.info.kind !== b.info.kind) return a.info.kind - b.info.kind;
    if (a.info.kind === 0) {
      if (a.info.real !== null && b.info.real !== null) {
        const cmp = ratCompare(a.info.real, b.info.real);
        if (cmp !== 0) return cmp;
      }
      const sa = nodeToString(a.node);
      const sb = nodeToString(b.node);
      return sa < sb ? -1 : sa > sb ? 1 : 0;
    }
    if (a.info.imagSign !== b.info.imagSign) return b.info.imagSign - a.info.imagSign;
    const sa = nodeToString(a.node);
    const sb = nodeToString(b.node);
    return sa < sb ? -1 : sa > sb ? 1 : 0;
  });
  return withInfo.map((entry) => entry.node);
}

// a^(b*x + c) = d denklemini çözer: x = (ln(d)/ln(a) - c) / b.
// `difference` = sol - sağ farkıdır; içinden tabanı sabit, üssü x'te doğrusal
// olan tek bir kuvvet terimi ayıklanır.
function solveExponential(difference, variable, budget = null) {
  const terms = difference.k === "add" ? difference.terms : [difference];
  const powerTerms = [];
  const restTerms = [];
  for (const term of terms) {
    const { coeff, rest } = splitCoeff(term);
    if (rest && rest.k === "pow" && !containsSymbol(rest.base, variable) &&
        containsSymbol(rest.exp, variable)) {
      powerTerms.push({ coeff, power: rest });
    } else {
      restTerms.push(term);
    }
  }
  if (powerTerms.length !== 1) return null;
  const { coeff, power } = powerTerms[0];
  const restNode = restTerms.length ? mkAdd(restTerms) : R(0n);
  if (containsSymbol(restNode, variable)) return null;
  const constant = mkDiv(mkMul([R(-1n), restNode]), R(coeff.n, coeff.d));
  const slope = linearSlope(power.exp, variable);
  if (!slope) return null;
  const poly = polyUnivariate(nodeToPoly(power.exp, [variable]), variable);
  if (!poly || poly.length > 2) return null;
  const shift = poly[0];
  const ratio = logRatioNode(constant, power.base);
  const numerator = mkSub(simplifyNode(ratio, budget), R(shift.n, shift.d));
  return [simplifyNode(mkDiv(numerator, slope), budget)];
}

// ln(a)/ln(b): rasyonel ise tam kuvveti döndürür (ln(8)/ln(2) = 3).
function logRatioNode(numeratorNode, denominatorNode) {
  const a = rationalValueOf(numeratorNode);
  const b = rationalValueOf(denominatorNode);
  if (a && b) {
    const exponent = rationalLog(a, b);
    if (exponent) return R(exponent.n, exponent.d);
  }
  return mkDiv(mkFn("ln", [numeratorNode]), mkFn("ln", [denominatorNode]));
}

function rootRatValue(node) {
  const value = rationalValueOf(node);
  return value ?? ZERO_RAT;
}

function rationalValueOf(node) {
  switch (node.k) {
    case "rat": return { n: node.n, d: node.d };
    case "add": {
      let sum = ZERO_RAT;
      for (const term of node.terms) {
        const value = rationalValueOf(term);
        if (!value) return null;
        sum = ratAdd(sum, value);
      }
      return sum;
    }
    case "mul": {
      let product = ONE_RAT;
      for (const factor of node.factors) {
        const value = rationalValueOf(factor);
        if (!value) return null;
        product = ratMul(product, value);
      }
      return product;
    }
    case "pow": {
      const base = rationalValueOf(node.base);
      const exp = rationalValueOf(node.exp);
      if (!base || !exp || !ratIsInteger(exp)) return null;
      if (exp.n < -64n || exp.n > 64n) return null;
      return ratPowInt(base, exp.n);
    }
    default: return null;
  }
}

function classifyRoot(node) {
  // i içeren karmaşık kökleri reel/sanal kısımlarına göre sınıflandırır.
  const symbols = freeSymbols(node);
  const hasI = containsConst(node, "i");
  if (!hasI) {
    return { kind: 0, real: rationalValueOf(node), imagSign: 0 };
  }
  // i katsayısını bul: node'u i'nin polinomu olarak yaz.
  const parts = splitComplex(node);
  return { kind: 1, real: parts.real, imagSign: parts.imagSign };
}

function containsConst(node, name) {
  switch (node.k) {
    case "const": return node.name === name;
    case "add": return node.terms.some((term) => containsConst(term, name));
    case "mul": return node.factors.some((factor) => containsConst(factor, name));
    case "pow": return containsConst(node.base, name) || containsConst(node.exp, name);
    case "fn": return node.args.some((arg) => containsConst(arg, name));
    default: return false;
  }
}

function splitComplex(node) {
  // Düğümü a + b*i (a, b rasyonel) olarak ayırır; ayrılamazsa null.
  const real = rationalValueOf(node);
  if (real) return { real, imagSign: 0 };
  // Toplamlardaki i'li terimleri topla.
  const terms = node.k === "add" ? node.terms : [node];
  let realSum = ZERO_RAT;
  let imagSum = ZERO_RAT;
  for (const term of terms) {
    const withoutI = removeI(term);
    if (!withoutI) return { real: null, imagSign: 0 };
    if (withoutI.isImag) imagSum = ratAdd(imagSum, withoutI.value);
    else realSum = ratAdd(realSum, withoutI.value);
  }
  return { real: realSum, imagSign: imagSum.n > 0n ? 1 : imagSum.n < 0n ? -1 : 0 };
}

function removeI(node) {
  // node = rasyonel * i^k (k ∈ {0,1}) ise {value, isImag}; değilse null.
  if (node.k === "const" && node.name === "i") return { value: ONE_RAT, isImag: true };
  if (node.k === "mul") {
    let coeff = ONE_RAT;
    let isImag = false;
    for (const factor of node.factors) {
      if (factor.k === "rat") {
        coeff = ratMul(coeff, { n: factor.n, d: factor.d });
      } else if (factor.k === "const" && factor.name === "i") {
        if (isImag) return null;
        isImag = true;
      } else {
        const value = rationalValueOf(factor);
        if (!value) return null;
        coeff = ratMul(coeff, value);
      }
    }
    return { value: coeff, isImag };
  }
  const value = rationalValueOf(node);
  return value ? { value, isImag: false } : null;
}

function solvePolynomial(coefficients, varName, budget, addRoot) {
  let poly = trimPoly(coefficients);
  let guard = 0;
  while (poly.length > 1 && guard < 64) {
    guard += 1;
    tick(budget);
    if (poly[0].n === 0n) {
      addRoot(R(0n));
      poly = trimPoly(poly.slice(1));
      continue;
    }
    const candidates = rationalRootCandidates(poly);
    let found = null;
    for (const candidate of candidates) {
      if (polyEvalRat(poly, candidate).n === 0n) {
        found = candidate;
        break;
      }
    }
    if (!found) break;
    addRoot(R(found.n, found.d));
    const { quotient, remainder } = polyDivideByLinear(poly, found);
    if (remainder.n !== 0n) break;
    poly = quotient;
  }
  if (poly.length === 2) {
    addRoot(R(-poly[0].n, poly[1].n));
    return poly;
  }
  if (poly.length === 3) {
    solveQuadratic(poly, addRoot);
    return poly;
  }
  if (poly.length > 3) {
    // x^n = c biçimi: yalnızca sabit terim ve x^n katsayısı.
    const degree = poly.length - 1;
    const middleNonZero = poly.slice(1, degree).some((coeff) => coeff.n !== 0n);
    if (!middleNonZero && degree <= 8 && [3, 4, 5, 6, 7, 8].includes(degree)) {
      solveBinomial(poly[degree], poly[0], degree, addRoot);
      return poly;
    }
    fail("cas_operation_error", { operation: "solve" });
  }
  return poly;
}

function solveQuadratic(coefficients, addRoot) {
  const [c, b, a] = coefficients;
  const discriminant = ratSub(ratMul(b, b), ratMul(R(4n), ratMul(a, c)));
  const twoA = ratMul(R(2n), a);
  if (discriminant.n === 0n) {
    addRoot(R(...Object.values(ratDiv(ratNeg(b), twoA))));
    return;
  }
  const negative = discriminant.n < 0n;
  const positive = negative ? ratNeg(discriminant) : discriminant;
  const numerator = positive.n * positive.d;
  let squareFactor = 1n;
  let squareFree = numerator;
  for (let f = 2n; f * f <= squareFree && f <= 100000n; f += 1n) {
    while (squareFree % (f * f) === 0n) {
      squareFree /= f * f;
      squareFactor *= f;
    }
  }
  const sqrtCoefficient = ratDiv({ n: squareFactor, d: positive.d }, twoA);
  const realPart = ratDiv(ratNeg(b), twoA);
  const radical = sqrtNode(squareFree);
  const makeRoot = (sign) => {
    const radicalTerm = ratIsOne(sqrtCoefficient)
      ? radical
      : mkMul([R(sqrtCoefficient.n, sqrtCoefficient.d), radical]);
    const signed = sign < 0 ? mkMul([R(-1n), radicalTerm]) : radicalTerm;
    if (negative) {
      const imaginary = mkMul([C("i"), signed]);
      return ratIsZero(realPart) ? imaginary : mkAdd([R(realPart.n, realPart.d), imaginary]);
    }
    return ratIsZero(realPart) ? signed : mkAdd([R(realPart.n, realPart.d), signed]);
  };
  addRoot(makeRoot(1));
  addRoot(makeRoot(-1));
}

function solveBinomial(leading, constant, degree, addRoot) {
  const ratio = ratDiv(ratNeg(constant), leading);
  const n = BigInt(degree);
  // k = -c/a; k = 0 ise kök 0 (çok katlı, tek kök).
  if (ratio.n === 0n) {
    addRoot(R(0n));
    return;
  }
  const negative = ratio.n < 0n;
  const magnitude = { n: negative ? -ratio.n : ratio.n, d: ratio.d };
  const rootNum = perfectRoot(magnitude.n, n);
  const rootDen = perfectRoot(magnitude.d, n);
  let realRoot;
  if (rootNum !== null && rootDen !== null) {
    const value = ratPowInt({ n: rootNum, d: rootDen }, 1n);
    realRoot = R(negative ? -value.n : value.n, value.d);
  } else {
    const base = R(magnitude.n, magnitude.d);
    const radical = mkPow(base, R(1n, n));
    realRoot = negative ? mkMul([R(-1n), radical]) : radical;
  }
  if (![3, 4, 6, 8].includes(degree)) fail("cas_operation_error", { operation: "solve" });
  for (let m = 0; m < degree; m += 1) {
    const angleNumerator = 2n * BigInt(m);
    const angleDenominator = BigInt(degree);
    const angle = ratDiv({ n: angleNumerator, d: 1n }, { n: angleDenominator, d: 1n });
    const scaled = ratMul(angle, R(12n));
    if (!ratIsInteger(scaled)) fail("cas_operation_error", { operation: "solve" });
    const k = Number(((scaled.n % 24n) + 24n) % 24n);
    const [sinNode, cosNode] = trigTable(k);
    const realPart = mkMul([cosNode, realRoot]);
    const imagPart = mkMul([C("i"), mkMul([sinNode, realRoot])]);
    const root = (cosNode.k === "rat" && cosNode.n === 0n)
      ? imagPart
      : (sinNode.k === "rat" && sinNode.n === 0n)
        ? realPart
        : mkAdd([realPart, imagPart]);
    addRoot(root);
  }
}

function solveCall(args, budget = null) {
  if (args.length < 1 || args.length > 2) fail("cas_function_arguments", { function: "solve" });
  const first = args[0];
  let lhs;
  let rhs;
  if (first.k === "fn" && first.name === "solve") fail("cas_operation_error", { operation: "solve" });
  // Denklem argümanı: ayrıştırma sırasında '=' içeren ifade denlem düğümü
  // olarak gelir (bkz. parseCasEquationNode).
  if (first.k === "equation") {
    lhs = first.lhs;
    rhs = first.rhs;
  } else {
    lhs = first;
    rhs = R(0n);
  }
  let variable = null;
  if (args.length === 2) {
    if (args[1].k !== "sym") fail("cas_operation_error", { operation: "solve" });
    variable = args[1].name;
  }
  const roots = solveEquationNodes(lhs, rhs, variable, budget);
  return `[${roots.map((root) => nodeToString(root)).join(", ")}]`;
}

// ---------------------------------------------------------------------------
// Seri, limit, analiz
// ---------------------------------------------------------------------------

function seriesNode(node, varName, pointNode, order, budget = null) {
  if (!Number.isInteger(order) || order < 1 || order > MAX_CAS_SERIES_ORDER) {
    fail("cas_order_range", { maximum: MAX_CAS_SERIES_ORDER });
  }
  const pointRat = ratOfNode(pointNode);
  const terms = [];
  let derivative = node;
  for (let k = 0; k < order; k += 1) {
    tick(budget);
    if (k > 0) derivative = diffNode(derivative, varName, budget);
    const value = simplifyTree(subsNode(derivative, varName, pointNode), budget);
    if (containsSymbol(value, varName)) fail("cas_operation_error", { operation: "series" });
    if (value.k === "rat" && value.n === 0n) continue;
    let coefficient = value;
    if (k > 1) {
      let factorial = 1n;
      for (let i = 2n; i <= BigInt(k); i += 1n) factorial *= i;
      coefficient = mkDiv(coefficient, R(factorial));
    }
    const power = k === 0 ? R(1n) : mkPow(mkAdd([S(varName), mkMul([R(-1n), pointNode])]), R(k));
    terms.push({ k, term: k === 0 ? coefficient : mkMul([coefficient, power]) });
  }
  const ascending = terms.map(({ term }) => term);
  let text = "";
  ascending.forEach((term, index) => {
    const { negative, body } = splitSign(term);
    const bodyText = nodeToString(body);
    if (index === 0) text += (negative ? "-" : "") + bodyText;
    else text += (negative ? " - " : " + ") + bodyText;
  });
  if (!text) text = "0";
  const pointText = pointRat && pointRat.n === 0n ? "x" : `(${nodeToString(mkSub(S(varName), pointNode))})`;
  const variableText = pointRat && pointRat.n === 0n ? varName : `(${nodeToString(mkSub(S(varName), pointNode))})`;
  void pointText;
  return `${text} + O(${variableText}^${order})`;
}

// "oo" / "-oo" sabitlerini tanır (sympy'deki sonsuzluk karşılığı).
function infinityKind(node) {
  if (node.k === "const" && node.name === "oo") return "oo";
  if (node.k === "mul" && node.factors.length === 2) {
    const [first, second] = node.factors;
    const negativeRat = (value) => value.k === "rat" && value.n === -1n && value.d === 1n;
    if (negativeRat(first) && second.k === "const" && second.name === "oo") return "-oo";
    if (negativeRat(second) && first.k === "const" && first.name === "oo") return "-oo";
  }
  return null;
}

function limitNode(node, varName, pointNode, direction, budget = null) {
  if (direction !== "+" && direction !== "-") fail("cas_invalid_direction");
  const kind = infinityKind(pointNode);
  const isPlusInfinity = kind === "oo";
  const isMinusInfinity = kind === "-oo";
  if (isPlusInfinity || isMinusInfinity) {
    const t = S("__t");
    const substituted = subsNode(node, varName, mkDiv(R(1n), t));
    const result = limitAtZero(substituted, t.name, "+", budget);
    if (isMinusInfinity && result.infinite && result.oddPower) {
      return { value: result.sign > 0 ? "-oo" : "oo", infinite: true, oddPower: true };
    }
    if (isMinusInfinity && result.infinite) {
      return { value: result.sign > 0 ? "oo" : "-oo", infinite: true, oddPower: false };
    }
    return result;
  }
  const result = limitAtZero(node, varName, direction, budget, pointNode);
  return result;
}

function finiteLimit(text) {
  return { value: text, infinite: false, oddPower: false, finite: true };
}

function firstNonZeroIndex(coefficients) {
  for (let index = 0; index < coefficients.length; index += 1) {
    if (coefficients[index].n !== 0n) return index;
  }
  return -1;
}

function firstNonZero(series) {
  for (const entry of series) {
    if (!(entry.value.k === "rat" && entry.value.n === 0n)) return entry;
  }
  return null;
}

function limitAtZero(node, varName, direction, budget = null, pointNode = null) {
  // pointNode verilirse x = point + t dönüşümü uygulanır.
  let target = node;
  let name = varName;
  if (pointNode) {
    const t = S("__t");
    target = subsNode(node, varName, mkAdd([pointNode, t]));
    name = t.name;
  }
  // 1) Doğrudan yerine koyma: tanımsızlık (0^-1, 0/0) yakalanırsa seri yoluna geç.
  try {
    const direct = simplifyTree(subsNode(target, name, R(0n)), budget);
    if (!containsSymbol(direct, name) && direct.k !== "fn") {
      const value = rationalValueOf(direct);
      return finiteLimit(value ? ratToString(value) : nodeToString(direct));
    }
  } catch (error) {
    const ignorable = error instanceof CalcError &&
      (error.code === "zero_power" || error.code === "division_zero");
    if (!ignorable) throw error;
  }
  // 2a) Rasyonel fonksiyon: pay ve paydanın en düşük dereceli terimleri
  //     Laurent baş terimini verir (kutup ve kaldırılabilir tekillikler dahil).
  const rational = nodeToRational(target, [name], budget);
  if (rational) {
    const numArr = polyUnivariate(rational.num, name);
    const denArr = polyUnivariate(rational.den, name);
    if (numArr && denArr) {
      const numIndex = firstNonZeroIndex(numArr);
      const denIndex = firstNonZeroIndex(denArr);
      if (numIndex < 0) return finiteLimit("0");
      if (denIndex >= 0) {
        const power = numIndex - denIndex;
        const ratioRat = ratDiv(numArr[numIndex], denArr[denIndex]);
        if (power > 0) return finiteLimit("0");
        if (power === 0) return finiteLimit(ratToString(ratioRat));
        const odd = Math.abs(power) % 2 === 1;
        const positive = ratioRat.n > 0n;
        const effectiveSign = odd && direction === "-" ? !positive : positive;
        return {
          value: effectiveSign ? "oo" : "-oo",
          infinite: true,
          oddPower: odd,
          sign: effectiveSign ? 1 : -1,
        };
      }
    }
  }
  // 2b) Pay/payda ayrımı: her iki tarafın Taylor serisinin ilk sıfır olmayan
  //     terimi limiti belirler (aşkın fonksiyonlarda).
  const parts = quotientParts(target);
  const numerator = parts ? parts.numerator : target;
  const denominator = parts ? parts.denominator : R(1n);
  try {
    const numFirst = firstNonZero(taylorCoefficients(numerator, name, 4, budget));
    const denFirst = parts ? firstNonZero(taylorCoefficients(denominator, name, 4, budget)) : { k: 0, value: R(1n) };
    if (!numFirst) return finiteLimit("0");
    if (denFirst) {
      const power = numFirst.k - denFirst.k;
      const ratio = simplifyNode(mkDiv(numFirst.value, denFirst.value), budget);
      const ratioValue = rationalValueOf(ratio);
      if (power > 0) return finiteLimit("0");
      if (power === 0) {
        if (ratioValue) return finiteLimit(ratToString(ratioValue));
        // tan(pi/2) gibi tanımsız sabit fonksiyonlar limit değildir.
        if (ratio.k === "fn") fail("cas_operation_error", { operation: "limit" });
        if (!containsSymbol(ratio, name)) return finiteLimit(nodeToString(ratio));
      }
      // Sonsuz limit: işaret katsayıdan, tek/çift kuvvet yön seçimini belirler.
      const sign = ratioValue ? (ratioValue.n < 0n ? -1 : 1) : 1;
      const odd = Math.abs(power) % 2 === 1;
      const effectiveSign = odd && direction === "-" ? -sign : sign;
      return {
        value: effectiveSign > 0 ? "oo" : "-oo",
        infinite: true,
        oddPower: odd,
        sign: effectiveSign,
      };
    }
  } catch (error) {
    if (!(error instanceof CalcError && error.code === "cas_operation_error")) throw error;
  }
  // 3) Kutup derecesi: t^m * ifade ile düzenli hale getirip seri al.
  for (let m = 0; m <= 8; m += 1) {
    const factor = m === 0 ? R(1n) : mkPow(S(name), R(m));
    const product = mkMul([factor, target]);
    try {
      const coefficients = taylorCoefficients(product, name, 3, budget);
      const first = firstNonZero(coefficients);
      if (!first) return finiteLimit("0");
      const power = first.k - m;
      const coeffValue = rationalValueOf(first.value);
      if (power > 0) return finiteLimit("0");
      if (power === 0) {
        if (coeffValue) return finiteLimit(ratToString(coeffValue));
        // tan(pi/2) gibi tanımsız sabit fonksiyonlar limit değildir.
        if (first.value.k === "fn") break;
        return finiteLimit(nodeToString(first.value));
      }
      const sign = coeffValue ? (coeffValue.n < 0n ? -1 : 1) : 1;
      const odd = Math.abs(power) % 2 === 1;
      const effectiveSign = odd && direction === "-" ? -sign : sign;
      return {
        value: effectiveSign > 0 ? "oo" : "-oo",
        infinite: true,
        oddPower: odd,
        sign: effectiveSign,
      };
    } catch (error) {
      if (error instanceof CalcError && error.code === "cas_operation_error") continue;
      throw error;
    }
  }
  fail("cas_operation_error", { operation: "limit" });
}

function taylorCoefficients(node, varName, count, budget = null) {
  const result = [];
  let derivative = node;
  for (let k = 0; k < count; k += 1) {
    tick(budget);
    if (k > 0) derivative = diffNode(derivative, varName, budget);
    let value;
    try {
      value = simplifyTree(subsNode(derivative, varName, R(0n)), budget);
    } catch {
      fail("cas_operation_error", { operation: "limit" });
    }
    if (containsSymbol(value, varName)) fail("cas_operation_error", { operation: "limit" });
    let coefficient = value;
    if (k > 1) {
      let factorial = 1n;
      for (let i = 2n; i <= BigInt(k); i += 1n) factorial *= i;
      coefficient = mkDiv(coefficient, R(factorial));
    }
    result.push({ k, value: coefficient });
  }
  return result;
}

function analyzeNode(node, budget = null) {
  const report = {};
  const original = nodeToString(node);
  report.expression = original;
  try {
    const simplified = simplifyNode(expandNodeSmart(node, budget), budget);
    report.simplified = nodeToString(simplified);
    report.expanded = nodeToString(expandNodeSmart(node, budget));
    report.factored = nodeToString(factorNode(node, budget));
    const symbols = [...freeSymbols(node)].sort();
    report.variables = symbols.length ? `(${symbols.join(", ")})` : "()";
    if (symbols.length === 1) {
      const varName = symbols[0];
      const derivatives = {};
      try { derivatives[varName] = nodeToString(differentiate(node, varName, 1, budget)); } catch { /* yok say */ }
      if (Object.keys(derivatives).length) {
        report.derivatives = Object.entries(derivatives).map(([k, v]) => `${k}: ${v}`).join(", ");
      }
      try { report.integrals = `${varName}: ${nodeToString(integrate(node, varName, budget))}`; } catch { /* yok say */ }
      try {
        const solutions = solveEquationNodes(node, R(0n), varName, budget);
        report.solutions = `[${solutions.map((root) => nodeToString(root)).join(", ")}]`;
      } catch { /* yok say */ }
      try {
        report.series = seriesNode(node, varName, R(0n), 6, budget);
      } catch { /* yok say */ }
    }
  } catch {
    // Analiz en iyi çaba raporudur; başarısız alanlar atlanır.
  }
  return report;
}

function formatReport(report) {
  return Object.entries(report).map(([key, value]) => `${key}: ${value}`).join("\n");
}

// ---------------------------------------------------------------------------
// Ayrıştırıcı (Pratt)
// ---------------------------------------------------------------------------

const CAS_PRECEDENCE = {
  "=": 0, "|": 1, "^^": 2, "&": 3, "<<": 4, ">>": 4, "+": 5, "-": 5,
  "*": 6, "*u": 6, "/": 6, "//": 6, "%": 6,
  "u-": 7, "u+": 7, "bnot": 7, "**": 8, sqrt: 9,
};

const CAS_MATH_FUNCTIONS = new Set([
  "sin", "cos", "tan", "asin", "acos", "atan", "atan2", "sinh", "cosh", "tanh",
  "exp", "ln", "log", "log2", "log10", "sqrt", "cbrt", "abs", "sign", "floor",
  "ceil", "round", "trunc", "factorial", "ncr", "npr", "binomial", "gcd", "lcm",
  "min", "max", "re", "im", "arg", "conjugate",
]);

const CAS_OPERATIONS = new Set([
  "solve", "solveset", "expand", "factor", "factor_terms", "simplify", "cancel",
  "apart", "trigsimp", "diff", "derivative", "integrate", "limit", "series", "subs",
  "analyze", "nsolve", "nonlinsolve",
]);

const CAS_DISPLAY_FUNCTIONS = new Set([
  "to_binary", "to_hex", "to_octal", "bytes_to_hex", "popcount", "trailing_zeros",
  "ctz", "xor", "bin2int", "to_signed", "twos_complement",
]);

const CAS_ALL_FUNCTIONS = new Set([...CAS_MATH_FUNCTIONS, ...CAS_OPERATIONS, ...CAS_DISPLAY_FUNCTIONS]);

const TRANSFORM_OPERATIONS = new Set([
  "solve", "solveset", "expand", "factor", "factor_terms", "simplify", "cancel",
  "apart", "trigsimp", "diff", "derivative", "integrate", "limit", "series", "subs",
  "analyze", "nsolve", "nonlinsolve",
]);

class CasParser {
  constructor(tokens, scope, budget) {
    this.tokens = tokens;
    this.pos = 0;
    this.scope = scope;
    this.budget = budget;
  }

  peek() {
    return this.tokens[this.pos];
  }

  next() {
    return this.tokens[this.pos++];
  }

  expect(type, value = null) {
    const token = this.next();
    if (!token || token.type !== type || (value !== null && token.value !== value)) {
      fail("invalid_expression", token ? { position: token.position } : undefined);
    }
    return token;
  }

  parseExpression(minPrec = 0) {
    let left = this.parsePrefix();
    for (;;) {
      const token = this.peek();
      if (!token) break;
      if (token.type === TokenType.FACTORIAL) {
        this.next();
        left = mkFn("factorial", [left]);
        continue;
      }
      if (token.type === TokenType.PERCENT) {
        this.next();
        left = mkMul([left, R(1n, 100n)]);
        continue;
      }
      if (token.type === TokenType.DEGREE) {
        this.next();
        left = mkMul([left, mkDiv(C("pi"), R(180n))]);
        continue;
      }
      if (token.type !== TokenType.OPERATOR) break;
      const op = String(token.value);
      const prec = CAS_PRECEDENCE[op];
      if (prec === undefined || prec < minPrec) break;
      this.next();
      const rightAssoc = op === "**" || op === "=";
      const right = this.parseExpression(rightAssoc ? prec : prec + 1);
      left = this.applyBinary(op, left, right);
    }
    return left;
  }

  applyBinary(op, left, right) {
    switch (op) {
      case "+": return mkAdd([left, right]);
      case "-": return mkAdd([left, mkMul([R(-1n), right])]);
      case "*": case "*u": return mkMul([left, right]);
      case "/": return mkDiv(left, right);
      // "a = b" denklemi "a - b" olarak kodlanır (kök arama / analiz için).
      case "=": return mkAdd([left, mkMul([R(-1n), right])]);
      case "//": case "%": return integerBinary(op, left, right);
      case "**": return mkPow(left, right);
      case "&": case "|": case "^^": case "<<": case ">>": return bitwiseBinary(op, left, right);
      default: fail("invalid_expression");
    }
  }

  parsePrefix() {
    const token = this.next();
    if (!token) fail("missing_operand");
    switch (token.type) {
      case TokenType.UNARY_MINUS:
        return mkMul([R(-1n), this.parseExpression(7)]);
      case TokenType.UNARY_PLUS:
        return this.parseExpression(7);
      case TokenType.UNARY_SQRT:
        return mkFn("sqrt", [this.parseExpression(9)]);
      case TokenType.NUMBER:
        return R(...Object.values(ratFromDecimalString(token.literal ?? token.value)));
      case TokenType.CONSTANT:
        return this.resolveConstant(String(token.value));
      case TokenType.FUNCTION:
        return this.parseCall(String(token.value), token.position);
      case TokenType.LPAREN: {
        const inner = this.parseExpression(0);
        this.expect(TokenType.RPAREN);
        return inner;
      }
      default:
        fail("invalid_expression", { position: token.position });
    }
  }

  resolveConstant(name) {
    const scope = this.scope;
    // Dizge sabitleri ("-") tokenize öncesi yer tutucu ada çevrilir.
    const stringMatch = /^zzcasstr(\d+)zz$/.exec(name);
    if (stringMatch && scope.strings) {
      const value = scope.strings[Number(stringMatch[1])];
      if (value !== undefined) return { k: "str", value };
    }
    if (scope.values.has(name)) {
      if (scope.depth >= 12) fail("cas_limit", { limit: "değişken açılımı" });
      const text = scope.values.get(name);
      if (typeof text !== "string") fail("cas_invalid_value", { name });
      const nestedScope = { ...scope, depth: scope.depth + 1 };
      const nested = parseCasExpression(text, nestedScope, this.budget);
      return nested;
    }
    if (name === "pi") return C("pi");
    if (name === "oo") return C("oo");
    if (name === "e") return C("e");
    if (name === "tau") return mkMul([R(2n), C("pi")]);
    if (name === "i") return C("i");
    if (name === "deg") return mkDiv(C("pi"), R(180n));
    return S(name);
  }

  parseCall(name, position) {
    this.expect(TokenType.LPAREN);
    const args = [];
    if (this.peek() && this.peek().type === TokenType.RPAREN) {
      this.next();
      return { k: "fn", name, args };
    }
    for (;;) {
      args.push(this.parseExpression(0));
      const token = this.peek();
      if (token && token.type === TokenType.ARGSEP) {
        this.next();
        continue;
      }
      this.expect(TokenType.RPAREN);
      break;
    }
    void position;
    return { k: "fn", name, args };
  }
}

function integerBinary(op, left, right) {
  const a = rationalValueOf(left);
  const b = rationalValueOf(right);
  if (!a || !b || !ratIsInteger(a) || !ratIsInteger(b)) {
    fail("cas_operation_error", { operation: op });
  }
  if (op === "//") {
    if (b.n === 0n) fail("division_zero");
    const quotient = a.n / b.n;
    const remainder = a.n % b.n;
    return R(remainder !== 0n && (a.n < 0n) !== (b.n < 0n) ? quotient - 1n : quotient);
  }
  if (b.n === 0n) fail("division_zero");
  const remainder = a.n % b.n;
  return R(remainder !== 0n && (remainder < 0n) !== (b.n < 0n) ? remainder + b.n : remainder);
}

function bitwiseBinary(op, left, right) {
  const a = rationalValueOf(left);
  const b = rationalValueOf(right);
  if (!a || !b || !ratIsInteger(a) || !ratIsInteger(b)) {
    fail("cas_operation_error", { operation: op });
  }
  let result;
  if (op === "&") result = a.n & b.n;
  else if (op === "|") result = a.n | b.n;
  else if (op === "^^") result = a.n ^ b.n;
  else if (op === "<<") {
    if (b.n < 0n || b.n > 1023n) fail("overflow");
    result = a.n << b.n;
  } else {
    if (b.n < 0n || b.n > 1023n) fail("overflow");
    result = a.n >> b.n;
  }
  return R(result);
}

// CAS dilinde "..." dizge sabitleri vardır (ör. limit(..., "-")). Motorun
// tokenizer'ı dizge tanımadığı için bunlar tokenize öncesinde benzersiz bir
// ada çevrilir; ayrıştırıcı ada bakıp {k:"str"} düğümü üretir.
function maskCasStrings(source) {
  const values = [];
  let text = "";
  let index = 0;
  while (index < source.length) {
    const ch = source[index];
    if (ch === '"') {
      const end = source.indexOf('"', index + 1);
      if (end < 0) fail("invalid_expression", { position: index });
      values.push(source.slice(index + 1, end));
      text += `zzcasstr${values.length - 1}zz`;
      index = end + 1;
      continue;
    }
    text += ch;
    index += 1;
  }
  return { text, values };
}

function parseCasExpression(text, scope, budget = null) {
  const source = String(text).trim();
  if (!source) fail("empty_expression");
  if (source.length > MAX_CAS_EXPRESSION_LENGTH) fail("cas_limit", { limit: MAX_CAS_EXPRESSION_LENGTH });
  const presence = Object.create(null);
  for (const name of scope.values.keys()) presence[name] = 0;
  for (const name of scope.functions.keys()) presence[name] = 0;
  const symbolicFunctions = new Set([...CAS_ALL_FUNCTIONS, ...scope.functions.keys()]);
  const masked = maskCasStrings(source);
  const stringScope = masked.values.length ? { ...scope, strings: masked.values } : scope;
  const tokens = insertImplicitMultiplication(
    tokenize(masked.text, { names: presence, symbolic: true, symbolicFunctions }),
  );
  validateTokens(tokens);
  const parser = new CasParser(tokens, stringScope, budget);
  const node = parser.parseExpression(0);
  if (parser.peek()) fail("invalid_expression", { position: parser.peek().position });
  return node;
}

function parseCasEquation(text, scope, budget = null) {
  const positions = findTopLevelEquals(text);
  if (positions.length === 0) return null;
  if (positions.length > 1) fail("cas_invalid_equation");
  const index = positions[0];
  const lhsText = text.slice(0, index).trim();
  const rhsText = text.slice(index + 1).trim();
  if (!lhsText || !rhsText) fail("cas_invalid_equation");
  return {
    lhs: parseCasExpression(lhsText, scope, budget),
    rhs: parseCasExpression(rhsText, scope, budget),
    lhsText,
    rhsText,
  };
}

// ---------------------------------------------------------------------------
// CAS fonksiyon değerlendirme
// ---------------------------------------------------------------------------

function casScope(session) {
  const values = new Map();
  for (const [name, value] of session.variables) values.set(name, value);
  if (session.ans !== null) values.set("ans", session.ans);
  session.history.forEach((value, index) => values.set(`_${index + 1}`, value));
  if (session.history.length) values.set("_", session.history[session.history.length - 1]);
  const functions = session.casFunctions ?? new Map();
  return { values, functions, depth: 0 };
}

function requireSymbol(node, operation) {
  if (!node || node.k !== "sym") fail("cas_operation_error", { operation });
  return node.name;
}

function evalCasNode(node, scope, budget = null) {
  if (typeof node === "string") return node;
  switch (node.k) {
    case "rat": case "sym": case "const": case "str":
      return node;
    case "add":
      return mkAdd(node.terms.map((term) => evalCasNode(term, scope, budget)));
    case "mul":
      return mkMul(node.factors.map((factor) => evalCasNode(factor, scope, budget)));
    case "pow":
      return mkPow(evalCasNode(node.base, scope, budget), evalCasNode(node.exp, scope, budget));
    case "fn":
      return evalCasCall(node, scope, budget);
    case "equation":
      return node;
    default:
      fail("cas_result_error");
  }
}

function evalCasCall(node, scope, budget = null) {
  const { name, args } = node;
  if (scope.functions.has(name)) {
    const definition = scope.functions.get(name);
    if (args.length !== definition.params.length) {
      fail("cas_function_arguments", { function: name });
    }
    let body = definition.body;
    definition.params.forEach((param, index) => {
      const argNode = evalCasNode(args[index], scope, budget);
      if (typeof argNode === "string") fail("cas_operation_error", { operation: name });
      body = subsNode(body, param, argNode);
    });
    return evalCasNode(body, scope, budget);
  }
  if (TRANSFORM_OPERATIONS.has(name)) {
    const evaluated = args.map((arg) => evalCasNode(arg, scope, budget));
    return applyCasOperation(name, evaluated, scope, budget);
  }
  if (CAS_MATH_FUNCTIONS.has(name) || CAS_DISPLAY_FUNCTIONS.has(name)) {
    const evaluated = args.map((arg) => evalCasNode(arg, scope, budget));
    for (const arg of evaluated) {
      if (typeof arg === "string") fail("cas_operation_error", { operation: name });
    }
    return applyMathFunction(name, evaluated);
  }
  fail("cas_unknown_function", { function: name });
}

function applyMathFunction(name, args) {
  if (name === "binomial") {
    if (args.length !== 2) fail("cas_function_arguments", { function: name });
    return mkFn("ncr", args);
  }
  if (name === "log10") {
    if (args.length !== 1) fail("cas_function_arguments", { function: name });
    return mkFn("log", [args[0], R(10n)]);
  }
  if (name === "re" || name === "im" || name === "arg" || name === "conjugate") {
    if (args.length !== 1) fail("cas_function_arguments", { function: name });
    const value = rationalValueOf(args[0]);
    if (value) {
      if (name === "re") return R(value.n, value.d);
      if (name === "im") return R(0n);
      if (name === "arg") return value.n > 0n ? R(0n) : value.n < 0n ? mkMul([C("pi")]) : R(0n);
      return R(value.n, value.d);
    }
    return { k: "fn", name, args };
  }
  if (CAS_DISPLAY_FUNCTIONS.has(name)) {
    return applyDisplayFunction(name, args);
  }
  if (name === "atan2") {
    if (args.length !== 2) fail("cas_function_arguments", { function: name });
    const y = rationalValueOf(args[0]);
    const x = rationalValueOf(args[1]);
    if (y && x && !ratIsZero(x) && !ratIsZero(y)) {
      return mkFn("atan", [mkDiv(args[0], args[1])]);
    }
    return { k: "fn", name, args };
  }
  const arity = mathArity(name);
  if (args.length < arity[0] || (arity[1] !== null && args.length > arity[1])) {
    fail("cas_function_arguments", { function: name });
  }
  return mkFn(name, args);
}

function mathArity(name) {
  switch (name) {
    case "log": return [1, 2];
    case "min": case "max": case "gcd": case "lcm": return [2, null];
    case "ncr": case "npr": return [2, 2];
    default: return [1, 1];
  }
}

function applyDisplayFunction(name, args) {
  const integers = args.map((arg) => {
    const value = rationalValueOf(arg);
    if (!value || !ratIsInteger(value)) fail("integer_expected");
    return value.n;
  });
  const requireArity = (min, max) => {
    if (args.length < min || (max !== null && args.length > max)) {
      fail("cas_function_arguments", { function: name });
    }
  };
  const signed = (value, radix, prefix) => {
    const negative = value < 0n;
    const magnitude = negative ? -value : value;
    return `${negative ? "-" : ""}${prefix}${magnitude.toString(radix)}`;
  };
  switch (name) {
    case "to_binary": requireArity(1, 1); return signed(integers[0], 2, "0b");
    case "to_hex": requireArity(1, 1); return signed(integers[0], 16, "0x");
    case "to_octal": requireArity(1, 1); return signed(integers[0], 8, "0o");
    case "bytes_to_hex": {
      requireArity(1, 1);
      const n = integers[0];
      if (n < 0n) fail("domain");
      return n.toString(16).padStart(Math.max(1, Math.ceil(n.toString(2).length / 8)) * 2, "0");
    }
    case "popcount": {
      requireArity(1, 1);
      let n = integers[0] < 0n ? -integers[0] : integers[0];
      let count = 0n;
      while (n) { count += n & 1n; n >>= 1n; }
      return R(count);
    }
    case "trailing_zeros": case "ctz": {
      requireArity(1, 1);
      let n = integers[0] < 0n ? -integers[0] : integers[0];
      if (n === 0n) return R(0n);
      let count = 0n;
      while ((n & 1n) === 0n) { count += 1n; n >>= 1n; }
      return R(count);
    }
    case "xor": {
      requireArity(2, 2);
      return R(integers[0] ^ integers[1]);
    }
    case "bin2int": {
      requireArity(1, 1);
      const n = integers[0];
      if (n < 0n || /[^01]/.test(n.toString())) fail("domain");
      return R(BigInt(`0b${n}`));
    }
    case "to_signed": case "twos_complement": {
      requireArity(2, 2);
      const width = Number(integers[1]);
      if (!Number.isInteger(width) || width < 1 || width > 1024) fail("domain");
      const modulus = 1n << BigInt(width);
      if (name === "to_signed") {
        let masked = integers[0] & (modulus - 1n);
        if (masked >= modulus / 2n) masked -= modulus;
        return R(masked);
      }
      return R((-integers[0]) & (modulus - 1n));
    }
    default:
      fail("cas_unknown_function", { function: name });
  }
}

// Bağımsız değişken çıkarımı: açıkça verilmediyse "x" varsa o, yoksa ifadenin
// tek serbest sembolü, o da yoksa "x" (Python tarafındaki _find_variable ile
// aynı varsayılan).
function inferVariable(node) {
  const symbols = [...freeSymbols(node)].sort();
  if (symbols.includes("x")) return "x";
  if (symbols.length === 1) return symbols[0];
  return "x";
}

function variableArg(args, index, operation, fallbackNode) {
  if (args.length > index) return requireSymbol(args[index], operation);
  return inferVariable(fallbackNode);
}

function applyCasOperation(name, args, scope, budget = null) {
  switch (name) {
    case "expand":
      if (args.length !== 1) fail("cas_function_arguments", { function: name });
      return expandNodeSmart(args[0], budget);
    case "factor": case "factor_terms":
      if (args.length !== 1) fail("cas_function_arguments", { function: name });
      return factorNode(args[0], budget);
    case "simplify":
      if (args.length !== 1) fail("cas_function_arguments", { function: name });
      return simplifyNode(args[0], budget);
    case "cancel":
      if (args.length !== 1) fail("cas_function_arguments", { function: name });
      return cancelNode(args[0], budget);
    case "apart":
      if (args.length < 1 || args.length > 2) fail("cas_function_arguments", { function: name });
      return apartNode(args[0], budget);
    case "trigsimp":
      if (args.length !== 1) fail("cas_function_arguments", { function: name });
      return trigsimpNode(args[0], budget);
    case "diff": case "derivative": {
      if (args.length < 1 || args.length > 3) fail("cas_function_arguments", { function: name });
      // diff(expr) / diff(expr, x) / diff(expr, x, n) / diff(expr, n)
      const secondIsNumber = args.length >= 2 && args[1].k === "rat" &&
        ratIsInteger({ n: args[1].n, d: args[1].d });
      const varName = secondIsNumber ? inferVariable(args[0]) : variableArg(args, 1, "differentiate", args[0]);
      const orderNode = args.length === 3 ? args[2] : secondIsNumber ? args[1] : null;
      const order = orderNode ? rationalValueOf(orderNode) : ONE_RAT;
      if (!order || !ratIsInteger(order)) fail("cas_order_range", { maximum: MAX_CAS_SERIES_ORDER });
      return differentiate(args[0], varName, Number(order.n), budget);
    }
    case "integrate": {
      if (args.length < 1 || args.length > 4) fail("cas_function_arguments", { function: name });
      const varName = variableArg(args, 1, "integrate", args[0]);
      const antiderivative = integrateNode(args[0], varName, budget);
      if (args.length <= 2) return simplifyNode(expandNodeSmart(antiderivative, budget), budget);
      if (args.length === 4) {
        const upper = simplifyTree(subsNode(antiderivative, varName, args[2]), budget);
        const lower = simplifyTree(subsNode(antiderivative, varName, args[3]), budget);
        return simplifyNode(mkSub(upper, lower), budget);
      }
      fail("cas_function_arguments", { function: name });
    }
    case "solve": case "solveset": case "nonlinsolve": {
      return solveCall(args, budget);
    }
    case "nsolve": {
      if (args.length < 2 || args.length > 3) fail("cas_function_arguments", { function: name });
      const varName = requireSymbol(args[1], "nsolve");
      const guessNode = args.length === 3 ? args[2] : R(0n);
      const guess = rationalValueOf(guessNode);
      if (!guess) fail("cas_operation_error", { operation: "nsolve" });
      return nsolveNumeric(args[0], varName, Number(guess.n) / Number(guess.d), budget);
    }
    case "limit": {
      if (args.length < 3 || args.length > 4) fail("cas_function_arguments", { function: name });
      const varName = requireSymbol(args[1], "limit");
      let direction = "+";
      if (args.length === 4) {
        const dirValue = rationalValueOf(args[3]);
        const dirNode = args[3];
        if (dirNode.k === "sym" && dirNode.name === "plus") direction = "+";
        else if (dirNode.k === "sym" && dirNode.name === "minus") direction = "-";
        else if (dirNode.k === "str" && (dirNode.value === "+" || dirNode.value === "-")) {
          direction = dirNode.value;
        }
        else if (dirValue && dirValue.n === 1n) direction = "+";
        else if (dirValue && dirValue.n === -1n) direction = "-";
        else fail("cas_invalid_direction");
      }
      const result = limitNode(args[0], varName, args[2], direction, budget);
      return result.value;
    }
    case "series": {
      if (args.length < 3 || args.length > 4) fail("cas_function_arguments", { function: name });
      const varName = requireSymbol(args[1], "series");
      const orderValue = args.length === 4 ? rationalValueOf(args[3]) : R(6n);
      if (!orderValue || !ratIsInteger(orderValue)) fail("cas_order_range", { maximum: MAX_CAS_SERIES_ORDER });
      return seriesNode(args[0], varName, args[2], Number(orderValue.n), budget);
    }
    case "subs": {
      if (args.length !== 3) fail("cas_function_arguments", { function: name });
      const varName = requireSymbol(args[1], "subs");
      const result = simplifyTree(subsNode(args[0], varName, args[2]), budget);
      return result;
    }
    case "analyze": {
      if (args.length !== 1) fail("cas_function_arguments", { function: name });
      const report = analyzeNode(args[0], budget);
      return formatReport(report);
    }
    default:
      fail("cas_unknown_operation", { operation: name });
  }
}

function nsolveNumeric(node, varName, guess, budget = null) {
  const f = (x) => {
    const substituted = simplifyTree(subsNode(node, varName, R(...toRat(x))), budget);
    const value = rationalValueOf(substituted);
    return value ? Number(value.n) / Number(value.d) : null;
  };
  const df = (x) => {
    const derivative = differentiate(node, varName, 1, budget);
    const substituted = simplifyTree(subsNode(derivative, varName, R(...toRat(x))), budget);
    const value = rationalValueOf(substituted);
    return value ? Number(value.n) / Number(value.d) : null;
  };
  let x = guess;
  for (let i = 0; i < 60; i += 1) {
    const fx = f(x);
    const dfx = df(x);
    if (fx === null || dfx === null || dfx === 0) break;
    const next = x - fx / dfx;
    if (!Number.isFinite(next)) break;
    if (Math.abs(next - x) <= 1e-12 * Math.max(1, Math.abs(next))) {
      x = next;
      break;
    }
    x = next;
  }
  return String(Number(x.toPrecision(15)));
}

function toRat(value) {
  const text = Number(value).toString();
  if (text.includes("e")) {
    const [mantissa, expText] = text.split("e");
    const exp = Number(expText);
    const [intPart, fracPart = ""] = mantissa.split(".");
    const digits = `${intPart}${fracPart}`;
    const shift = exp - fracPart.length;
    let n = BigInt(digits);
    let d = 1n;
    if (shift >= 0) n *= 10n ** BigInt(shift);
    else d = 10n ** BigInt(-shift);
    const value = rat(n, d);
    return [value.n, value.d];
  }
  if (text.includes(".")) {
    const [intPart, fracPart] = text.split(".");
    const value = rat(BigInt(`${intPart}${fracPart}`), 10n ** BigInt(fracPart.length));
    return [value.n, value.d];
  }
  return [BigInt(text), 1n];
}

// ---------------------------------------------------------------------------
// Oturum ifadeleri
// ---------------------------------------------------------------------------

// engine.js ile karşılıklı (çevrimsel) import olduğu için bu kü modül
// yüklenirken değil, ilk kullanımda kurulur: engine sabitleri o sırada henüz
// başlatılmamış olabilir.
let reservedCasNames = null;
function reservedCasNamesSet() {
  if (!reservedCasNames) {
    reservedCasNames = new Set([
      ...Object.keys(CONSTANTS),
      ...Object.keys(FUNCTIONS),
      ...CAS_ALL_FUNCTIONS,
      "ans", "who", "who_ls",
    ]);
  }
  return reservedCasNames;
}

// Gövde boş olabilir ("f(x) :="); boş gövde ayrıştırıcıda
// cas_invalid_function_definition hatası verir.
const FUNCTION_DEFINITION_RE = /^([^\W\d]\w*)\s*\(([^()]*)\)\s*:=\s*(?!=)([\s\S]*)$/u;

function isIdentifier(text) {
  return /^[^\W\d]\w*$/u.test(text);
}

export function evaluateCasStatement(session, text) {
  const source = String(text).trim();
  if (!source) fail("empty_expression");
  if (source.length > MAX_CAS_EXPRESSION_LENGTH) fail("cas_limit", { limit: MAX_CAS_EXPRESSION_LENGTH });

  // Sorgu: sondaki '?' analiz raporu ister; oturum değeri yine kaydedilir.
  let query = false;
  let statement = source;
  if (statement.endsWith("?")) {
    query = true;
    statement = statement.slice(0, -1).trim();
    if (!statement) fail("empty_expression");
  }

  const budget = makeBudget();
  const scope = casScope(session);
  if (!session.casFunctions) session.casFunctions = new Map();

  // Fonksiyon tanımı: f(a, b) := gövde
  const definitionMatch = FUNCTION_DEFINITION_RE.exec(statement);
  if (definitionMatch) {
    const [, rawName, rawParams, rawBody] = definitionMatch;
    const name = rawName.normalize("NFC").replace(/İ/g, "i").replace(/i̇/g, "i").toLowerCase();
    if (!isIdentifier(name) || reservedCasNamesSet().has(name)) {
      fail("cas_reserved_name", { name: rawName });
    }
    const params = rawParams.split(",").map((part) => part.trim()).filter((part) => part.length > 0);
    if (!params.length || params.some((param) => !isIdentifier(param))) {
      fail("cas_invalid_function_definition");
    }
    const normalizedParams = params.map((param) => param.toLowerCase());
    if (new Set(normalizedParams).size !== normalizedParams.length) {
      fail("cas_invalid_function_definition");
    }
    const bodyText = rawBody.trim();
    if (!bodyText) fail("cas_invalid_function_definition");
    const bodyScope = {
      values: new Map(),
      functions: session.casFunctions,
      depth: 0,
    };
    const body = parseCasExpression(bodyText, bodyScope, budget);
    session.casFunctions.set(name, { params: normalizedParams, body, bodyText });
    session.lastInfo = false;
    session.lastAssignment = name;
    const rendered = `${name}(${normalizedParams.join(", ")}) := ${bodyText}`;
    return session.commit(rendered);
  }

  const equation = parseCasEquation(statement, scope, budget);

  if (equation) {
    const lhsName = equation.lhsText;
    if (isIdentifier(lhsName)) {
      const name = lhsName.normalize("NFC").replace(/İ/g, "i").replace(/i̇/g, "i").toLowerCase();
      if (reservedCasNamesSet().has(name)) fail("reserved_name", { name });
      const valueNode = simplifyNode(expandNodeSmart(equation.rhs, budget), budget);
      const rendered = nodeToString(valueNode);
      if (rendered.length > MAX_CAS_RESULT_LENGTH) fail("cas_limit", { limit: MAX_CAS_RESULT_LENGTH });
      session.variables.set(name, rendered);
      session.lastInfo = false;
      session.lastAssignment = name;
      return session.commit(rendered);
    }
    // Denklem: otomatik çözüm.
    const roots = solveEquationNodes(equation.lhs, equation.rhs, null, budget);
    const rendered = `[${roots.map((root) => nodeToString(root)).join(", ")}]`;
    session.lastInfo = false;
    session.lastAssignment = null;
    if (query) {
      const report = formatReport(analyzeNode(mkSub(equation.lhs, equation.rhs), budget));
      const value = session.commit(rendered);
      session.lastInfo = true;
      return report;
    }
    return session.commit(rendered);
  }

  // Düz ifade: ayrıştır, tek bir CAS işlemi ise doğrudan uygula.
  const parsed = parseCasExpression(statement, scope, budget);
  const isTransformCall = parsed.k === "fn" && TRANSFORM_OPERATIONS.has(parsed.name) &&
    !scope.functions.has(parsed.name);
  let resultNode;
  if (isTransformCall) {
    const evaluated = parsed.args.map((arg) => evalCasNode(arg, scope, budget));
    resultNode = applyCasOperation(parsed.name, evaluated, scope, budget);
  } else {
    const evaluated = evalCasNode(parsed, scope, budget);
    if (typeof evaluated === "string") {
      session.lastInfo = false;
      session.lastAssignment = null;
      return session.commit(evaluated);
    }
    resultNode = simplifyNode(expandNodeSmart(evaluated, budget), budget);
  }

  let rendered;
  if (typeof resultNode === "string") rendered = resultNode;
  else rendered = nodeToString(resultNode);
  if (rendered.length > MAX_CAS_RESULT_LENGTH) fail("cas_limit", { limit: MAX_CAS_RESULT_LENGTH });

  session.lastAssignment = null;
  const value = session.commit(rendered);
  if (query) {
    let report;
    try {
      report = formatReport(analyzeNode(typeof resultNode === "string" ? parsed : resultNode, budget));
    } catch {
      report = `expression: ${rendered}`;
    }
    session.lastInfo = true;
    return report;
  }
  session.lastInfo = false;
  return value;
}