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
import { latexToCas } from "./latex.js";
import {
  CalcError,
  CONSTANTS,
  FUNCTIONS,
  formatResult,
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
// Matris boyutu ve permütasyon derecesi sınırları (Python cas.py ile aynı).
export const MAX_CAS_MATRIX_DIMENSION = 32;
export const MAX_PERMUTATION_DEGREE = 10000;
const MAX_CAS_MATRIX_CELLS = 1024;
const MATRIX_INPUT_OPEN = "[[";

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
      case "exp":
        if (ratIsZero(value)) return R(1n);
        if (ratIsOne(value)) return C("E");
        break;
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

// Çarpan sıralaması SymPy'nin sort_key davranışını izler: sanal birim ve
// sabitler önce, sonra sembol/üs (üs tabanına göre), toplam ve en sonda
// fonksiyonlar (aşağıdaki kalıcı sıra tablosuna göre).
const FN_RANK = Object.assign(Object.create(null), {
  exp: 0, log: 10, ln: 10, sin: 20, cos: 30, tan: 40, cot: 50, cosh: 60,
  sinh: 65, abs: 70, csc: 80, acsch: 85, acos: 90, acosh: 100, asin: 110,
  asinh: 120, asech: 125, atan: 130, acoth: 135, atanh: 140, acot: 145,
  erf: 150, erfc: 150, beta: 155, gamma: 160, sec: 170, asec: 175,
  acsc: 180, zeta: 190,
});

function factorPrimary(node) {
  switch (node.k) {
    case "const": return node.name === "i" ? [0] : [1, 0, node.name];
    case "sym": return [2, 0, node.name];
    case "pow": return factorPrimary(node.base);
    case "add": return [3];
    case "fn": return [4, FN_RANK[node.name] ?? 1000, node.name];
    case "mul": {
      const first = node.factors.find((factor) => factor.k !== "rat");
      return first ? factorPrimary(first) : [5, nodeToString(node)];
    }
    default: return [5, nodeToString(node)];
  }
}

function comparePrimary(a, b) {
  const left = factorPrimary(a);
  const right = factorPrimary(b);
  const length = Math.min(left.length, right.length);
  for (let i = 0; i < length; i += 1) {
    if (left[i] === right[i]) continue;
    return left[i] < right[i] ? -1 : 1;
  }
  if (left.length !== right.length) return left.length < right.length ? -1 : 1;
  return 0;
}

const ONE_NODE = { k: "rat", n: 1n, d: 1n };

function compareFactors(a, b) {
  const primary = comparePrimary(a, b);
  if (primary !== 0) return primary;
  if (a.k === "pow" || b.k === "pow") {
    const expCompare = compareFactors(
      a.k === "pow" ? a.exp : ONE_NODE,
      b.k === "pow" ? b.exp : ONE_NODE,
    );
    if (expCompare !== 0) return expCompare;
  }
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
  const primary = compareFactors(a, b);
  if (primary !== 0) return primary;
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
  } else if (exp && ratIsInteger(exp) && exp.n < 0n) {
    const positivePower = mkPow(node.base, R(-exp.n, exp.d));
    text = `1/${printNode(positivePower, 3)}`;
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

const DISPLAY_FUNCTION_NAMES = Object.assign(Object.create(null), {
  abs: "Abs",
  min: "Min",
  max: "Max",
  rational: "Rational",
  mod: "Mod",
  eq: "Eq",
  ne: "Ne",
  lt: "Lt",
  le: "Le",
  gt: "Gt",
  ge: "Ge",
  diracdelta: "DiracDelta",
  factorial: "factorial",
  sum: "Sum",
  product: "Product",
  integral: "Integral",
});

function orderedAddTerms(node) {
  const terms = [...node.terms];
  if (terms.length === 2) {
    const numericIndex = terms.findIndex((term) =>
      term.k === "rat" || (term.k === "const" && ["pi", "E", "e", "EulerGamma"].includes(term.name)));
    if (numericIndex >= 0) {
      const otherIndex = 1 - numericIndex;
      const numeric = terms[numericIndex];
      const numericValue = numericValueOf(numeric);
      if (numericValue !== null && numericValue > 0 && splitSign(terms[otherIndex]).negative) {
        return [numeric, terms[otherIndex]];
      }
    }
  }
  const numericValues = terms.map((term) => numericValueOf(term));
  if (numericValues.every((value) => value !== null && Number.isFinite(value))) {
    return terms.map((term, index) => ({ term, value: numericValues[index] }))
      .sort((a, b) => a.value - b.value).map((entry) => entry.term);
  }
  return terms.sort(compareNodes);
}

export function printNode(node, parentPrec = 0) {
  switch (node.k) {
    case "rat":
      return node.d === 1n ? node.n.toString() : `${node.n}/${node.d}`;
    case "sym":
    case "const":
      if (node.k === "const" && node.name === "i") return "I";
      if (node.k === "const" && node.name === "catalan") return "Catalan";
      return node.name;
    case "add": {
      let text = "";
      orderedAddTerms(node).forEach((term, index) => {
        const { negative, body } = splitSign(term);
        const bodyText = printNode(body, 1);
        if (index === 0) text += (negative ? "-" : "") + bodyText;
        else text += (negative ? " - " : " + ") + bodyText;
      });
      return parentPrec > 1 ? `(${text})` : text;
    }
    case "mul":
      return printMul(node, parentPrec);
    case "pow":
      return printPow(node, parentPrec);
    case "fn": {
      const name = node.name === "ln" ? "log" : (DISPLAY_FUNCTION_NAMES[node.name] ?? node.name);
      return `${name}(${node.args.map((arg) => printNode(arg, 0)).join(", ")})`;
    }
    case "str":
      return `"${node.value}"`;
    case "equation":
      return `${printNode(node.lhs, 0)} = ${printNode(node.rhs, 0)}`;
    case "mat":
      return renderMatrixNode(node);
    case "list":
      return `[${node.items.map((item) => printNode(item, 0)).join(", ")}]`;
    case "tuple":
      return `(${node.items.map((item) => printNode(item, 0)).join(", ")})`;
    case "dict": {
      const body = node.entries
        .map(([key, value]) => `${printNode(key, 0)}: ${printNode(value, 0)}`)
        .join(", ");
      return `{${body}}`;
    }
    case "set": {
      const body = node.items.map((item) => printNode(item, 0)).join(", ");
      return `{${body}}`;
    }
    case "family": {
      // _render_infinite_set kullanan Python biçimlendiricisi ImageSet
      // lambdasında I harfini korur; finite set renderında i'ye çevrilir.
      const body = node.expressions.map((item) => printNode(item, 0).replace(/\bi\b/g, "I")).join(" or ");
      return `{${body} | ${node.varName} in Z}`;
    }
    case "condset":
      return `ConditionSet(${node.varName}, Eq(${node.equationText}, 0), ${node.domain})`;
    case "poly":
      return renderCharpolyNode(node);
    case "perm":
      return renderPermNode(node);
    case "date":
      return renderDateNode(node);
    case "datetime":
      return renderDatetimeNode(node);
    case "dur":
      return renderDurationNode(node);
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

const EXTENDED_NODE_KINDS = new Set([
  "mat", "list", "tuple", "dict", "set", "family", "poly", "perm",
  "date", "datetime", "dur", "condset",
]);

function isExtendedNode(node) {
  return !!node && EXTENDED_NODE_KINDS.has(node.k);
}

function isCasContainerNode(node) {
  return !!node && ["list", "tuple", "dict", "set", "family", "poly", "perm", "condset", "date", "datetime", "dur"].includes(node.k);
}

function repeatCasContainerNode(containerNode, countNode) {
  const count = rationalValueOf(countNode);
  if (!count || !ratIsInteger(count) || !["list", "tuple"].includes(containerNode.k)) {
    fail("cas_operation_error", { operation: "*" });
  }
  const amount = Number(count.n);
  if (!Number.isSafeInteger(amount) || Math.abs(amount) > 10000) fail("cas_limit", { limit: "10000 öge" });
  const items = amount <= 0 ? [] : Array.from({ length: amount }, () => containerNode.items).flat();
  return containerNode.k === "list" ? listNode(items) : tupNode(items);
}

const CONTAINER_RETURNING_CALLS = new Set([
  "solve", "solveset", "nonlinsolve", "matrix", "inv", "inverse", "eigenvals",
  "eigenvects", "charpoly", "rref", "nullspace", "pinv", "diagonalize", "transpose",
  "factorint", "permutation", "cycle", "symbols", "parse_latex",
]);

// Matris/hücre ve konteyner sonuçları da normal sembolik düğümler gibi
// sadeleştirilebilir. Tarih ve permütasyon düğümleri ise atomik kalır.
function mapExtendedChildren(node, callback) {
  switch (node.k) {
    case "mat":
      return matNode(node.rows.map((row) => row.map(callback)));
    case "list": return listNode(node.items.map(callback));
    case "tuple": return tupNode(node.items.map(callback));
    case "dict": return dictNode(node.entries.map(([key, value]) => [callback(key), callback(value)]));
    case "set": return setNode(node.items.map(callback));
    case "family": return familyNode(node.expressions.map(callback), node.varName);
    default: return node;
  }
}

function freeSymbols(node, into = new Set()) {
  switch (node.k) {
    case "sym": into.add(node.name); break;
    case "add": node.terms.forEach((term) => freeSymbols(term, into)); break;
    case "mul": node.factors.forEach((factor) => freeSymbols(factor, into)); break;
    case "pow": freeSymbols(node.base, into); freeSymbols(node.exp, into); break;
    case "fn": node.args.forEach((arg) => freeSymbols(arg, into)); break;
    case "equation": freeSymbols(node.lhs, into); freeSymbols(node.rhs, into); break;
    case "mat": node.rows.forEach((row) => row.forEach((cell) => freeSymbols(cell, into))); break;
    case "list": case "tuple": case "set":
      node.items.forEach((item) => freeSymbols(item, into));
      break;
    case "dict":
      node.entries.forEach(([key, value]) => { freeSymbols(key, into); freeSymbols(value, into); });
      break;
    case "family": node.expressions.forEach((item) => freeSymbols(item, into)); break;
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
    case "equation": return { k: "equation", lhs: subsNode(node.lhs, name, replacement), rhs: subsNode(node.rhs, name, replacement) };
    case "mat": case "list": case "tuple": case "dict": case "set": case "family":
      return mapExtendedChildren(node, (child) => subsNode(child, name, replacement));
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
  if (isExtendedNode(node)) return mapExtendedChildren(node, (child) => expandNode(child, budget));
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
  if (isExtendedNode(node)) return mapExtendedChildren(node, (child) => expandNodeSmart(child, budget));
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
  if (isExtendedNode(node)) {
    return mapExtendedChildren(node, (child) => simplifyNode(child, budget, allowTrig));
  }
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
  if (isExtendedNode(node)) return mapExtendedChildren(node, (child) => simplifyTree(child, budget));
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
  // sin^2 + cos^2 → 1 özdeşliği; tan olduğu gibi korunur.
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
      // tan(x) olduğu gibi korunur (Python/SymPy da tan'ı sin/cos'a çevirmez).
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
        case "sec": return chain(mkMul([mkFn("tan", [arg]), mkFn("sec", [arg])]));
        case "csc": return chain(mkMul([R(-1n), mkFn("cot", [arg]), mkFn("csc", [arg])]));
        case "cot": return chain(mkMul([R(-1n), mkFn("cot", [arg]), mkFn("csc", [arg])]));
        case "csch": return chain(mkMul([R(-1n), mkFn("csch", [arg]), mkFn("coth", [arg])]));
        case "sech": return chain(mkMul([R(-1n), mkFn("sech", [arg]), mkFn("tanh", [arg])]));
        case "coth": return chain(mkMul([R(-1n), mkPow(mkFn("sinh", [arg]), R(-2n))]));
        case "asinh":
          return chain(mkDiv(R(1n), mkPow(mkAdd([R(1n), mkPow(arg, R(2n))]), R(1n, 2n))));
        case "acosh":
          return chain(mkDiv(R(1n), mkMul([
            mkPow(mkSub(arg, R(1n)), R(1n, 2n)),
            mkPow(mkAdd([arg, R(1n)]), R(1n, 2n)),
          ])));
        case "atanh":
        case "acoth":
          return chain(mkDiv(R(1n), mkSub(R(1n), mkPow(arg, R(2n)))));
        case "acot":
          return chain(mkDiv(R(-1n), mkAdd([R(1n), mkPow(arg, R(2n))])));
        case "acsc":
          return chain(mkDiv(R(-1n), mkMul([
            mkPow(arg, R(2n)),
            mkPow(mkSub(mkPow(arg, R(2n)), R(1n)), R(1n, 2n)),
          ])));
        case "asec":
          return chain(mkDiv(R(1n), mkMul([
            mkPow(arg, R(2n)),
            mkPow(mkSub(mkPow(arg, R(2n)), R(1n)), R(1n, 2n)),
          ])));
        case "asech":
          return chain(mkDiv(R(-1n), mkMul([
            arg,
            mkPow(mkSub(R(1n), mkPow(arg, R(2n))), R(1n, 2n)),
          ])));
        case "acsch":
          return chain(mkDiv(R(-1n), mkMul([
            mkPow(arg, R(2n)),
            mkPow(mkAdd([R(1n), mkPow(arg, R(2n))]), R(1n, 2n)),
          ])));
        case "sinc": {
          const numerator = mkSub(mkMul([arg, mkFn("cos", [arg])]), mkFn("sin", [arg]));
          return chain(mkDiv(numerator, mkPow(arg, R(2n))));
        }
        case "erf":
          return chain(mkDiv(
            mkMul([R(2n), mkFn("exp", [mkMul([R(-1n), mkPow(arg, R(2n))])])]),
            mkPow(C("pi"), R(1n, 2n)),
          ));
        case "erfc":
          return chain(mkDiv(
            mkMul([R(-2n), mkFn("exp", [mkMul([R(-1n), mkPow(arg, R(2n))])])]),
            mkPow(C("pi"), R(1n, 2n)),
          ));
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
    // Katsayı dizisi 0. dereceden başlar; integral her katsayıyı bir
    // derece yukarı taşır ve 0. dereceye yeni sabit katsayı ekler.
    const integrated = [ZERO_RAT];
    coefficients.forEach((coeff, degree) => {
      integrated.push(ratDiv(coeff, { n: BigInt(degree + 1), d: 1n }));
    });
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
  // Temel parçalara ayırma: polinom çarpan u, kalan dv.
  if (node.k === "mul" && depth < 3) {
    const factors = node.factors;
    for (let i = 0; i < factors.length; i += 1) {
      const u = factors[i];
      if (!containsSymbol(u, varName)) continue;
      if (nodeToPoly(u, [varName], budget) === null) continue;
      const rest = factors.filter((_, index) => index !== i);
      const dv = rest.length ? mkMul(rest) : R(1n);
      try {
        const v = integrateNode(dv, varName, budget, depth + 1);
        const du = diffNode(u, varName, budget);
        const uvTerm = integrateNode(mkMul([du, v]), varName, budget, depth + 1);
        return mkSub(mkMul([u, v]), uvTerm);
      } catch {
        // Bu çarpan u olarak işe yaramadı; sıradakini dene.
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

function perfectSquareRootNode(value) {
  const negative = value.n < 0n;
  const numerator = negative ? -value.n : value.n;
  const rootNumerator = perfectRoot(numerator, 2n);
  const rootDenominator = perfectRoot(value.d, 2n);
  if (rootNumerator === null || rootDenominator === null) return null;
  const root = R(rootNumerator, rootDenominator);
  return negative ? mkMul([C("i"), root]) : root;
}

function polynomialNumericContent(poly) {
  let numeratorGcd = 0n;
  let denominatorLcm = 1n;
  for (const coefficient of poly.values()) {
    numeratorGcd = bigGcd(numeratorGcd, coefficient.n < 0n ? -coefficient.n : coefficient.n);
    const divisor = bigGcd(denominatorLcm, coefficient.d);
    denominatorLcm = (denominatorLcm / divisor) * coefficient.d;
    if (denominatorLcm > 1000000000000n) return null;
  }
  if (numeratorGcd === 0n) return null;
  return rat(numeratorGcd, denominatorLcm);
}

// Polinom katsayılarında ortak tam kare sayısal içerik ve tek terimli
// ifadelerde çift üsleri çıkarır. Bu, solve(x^2+y^2) için SymPy'nin
// 2*i*y diskriminant sadeleştirmesini de kapsar.
function symbolicSquareRoot(node, budget = null, depth = 0) {
  const value = rationalValueOf(node);
  if (value) {
    const root = perfectSquareRootNode(value);
    return root || mkPow(node, R(1n, 2n));
  }
  if (depth > 4) return mkPow(node, R(1n, 2n));
  const symbols = [...freeSymbols(node)];
  const poly = nodeToPoly(node, symbols, budget);
  if (poly) {
    if (poly.size === 1) {
      const [key, coefficient] = [...poly.entries()][0];
      const pairs = parseMonomial(key);
      if ([...pairs.values()].every((exponent) => exponent % 2 === 0)) {
        const coefficientRoot = perfectSquareRootNode(coefficient);
        if (coefficientRoot) {
          const factors = [...pairs].map(([name, exponent]) => S(name).name === name ?
            mkPow(S(name), R(BigInt(exponent / 2))) : null);
          return mkMul([coefficientRoot, ...factors]);
        }
      }
    }
    const content = polynomialNumericContent(poly);
    if (content && !ratIsOne(content)) {
      const contentRoot = perfectSquareRootNode(content);
      if (contentRoot) {
        const remainder = new Map();
        for (const [key, coefficient] of poly) remainder.set(key, ratDiv(coefficient, content));
        const remainderRoot = symbolicSquareRoot(polyToNode(remainder), budget, depth + 1);
        return mkMul([contentRoot, remainderRoot]);
      }
    }
  }
  return mkPow(node, R(1n, 2n));
}

function expandSymbolicQuotient(node, budget = null) {
  const parts = quotientParts(node);
  if (!parts || parts.numerator.k !== "add") return node;
  return mkAdd(parts.numerator.terms.map((term) => mkDiv(term, parts.denominator)));
}

function divideSymbolicExpression(node, denominator, budget = null) {
  const value = rationalValueOf(denominator);
  if (value && value.n !== 0n) {
    const reciprocal = R(value.d, value.n);
    if (node.k === "add") return mkAdd(node.terms.map((term) => mkMul([term, reciprocal])));
    return mkMul([node, reciprocal]);
  }
  return expandSymbolicQuotient(simplifyNode(mkDiv(node, denominator), budget), budget);
}

// Diğer sembolleri parametre olarak tutarak tek değişkenli polinomun
// doğrusal veya karesel köklerini üretir. Sayısal-only denklemler bu
// yolla işlenmez; mevcut kesin kök çözücü korunur.
function parametricPolynomialRoots(expression, variable, budget = null) {
  const symbols = [...freeSymbols(expression)];
  if (!symbols.includes(variable) || symbols.every((name) => name === variable)) return null;
  const poly = nodeToPoly(expression, symbols, budget);
  if (!poly) return null;
  const byDegree = new Map();
  for (const [key, coefficient] of poly) {
    const pairs = parseMonomial(key);
    const degree = pairs.get(variable) ?? 0;
    pairs.delete(variable);
    const factors = [...pairs].map(([name, exponent]) => mkPow(S(name), R(BigInt(exponent))));
    const term = mkMul([R(coefficient.n, coefficient.d), ...factors]);
    byDegree.set(degree, mkAdd([...(byDegree.get(degree) ? [byDegree.get(degree)] : []), term]));
  }
  if (!byDegree.size) return [];
  const coefficients = Array.from({ length: Math.max(...byDegree.keys()) + 1 }, (_, degree) =>
    byDegree.get(degree) ?? R(0n));
  while (coefficients.length > 1 && isZeroExpression(coefficients[coefficients.length - 1])) coefficients.pop();
  if (coefficients.length === 1) return [];
  if (coefficients.length === 2) {
    const [constant, leading] = coefficients;
    if (isZeroExpression(leading)) return null;
    return [divideSymbolicExpression(mkMul([R(-1n), constant]), leading, budget)];
  }
  if (coefficients.length !== 3) return null;
  const [constant, linear, leading] = coefficients;
  if (isZeroExpression(leading)) return null;
  const denominator = mkMul([R(2n), leading]);
  const discriminant = mkSub(mkMul([linear, linear]), mkMul([R(4n), leading, constant]));
  if (isZeroExpression(discriminant)) {
    return [divideSymbolicExpression(mkMul([R(-1n), linear]), denominator, budget)];
  }
  const radical = symbolicSquareRoot(discriminant, budget);
  const negativeLinear = mkMul([R(-1n), linear]);
  const minus = divideSymbolicExpression(mkSub(negativeLinear, radical), denominator, budget);
  const plus = divideSymbolicExpression(mkAdd([negativeLinear, radical]), denominator, budget);
  return [minus, plus];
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
    const parametric = parametricPolynomialRoots(difference, variable, budget);
    if (parametric) return parametric;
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
    if (a.info.imagSign !== b.info.imagSign) {
      const hasRealPart = Math.abs(a.info.realNumeric ?? 0) > 1e-12 ||
        Math.abs(b.info.realNumeric ?? 0) > 1e-12;
      return hasRealPart ? a.info.imagSign - b.info.imagSign : b.info.imagSign - a.info.imagSign;
    }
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
  if (parts.imagSign !== 0) return { kind: 1, real: parts.real, imagSign: parts.imagSign, realNumeric: null };
  // Kök katsayılarında sqrt(3) gibi rasyonel olmayan çarpanlar varsa
  // işaretleri sayısal olarak ayıkla.
  let imaginary = 0;
  let real = 0;
  const terms = node.k === "add" ? node.terms : [node];
  for (const term of terms) {
    const separated = separateImaginaryFactor(term);
    const value = numericValueOf(separated.node);
    if (value === null) return { kind: 1, real: parts.real, imagSign: 0, realNumeric: null };
    if (separated.imaginary) imaginary += value;
    else real += value;
  }
  return { kind: 1, real: parts.real, imagSign: Math.sign(imaginary), realNumeric: real };
}

function separateImaginaryFactor(node) {
  if (node.k === "const" && node.name === "i") return { imaginary: true, node: R(1n) };
  if (node.k !== "mul") return { imaginary: false, node };
  const factors = [];
  let imaginary = false;
  for (const factor of node.factors) {
    if (factor.k === "const" && factor.name === "i") imaginary = !imaginary;
    else factors.push(factor);
  }
  return { imaginary, node: mkMul(factors) };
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

function solveCall(args, budget = null, operation = "solve") {
  if (!args.length) fail("cas_function_arguments", { function: operation });
  let equations;
  let variables = [];
  if (args[0].k === "tuple") {
    equations = args[0].items;
    if (args[1] && args[1].k === "tuple") variables = args[1].items;
    else {
      let split = args.length;
      while (split > 1 && args[split - 1].k === "sym") split -= 1;
      variables = args.slice(split);
    }
  } else {
    // Sondaki semboller çözülecek değişkenlerdir: solve(f, x),
    // solve(f, x, y), solve(f, g, x, y).
    let split = args.length;
    while (split > 1 && args[split - 1].k === "sym") split -= 1;
    equations = args.slice(0, split);
    variables = args.slice(split);
  }
  if (!equations.length) fail("cas_function_arguments", { function: operation });
  if (variables.some((variable) => variable.k !== "sym")) {
    fail("cas_operation_error", { operation });
  }
  const differences = equations.map((equation) => equation.k === "equation" ?
    mkSub(equation.lhs, equation.rhs) : equation);
  const emptyResult = () => operation === "solveset" ? C("EmptySet") : listNode([]);
  if (operation === "solveset" && differences.length === 1) {
    const constant = rationalValueOf(differences[0]);
    if (constant) return constant.n === 0n ? C("Complexes") : C("EmptySet");
  }
  // Matris ve diğer konteynerler tek bilinmeyenli denklem değildir; Python
  // çözücü bunları boş listeyle karşılar.
  if (differences.some((equation) => ["mat", "list", "tuple", "dict", "set"].includes(equation.k))) {
    return emptyResult();
  }
  if (operation === "solve" && args.length > 1 && args.every((arg) => arg.k === "sym")) return listNode([]);
  if (equations.length > 1 && equations.every((equation) => equation.k === "sym")) return emptyResult();
  if (equations.length === 1 && equations[0].k === "sym" && variables.length === 1 &&
      equations[0].name !== variables[0].name) return emptyResult();
  if (!variables.length) {
    const symbols = [...new Set(differences.flatMap((equation) => [...freeSymbols(equation)]))].sort();
    if (!symbols.length) return emptyResult();
    if (operation === "solve" && differences.length === 1 && symbols.length > 1) {
      const implicit = implicitSolveCall(differences[0], symbols, budget);
      if (implicit) return implicit;
    }
    variables = [S(symbols[0])];
  }
  const variableNames = variables.map((variable) => variable.name);

  if (differences.length === 1 && variableNames.length === 1) {
    const variable = variableNames[0];
    const exponential = exponentialFunctionInfo(differences[0], variable, budget);
    if (exponential) {
      const targetValue = numericValueOf(exponential.target);
      const noRealRoot = targetValue !== null && targetValue <= 0;
      if (operation === "solveset" || (noRealRoot && targetValue !== 0)) {
        const family = exponentialFamilyNode(exponential, budget);
        if (family) return family;
      }
      if (targetValue === 0) return emptyResult();
      const roots = exponentialRealRoots(exponential, budget);
      if (roots) {
        if (operation === "nonlinsolve") return listNode([tupNode(roots)]);
        return listNode(roots);
      }
    }
    if (operation === "solveset" || operation === "solve") {
      const family = trigonometricSolutionSet(differences[0], variable, budget);
      if (family) return family;
    }
  }

  // Tek denklem/tek bilinmeyenli klasik polinom yolu, radikal ve karmaşık
  // köklerin mevcut davranışını korur.
  if (differences.length === 1 && variableNames.length === 1) {
    const variable = variableNames[0];
    const symbols = [...freeSymbols(differences[0])];
    if (symbols.every((name) => name === variable)) {
      if (operation === "solveset") {
        const roots = solveEquationNodes(differences[0], R(0n), variable, budget);
        return roots.length ? setNode(sortSolutionNodes(roots)) : C("EmptySet");
      }
      const roots = solveEquationNodes(differences[0], R(0n), variable, budget);
      if (operation === "nonlinsolve") return listNode([tupNode(roots)]);
      return listNode(roots);
    }
  }

  const solutionVectors = solveSystemVectors(differences, variableNames, budget);
  if (operation === "solveset") {
    if (variableNames.length === 1 && solutionVectors.length === 1) return setNode(solutionVectors[0]);
    fail("cas_operation_error", { operation });
  }
  if (operation === "nonlinsolve" || variableNames.length > 1) {
    return listNode(solutionVectors.map((solution) => tupNode(solution)));
  }
  return listNode(solutionVectors.flatMap((solution) => solution));
}

function implicitSolveCall(difference, symbols, budget = null) {
  // x*y*... = 0, SymPy'nin her faktörü sıfıra eşitleyen ayrı sözlüklerini
  // verir. Diğer doğrusal olmayan ifadelerde bu ayrıştırma yapılmaz.
  const expanded = expandNodeSmart(difference, budget);
  if (expanded.k === "mul") {
    const factors = expanded.factors;
    const nonNumeric = factors.filter((factor) => factor.k !== "rat");
    if (nonNumeric.length > 1 && nonNumeric.every((factor) => factor.k === "sym" && symbols.includes(factor.name))) {
      return listNode(symbols.map((name) => dictNode([[S(name), R(0n)]])));
    }
  }
  try {
    const vector = parametricLinearSolutions([difference], symbols, budget);
    const entries = [];
    vector.forEach((value, index) => {
      if (nodeKey(value) !== nodeKey(S(symbols[index]))) entries.push([S(symbols[index]), value]);
    });
    if (entries.length) return listNode([dictNode(entries)]);
  } catch {
    // Aşağıdaki bağımsız değişken çözümlerine devam et.
  }
  // Önce doğrusal çözümleri tercih et: x^2+x*y+1 gibi ifadelerde
  // SymPy y'yi x'e göre karesel kök yerine doğrusal olarak çözer.
  for (const name of symbols) {
    try {
      const vector = parametricLinearSolutions([difference], [name], budget);
      if (vector?.length === 1 && nodeKey(vector[0]) !== nodeKey(S(name))) {
        return listNode([dictNode([[S(name), vector[0]]])]);
      }
    } catch {
      // Bu değişken için doğrusal çözüm yok; diğerlerini dene.
    }
  }
  // Doğrusal çözüm yoksa ilk çözülebilir değişkenin tüm köklerini ver.
  for (const name of symbols) {
    try {
      const roots = parametricPolynomialRoots(difference, name, budget);
      if (roots?.length) {
        return listNode(roots.map((root) => dictNode([[S(name), root]])));
      }
    } catch {
      // Bu değişken için kapalı çözüm yok; diğerlerini dene.
    }
  }
  return null;
}

// exp(a*x+b) = c biçimini tanır. `target`, c'nin kendisidir; üslü ifade
// doğrusal olduğu sürece gerçek kök ve karmaşık aile ayrı üretilebilir.
function exponentialFunctionInfo(difference, variable, budget = null) {
  const terms = difference.k === "add" ? difference.terms : [difference];
  let exponential = null;
  let coefficient = ONE_RAT;
  const restTerms = [];
  for (const term of terms) {
    const parts = splitCoeff(term);
    if (parts.rest && parts.rest.k === "fn" && parts.rest.name === "exp" &&
        containsSymbol(parts.rest.args[0], variable)) {
      if (exponential) return null;
      exponential = parts.rest;
      coefficient = parts.coeff;
    } else {
      restTerms.push(term);
    }
  }
  if (!exponential) return null;
  const rest = mkAdd(restTerms);
  if (containsSymbol(rest, variable)) return null;
  const target = simplifyNode(mkDiv(mkMul([R(-1n), rest]), R(coefficient.n, coefficient.d)), budget);
  const inner = exponential.args[0];
  const poly = nodeToPoly(inner, [variable], budget);
  if (!poly) return null;
  const coefficients = polyUnivariate(poly, variable);
  if (!coefficients || coefficients.length > 2) return null;
  const shift = coefficients[0] ?? ZERO_RAT;
  const slope = coefficients[1] ?? ZERO_RAT;
  if (slope.n === 0n) return null;
  return { target, shift, slope };
}

function exponentialRealRoots(info, budget = null) {
  const value = numericValueOf(info.target);
  if (value !== null && value <= 0) return null;
  const logarithm = mkFn("ln", [info.target]);
  const numerator = mkSub(logarithm, R(info.shift.n, info.shift.d));
  return [simplifyNode(expandNodeSmart(mkDiv(numerator, R(info.slope.n, info.slope.d)), budget), budget)];
}

function exponentialFamilyNode(info, budget = null) {
  const value = numericValueOf(info.target);
  const rational = rationalValueOf(info.target);
  if ((rational && ratIsZero(rational)) || value === 0) return null;
  const negative = value !== null ? value < 0 : (rational && rational.n < 0n);
  const n = S("n");
  const pi = C("pi");
  const slope = R(info.slope.n, info.slope.d);
  const shift = R(info.shift.n, info.shift.d);
  // En sık görülen exp(x)=-1 ve exp(x)=1 biçimlerini SymPy'nin sade
  // gösterimiyle üret.
  if (value === -1 && info.shift.n === 0n && info.slope.n === 1n && info.slope.d === 1n) {
    return familyNode([mkMul([C("i"), mkAdd([mkMul([R(2n), n, pi]), pi])])], "n");
  }
  if (value === 1 && info.shift.n === 0n && info.slope.n === 1n && info.slope.d === 1n) {
    return familyNode([mkMul([R(2n), n, C("i"), pi])], "n");
  }
  const magnitude = negative ? mkMul([R(-1n), info.target]) : info.target;
  const realPart = mkSub(mkFn("ln", [magnitude]), shift);
  const imaginary = negative ? mkMul([C("i"), pi]) : R(0n);
  const period = mkMul([R(2n), pi, C("i"), n]);
  const expression = simplifyNode(expandNodeSmart(mkDiv(mkAdd([realPart, imaginary, period]), slope), budget), budget);
  return familyNode([expression], "n");
}

function sortSolutionNodes(nodes) {
  return [...nodes].sort((a, b) => {
    const sa = nodeToString(a);
    const sb = nodeToString(b);
    return sa < sb ? -1 : sa > sb ? 1 : 0;
  });
}

// Her denklemi a1*x1 + ... + an*xn + c = 0 biçimine çevirir. Diğer
// semboller serbest parametre olarak kalır; iki bilinmeyenin çarpımı gibi
// doğrusal olmayan terimleri reddeder.
function linearForm(node, variableNames, budget = null) {
  const expanded = expandNodeSmart(node, budget);
  const terms = expanded.k === "add" ? expanded.terms : [expanded];
  const variableSet = new Set(variableNames);
  const coefficients = new Map(variableNames.map((name) => [name, []]));
  const constants = [];
  for (const term of terms) {
    const factors = term.k === "mul" ? term.factors : [term];
    const coefficientFactors = [];
    const present = [];
    let nonlinear = false;
    for (const factor of factors) {
      let base = factor;
      let exponent = ONE_RAT;
      if (factor.k === "pow") {
        base = factor.base;
        const value = ratOfNode(factor.exp);
        if (!value || !ratIsInteger(value)) {
          if (containsSymbol(factor, [...variableSet][0]) || variableNames.some((name) => containsSymbol(factor, name))) nonlinear = true;
          else coefficientFactors.push(factor);
          continue;
        }
        exponent = value;
      }
      if (base.k === "sym" && variableSet.has(base.name)) {
        if (!ratIsOne(exponent)) nonlinear = true;
        else present.push(base.name);
      } else if (variableNames.some((name) => containsSymbol(factor, name))) {
        nonlinear = true;
      } else coefficientFactors.push(factor);
    }
    if (nonlinear || present.length > 1) return null;
    if (present.length === 1) coefficients.get(present[0]).push(mkMul(coefficientFactors));
    else constants.push(term);
  }
  const result = new Map();
  for (const name of variableNames) result.set(name, mkAdd(coefficients.get(name)));
  return { coefficients: result, constant: mkAdd(constants) };
}

function isZeroExpression(node) {
  const value = rationalValueOf(node);
  return value ? value.n === 0n : node.k === "rat" && node.n === 0n;
}

function solveSystemVectors(equations, variableNames, budget = null) {
  tick(budget);
  try {
    return [parametricLinearSolutions(equations, variableNames, budget)];
  } catch (error) {
    if (!(error instanceof CalcError) || error.code !== "cas_operation_error") throw error;
  }
  if (equations.length === 1 && variableNames.length === 1) {
    const variable = variableNames[0];
    const symbols = [...freeSymbols(equations[0])];
    if (symbols.some((name) => name !== variable)) {
      const roots = parametricPolynomialRoots(equations[0], variable, budget);
      if (roots) return roots.map((root) => [root]);
    }
    if (symbols.every((name) => name === variable)) {
      const roots = solveEquationNodes(equations[0], R(0n), variable, budget);
      return roots.map((root) => [root]);
    }
  }
  if (!equations.length) return [variableNames.map((name) => S(name))];
  if (!variableNames.length) {
    return equations.every((equation) => isZeroExpression(equation)) ? [[]] : [];
  }
  // En az bir denklemde bir değişken doğrusalsa onu elimine et ve kalan
  // değişkenler üzerinde özyinelemeli olarak çöz.
  for (let equationIndex = 0; equationIndex < equations.length; equationIndex += 1) {
    for (const variable of variableNames) {
      const form = linearForm(equations[equationIndex], [variable], budget);
      if (!form || isZeroExpression(form.coefficients.get(variable))) continue;
      let eliminated;
      try {
        eliminated = parametricLinearSolutions([equations[equationIndex]], [variable], budget)[0];
      } catch {
        continue;
      }
      const remainingVariables = variableNames.filter((name) => name !== variable);
      const remainingEquations = equations.filter((_, index) => index !== equationIndex)
        .map((equation) => subsNode(equation, variable, eliminated));
      const remainingSolutions = solveSystemVectors(remainingEquations, remainingVariables, budget);
      const result = [];
      for (const solution of remainingSolutions) {
        const assignments = new Map(remainingVariables.map((name, index) => [name, solution[index]]));
        let target = eliminated;
        for (const [name, value] of assignments) target = subsNode(target, name, value);
        const vector = variableNames.map((name) => name === variable ? target :
          assignments.get(name) ?? S(name));
        result.push(vector);
      }
      if (result.length) return result;
    }
  }
  fail("cas_operation_error", { operation: "solve" });
}

function parametricLinearSolutions(equations, variableNames, budget = null) {
  const forms = equations.map((equation) => linearForm(equation, variableNames, budget));
  if (forms.some((form) => form === null)) fail("cas_operation_error", { operation: "solve" });
  const n = variableNames.length;
  const matrix = forms.map((form) => [
    ...variableNames.map((name) => form.coefficients.get(name)), form.constant,
  ]);
  const pivots = [];
  let row = 0;
  for (let column = 0; column < n && row < matrix.length; column += 1) {
    let pivot = row;
    while (pivot < matrix.length && isZeroExpression(matrix[pivot][column])) pivot += 1;
    if (pivot === matrix.length) continue;
    [matrix[row], matrix[pivot]] = [matrix[pivot], matrix[row]];
    const pivotValue = matrix[row][column];
    matrix[row] = matrix[row].map((cell) => simplifyNode(mkDiv(cell, pivotValue), budget));
    for (let other = 0; other < matrix.length; other += 1) {
      if (other === row || isZeroExpression(matrix[other][column])) continue;
      const factor = matrix[other][column];
      matrix[other] = matrix[other].map((cell, index) =>
        simplifyNode(mkSub(cell, mkMul([factor, matrix[row][index]])), budget));
    }
    pivots.push(column);
    row += 1;
  }
  for (let r = row; r < matrix.length; r += 1) {
    if (variableNames.every((_, column) => isZeroExpression(matrix[r][column])) &&
        !isZeroExpression(matrix[r][n])) fail("cas_operation_error", { operation: "solve" });
  }
  const free = variableNames.map((_, index) => index).filter((index) => !pivots.includes(index));
  const solutions = variableNames.map((name) => S(name));
  pivots.forEach((column, pivotRow) => {
    let value = mkMul([R(-1n), matrix[pivotRow][n]]);
    for (const freeColumn of free) {
      value = mkSub(value, mkMul([matrix[pivotRow][freeColumn], S(variableNames[freeColumn])]));
    }
    solutions[column] = expandSymbolicQuotient(simplifyNode(value, budget), budget);
  });
  return solutions;
}

function trigonometricSolutionSet(node, variable, budget = null) {
  const difference = node;
  const terms = difference.k === "add" ? difference.terms : [difference];
  let trigTerm = null;
  let trigCoefficient = null;
  const constantTerms = [];
  for (const term of terms) {
    const { coeff, rest } = splitCoeff(term);
    if (rest && rest.k === "fn" && ["sin", "cos", "tan"].includes(rest.name) &&
        containsSymbol(rest, variable) && !containsSymbol(rest.args[0], variable) === false) {
      if (trigTerm) return null;
      trigTerm = rest;
      trigCoefficient = coeff;
    } else if (!containsSymbol(term, variable)) {
      constantTerms.push(term);
    } else {
      return null;
    }
  }
  if (!trigTerm) return null;
  const constant = mkAdd(constantTerms);
  const coefficientNode = R(trigCoefficient.n, trigCoefficient.d);
  const right = simplifyNode(mkDiv(mkMul([R(-1n), constant]), coefficientNode), budget);
  if (containsSymbol(right, variable)) return null;

  const inner = trigTerm.args[0];
  const innerPoly = nodeToPoly(inner, [variable], budget);
  if (!innerPoly) return null;
  const innerCoefficients = polyUnivariate(innerPoly, variable);
  if (!innerCoefficients || innerCoefficients.length > 2) return null;
  const intercept = innerCoefficients[0] ?? ZERO_RAT;
  const slope = innerCoefficients[1] ?? ZERO_RAT;
  if (slope.n === 0n) return null;

  const angles = trigonometricBaseAngles(trigTerm.name, right, budget);
  if (!angles) return null;
  const period = trigTerm.name === "tan" ? C("pi") : mkMul([R(2n), C("pi")]);
  const families = [];
  const seen = new Set();
  for (const angle of angles) {
    const numerator = mkAdd([
      angle,
      mkMul([R(-intercept.n, intercept.d)]),
      mkMul([period, S("n")]),
    ]);
    const expression = simplifyNode(expandNodeSmart(mkDiv(numerator, R(slope.n, slope.d)), budget), budget);
    const key = nodeToString(expression);
    if (!seen.has(key)) {
      seen.add(key);
      families.push(expression);
    }
  }
  return familyNode(families, "n");
}

function trigonometricBaseAngles(name, right, budget = null) {
  const pi = C("pi");
  const halfPi = mkDiv(pi, R(2n));
  const rational = rationalValueOf(right);
  const numeric = numericValueOf(right);
  const close = (value) => numeric !== null && Number.isFinite(numeric) && Math.abs(numeric - value) < 1e-12;
  const special = (angles) => angles.map((angle) => simplifyNode(angle, budget));
  if (name === "tan") {
    if (rational && ratIsZero(rational)) return special([R(0n)]);
    if (close(1)) return special([mkDiv(pi, R(4n))]);
    if (close(-1)) return special([mkMul([R(-1n), mkDiv(pi, R(4n))])]);
    return [mkFn("atan", [right])];
  }
  if (name === "sin") {
    if (rational && ratIsZero(rational)) return special([R(0n), pi]);
    if (close(1)) return special([halfPi]);
    if (close(-1)) return special([mkMul([R(3n), halfPi])]);
    if (close(0.5)) return special([mkDiv(pi, R(6n)), mkMul([R(5n), mkDiv(pi, R(6n))])]);
    if (close(-0.5)) return special([mkMul([R(7n), mkDiv(pi, R(6n))]), mkMul([R(11n), mkDiv(pi, R(6n))])]);
    if (close(Math.SQRT1_2)) return special([mkDiv(pi, R(4n)), mkMul([R(3n), mkDiv(pi, R(4n))])]);
    if (close(-Math.SQRT1_2)) return special([mkMul([R(5n), mkDiv(pi, R(4n))]), mkMul([R(7n), mkDiv(pi, R(4n))])]);
    if (close(Math.sqrt(3) / 2)) return special([mkDiv(pi, R(3n)), mkMul([R(2n), mkDiv(pi, R(3n))])]);
    if (close(-Math.sqrt(3) / 2)) return special([mkMul([R(4n), mkDiv(pi, R(3n))]), mkMul([R(5n), mkDiv(pi, R(3n))])]);
    const angle = mkFn("asin", [right]);
    return [angle, mkSub(pi, angle)];
  }
  // cos
  if (close(1)) return special([R(0n)]);
  if (close(-1)) return special([pi]);
  if (rational && ratIsZero(rational)) return special([halfPi, mkMul([R(3n), halfPi])]);
  if (close(0.5)) return special([mkDiv(pi, R(3n)), mkMul([R(5n), mkDiv(pi, R(3n))])]);
  if (close(-0.5)) return special([mkMul([R(2n), mkDiv(pi, R(3n))]), mkMul([R(4n), mkDiv(pi, R(3n))])]);
  if (close(Math.SQRT1_2)) return special([mkDiv(pi, R(4n)), mkMul([R(7n), mkDiv(pi, R(4n))])]);
  if (close(-Math.SQRT1_2)) return special([mkMul([R(3n), mkDiv(pi, R(4n))]), mkMul([R(5n), mkDiv(pi, R(4n))])]);
  if (close(Math.sqrt(3) / 2)) return special([mkDiv(pi, R(6n)), mkMul([R(11n), mkDiv(pi, R(6n))])]);
  if (close(-Math.sqrt(3) / 2)) return special([mkMul([R(5n), mkDiv(pi, R(6n))]), mkMul([R(7n), mkDiv(pi, R(6n))])]);
  const angle = mkFn("acos", [right]);
  return [angle, mkMul([R(-1n), angle])];
}

// ---------------------------------------------------------------------------
// Seri, limit, analiz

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

function trigonometricPoleLimit(node, varName, pointNode, direction) {
  if (!containsFunction(node, new Set(["tan", "cot", "sec", "csc"]))) return null;
  const center = numericValueOf(pointNode);
  if (center === null || !Number.isFinite(center)) return null;
  const values = [];
  for (const h of [1e-3, 1e-5]) {
    const x = center + (direction === "+" ? h : -h);
    const value = numericValueOf(node, new Map([[varName, x]]));
    if (value === null || !Number.isFinite(value)) return null;
    values.push(value);
  }
  const [near, far] = values;
  // Kutupta değer h küçülürken yaklaşık 1/h büyür; düzenli trigonometrik
  // noktalarda bu büyüme oluşmaz.
  if (Math.abs(far) < 1e3 || Math.abs(far) < Math.abs(near) * 20 || Math.abs(near) < 10) return null;
  const sign = far < 0 ? -1 : 1;
  return { value: sign > 0 ? "oo" : "-oo", infinite: true, oddPower: true, sign };
}

function containsFunction(node, names) {
  if (!node || typeof node !== "object") return false;
  if (node.k === "fn" && names.has(node.name)) return true;
  if (node.k === "add") return node.terms.some((term) => containsFunction(term, names));
  if (node.k === "mul") return node.factors.some((factor) => containsFunction(factor, names));
  if (node.k === "pow") return containsFunction(node.base, names) || containsFunction(node.exp, names);
  if (node.k === "fn") return node.args.some((arg) => containsFunction(arg, names));
  return false;
}

function exponentialLimitAtInfinity(node, varName, pointNode) {
  if (infinityKind(pointNode) !== "oo" || node.k !== "pow") return null;
  const exponentSlope = linearSlope(node.exp, varName);
  if (!exponentSlope) return null;
  const exponentPoly = polyUnivariate(nodeToPoly(node.exp, [varName]), varName);
  if (!exponentPoly || exponentPoly.length > 2) return null;
  const exponentShift = exponentPoly[0] ?? ZERO_RAT;
  const terms = node.base.k === "add" ? node.base.terms : [node.base];
  let constant = null;
  let inverseCoefficient = null;
  for (const term of terms) {
    const value = rationalValueOf(term);
    if (value && !containsSymbol(term, varName)) {
      if (constant !== null) return null;
      constant = value;
      continue;
    }
    const parts = quotientParts(term);
    if (!parts || containsSymbol(parts.numerator, varName)) return null;
    const denominator = parts.denominator;
    if (denominator.k !== "sym" || denominator.name !== varName) return null;
    if (inverseCoefficient !== null) return null;
    inverseCoefficient = rationalValueOf(parts.numerator);
    if (!inverseCoefficient) return null;
  }
  if (!constant || !ratIsOne(constant) || !inverseCoefficient) return null;
  const exponent = ratMul(inverseCoefficient, { n: exponentSlope.n, d: exponentSlope.d });
  const shiftFactor = exponentShift.n === 0n ? null : exponentShift;
  void shiftFactor; // sabit üs çarpanı limiti değiştirmez.
  if (ratIsOne(exponent)) return { value: C("E"), infinite: false, oddPower: false, finite: true };
  return { value: mkFn("exp", [R(exponent.n, exponent.d)]), infinite: false, oddPower: false, finite: true };
}

function limitNode(node, varName, pointNode, direction, budget = null) {
  if (direction !== "+" && direction !== "-") fail("cas_invalid_direction");
  const pole = trigonometricPoleLimit(node, varName, pointNode, direction);
  if (pole) return pole;
  const exponential = exponentialLimitAtInfinity(node, varName, pointNode);
  if (exponential) return exponential;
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
    const approxValue = numericValueOf(node);
    if (approxValue !== null && Number.isFinite(approxValue)) {
      report.approximation = formatApproximateNumber(approxValue);
    }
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
  "sin", "cos", "tan", "cot", "sec", "csc", "asin", "acos", "atan", "atan2", "sinh", "cosh", "tanh",
  "csch", "sech", "coth", "acosh", "acoth", "acsch", "asech", "asinh", "atanh",
  "acot", "acsc", "asec", "sinc", "diracdelta",
  "exp", "ln", "log", "log2", "log10", "sqrt", "cbrt", "abs", "sign", "floor",
  "ceil", "round", "trunc", "factorial", "ncr", "npr", "binomial", "gcd", "lcm",
  "min", "max", "re", "im", "arg", "conjugate",
  // Matrisler
  "matrix", "det", "trace", "rank", "inv", "inverse", "eigenvals", "eigenvects",
  "charpoly", "rref", "nullspace", "pinv", "norm", "diagonalize", "transpose",
  // Permütasyonlar
  "permutation", "cycle",
  // Özel fonksiyonlar
  "gamma", "factorial2", "erf", "erfc", "erfi", "besselj", "besseli", "besselk",
  "bessely", "airyai", "airybi", "zeta", "loggamma", "stieltjes", "digamma",
  "polygamma", "beta", "bernoulli", "fibonacci", "lucas", "harmonic",
  "chebyshevt", "chebyshevu", "legendre", "assoc_legendre", "hermite", "laguerre",
  "resultant", "periodicity", "factorint", "nsimplify", "chop",
  "catalan", "rf", "root", "hyper", "meijerg",
]);

const MATRIX_FUNCTION_NAMES = new Set([
  "matrix", "det", "trace", "rank", "inv", "inverse", "eigenvals", "eigenvects",
  "charpoly", "rref", "nullspace", "pinv", "norm", "diagonalize", "transpose",
]);

const SPECIAL_FUNCTION_NAMES = new Set([
  "gamma", "factorial2", "erf", "erfc", "erfi", "besselj", "besseli", "besselk",
  "bessely", "airyai", "airybi", "zeta", "loggamma", "stieltjes", "digamma",
  "polygamma", "beta", "bernoulli", "fibonacci", "lucas", "harmonic",
  "chebyshevt", "chebyshevu", "legendre", "assoc_legendre", "hermite", "laguerre",
  "resultant", "periodicity", "factorint", "nsimplify", "chop",
]);

const CAS_OPERATIONS = new Set([
  "solve", "solveset", "expand", "factor", "factor_terms", "simplify", "cancel",
  "apart", "trigsimp", "diff", "differentiate", "derivative", "integrate", "limit", "series", "subs",
  "analyze", "nsolve", "nonlinsolve", "sum", "summation", "product",
  "integral", "symbols", "parse_latex",
  "together", "powsimp", "powdenest", "radsimp", "sqrtdenest", "logcombine", "expand_trig", "collect",
]);

const CAS_DISPLAY_FUNCTIONS = new Set([
  "to_binary", "to_hex", "to_octal", "bytes_to_hex", "popcount", "trailing_zeros",
  "ctz", "xor", "bin2int", "to_signed", "twos_complement",
]);

const CAS_ALL_FUNCTIONS = new Set([...CAS_MATH_FUNCTIONS, ...CAS_OPERATIONS, ...CAS_DISPLAY_FUNCTIONS]);

const TRANSFORM_OPERATIONS = new Set([
  "solve", "solveset", "expand", "factor", "factor_terms", "simplify", "cancel",
  "apart", "trigsimp", "diff", "differentiate", "derivative", "integrate", "limit", "series", "subs",
  "analyze", "nsolve", "nonlinsolve", "sum", "summation", "product", "integral",
  "symbols", "parse_latex",
  "together", "powsimp", "powdenest", "radsimp", "sqrtdenest", "logcombine", "expand_trig", "collect",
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
    const container = (node) => node && ["list", "tuple", "dict", "set", "family", "poly", "perm", "condset", "date", "datetime", "dur"].includes(node.k);
    const repeated = (containerNode, countNode) => {
      const count = rationalValueOf(countNode);
      if (!count || !ratIsInteger(count) || (containerNode.k !== "list" && containerNode.k !== "tuple")) {
        fail("cas_operation_error", { operation: "*" });
      }
      const amount = Number(count.n);
      if (!Number.isSafeInteger(amount) || Math.abs(amount) > 10000) fail("cas_limit", { limit: "10000 öge" });
      const items = amount <= 0 ? [] : Array.from({ length: amount }, () => containerNode.items).flat();
      return containerNode.k === "list" ? listNode(items) : tupNode(items);
    };
    switch (op) {
      case "+": {
        if (isDurationNode(left) && isDurationNode(right)) return checkedDurationFromMicros(durationMicros(left) + durationMicros(right));
        if (isDateNode(left) && isDurationNode(right)) return addDurationToDate(left, right);
        if (isDurationNode(left) && isDateNode(right)) return addDurationToDate(right, left);
        if (isDateNode(left) && !isDateNode(right) && !isDurationNode(right) &&
            !isCasContainerNode(right) && !isMat(right)) {
          return addDurationToDate(left, numericDurationFromDays(right));
        }
        if (isDateNode(right) && !isDateNode(left) && !isDurationNode(left) &&
            !isCasContainerNode(left) && !isMat(left)) {
          return addDurationToDate(right, numericDurationFromDays(left));
        }
        if (isDateOrDurationNode(left) || isDateOrDurationNode(right)) fail("invalid_expression");
        if (isMat(left) || isMat(right)) return matAddNodes(left, right);
        if (isPerm(left) && isPerm(right)) return permMultiply(left, right);
        if (container(left) || container(right)) fail("cas_operation_error", { operation: "+" });
        return mkAdd([left, right]);
      }
      case "-": {
        if (isDateNode(left) && isDateNode(right)) return dateDifference(left, right);
        if (isDurationNode(left) && isDurationNode(right)) return checkedDurationFromMicros(durationMicros(left) - durationMicros(right));
        if (isDateNode(left) && isDurationNode(right)) return addDurationToDate(left, checkedDurationFromMicros(-durationMicros(right)));
        if (isDateNode(left) && !isDateNode(right) && !isDurationNode(right) &&
            !isCasContainerNode(right) && !isMat(right)) {
          const duration = numericDurationFromDays(right);
          return addDurationToDate(left, checkedDurationFromMicros(-durationMicros(duration)));
        }
        if (isDateOrDurationNode(left) || isDateOrDurationNode(right)) fail("invalid_expression");
        if (isMat(left) || isMat(right)) return matSubNodes(left, right);
        if (container(left) || container(right)) fail("cas_operation_error", { operation: "-" });
        return mkAdd([left, mkMul([R(-1n), right])]);
      }
      case "*": case "*u":
        if (isDateOrDurationNode(left) || isDateOrDurationNode(right)) fail("invalid_expression");
        if ((left.k === "fn" && CONTAINER_RETURNING_CALLS.has(left.name)) ||
            (right.k === "fn" && CONTAINER_RETURNING_CALLS.has(right.name))) {
          return { k: "mul", factors: [left, right] };
        }
        if (isMat(left) || isMat(right)) return matMulNodes(left, right);
        if (isPerm(left) && isPerm(right)) return permMultiply(left, right);
        if (left.k === "list" || left.k === "tuple") return repeated(left, right);
        if (right.k === "list" || right.k === "tuple") return repeated(right, left);
        if (container(left) || container(right)) fail("cas_operation_error", { operation: "*" });
        return mkMul([left, right]);
      case "/":
        if (isDateOrDurationNode(left) || isDateOrDurationNode(right)) fail("invalid_expression");
        if (isMat(left)) {
          if (isMat(right)) fail("cas_operation_error", { operation: "/" });
          return matScaleNodes(left, mkPow(right, R(-1n)));
        }
        if (container(left) || container(right)) fail("cas_operation_error", { operation: "/" });
        return mkDiv(left, right);
      // Çözücü çağrılarının içinde denklemi koru; böylece solve/nsolve
      // sağı ve solu ayrı ayrı alabilir. Diğer bağlamlarda eski fark
      // temsilini kullanır.
      case "=":
        if (this.allowEquations) return { k: "equation", lhs: left, rhs: right };
        return mkAdd([left, mkMul([R(-1n), right])]);
      case "//": case "%":
        if (op === "//" && (isDateOrDurationNode(left) || isDateOrDurationNode(right))) {
          fail("invalid_expression");
        }
        if (isMat(left) && !isMat(right)) {
          return matNode(left.rows.map((row) => row.map((cell) => integerBinary(op, cell, right))));
        }
        return integerBinary(op, left, right);
      case "**":
        if (isDateOrDurationNode(left) || isDateOrDurationNode(right)) fail("invalid_expression");
        if (isMat(left) || isMat(right)) return matPowNodes(left, right);
        if (container(left) || container(right)) fail("cas_operation_error", { operation: "**" });
        return mkPow(left, right);
      case "&": case "|": case "^^": case "<<": case ">>": return bitwiseBinary(op, left, right);
      default: fail("invalid_expression");
    }
  }

  parsePrefix() {
    const token = this.next();
    if (!token) fail("missing_operand");
    switch (token.type) {
      case TokenType.UNARY_MINUS: {
        const operand = this.parseExpression(7);
        if (operand && ["list", "tuple", "dict", "set", "family", "poly", "perm", "condset"].includes(operand.k)) {
          fail("cas_operation_error", { operation: "u-" });
        }
        if (isMat(operand)) return matNegNode(operand);
        if (containsDurationLiteral(operand)) {
          try {
            const value = evalCasNode(operand, this.scope, this.budget);
            if (isDurationNode(value)) return checkedDurationFromMicros(-durationMicros(value));
          } catch {
            // Unsupported duration operations retain the ordinary error path.
          }
        }
        return mkMul([R(-1n), operand]);
      }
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
        if (this.peek() && this.peek().type === TokenType.RPAREN) {
          this.next();
          return tupNode([]);
        }
        const items = [this.parseExpression(0)];
        while (this.peek() && this.peek().type === TokenType.ARGSEP) {
          this.next();
          if (this.peek() && this.peek().type === TokenType.RPAREN) break;
          items.push(this.parseExpression(0));
        }
        this.expect(TokenType.RPAREN);
        return items.length === 1 ? items[0] : tupNode(items);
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
    if (scope.nodes && scope.nodes.has(name)) {
    return scope.nodes.get(name);
  }
  if (scope.values.has(name)) {
      if (scope.depth >= 12) fail("cas_limit", { limit: "değişken açılımı" });
      const text = scope.values.get(name);
      if (typeof text !== "string") fail("cas_invalid_value", { name });
      const nestedScope = { ...scope, depth: scope.depth + 1 };
      if (text === name) return S(name);
      const nested = parseCasText(exactCasInputText(text), nestedScope, this.budget);
      return evalCasNode(nested, nestedScope, this.budget);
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
    const previousEquationContext = this.allowEquations;
    this.allowEquations = previousEquationContext ||
      ["solve", "solveset", "nonlinsolve", "nsolve"].includes(name.toLowerCase());
    try {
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
    } finally {
      this.allowEquations = previousEquationContext;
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

function convertCasSquareBrackets(source) {
  let result = "";
  let quote = null;
  for (let index = 0; index < source.length; index += 1) {
    const character = source[index];
    if (quote) {
      result += character;
      if (character === "\\" && index + 1 < source.length) result += source[++index];
      else if (character === quote) quote = null;
      continue;
    }
    if (character === '"' || character === "'") { quote = character; result += character; continue; }
    if (character === "[") result += "(";
    else if (character === "]") result += ")";
    else result += character;
  }
  return result;
}

function parseCasExpression(text, scope, budget = null) {
  const source = convertCasSquareBrackets(String(text).trim());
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
  // Sonlandırıcı virgül ("(2,)") demetlerde geçerlidir; doğrulayıcıdan önce at.
  const usableTokens = tokens.filter((token, index) =>
    !(token.type === TokenType.ARGSEP && tokens[index + 1]?.type === TokenType.RPAREN));
  validateTokens(usableTokens, { allowTupleSeparators: true });
  const parser = new CasParser(usableTokens, stringScope, budget);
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
    k: "equation",
    lhs: parseCasText(lhsText, scope, budget),
    rhs: parseCasText(rhsText, scope, budget),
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
  const nodes = session.casNodes ?? new Map();
  const assumptions = session.casAssumptions ?? new Map();
  return { values, functions, nodes, assumptions, depth: 0 };
}

function requireSymbol(node, operation) {
  if (!node || node.k !== "sym") fail("cas_operation_error", { operation });
  return node.name;
}

function evalCasNode(node, scope, budget = null) {
  if (typeof node === "string") return node;
  switch (node.k) {
    case "rat": case "sym": case "const": case "str":
    case "perm": case "date": case "datetime": case "dur":
    case "poly": case "condset":
      return node;
    case "mat": case "list": case "tuple": case "dict": case "set": case "family":
      return mapExtendedChildren(node, (child) => evalCasNode(child, scope, budget));
    case "add": {
      const terms = node.terms.map((term) => evalCasNode(term, scope, budget));
      if (terms.some(isMat)) return terms.slice(1).reduce((result, term) => matAddNodes(result, term), terms[0]);
      if (terms.some(isDurationNode)) {
        if (terms.every(isDurationNode)) return checkedDurationFromMicros(terms.reduce((sum, term) => sum + durationMicros(term), 0n));
        fail("cas_operation_error", { operation: "+" });
      }
      if (terms.some(isCasContainerNode)) fail("cas_operation_error", { operation: "+" });
      return mkAdd(terms);
    }
    case "mul": {
      const factors = node.factors.map((factor) => evalCasNode(factor, scope, budget));
      if (factors.some(isMat)) return factors.slice(1).reduce((result, factor) => matMulNodes(result, factor), factors[0]);
      if (factors.some(isPerm)) {
        if (factors.every(isPerm)) return factors.reduce((result, factor) => permMultiply(result, factor));
        fail("cas_operation_error", { operation: "*" });
      }
      if (factors.some((factor) => factor.k === "list" || factor.k === "tuple")) {
        if (factors.length === 2) {
          const container = factors.find((factor) => factor.k === "list" || factor.k === "tuple");
          const count = factors.find((factor) => factor !== container);
          return repeatCasContainerNode(container, count);
        }
        fail("cas_operation_error", { operation: "*" });
      }
      if (factors.some(isCasContainerNode)) fail("cas_operation_error", { operation: "*" });
      return mkMul(factors);
    }
    case "pow": {
      const base = evalCasNode(node.base, scope, budget);
      const exponent = evalCasNode(node.exp, scope, budget);
      if (isMat(base)) return matPowNodes(base, exponent);
      if (isPerm(base)) return permPowNode(base, exponent);
      if (isCasContainerNode(base) || isCasContainerNode(exponent)) fail("cas_operation_error", { operation: "**" });
      return mkPow(base, exponent);
    }
    case "fn":
      return evalCasCall(node, scope, budget);
    case "equation":
      return { k: "equation", lhs: evalCasNode(node.lhs, scope, budget), rhs: evalCasNode(node.rhs, scope, budget) };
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
    return applyMathFunction(name, evaluated, scope, budget);
  }
  fail("cas_unknown_function", { function: name });
}

// Düğümü a + b*i (a, b rasyonel) olarak ayırır; ayrılamazsa null.
function complexRationalParts(node) {
  const terms = node.k === "add" ? node.terms : [node];
  let real = ZERO_RAT;
  let imaginary = ZERO_RAT;
  for (const term of terms) {
    const separated = removeI(term);
    if (!separated) return null;
    if (separated.isImag) imaginary = ratAdd(imaginary, separated.value);
    else real = ratAdd(real, separated.value);
  }
  return { real, imaginary };
}

function applyMathFunction(name, args, scope = null, budget = null) {
  if (MATRIX_FUNCTION_NAMES.has(name)) return applyMatrixFunction(name, args);
  if (name === "permutation" || name === "cycle") return applyPermFunction(name, args);
  if (SPECIAL_FUNCTION_NAMES.has(name)) return evalSpecialFunction(name, args);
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
    const parts = complexRationalParts(args[0]);
    if (parts) {
      const { real, imaginary } = parts;
      if (name === "re") return R(real.n, real.d);
      if (name === "im") return R(imaginary.n, imaginary.d);
      if (name === "conjugate") {
        return imaginary.n === 0n
          ? R(real.n, real.d)
          : mkAdd([R(real.n, real.d), mkMul([R(-imaginary.n, imaginary.d), C("i")])]);
      }
      // arg: kadran düzeltmeli atan
      if (imaginary.n === 0n) return real.n > 0n ? R(0n) : C("pi");
      if (real.n === 0n) {
        return imaginary.n > 0n
          ? mkDiv(C("pi"), R(2n))
          : mkMul([R(-1n), mkDiv(C("pi"), R(2n))]);
      }
      const ratio = mkFn("atan", [mkDiv(R(imaginary.n, imaginary.d), R(real.n, real.d))]);
      if (real.n > 0n) return ratio;
      return imaginary.n > 0n ? mkAdd([ratio, C("pi")]) : mkSub(ratio, C("pi"));
    }
    return { k: "fn", name, args };
  }
  if (name === "sinc") {
    if (args.length !== 1) fail("cas_function_arguments", { function: name });
    const value = rationalValueOf(args[0]);
    if (value && value.n === 0n) return R(1n);
    // Sabit argümanda sin biliniyorsa sinc = sin(a)/a açıkça hesaplanır
    // (ör. sinc(pi) = 0, sinc(pi/2) = 2/pi); sembolik argümanda sinc korunur.
    if (freeSymbols(args[0]).size === 0) {
      const sin = mkFn("sin", [args[0]]);
      if (sin.k !== "fn" || sin.name !== "sin") {
        return simplifyNode(mkDiv(sin, args[0]));
      }
    }
    return mkFn("sinc", args);
  }
  if (name === "diracdelta") {
    if (args.length < 1 || args.length > 2) fail("cas_function_arguments", { function: name });
    return mkFn("diracdelta", args);
  }
  if (name === "catalan") {
    if (args.length !== 0) fail("cas_function_arguments", { function: name });
    return C("catalan");
  }
  if (name === "rf") {
    if (args.length !== 2) fail("cas_function_arguments", { function: name });
    const count = rationalValueOf(args[1]);
    if (count && ratIsInteger(count) && count.n >= 0n && count.n <= 1000n) {
      const factors = [];
      for (let k = 0n; k < count.n; k += 1n) factors.push(mkAdd([args[0], R(k)]));
      return factors.length ? mkMul(factors) : R(1n);
    }
    return mkFn("rf", args);
  }
  if (name === "root") {
    if (args.length !== 2) fail("cas_function_arguments", { function: name });
    return mkPow(args[0], mkDiv(R(1n), args[1]));
  }
  if (name === "hyper" || name === "meijerg") {
    // Python tarafındaki demet girdisi matris sayılır, düz girdi sayı
    // olarak okunamaz; hata kodları bilinçli olarak eşlenir.
    if (args.some((arg) => arg.k === "tuple")) fail("cas_invalid_matrix");
    fail("invalid_number", { literal: name });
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

function boundLimits(args, operation) {
  if (args.length === 2 && args[1].k === "tuple" && args[1].items.length === 3) {
    return args[1].items;
  }
  if (args.length === 4) return args.slice(1);
  fail("cas_function_arguments", { function: operation });
}

function evalRatPoly(coeffs, x) {
  let acc = ZERO_RAT;
  for (let i = coeffs.length - 1; i >= 0; i -= 1) {
    acc = ratAdd(ratMul(acc, x), coeffs[i]);
  }
  return acc;
}

// S(n) = Σ_{k=0}^n P(k) ön ek toplamının katsayı dizisi (artan üs).
// Newton ileri farkları: S(n) = Σ_j Δ^j S(0) · C(n, j).
function prefixSumCoefficients(coeffs) {
  const degree = coeffs.length - 1;
  const values = [];
  let acc = ZERO_RAT;
  for (let n = 0; n <= degree + 1; n += 1) {
    acc = ratAdd(acc, evalRatPoly(coeffs, { n: BigInt(n), d: 1n }));
    values.push(acc);
  }
  const diffs = [];
  let level = values;
  for (let j = 0; j <= degree + 1; j += 1) {
    diffs.push(level[0]);
    level = level.slice(1).map((value, i) => ratSub(value, level[i]));
  }
  const result = Array.from({ length: degree + 2 }, () => ({ n: 0n, d: 1n }));
  let binom = [{ n: 1n, d: 1n }];
  for (let j = 0; j <= degree + 1; j += 1) {
    if (diffs[j].n !== 0n) {
      for (let i = 0; i < binom.length; i += 1) {
        result[i] = ratAdd(result[i], ratMul(diffs[j], binom[i]));
      }
    }
    const next = Array.from({ length: binom.length + 1 }, () => ({ n: 0n, d: 1n }));
    for (let i = 0; i < binom.length; i += 1) {
      next[i + 1] = ratAdd(next[i + 1], binom[i]);
      next[i] = ratSub(next[i], ratMul(binom[i], { n: BigInt(j), d: 1n }));
    }
    const divisor = { n: BigInt(j + 1), d: 1n };
    binom = next.map((coeff) => ratDiv(coeff, divisor));
  }
  return result;
}

// Çarpanı r^k geometrik kuvveti olarak eşler; r (rasyonel) ya da null döner.
// (a^m)^n biçimi de a^(m*n) olarak düzleştirilir.
function matchGeometricPower(factor, varName) {
  if (factor.k !== "pow") return null;
  const expNodes = [factor.exp];
  let base = factor.base;
  if (base.k === "pow") {
    expNodes.push(base.exp);
    base = base.base;
  }
  const baseRat = ratOfNode(base);
  if (!baseRat) return null;
  let expCoeff = 1n;
  for (const expNode of expNodes) {
    const expRat = ratOfNode(expNode);
    if (expRat && ratIsInteger(expRat)) {
      expCoeff *= expRat.n;
      continue;
    }
    let coeff = null;
    if (expNode.k === "sym" && expNode.name === varName) {
      coeff = 1n;
    } else if (expNode.k === "mul") {
      const { coeff: split, rest } = splitCoeff(expNode);
      if (rest && rest.k === "sym" && rest.name === varName && ratIsInteger(split)) {
        coeff = split.n;
      }
    }
    if (coeff === null) return null;
    expCoeff *= coeff;
  }
  if (expCoeff > 64n || expCoeff < -64n) return null;
  return ratPowInt(baseRat, expCoeff);
}

// Terimi katsayı · r^k · P(k) (P en çok ikinci derece) olarak ayrıştırır.
function extractGeometric(term, varName) {
  const factors = term.k === "mul" ? term.factors : [term];
  let r = null;
  const rest = [];
  const coeffFactors = [];
  for (const factor of factors) {
    if (!containsSymbol(factor, varName)) {
      coeffFactors.push(factor);
      continue;
    }
    if (r === null) {
      const matched = matchGeometricPower(factor, varName);
      if (matched) {
        r = matched;
        continue;
      }
    }
    rest.push(factor);
  }
  if (r === null) return null;
  const restNode = rest.length ? mkMul(rest) : R(1n);
  const poly = nodeToPoly(restNode, [varName]);
  if (!poly) return null;
  const coeffs = polyUnivariate(poly, varName);
  if (!coeffs || coeffs.length > 3) return null;
  return {
    coeffNode: coeffFactors.length ? mkMul(coeffFactors) : R(1n),
    r,
    coeffs,
  };
}

// Σ_{k=n}^∞ P(k) r^k kuyruk toplamı (r ≠ 1, n tam sayı).
function geometricTailSum(geo, nRat) {
  const { r, coeffs } = geo;
  const oneMinusR = ratSub(ONE_RAT, r);
  const oneMinusRSq = ratMul(oneMinusR, oneMinusR);
  const rn = ratPowInt(r, nRat.n);
  let total = ratMul(coeffs[0] ?? ZERO_RAT, ratDiv(rn, oneMinusR));
  if (coeffs.length > 1) {
    const s1 = ratMul(rn, ratAdd(
      ratDiv(nRat, oneMinusR),
      ratDiv(r, oneMinusRSq),
    ));
    total = ratAdd(total, ratMul(coeffs[1], s1));
  }
  if (coeffs.length > 2) {
    const nn = ratMul(nRat, nRat);
    const term1 = ratDiv(nn, oneMinusR);
    const term2 = ratDiv(ratMul({ n: 2n, d: 1n }, ratMul(nRat, r)), oneMinusRSq);
    const term3 = ratDiv(ratMul(r, ratAdd(ONE_RAT, r)), ratMul(oneMinusRSq, oneMinusR));
    const s2 = ratMul(rn, ratAdd(ratAdd(term1, term2), term3));
    total = ratAdd(total, ratMul(coeffs[2], s2));
  }
  return total;
}

function boundSumCall(args, budget = null) {
  if (args.length < 2) fail("cas_function_arguments", { function: "summation" });
  const [variableNode, lowerNode, upperNode] = boundLimits(args, "summation");
  if (variableNode.k !== "sym") fail("cas_function_arguments", { function: "summation" });
  const varName = variableNode.name;
  const term = args[0];
  const unevaluated = () => mkFn("sum", [term, tupNode([variableNode, lowerNode, upperNode])]);
  const lower = rationalValueOf(lowerNode);
  const upper = rationalValueOf(upperNode);
  const upperIsOo = upperNode.k === "const" && upperNode.name === "oo";
  const diverges = (coeffNode) => {
    const value = rationalValueOf(coeffNode);
    if (value) {
      if (value.n === 0n) return R(0n);
      return value.n < 0n ? mkMul([R(-1n), C("oo")]) : C("oo");
    }
    return mkMul([coeffNode, C("oo")]);
  };

  if (!containsSymbol(term, varName)) {
    if (upperIsOo) return diverges(term);
  } else if (upperIsOo) {
    // Harmonik ve ters-kare kalıpları ile geometrik kuyruklar.
    const parts = quotientParts(term);
    if (parts && !containsSymbol(parts.numerator, varName)) {
      const den = parts.denominator;
      let denExp = null;
      if (den.k === "sym" && den.name === varName) denExp = ONE_RAT;
      else if (den.k === "pow" && den.base.k === "sym" && den.base.name === varName) {
        denExp = ratOfNode(den.exp);
      }
      if (denExp && ratIsInteger(denExp)) {
        if (denExp.n === 1n) return diverges(parts.numerator);
        if (denExp.n === 2n && lower && lower.n === 1n && lower.d === 1n) {
          return mkMul([parts.numerator, mkPow(C("pi"), R(2n)), R(1n, 6n)]);
        }
      }
    }
    const geo = extractGeometric(term, varName);
    if (geo && lower && ratIsInteger(lower)) {
      const cmpOne = ratCompare(geo.r, ONE_RAT);
      if (cmpOne !== 0 && ratCompare(ratAbs(geo.r), ONE_RAT) < 0) {
        const tail = geometricTailSum(geo, lower);
        return mkMul([geo.coeffNode, R(tail.n, tail.d)]);
      }
      if (cmpOne !== 0) {
        const lead = geo.coeffs[geo.coeffs.length - 1];
        return diverges(mkMul([geo.coeffNode, R(lead.n, lead.d)]));
      }
      const lead = geo.coeffs[geo.coeffs.length - 1];
      return diverges(mkMul([geo.coeffNode, R(lead.n, lead.d)]));
    }
    return unevaluated();
  }

  // Sembolik üst sınırlı polinom toplamı: S(üst) - S(alt - 1).
  if (lower && ratIsInteger(lower) && !upper && !containsSymbol(upperNode, varName)) {
    const poly = nodeToPoly(term, [varName], budget);
    if (poly) {
      const coeffs = polyUnivariate(poly, varName);
      if (coeffs && coeffs.length <= 33) {
        tick(budget, coeffs.length);
        const prefix = prefixSumCoefficients(coeffs);
        const prefixNode = polyToNodeFromArray(prefix, varName);
        const atUpper = expandNodeSmart(subsNode(prefixNode, varName, upperNode), budget);
        const atLower = evalRatPoly(prefix, ratSub(lower, ONE_RAT));
        return expandNodeSmart(mkSub(atUpper, R(atLower.n, atLower.d)), budget);
      }
    }
  }

  if (!lower || !upper || !ratIsInteger(lower) || !ratIsInteger(upper)) return unevaluated();

  // Sonlu geometrik toplamlar kapalı biçimde (büyük aralıklarda da).
  const geo = extractGeometric(term, varName);
  if (geo && ratCompare(geo.r, ONE_RAT) !== 0) {
    const total = ratSub(
      geometricTailSum(geo, lower),
      geometricTailSum(geo, ratAdd(upper, ONE_RAT)),
    );
    return mkMul([geo.coeffNode, R(total.n, total.d)]);
  }

  // Polinom toplamları ön ek toplam polinomuyla (büyük aralıklarda da).
  const poly = nodeToPoly(term, [varName], budget);
  if (poly) {
    const coeffs = polyUnivariate(poly, varName);
    if (coeffs && coeffs.length <= 33) {
      tick(budget, coeffs.length);
      const prefix = prefixSumCoefficients(coeffs);
      const total = ratSub(
        evalRatPoly(prefix, upper),
        evalRatPoly(prefix, ratSub(lower, ONE_RAT)),
      );
      return R(total.n, total.d);
    }
  }

  const first = Number(lower.n);
  const last = Number(upper.n);
  if (!Number.isSafeInteger(first) || !Number.isSafeInteger(last) || Math.abs(last - first) > 10000) {
    fail("cas_limit", { limit: "10000 terim" });
  }
  let result = R(0n);
  for (let value = first; value <= last; value += 1) {
    const sub = subsNode(term, varName, R(BigInt(value)));
    result = mkAdd([result, simplifyNode(expandNodeSmart(sub, budget), budget)]);
  }
  return simplifyNode(expandNodeSmart(result, budget), budget);
}

function boundProductCall(args) {
  if (args.length < 2) fail("cas_function_arguments", { function: "product" });
  const limits = boundLimits(args, "product");
  return mkFn("product", [args[0], tupNode(limits)]);
}

function boundIntegralCall(args) {
  if (args.length < 2) fail("cas_function_arguments", { function: "integral" });
  const limits = boundLimits(args, "integral");
  return mkFn("integral", [args[0], tupNode(limits)]);
}

function symbolsFromArguments(args, scope) {
  const names = [];
  const assumptions = new Map();
  for (const arg of args) {
    if (arg.k === "sym") names.push(arg.name);
    else if (arg.k === "mul" && arg.factors.every((factor) => factor.k === "sym")) {
      names.push(...arg.factors.map((factor) => factor.name));
    } else fail("cas_invalid_name");
  }
  if (!names.length || new Set(names).size !== names.length) fail("cas_invalid_name");
  if (!scope.assumptions) scope.assumptions = new Map();
  for (const name of names) {
    scope.assumptions.set(name, assumptions.get(name) ?? {});
  }
  return names.length === 1 ? S(names[0]) : tupNode(names.map(S));
}

function evaluateSymbolsDeclaration(statement, session) {
  const match = /^symbols\s*\(([\s\S]*)\)$/i.exec(statement.trim());
  if (!match) return null;
  const parts = splitTopLevelText(match[1], ",").map((part) => part.trim()).filter(Boolean);
  const names = [];
  const keywordAssumptions = new Map();
  for (const part of parts) {
    const assignment = /^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(True|False)$/i.exec(part);
    if (assignment) {
      keywordAssumptions.set(assignment[1].toLowerCase(), assignment[2].toLowerCase() === "true");
      continue;
    }
    const group = part.split(/\s+/).filter(Boolean);
    for (const name of group) {
      if (!isIdentifier(name)) fail("cas_invalid_name", { name });
      names.push(name.toLowerCase());
    }
  }
  if (!names.length || new Set(names).size !== names.length) fail("cas_invalid_name");
  if (!session.casNodes) session.casNodes = new Map();
  if (!session.casAssumptions) session.casAssumptions = new Map();
  for (const name of names) {
    // nodes önceliği, "x" metninin kendisini sonsuza dek açmasını önler.
    session.casNodes.set(name, S(name));
    if (!session.variables.has(name)) session.variables.set(name, name);
    session.casAssumptions.set(name, Object.fromEntries(keywordAssumptions));
  }
  const result = names.length === 1 ? S(names[0]) : tupNode(names.map(S));
  const rendered = nodeToString(result);
  session.lastAssignment = names.length === 1 ? names[0] : null;
  session.lastInfo = false;
  return session.commit(rendered);
}

// ---------------------------------------------------------------------------
// Ek işlemler: together / powsimp / powdenest / radsimp / sqrtdenest /
// expand_trig / collect (Python CAS kayıt defteriyle aynı adlar)
// ---------------------------------------------------------------------------

function fractionParts(node) {
  switch (node.k) {
    case "add": {
      let num = R(0n);
      let den = R(1n);
      for (const term of node.terms) {
        const part = fractionParts(term);
        num = mkAdd([mkMul([num, part.den]), mkMul([part.num, den])]);
        den = mkMul([den, part.den]);
      }
      return { num, den };
    }
    case "mul": {
      let num = R(1n);
      let den = R(1n);
      for (const factor of node.factors) {
        const part = fractionParts(factor);
        num = mkMul([num, part.num]);
        den = mkMul([den, part.den]);
      }
      return { num, den };
    }
    case "pow": {
      const exp = ratOfNode(node.exp);
      if (exp && ratIsInteger(exp)) {
        if (exp.n >= 0n) return { num: mkPow(node.base, node.exp), den: R(1n) };
        return { num: R(1n), den: mkPow(node.base, R(-exp.n, exp.d)) };
      }
      return { num: node, den: R(1n) };
    }
    default:
      return { num: node, den: R(1n) };
  }
}

function factorExponent(factor) {
  if (factor.k === "pow") {
    const exp = ratOfNode(factor.exp);
    return exp && ratIsInteger(exp) ? exp : null;
  }
  return ONE_RAT;
}

// İfadeyi çarpandan böler (node / factor); bölünemezse null döner.
function extractFactor(node, factor) {
  if (nodeKey(node) === nodeKey(factor)) return R(1n);
  if (node.k === "mul") {
    const factors = [...node.factors];
    for (let i = 0; i < factors.length; i += 1) {
      const current = factors[i];
      if (nodeKey(current) === nodeKey(factor)) {
        factors.splice(i, 1);
        return factors.length ? mkMul(factors) : R(1n);
      }
      const currentExp = factorExponent(current);
      const factorExp = factorExponent(factor);
      const currentBase = current.k === "pow" ? current.base : current;
      const factorBase = factor.k === "pow" ? factor.base : factor;
      if (!currentExp || !factorExp || nodeKey(currentBase) !== nodeKey(factorBase)) continue;
      const diff = ratSub(currentExp, factorExp);
      if (diff.n < 0n) continue;
      if (diff.n === 0n) factors.splice(i, 1);
      else factors[i] = mkPow(currentBase, R(diff.n, diff.d));
      return factors.length ? mkMul(factors) : R(1n);
    }
    return null;
  }
  if (node.k === "add") {
    const parts = [];
    for (const term of node.terms) {
      const quotient = extractFactor(term, factor);
      if (quotient === null) return null;
      parts.push(quotient);
    }
    return mkAdd(parts);
  }
  return null;
}

function togetherNode(node, budget = null) {
  const symbols = [...freeSymbols(node)];
  if (symbols.length === 1) {
    const rational = nodeToRational(node, symbols, budget);
    if (rational) {
      const normalized = normalizeRational(rational, symbols[0]);
      if (normalized) {
        const numArr = polyUnivariate(normalized.num, symbols[0]);
        const denArr = polyUnivariate(normalized.den, symbols[0]);
        if (numArr && denArr) {
          const numNode = polyToNodeFromArray(numArr, symbols[0]);
          const denNode = polyToNodeFromArray(denArr, symbols[0]);
          const denRat = ratOfNode(denNode);
          return denRat && ratIsOne(denRat) ? numNode : mkDiv(numNode, denNode);
        }
      }
    }
  }
  const parts = fractionParts(node);
  const denRat = ratOfNode(parts.den);
  if (denRat && ratIsOne(denRat)) return node;
  let num = parts.num;
  const denFactors = parts.den.k === "mul" ? [...parts.den.factors] : [parts.den];
  const unitFactors = [];
  for (const factor of denFactors) {
    const exp = factorExponent(factor);
    const base = factor.k === "pow" ? factor.base : factor;
    if (exp && ratIsInteger(exp) && exp.n > 0n && exp.n <= 64n) {
      for (let i = 0n; i < exp.n; i += 1n) unitFactors.push(base);
    } else {
      unitFactors.push(factor);
    }
  }
  const remaining = [];
  for (const factor of unitFactors) {
    const cancelled = extractFactor(num, factor);
    if (cancelled !== null) num = cancelled;
    else remaining.push(factor);
  }
  const den = remaining.length ? mkMul(remaining) : R(1n);
  const finalDen = ratOfNode(den);
  return finalDen && ratIsOne(finalDen) ? num : mkDiv(num, den);
}

function powsimpNode(node) {
  switch (node.k) {
    case "add":
      return mkAdd(node.terms.map(powsimpNode));
    case "fn":
      return mkFn(node.name, node.args.map(powsimpNode));
    case "pow": {
      const base = powsimpNode(node.base);
      if (base.k === "fn" && base.name === "exp") {
        const exp = ratOfNode(node.exp);
        if (exp) return mkFn("exp", [mkMul([R(exp.n, exp.d), base.args[0]])]);
      }
      return mkPow(base, powsimpNode(node.exp));
    }
    case "mul": {
      const rest = [];
      let expSum = null;
      for (const factor of node.factors.map(powsimpNode)) {
        let expArg = null;
        if (factor.k === "fn" && factor.name === "exp") {
          expArg = factor.args[0];
        } else if (factor.k === "pow" && factor.base.k === "fn" && factor.base.name === "exp") {
          const exp = ratOfNode(factor.exp);
          if (exp) expArg = mkMul([R(exp.n, exp.d), factor.base.args[0]]);
        }
        if (expArg !== null) expSum = expSum === null ? expArg : mkAdd([expSum, expArg]);
        else rest.push(factor);
      }
      if (expSum !== null) rest.push(mkFn("exp", [expSum]));
      // Aynı tabanlı kuvvetleri birleştir: x^a * x^b -> x^(a+b).
      const groups = new Map();
      for (const factor of rest) {
        const base = factor.k === "pow" ? factor.base : factor;
        const key = nodeKey(base);
        const exp = factor.k === "pow" ? factor.exp : R(1n);
        const existing = groups.get(key);
        if (existing) existing.exps.push(exp);
        else groups.set(key, { base, exps: [exp] });
      }
      const combined = [];
      for (const { base, exps } of groups.values()) {
        if (exps.length === 1) {
          const only = exps[0];
          combined.push(only.k === "rat" && only.n === 1n && only.d === 1n ? base : mkPow(base, only));
        } else {
          combined.push(mkPow(base, mkAdd(exps)));
        }
      }
      return mkMul(combined);
    }
    default:
      return node;
  }
}

function powdenestNode(node) {
  switch (node.k) {
    case "add":
      return mkAdd(node.terms.map(powdenestNode));
    case "mul":
      return mkMul(node.factors.map(powdenestNode));
    case "fn":
      return mkFn(node.name, node.args.map(powdenestNode));
    case "pow": {
      const base = powdenestNode(node.base);
      const exp = ratOfNode(node.exp);
      if (base.k === "pow" && exp && ratIsInteger(exp)) {
        return mkPow(base.base, mkMul([base.exp, node.exp]));
      }
      if (base.k === "fn" && base.name === "exp" && exp && ratIsInteger(exp)) {
        return mkFn("exp", [mkMul([node.exp, base.args[0]])]);
      }
      return mkPow(base, powdenestNode(node.exp));
    }
    default:
      return node;
  }
}

function isSqrtForm(node) {
  if (node.k === "fn" && node.name === "sqrt" && node.args.length === 1) return true;
  if (node.k === "pow") {
    const exp = ratOfNode(node.exp);
    return !!exp && exp.n === 1n && exp.d === 2n;
  }
  return false;
}

function sqrtArgument(node) {
  return node.k === "fn" ? node.args[0] : node.base;
}

function containsSqrt(node) {
  switch (node.k) {
    case "fn":
      return node.name === "sqrt" || node.args.some(containsSqrt);
    case "pow": {
      const exp = ratOfNode(node.exp);
      if (exp && !ratIsInteger(exp)) return true;
      return containsSqrt(node.base) || containsSqrt(node.exp);
    }
    case "add":
      return node.terms.some(containsSqrt);
    case "mul":
      return node.factors.some(containsSqrt);
    default:
      return false;
  }
}

function conjugateRadical(node) {
  if (node.k !== "add") return containsSqrt(node) ? mkMul([R(-1n), node]) : node;
  return mkAdd(node.terms.map((term) =>
    containsSqrt(term) ? mkMul([R(-1n), term]) : term));
}

function simplifyRadicalPowers(node) {
  switch (node.k) {
    case "pow": {
      const base = simplifyRadicalPowers(node.base);
      const exp = ratOfNode(node.exp);
      if (isSqrtForm(base) && exp && ratIsInteger(exp)) {
        const arg = sqrtArgument(base);
        if (exp.n >= 0n && exp.n % 2n === 0n) return mkPow(arg, R(exp.n / 2n));
        if (exp.n > 0n) return mkMul([mkPow(arg, R((exp.n - 1n) / 2n)), base]);
      }
      return mkPow(base, simplifyRadicalPowers(node.exp));
    }
    case "mul":
      return mkMul(node.factors.map(simplifyRadicalPowers));
    case "add":
      return mkAdd(node.terms.map(simplifyRadicalPowers));
    case "fn":
      return mkFn(node.name, node.args.map(simplifyRadicalPowers));
    default:
      return node;
  }
}

function expandWithRadicals(node, budget) {
  let current = expandNodeSmart(node, budget);
  for (let i = 0; i < 4; i += 1) {
    const next = simplifyRadicalPowers(current);
    if (nodeKey(next) === nodeKey(current)) break;
    current = next;
  }
  return current;
}

function radsimpNode(node, budget = null) {
  let current = node;
  for (let round = 0; round < 3; round += 1) {
    const parts = fractionParts(current);
    const denFactors = parts.den.k === "mul" ? parts.den.factors : [parts.den];
    const plans = [];
    for (const factor of denFactors) {
      if (factor.k === "add" && containsSqrt(factor)) {
        plans.push(conjugateRadical(factor));
      } else if (factor.k === "pow" && factor.base.k === "add" && containsSqrt(factor.base)) {
        const exp = ratOfNode(factor.exp);
        if (exp && ratIsInteger(exp) && exp.n > 0n && exp.n <= 8n) {
          let conj = R(1n);
          for (let k = 0n; k < exp.n; k += 1n) conj = mkMul([conj, conjugateRadical(factor.base)]);
          plans.push(conj);
        }
      }
    }
    if (!plans.length) break;
    const multiplier = plans.length > 1 ? mkMul(plans) : plans[0];
    const num = expandWithRadicals(mkMul([parts.num, multiplier]), budget);
    const den = expandWithRadicals(mkMul([parts.den, multiplier]), budget);
    const denRat = ratOfNode(den);
    let next;
    if (denRat && denRat.n === -1n && denRat.d === 1n) {
      next = expandWithRadicals(mkMul([num, R(-1n)]), budget);
    } else {
      next = mkDiv(num, den);
    }
    if (nodeKey(next) === nodeKey(current)) break;
    current = next;
  }
  return tidyRationalDenominator(current);
}

// (6 - 2*sqrt(5))/4 -> (3 - sqrt(5))/2 gibi ortak tam böleni paydayla böler.
function tidyRationalDenominator(node) {
  if (node.k !== "mul") return node;
  const { coeff, rest } = splitCoeff(node);
  if (rest === null) return node;
  // Katsayı 1/d biçiminde (payda tam sayı) değilse uygulanmaz.
  if (coeff.n !== 1n || coeff.d <= 1n || coeff.d > 1000000000n) return node;
  const den = coeff.d;
  const terms = rest.k === "add" ? rest.terms : [rest];
  const coeffs = terms.map((term) => splitCoeff(term).coeff);
  const divisors = [];
  for (let d = 1n; d * d <= den; d += 1n) {
    if (den % d === 0n) {
      divisors.push(d);
      if (d * d !== den) divisors.push(den / d);
    }
  }
  divisors.sort((a, b) => (a > b ? -1 : a < b ? 1 : 0));
  for (const d of divisors) {
    if (d <= 1n) continue;
    if (!coeffs.every((c) => c.n % (d * c.d) === 0n)) continue;
    const divided = mkAdd(terms.map((term) => {
      const { coeff: termCoeff, rest: restNode } = splitCoeff(term);
      const scaled = ratDiv(termCoeff, { n: d, d: 1n });
      return restNode === null
        ? R(scaled.n, scaled.d)
        : mkMul([R(scaled.n, scaled.d), restNode]);
    }));
    return mkDiv(divided, R(den / d));
  }
  return node;
}

function perfectSquareRat(value) {
  if (value.n < 0n) return null;
  const rootN = perfectRoot(value.n, 2n);
  const rootD = perfectRoot(value.d, 2n);
  if (rootN === null || rootD === null) return null;
  return rat(rootN, rootD);
}

// sqrt(a + b*sqrt(c)) = sqrt(u) + sqrt(v) açılımı; u + v = a, 4uv = b²c.
function denestRadical(inner) {
  const terms = inner.k === "add" ? inner.terms : [inner];
  let constant = null;
  let radical = null;
  for (const term of terms) {
    const value = rationalValueOf(term);
    if (value) {
      if (constant !== null) return null;
      constant = value;
      continue;
    }
    if (radical !== null) return null;
    const { coeff, rest } = splitCoeff(term);
    if (!rest || !isSqrtForm(rest)) return null;
    const c = rationalValueOf(sqrtArgument(rest));
    if (!c) return null;
    radical = { coeff, c };
  }
  if (constant === null || radical === null) return null;
  const a = constant;
  const b = radical.coeff;
  const c = radical.c;
  if (b.n === 0n || c.n <= 0n) return null;
  const disc = ratSub(ratMul(a, a), ratMul(ratMul(b, b), c));
  const d = perfectSquareRat(disc);
  if (d === null) return null;
  const two = { n: 2n, d: 1n };
  const u = ratDiv(ratAdd(a, d), two);
  const v = ratDiv(ratSub(a, d), two);
  if (u.n < 0n || v.n < 0n) return null;
  const sqrtOfRat = (value) => {
    if (value.n === 0n) return R(0n);
    const root = perfectSquareRat(value);
    if (root !== null) return R(root.n, root.d);
    return mkFn("sqrt", [R(value.n, value.d)]);
  };
  const first = sqrtOfRat(u);
  const second = sqrtOfRat(v);
  return b.n < 0n ? mkAdd([first, mkMul([R(-1n), second])]) : mkAdd([first, second]);
}

function sqrtdenestNode(node) {
  if (isSqrtForm(node)) {
    const inner = sqrtdenestNode(sqrtArgument(node));
    const denested = denestRadical(inner);
    return denested !== null ? denested : mkFn("sqrt", [inner]);
  }
  switch (node.k) {
    case "add":
      return mkAdd(node.terms.map(sqrtdenestNode));
    case "mul":
      return mkMul(node.factors.map(sqrtdenestNode));
    case "pow":
      return mkPow(sqrtdenestNode(node.base), sqrtdenestNode(node.exp));
    case "fn":
      return mkFn(node.name, node.args.map(sqrtdenestNode));
    default:
      return node;
  }
}

function expandTrigNode(node) {
  switch (node.k) {
    case "mul": {
      const factors = node.factors.map(expandTrigNode);
      const sinIndex = factors.findIndex((f) => f.k === "fn" && f.name === "sin");
      const cosIndex = factors.findIndex((f) => f.k === "fn" && f.name === "cos");
      if (
        sinIndex >= 0 && cosIndex >= 0 &&
        nodeKey(factors[sinIndex].args[0]) === nodeKey(factors[cosIndex].args[0])
      ) {
        const arg = factors[sinIndex].args[0];
        const rest = factors.filter((_, i) => i !== sinIndex && i !== cosIndex);
        return mkMul([R(1n, 2n), mkFn("sin", [mkMul([R(2n), arg])]), ...rest]);
      }
      return mkMul(factors);
    }
    case "add":
      return mkAdd(node.terms.map(expandTrigNode));
    case "pow":
      return mkPow(expandTrigNode(node.base), expandTrigNode(node.exp));
    case "fn":
      return mkFn(node.name, node.args.map(expandTrigNode));
    default:
      return node;
  }
}

function collectNode(expr, varNode) {
  if (!varNode || varNode.k !== "sym") fail("cas_function_error", { function: "collect" });
  if (expr.k !== "add") return expr;
  const varName = varNode.name;
  const parts = [];
  for (const term of expr.terms) {
    const { coeff, rest } = splitCoeff(term);
    if (rest === null) return expr;
    if (rest.k === "sym" && rest.name === varName) {
      parts.push({ coeff, factor: null });
      continue;
    }
    if (rest.k !== "mul") return expr;
    const index = rest.factors.findIndex((f) => f.k === "sym" && f.name === varName);
    if (index < 0) return expr;
    const others = rest.factors.filter((_, i) => i !== index);
    parts.push({ coeff, factor: others.length ? mkMul(others) : null });
  }
  const inner = mkAdd(parts.map(({ coeff, factor }) =>
    factor === null ? R(coeff.n, coeff.d) : mkMul([R(coeff.n, coeff.d), factor])));
  // Python collect çıktısında değişken çarpanı başa gelir; mkMul sıralaması
  // bunu bozacağı için toplam çarpan ham düğüm olarak kurulur.
  return inner.k === "add"
    ? { k: "mul", factors: [S(varName), inner] }
    : mkMul([S(varName), inner]);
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
    case "together":
      if (args.length !== 1) fail("cas_function_arguments", { function: name });
      return togetherNode(args[0], budget);
    case "powsimp":
      if (args.length !== 1) fail("cas_function_arguments", { function: name });
      return powsimpNode(args[0]);
    case "powdenest":
      if (args.length !== 1) fail("cas_function_arguments", { function: name });
      return powdenestNode(args[0]);
    case "radsimp":
      if (args.length !== 1) fail("cas_function_arguments", { function: name });
      return radsimpNode(args[0], budget);
    case "sqrtdenest":
      if (args.length !== 1) fail("cas_function_arguments", { function: name });
      return sqrtdenestNode(args[0]);
    case "logcombine":
      if (args.length !== 1) fail("cas_function_arguments", { function: name });
      // SymPy'nin varsayılan davranışı (force olmadan) bu girdilerde
      // logaritmaları birleştirmez.
      return args[0];
    case "expand_trig":
      if (args.length !== 1) fail("cas_function_arguments", { function: name });
      return expandTrigNode(args[0]);
    case "collect":
      if (args.length > 2) fail("cas_function_error", { function: name });
      if (args.length !== 2) fail("cas_function_arguments", { function: name });
      return collectNode(args[0], args[1]);
    case "sum": case "summation": {
      return boundSumCall(args, budget);
    }
    case "product": {
      return boundProductCall(args);
    }
    case "integral": {
      return boundIntegralCall(args);
    }
    case "symbols": {
      return symbolsFromArguments(args, scope);
    }
    case "diff": case "differentiate": case "derivative": {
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
      let variableNode;
      let lowerNode = null;
      let upperNode = null;
      if (args.length === 1) {
        // SymPy integrate(expr) kullanır; tek serbest sembol varsa onu,
        // sıfır veya birden çok sembol varsa belirtik değişken ister.
        const symbols = [...freeSymbols(args[0])];
        if (symbols.length !== 1) fail("cas_function_error", { function: name });
        variableNode = S(symbols[0]);
      } else if (args.length === 2 && args[1].k === "tuple" && args[1].items.length === 3) {
        [variableNode, lowerNode, upperNode] = args[1].items;
      } else if (args.length === 2 && args[1].k === "sym") {
        variableNode = args[1];
      } else if (args.length === 4 && args[1].k === "sym") {
        variableNode = args[1];
        lowerNode = args[2];
        upperNode = args[3];
      } else {
        fail("cas_function_arguments", { function: name });
      }
      const varName = requireSymbol(variableNode, "integrate");
      const antiderivative = integrateNode(args[0], varName, budget);
      if (lowerNode === null) return simplifyNode(expandNodeSmart(antiderivative, budget), budget);
      const upper = simplifyTree(subsNode(antiderivative, varName, upperNode), budget);
      const lower = simplifyTree(subsNode(antiderivative, varName, lowerNode), budget);
      return simplifyNode(mkSub(upper, lower), budget);
    }
    case "solve": case "solveset": case "nonlinsolve": {
      return solveCall(args, budget, name);
    }
    case "nsolve": {
      if (args.length < 2 || args.length > 3) fail("cas_function_arguments", { function: name });
      const varName = requireSymbol(args[1], "nsolve");
      const expression = args[0].k === "equation" ? mkSub(args[0].lhs, args[0].rhs) : args[0];
      const guessNode = args.length === 3 ? args[2] : R(0n);
      const guess = rationalValueOf(guessNode);
      if (!guess) fail("cas_operation_error", { operation: "nsolve" });
      return nsolveNumeric(expression, varName, Number(guess.n) / Number(guess.d), budget);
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
  const f = (x) => numericValueOf(node, new Map([[varName, x]]));
  // SymPy nsolve varsayılan olarak mpmath.findroot/secant kullanır. İkinci
  // başlangıç noktası x0 + 0.25'tir; bu, özellikle türevi sıfır olan
  // başlangıçlarda hangi kökün seçileceğini de belirler.
  const secant = (start) => {
    let x0 = start;
    let x1 = start + 0.25;
    let f0 = f(x0);
    if (f0 === 0) return x0;
    if (!Number.isFinite(f0)) return null;
    let best = x0;
    let bestResidual = Math.abs(f0);
    for (let iteration = 0; iteration < 60; iteration += 1) {
      const f1 = f(x1);
      if (!Number.isFinite(f1)) return null;
      if (Math.abs(f1) < bestResidual) {
        best = x1;
        bestResidual = Math.abs(f1);
      }
      if (f1 === 0) return x1;
      const interval = x1 - x0;
      if (!interval) break;
      const slope = (f1 - f0) / interval;
      if (!Number.isFinite(slope) || slope === 0) break;
      const next = x1 - f1 / slope;
      if (!Number.isFinite(next)) break;
      x0 = x1;
      f0 = f1;
      x1 = next;
      if (Math.abs(interval) <= 1e-14 * Math.max(1, Math.abs(x1))) return x1;
    }
    return Number.isFinite(f(best)) && Math.abs(f(best)) <= 1e-8 ? best : null;
  };

  let approximate = secant(guess);
  // mpmath'ın 15 basamaklı çıktısında ikili kayan nokta son basamağı
  // değişebiliyor. Polinom denklemlerinde mevcut kesin kökleri sayısal
  // aday olarak kullanıp sekantın seçtiği kökü koruyoruz.
  if (approximate !== null) {
    try {
      const roots = solveEquationNodes(node, R(0n), varName, budget);
      let nearest = null;
      let distance = Infinity;
      for (const root of roots) {
        const value = numericValueOf(root);
        if (value === null || !Number.isFinite(value)) continue;
        const candidateDistance = Math.abs(value - approximate);
        if (candidateDistance < distance) {
          nearest = value;
          distance = candidateDistance;
        }
      }
      if (nearest !== null && distance <= 1e-6 * Math.max(1, Math.abs(approximate))) {
        approximate = nearest;
      }
    } catch {
      // Kesin kök bulunamaması sayısal sonucu geçersiz kılmaz.
    }
  }
  if (approximate === null || !Number.isFinite(f(approximate)) || Math.abs(f(approximate)) > 1e-8) {
    fail("cas_function_error", { function: "nsolve" });
  }
  // sympify(mpf(0)) tam sıfır olarak gösterilir; diğer değerler SymPy'nin
  // varsayılan 15 anlamlı basamaklı Float biçimindedir.
  return approximate === 0 ? "0" : approximate.toPrecision(15);
}

// Sayısal değerlendirme; sembolik sonuçların yaklaşık gösterimi, nsolve ve
// kutup limiti teşhisi için kullanılır. Başka serbest sembol varsa null döner.
function numericValueOf(node, assignments = new Map()) {
  if (!node || typeof node !== "object") return null;
  try {
    switch (node.k) {
      case "rat": return Number(node.n) / Number(node.d);
      case "sym": return assignments.has(node.name) ? assignments.get(node.name) : null;
      case "const": {
        if (node.name === "pi") return Math.PI;
        if (node.name === "e" || node.name === "E") return Math.E;
        if (node.name === "EulerGamma") return 0.5772156649015329;
        if (node.name === "oo") return Infinity;
        return null;
      }
      case "add": {
        let result = 0;
        for (const term of node.terms) {
          const value = numericValueOf(term, assignments);
          if (value === null) return null;
          result += value;
        }
        return result;
      }
      case "mul": {
        let result = 1;
        for (const factor of node.factors) {
          const value = numericValueOf(factor, assignments);
          if (value === null) return null;
          result *= value;
        }
        return result;
      }
      case "pow": {
        const base = numericValueOf(node.base, assignments);
        const exponent = numericValueOf(node.exp, assignments);
        if (base === null || exponent === null) return null;
        const result = base ** exponent;
        return Number.isNaN(result) ? null : result;
      }
      case "fn": {
        // Sınırlı integral ve çarpımda sınır tuple'ı sayısal bir argüman
        // değildir; değişken bağlamıyla birlikte değerlendirilmelidir.
        if (node.name === "product") return numericProduct(node.args[1], node.args[0], assignments);
        if (node.name === "integral") return numericIntegral(node.args[0], node.args[1], assignments);
        const args = node.args.map((arg) => numericValueOf(arg, assignments));
        if (args.some((arg) => arg === null)) return null;
        const [x, y] = args;
        switch (node.name) {
          case "sin": return Math.sin(x);
          case "cos": return Math.cos(x);
          case "tan": return Math.tan(x);
          case "cot": return Math.cos(x) / Math.sin(x);
          case "sec": return 1 / Math.cos(x);
          case "csc": return 1 / Math.sin(x);
          case "asin": return Math.asin(x);
          case "acos": return Math.acos(x);
          case "atan": return Math.atan(x);
          case "atan2": return Math.atan2(x, y);
          case "sinh": return Math.sinh(x);
          case "cosh": return Math.cosh(x);
          case "tanh": return Math.tanh(x);
          case "exp": return Math.exp(x);
          case "ln": return x > 0 ? Math.log(x) : null;
          case "log": return x > 0 && (args.length === 1 || y > 0) ?
            (args.length === 1 ? Math.log(x) : Math.log(x) / Math.log(y)) : null;
          case "log2": return x > 0 ? Math.log2(x) : null;
          case "log10": return x > 0 ? Math.log10(x) : null;
          case "sqrt": return x >= 0 ? Math.sqrt(x) : null;
          case "cbrt": return Math.cbrt(x);
          case "abs": return Math.abs(x);
          case "sign": return Math.sign(x);
          case "floor": return Math.floor(x);
          case "ceil": return Math.ceil(x);
          case "round": return Math.round(x);
          case "trunc": return Math.trunc(x);
          case "erf": return erfNumeric(x);
          case "erfc": return erfcNumeric(x);
          case "erfi": return erfiNumeric(x);
          case "gamma": return gammaNumeric(x);
          case "beta": {
            const ab = x + y;
            const ga = gammaNumeric(x);
            const gb = gammaNumeric(y);
            const gab = gammaNumeric(ab);
            return ga !== null && gb !== null && gab !== null && gab !== 0 ? ga * gb / gab : null;
          }
          case "stieltjes": return stieltjesNumeric(x, y);
          case "loggamma": {
            const value = gammaNumeric(x);
            return value !== null && value > 0 ? Math.log(value) : null;
          }
          case "zeta": return zetaNumeric(x);
          default: return null;
        }
      }
      default: return null;
    }
  } catch {
    return null;
  }
}

function erfNumeric(x) {
  if (!Number.isFinite(x)) return x > 0 ? 1 : x < 0 ? -1 : null;
  if (x === 0) return 0;
  const sign = x < 0 ? -1 : 1;
  const z = Math.abs(x);
  const squared = z * z;
  let value;
  if (squared <= 4) {
    // erf(x) = 2/sqrt(pi) * sum (-1)^n x^(2n+1)/(n!(2n+1)).
    let term = z;
    let sum = z;
    for (let n = 1; n <= 10000; n += 1) {
      term *= -squared / n * (2 * n - 1) / (2 * n + 1);
      sum += term;
      if (Math.abs(term) <= 1e-17 * Math.max(1, Math.abs(sum))) break;
    }
    value = 2 / Math.sqrt(Math.PI) * sum;
  } else {
    value = 1 - regularizedGammaQHalf(squared);
  }
  return sign * value;
}

function regularizedGammaQHalf(z) {
  // Q(1/2,z) = erfc(sqrt(z)); Lentz continued fraction for z > 4.
  const a = 0.5;
  let b = z + 1 - a;
  let c = 1e300;
  let d = 1 / b;
  let h = d;
  for (let i = 1; i <= 10000; i += 1) {
    const an = -i * (i - a);
    b += 2;
    d = an * d + b;
    if (Math.abs(d) < 1e-300) d = 1e-300;
    c = b + an / c;
    if (Math.abs(c) < 1e-300) c = 1e-300;
    d = 1 / d;
    const delta = d * c;
    h *= delta;
    if (Math.abs(delta - 1) < 2e-16) break;
  }
  return Math.exp(-z + a * Math.log(z) - 0.5 * Math.log(Math.PI)) * h;
}

function erfcNumeric(x) {
  if (!Number.isFinite(x)) return x > 0 ? 0 : x < 0 ? 2 : null;
  if (x < 0) return 2 - erfcNumeric(-x);
  if (x === 0) return 1;
  return x * x <= 4 ? 1 - erfNumeric(x) : regularizedGammaQHalf(x * x);
}

function erfiNumeric(x) {
  if (!Number.isFinite(x) || Math.abs(x) > 3) return null;
  const squared = x * x;
  let term = x;
  let sum = x;
  for (let n = 1; n <= 10000; n += 1) {
    term *= squared / n * (2 * n - 1) / (2 * n + 1);
    sum += term;
    if (Math.abs(term) <= 1e-17 * Math.max(1, Math.abs(sum))) break;
  }
  return 2 / Math.sqrt(Math.PI) * sum;
}

function logGammaNumeric(x) {
  if (!Number.isFinite(x) || (x <= 0 && Number.isInteger(x)) || x <= 0) return null;
  if (x < 0.5) {
    const sine = Math.sin(Math.PI * x);
    return Math.log(Math.PI) - Math.log(Math.abs(sine)) - logGammaNumeric(1 - x);
  }
  // Lanczos g=7, dokuz katsayı. log biçiminde değerlendirme, gamma
  // çarpanlarının taşmasını ve yuvarlama hatasını azaltır.
  const coefficients = [
    0.99999999999980993, 676.5203681218851, -1259.1392167224028,
    771.32342877765313, -176.61502916214059, 12.507343278686905,
    -0.13857109526572012, 9.9843695780195716e-6, 1.5056327351493116e-7,
  ];
  const z = x - 1;
  let series = coefficients[0];
  for (let i = 1; i < coefficients.length; i += 1) series += coefficients[i] / (z + i);
  const t = z + 7.5;
  return 0.5 * Math.log(2 * Math.PI) + (z + 0.5) * Math.log(t) - t + Math.log(series);
}

function gammaNumeric(x) {
  if (!Number.isFinite(x)) return null;
  if (x <= 0 && Number.isInteger(x)) return Infinity;
  if (x < 0) {
    const sine = Math.sin(Math.PI * x);
    const denominator = gammaNumeric(1 - x);
    return denominator === null ? null : Math.PI / (sine * denominator);
  }
  const logarithm = logGammaNumeric(x);
  return logarithm === null ? null : Math.exp(logarithm);
}

function zetaNumeric(s) {
  if (!Number.isFinite(s) || s === 1) return s === 1 ? Infinity : null;
  if (s === 0) return -0.5;
  if (s < 0) {
    // Fonksiyonel denklem: ζ(s)=2^s π^(s-1) sin(πs/2) Γ(1-s) ζ(1-s).
    return 2 ** s * Math.PI ** (s - 1) * Math.sin(Math.PI * s / 2) *
      gammaNumeric(1 - s) * zetaNumeric(1 - s);
  }
  const bernoulli = [0, 1 / 6, -1 / 30, 1 / 42, -1 / 30, 5 / 66,
    -691 / 2730, 7 / 6, -3617 / 510, 43867 / 798, -174611 / 330];
  const n = 32;
  let sum = 0;
  for (let k = 1; k < n; k += 1) sum += k ** (-s);
  let tail = n ** (1 - s) / (s - 1) + 0.5 * n ** (-s);
  let rising = s;
  let factorial = 2;
  for (let k = 1; k <= 10; k += 1) {
    if (k > 1) {
      rising *= (s + 2 * k - 3) * (s + 2 * k - 2);
      factorial *= (2 * k - 1) * (2 * k);
    }
    const term = bernoulli[k] / factorial * rising * n ** (-s - 2 * k + 1);
    tail += term;
    if (k >= 4 && Math.abs(term) < 1e-18 * Math.max(1, Math.abs(tail))) break;
  }
  return sum + tail;
}

const STIELTJES_AT_ONE = [
  0.577215664901532861, -0.0728158454836767249, -0.00969036319287231848,
  0.00205383442030334587, 0.00232537006546730006, 0.000793323817301062702,
  -0.000238769345430199610, -0.000527289567057751046, -0.000352123353803039510,
  -0.0000343947744180880482, 0.000205332814909064795,
];

function stieltjesNumeric(order, a) {
  if (!Number.isFinite(order) || !Number.isFinite(a) || order < 0 || !Number.isInteger(order)) return null;
  if (a === 1 && order < STIELTJES_AT_ONE.length) return STIELTJES_AT_ONE[order];
  if (order === 0) return 0.577215664901532861;
  // Genel a için doğrudan tanımdan kararlı bir yaklaşım; küçük n ve makul
  // sınırlar için yeterlidir. Diğer durumlarda yaklaşık gösterim atlanır.
  if (a > 0 && order <= 4) {
    const count = 20000;
    let sum = 0;
    for (let k = 1; k <= count; k += 1) sum += (a + k - 1) ** (-1) * Math.log(a + k - 1) ** order;
    return sum - Math.log(a + count) ** (order + 1) / (order + 1);
  }
  return null;
}

function numericProduct(limitsNode, expression, assignments) {
  if (!limitsNode || limitsNode.k !== "tuple" || limitsNode.items.length !== 3) return null;
  const [variable, lower, upper] = limitsNode.items;
  if (variable.k !== "sym") return null;
  const lo = numericValueOf(lower, assignments);
  const hi = numericValueOf(upper, assignments);
  if (lo === null || hi === null || !Number.isInteger(lo) || !Number.isInteger(hi)) return null;
  let result = 1;
  for (let n = lo; n <= hi; n += 1) {
    const nextAssignments = new Map(assignments);
    nextAssignments.set(variable.name, n);
    const value = numericValueOf(expression, nextAssignments);
    if (value === null) return null;
    result *= value;
  }
  return result;
}

function numericIntegral(expression, limitsNode, assignments) {
  if (!limitsNode || limitsNode.k !== "tuple" || limitsNode.items.length !== 3) return null;
  const [variable, lower, upper] = limitsNode.items;
  if (variable.k !== "sym") return null;
  const a = numericValueOf(lower, assignments);
  const b = numericValueOf(upper, assignments);
  if (a === null || b === null || !Number.isFinite(a) || !Number.isFinite(b)) return null;
  const steps = 1000;
  const h = (b - a) / steps;
  let sum = 0;
  for (let i = 0; i <= steps; i += 1) {
    const nextAssignments = new Map(assignments);
    nextAssignments.set(variable.name, a + i * h);
    const value = numericValueOf(expression, nextAssignments);
    if (value === null) return null;
    const weight = i === 0 || i === steps ? 1 : i % 2 ? 4 : 2;
    sum += weight * value;
  }
  return sum * h / 3;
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

function formatApproximateNumber(value) {
  if (!Number.isFinite(value)) return null;
  if (Object.is(value, -0)) value = 0;
  return value.toPrecision(15);
}

function renderCasResult(node) {
  // Python SymbolicSession sonucu tam biçimiyle basar; yaklaşık ondalık
  // yalnızca "?" analiz raporunda (approximation alanı) yer alır.
  return nodeToString(node);
}

function exactCasInputText(text) {
  const index = String(text).indexOf(" ≈ ");
  return index < 0 ? String(text) : String(text).slice(0, index);
}

/**
 * Sayısal kiplerdeki "ifade = ifade" denklemlerini CAS çözücüyle çözer
 * (Python tarafındaki `_solve_equation` karşılığı). Oturum değerleri
 * kanonik metinlerine çevrilip kapsam değerleri olarak taşınır. Sonuç
 * Python'daki gibi metin olarak döner; denklem değilse `null`.
 */
export function solveEquationForNumeric(text, names) {
  const budget = makeBudget();
  const emptyScope = () => ({
    values: new Map(),
    functions: new Map(),
    nodes: new Map(),
    assumptions: new Map(),
    depth: 0,
  });
  const values = new Map();
  for (const [name, value] of Object.entries(names ?? {})) {
    const text = formatResult(value);
    try {
      parseCasText(text, emptyScope(), budget);
      values.set(name, text);
    } catch {
      // CAS'a taşınamayan değer kapsam dışında bırakılır.
    }
  }
  const scope = { ...emptyScope(), values };
  const equation = parseCasEquation(text, scope, budget);
  if (!equation) return null;
  const solvedEquation = evalCasNode(equation, scope, budget);
  const solved = solveCall([solvedEquation], budget, "solve");
  return nodeToString(solved);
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

  const symbolDeclaration = evaluateSymbolsDeclaration(statement, session);
  if (symbolDeclaration) return symbolDeclaration;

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
    const body = parseCasText(bodyText, bodyScope, budget);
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
      return session.commit(renderCasResult(valueNode));
    }
    // Denklem: otomatik çözüm. Birden çok sembol varsa ilk sembol
    // çözülür; diğerleri parametre olarak bırakılır.
    const solvedEquation = evalCasNode(equation, scope, budget);
    if (isDateOrDurationNode(solvedEquation.lhs) || isDateOrDurationNode(solvedEquation.rhs)) {
      fail("cas_operation_error", { operation: "solve" });
    }
    const solved = solveCall([solvedEquation], budget, "solve");
    const rendered = nodeToString(solved);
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
  const parsed = parseCasText(statement, scope, budget);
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
  else rendered = renderCasResult(resultNode);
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
// ---------------------------------------------------------------------------
// Matrisler (tam rasyonel girdilerle; SymPy ImmutableMatrix ile aynı metin)
// ---------------------------------------------------------------------------

const MATRIX_NODE = "mat";
const isMat = (node) => !!node && node.k === MATRIX_NODE;
const matNode = (rows) => ({ k: MATRIX_NODE, rows });
const matDims = (m) => ({ rows: m.rows.length, cols: m.rows[0].length });

function ratMatRows(node) {
  if (!isMat(node)) return null;
  const rows = [];
  for (const row of node.rows) {
    const converted = [];
    for (const cell of row) {
      const value = ratOfNode(cell);
      if (!value) return null;
      converted.push(value);
    }
    rows.push(converted);
  }
  return rows;
}

function ratMatFromRows(rows) {
  return matNode(rows.map((row) => row.map((c) => R(c.n, c.d))));
}

function ratMatAdd(a, b) {
  return a.map((row, i) => row.map((c, j) => ratAdd(c, b[i][j])));
}

function ratMatSub(a, b) {
  return a.map((row, i) => row.map((c, j) => ratSub(c, b[i][j])));
}

function ratMatScale(a, factor) {
  return a.map((row) => row.map((c) => ratMul(c, factor)));
}

function ratMatMul(a, b) {
  const n = a.length;
  const m = b[0].length;
  const inner = b.length;
  const out = [];
  for (let i = 0; i < n; i += 1) {
    const row = [];
    for (let j = 0; j < m; j += 1) {
      let sum = ZERO_RAT;
      for (let k = 0; k < inner; k += 1) sum = ratAdd(sum, ratMul(a[i][k], b[k][j]));
      row.push(sum);
    }
    out.push(row);
  }
  return out;
}

function ratMatTranspose(a) {
  return a[0].map((_, j) => a.map((row) => row[j]));
}

function ratMatIdentity(n) {
  return Array.from({ length: n }, (_, i) =>
    Array.from({ length: n }, (_, j) => (i === j ? ONE_RAT : ZERO_RAT)),
  );
}

function ratMatTrace(a) {
  let sum = ZERO_RAT;
  for (let i = 0; i < a.length; i += 1) sum = ratAdd(sum, a[i][i]);
  return sum;
}

function ratMatDet(a) {
  const n = a.length;
  const work = a.map((row) => row.map((c) => ({ ...c })));
  let determinant = ONE_RAT;
  for (let col = 0; col < n; col += 1) {
    let pivot = -1;
    for (let row = col; row < n; row += 1) {
      if (work[row][col].n !== 0n) { pivot = row; break; }
    }
    if (pivot < 0) return ZERO_RAT;
    if (pivot !== col) {
      [work[col], work[pivot]] = [work[pivot], work[col]];
      determinant = ratNeg(determinant);
    }
    const pivotValue = work[col][col];
    determinant = ratMul(determinant, pivotValue);
    for (let row = col + 1; row < n; row += 1) {
      if (work[row][col].n === 0n) continue;
      const factor = ratDiv(work[row][col], pivotValue);
      for (let c = col; c < n; c += 1) {
        work[row][c] = ratSub(work[row][c], ratMul(factor, work[col][c]));
      }
    }
  }
  return determinant;
}

function ratMatRref(a) {
  const rows = a.length;
  const cols = a[0].length;
  const work = a.map((row) => row.map((c) => ({ ...c })));
  const pivots = [];
  let lead = 0;
  for (let r = 0; r < rows && lead < cols; r += 1) {
    let i = r;
    while (work[i][lead].n === 0n) {
      i += 1;
      if (i === rows) {
        i = r;
        lead += 1;
        if (lead === cols) return { rows: work, pivots };
      }
    }
    [work[r], work[i]] = [work[i], work[r]];
    const pivotValue = work[r][lead];
    work[r] = work[r].map((c) => ratDiv(c, pivotValue));
    for (let j = 0; j < rows; j += 1) {
      if (j === r || work[j][lead].n === 0n) continue;
      const factor = work[j][lead];
      work[j] = work[j].map((c, k) => ratSub(c, ratMul(factor, work[r][k])));
    }
    pivots.push(lead);
    lead += 1;
  }
  return { rows: work, pivots };
}

function ratMatRank(a) {
  return ratMatRref(a).pivots.length;
}

function ratMatInverse(a) {
  const n = a.length;
  const augmented = a.map((row, i) => {
    const identity = Array.from({ length: n }, (_, j) => (i === j ? ONE_RAT : ZERO_RAT));
    return [...row.map((c) => ({ ...c })), ...identity];
  });
  const { rows, pivots } = ratMatRref(augmented);
  if (pivots.length !== n || pivots.some((p, i) => p !== i)) return null;
  return rows.map((row) => row.slice(n));
}

function ratMatNullspace(a) {
  const cols = a[0].length;
  const { rows, pivots } = ratMatRref(a);
  const free = [];
  for (let j = 0; j < cols; j += 1) if (!pivots.includes(j)) free.push(j);
  return free.map((freeColumn) => {
    const vector = Array.from({ length: cols }, () => ZERO_RAT);
    vector[freeColumn] = ONE_RAT;
    pivots.forEach((pivotColumn, rowIndex) => {
      vector[pivotColumn] = ratNeg(rows[rowIndex][freeColumn]);
    });
    return vector;
  });
}

function ratMatPinv(a) {
  const m = a.length;
  const n = a[0].length;
  const { pivots } = ratMatRref(a);
  const rank = pivots.length;
  if (rank === 0) return Array.from({ length: n }, () => Array.from({ length: m }, () => ZERO_RAT));
  // A = C*R: C, bağımsız sütunlarından; R ise RREF'deki katsayılarından
  // oluşan tam sıralı bir factorization. Bu, rank-deficient matrislerde de
  // Moore–Penrose tersini verir.
  const c = a.map((row) => pivots.map((column) => row[column]));
  const augmented = c.map((row, i) => [...row, ...a[i]]);
  const reduced = ratMatRref(augmented).rows;
  const r = reduced.slice(0, rank).map((row) => row.slice(rank));
  const ct = ratMatTranspose(c);
  const rt = ratMatTranspose(r);
  const ctcInverse = ratMatInverse(ratMatMul(ct, c));
  const rrtInverse = ratMatInverse(ratMatMul(r, rt));
  if (!ctcInverse || !rrtInverse) return null;
  return ratMatMul(rt, ratMatMul(rrtInverse, ratMatMul(ctcInverse, ct)));
}

// Faddeev–LeVerrier: det(lambda*I - A) = lambda^n + c1*lambda^(n-1) + ... + cn
function ratMatCharpoly(a) {
  const n = a.length;
  let b = ratMatIdentity(n);
  const coefficients = [ONE_RAT];
  for (let k = 1; k <= n; k += 1) {
    const c = ratMatMul(a, b);
    const ck = ratDiv(ratNeg(ratMatTrace(c)), { n: BigInt(k), d: 1n });
    coefficients.push(ck);
    b = c.map((row, i) => row.map((value, j) => (i === j ? ratAdd(value, ck) : value)));
  }
  return coefficients;
}

function ratMatPow(a, exponent) {
  const n = a.length;
  if (exponent === 0n) return ratMatIdentity(n);
  if (exponent < 0n) {
    const inverse = ratMatInverse(a);
    if (!inverse) fail("cas_operation_error", { operation: "power" });
    return ratMatPow(inverse, -exponent);
  }
  let result = ratMatIdentity(n);
  let base = a;
  let exp = exponent;
  while (exp > 0n) {
    if (exp & 1n) result = ratMatMul(result, base);
    exp >>= 1n;
    if (exp > 0n) base = ratMatMul(base, base);
  }
  return result;
}

function matAddNodes(a, b) {
  if (!isMat(a) || !isMat(b)) fail("cas_operation_error", { operation: "+" });
  if (a.rows.length !== b.rows.length || a.rows[0].length !== b.rows[0].length) {
    fail("cas_operation_error", { operation: "+" });
  }
  return matNode(a.rows.map((row, i) => row.map((c, j) => mkAdd([c, b.rows[i][j]]))));
}

function matSubNodes(a, b) {
  if (!isMat(a) || !isMat(b)) fail("cas_operation_error", { operation: "-" });
  if (a.rows.length !== b.rows.length || a.rows[0].length !== b.rows[0].length) {
    fail("cas_operation_error", { operation: "-" });
  }
  return matNode(a.rows.map((row, i) => row.map((c, j) => mkSub(c, b.rows[i][j]))));
}

function matNegNode(a) {
  if (!isMat(a)) fail("cas_operation_error", { operation: "u-" });
  return matNode(a.rows.map((row) => row.map((c) => mkMul([R(-1n), c]))));
}

function matMulNodes(a, b) {
  const aMat = isMat(a);
  const bMat = isMat(b);
  if (!aMat && !bMat) return mkMul([a, b]);
  if (aMat && !bMat) return matNode(a.rows.map((row) => row.map((c) => mkMul([c, b]))));
  if (!aMat && bMat) return matNode(b.rows.map((row) => row.map((c) => mkMul([a, c]))));
  if (a.rows[0].length !== b.rows.length) fail("cas_operation_error", { operation: "*" });
  const rows = [];
  for (let i = 0; i < a.rows.length; i += 1) {
    const row = [];
    for (let j = 0; j < b.rows[0].length; j += 1) {
      let sum = R(0n);
      for (let k = 0; k < b.rows.length; k += 1) sum = mkAdd([sum, mkMul([a.rows[i][k], b.rows[k][j]])]);
      row.push(sum);
    }
    rows.push(row);
  }
  return matNode(rows);
}

function matScaleNodes(a, scalar) {
  if (!isMat(a)) fail("cas_operation_error", { operation: "*" });
  return matNode(a.rows.map((row) => row.map((c) => mkMul([c, scalar]))));
}

function matPowNodes(a, exponentNode) {
  if (!isMat(a)) return mkPow(a, exponentNode);
  const exponent = ratOfNode(exponentNode);
  if (!exponent || !ratIsInteger(exponent)) fail("cas_operation_error", { operation: "**" });
  if (a.rows.length !== a.rows[0].length) fail("cas_operation_error", { operation: "**" });
  const power = exponent.n;
  if (power < 0n) {
    const inverse = matInverseNode(a);
    return matPowNodes(inverse, R(-power));
  }
  let result = ratMatFromRows(ratMatIdentity(a.rows.length));
  let base = a;
  let remaining = power;
  while (remaining > 0n) {
    if (remaining & 1n) result = matMulNodes(result, base);
    remaining >>= 1n;
    if (remaining > 0n) base = matMulNodes(base, base);
  }
  return result;
}

function matDetNode(a) {
  const rows = ratMatRows(a);
  if (rows) {
    const determinant = ratMatDet(rows);
    return R(determinant.n, determinant.d);
  }
  if (a.rows.length !== a.rows[0].length) fail("cas_function_error", { function: "det" });
  if (a.rows.length === 1) return a.rows[0][0];
  if (a.rows.length === 2) {
    const [[p, q], [r, s]] = a.rows;
    return mkSub(mkMul([p, s]), mkMul([q, r]));
  }
  let determinant = R(0n);
  for (let column = 0; column < a.rows.length; column += 1) {
    const minor = a.rows.slice(1).map((row) => row.filter((_, index) => index !== column));
    const term = mkMul([a.rows[0][column], matDetNode(matNode(minor))]);
    determinant = column % 2 === 0 ? mkAdd([determinant, term]) : mkSub(determinant, term);
  }
  return determinant;
}

function matTraceNode(a) {
  if (a.rows.length !== a.rows[0].length) fail("cas_function_error", { function: "trace" });
  return mkAdd(a.rows.map((row, index) => row[index]));
}

function matrixCellSimplify(cell) {
  try { return simplifyNode(cell); } catch { return cell; }
}

function matrixCellZero(cell) {
  const value = rationalValueOf(cell);
  if (value) return value.n === 0n;
  try {
    const simplified = simplifyNode(cell);
    const simplifiedValue = rationalValueOf(simplified);
    return simplifiedValue ? simplifiedValue.n === 0n : nodeToString(simplified) === "0";
  } catch {
    return false;
  }
}

function symbolicMatIdentityRows(n) {
  return Array.from({ length: n }, (_, i) =>
    Array.from({ length: n }, (_, j) => i === j ? R(1n) : R(0n)));
}

function symbolicMatTransposeRows(rows) {
  return rows[0].map((_, column) => rows.map((row) => row[column]));
}

function symbolicMatMulRows(left, right) {
  const result = [];
  for (let i = 0; i < left.length; i += 1) {
    const row = [];
    for (let j = 0; j < right[0].length; j += 1) {
      let sum = R(0n);
      for (let k = 0; k < right.length; k += 1) {
        sum = matrixCellSimplify(mkAdd([sum, mkMul([left[i][k], right[k][j]])]));
      }
      row.push(sum);
    }
    result.push(row);
  }
  return result;
}

function symbolicMatRrefRows(input) {
  const rows = input.length;
  const cols = input[0].length;
  const work = input.map((row) => row.map(matrixCellSimplify));
  const pivots = [];
  let lead = 0;
  for (let r = 0; r < rows && lead < cols; r += 1) {
    let pivot = r;
    while (pivot < rows && matrixCellZero(work[pivot][lead])) pivot += 1;
    if (pivot === rows) { lead += 1; r -= 1; continue; }
    [work[r], work[pivot]] = [work[pivot], work[r]];
    const pivotValue = work[r][lead];
    work[r] = work[r].map((cell) => matrixCellSimplify(mkDiv(cell, pivotValue)));
    for (let other = 0; other < rows; other += 1) {
      if (other === r || matrixCellZero(work[other][lead])) continue;
      const factor = work[other][lead];
      work[other] = work[other].map((cell, column) =>
        matrixCellSimplify(mkSub(cell, mkMul([factor, work[r][column]]))));
    }
    pivots.push(lead);
    lead += 1;
  }
  return { rows: work, pivots };
}

function symbolicMatInverseRows(input) {
  const n = input.length;
  const augmented = input.map((row, i) => [
    ...row.map(matrixCellSimplify),
    ...Array.from({ length: n }, (_, j) => i === j ? R(1n) : R(0n)),
  ]);
  const { rows, pivots } = symbolicMatRrefRows(augmented);
  if (pivots.length !== n || pivots.some((pivot, index) => pivot !== index)) return null;
  return rows.map((row) => row.slice(n));
}

function symbolicMatNullspaceRows(input) {
  const cols = input[0].length;
  const { rows, pivots } = symbolicMatRrefRows(input);
  const free = [];
  for (let column = 0; column < cols; column += 1) {
    if (!pivots.includes(column)) free.push(column);
  }
  return free.map((freeColumn) => {
    const vector = Array.from({ length: cols }, () => R(0n));
    vector[freeColumn] = R(1n);
    pivots.forEach((pivotColumn, rowIndex) => {
      vector[pivotColumn] = matrixCellSimplify(mkMul([R(-1n), rows[rowIndex][freeColumn]]));
    });
    return vector;
  });
}

function symbolicMatPinvRows(input) {
  const m = input.length;
  const n = input[0].length;
  const { pivots } = symbolicMatRrefRows(input);
  const rank = pivots.length;
  if (rank === 0) return Array.from({ length: n }, () => Array.from({ length: m }, () => R(0n)));
  const transpose = symbolicMatTransposeRows(input);
  if (rank === n && m >= n) {
    const inverse = symbolicMatInverseRows(symbolicMatMulRows(transpose, input));
    if (inverse) return symbolicMatMulRows(inverse, transpose);
  }
  if (rank === m && m <= n) {
    const inverse = symbolicMatInverseRows(symbolicMatMulRows(input, transpose));
    if (inverse) return symbolicMatMulRows(transpose, inverse);
  }
  // Genel rank-deficient durum: A = C*R ayrıştırması.
  const c = input.map((row) => pivots.map((column) => row[column]));
  const augmented = c.map((row, i) => [...row, ...input[i]]);
  const reduced = symbolicMatRrefRows(augmented).rows;
  const r = reduced.slice(0, rank).map((row) => row.slice(rank));
  const ct = symbolicMatTransposeRows(c);
  const rt = symbolicMatTransposeRows(r);
  const ctcInverse = symbolicMatInverseRows(symbolicMatMulRows(ct, c));
  const rrtInverse = symbolicMatInverseRows(symbolicMatMulRows(r, rt));
  if (!ctcInverse || !rrtInverse) return null;
  return symbolicMatMulRows(rt, symbolicMatMulRows(rrtInverse, symbolicMatMulRows(ctcInverse, ct)));
}

function symbolicEigenvalues(a) {
  const n = a.rows.length;
  if (n !== a.rows[0].length) return null;
  let diagonal = true;
  for (let i = 0; i < n; i += 1) for (let j = 0; j < n; j += 1) {
    if (i !== j && !matrixCellZero(a.rows[i][j])) diagonal = false;
  }
  if (diagonal) {
    const entries = [];
    for (let i = 0; i < n; i += 1) {
      const value = matrixCellSimplify(a.rows[i][i]);
      const existing = entries.find((entry) => nodeKey(entry.value) === nodeKey(value));
      if (existing) existing.multiplicity += 1;
      else entries.push({ value, multiplicity: 1 });
    }
    return entries;
  }
  if (n === 1) return [{ value: matrixCellSimplify(a.rows[0][0]), multiplicity: 1 }];
  if (n === 2) {
    const trace = matTraceNode(a);
    const determinant = matDetNode(a);
    const discriminant = matrixCellSimplify(mkSub(mkPow(trace, R(2n)), mkMul([R(4n), determinant])));
    if (matrixCellZero(discriminant)) {
      return [{ value: matrixCellSimplify(mkDiv(trace, R(2n))), multiplicity: 2 }];
    }
    const root = mkPow(discriminant, R(1n, 2n));
    return [
      { value: matrixCellSimplify(mkDiv(mkAdd([trace, root]), R(2n))), multiplicity: 1 },
      { value: matrixCellSimplify(mkDiv(mkSub(trace, root), R(2n))), multiplicity: 1 },
    ];
  }
  return null;
}

function matRankNode(a) {
  const rows = ratMatRows(a);
  if (rows) return R(BigInt(ratMatRank(rows)));
  return R(BigInt(symbolicMatRrefRows(a.rows).pivots.length));
}

function matTransposeNode(a) {
  return matNode(a.rows[0].map((_, j) => a.rows.map((row) => row[j])));
}

function matInverseNode(a) {
  const rows = ratMatRows(a);
  if (rows) {
    const inverse = ratMatInverse(rows);
    if (!inverse) fail("cas_operation_error", { operation: "inv" });
    return ratMatFromRows(inverse);
  }
  const inverse = symbolicMatInverseRows(a.rows);
  if (!inverse) fail("cas_operation_error", { operation: "inv" });
  return matNode(inverse);
}

function matRrefNode(a) {
  const rows = ratMatRows(a);
  if (rows) {
    const { rows: reduced, pivots } = ratMatRref(rows);
    return tupNode([ratMatFromRows(reduced), tupNode(pivots.map((p) => R(BigInt(p))))]);
  }
  const { rows: reduced, pivots } = symbolicMatRrefRows(a.rows);
  return tupNode([matNode(reduced), tupNode(pivots.map((p) => R(BigInt(p))))]);
}

function matNullspaceNode(a) {
  const rows = ratMatRows(a);
  if (rows) return listNode(ratMatNullspace(rows).map((vector) =>
    matNode(vector.map((c) => [R(c.n, c.d)]))));
  return listNode(symbolicMatNullspaceRows(a.rows).map((vector) => matNode(vector.map((cell) => [cell]))));
}

function matPinvNode(a) {
  const rows = ratMatRows(a);
  if (rows) {
    const pseudo = ratMatPinv(rows);
    if (!pseudo) fail("cas_operation_error", { operation: "pinv" });
    return ratMatFromRows(pseudo);
  }
  const pseudo = symbolicMatPinvRows(a.rows);
  if (!pseudo) fail("cas_operation_error", { operation: "pinv" });
  return matNode(pseudo);
}

function matNormNode(a) {
  const rows = ratMatRows(a);
  let sum = R(0n);
  for (const row of a.rows) {
    for (const cell of row) {
      const term = rows ? cell : (cell.k === "rat" ? cell : mkFn("abs", [cell]));
      sum = mkAdd([sum, mkMul([term, term])]);
    }
  }
  return mkPow(sum, R(1n, 2n));
}

function symbolicMatCharpoly(a) {
  const n = a.rows.length;
  if (n !== a.rows[0].length) fail("cas_function_error", { function: "charpoly" });
  let b = matNode(symbolicMatIdentityRows(n));
  const coefficients = [R(1n)];
  for (let k = 1; k <= n; k += 1) {
    const c = matMulNodes(a, b);
    const ck = matrixCellSimplify(mkDiv(mkMul([R(-1n), matTraceNode(c)]), R(BigInt(k))));
    coefficients.push(ck);
    b = matNode(c.rows.map((row, i) => row.map((value, j) =>
      matrixCellSimplify(i === j ? mkAdd([value, ck]) : value))));
  }
  return coefficients;
}

function matCharpolyNode(a) {
  const rows = ratMatRows(a);
  if (rows) return charpolyNode(ratMatCharpoly(rows));
  return charpolyNode(symbolicMatCharpoly(a));
}

function matrixEigenData(a) {
  const n = a.rows.length;
  if (n !== a.rows[0].length) fail("cas_function_error", { function: "eigenvals" });
  const rows = ratMatRows(a);
  let data = rows ? eigenvalsFromCharpoly(ratMatCharpoly(rows)) : null;
  if (!data || data.reduce((sum, entry) => sum + entry.multiplicity, 0) !== n) {
    data = symbolicEigenvalues(a);
  }
  if (!data) fail("cas_function_error", { function: "eigenvals" });
  const normalized = data.map((entry) => ({
    ...entry,
    value: entry.value && entry.value.k ? entry.value : ratToNode(entry.value),
  }));
  if (normalized.every((entry) => numericValueOf(entry.value) !== null && freeSymbols(entry.value).size === 0)) {
    normalized.sort((a, b) => numericValueOf(a.value) - numericValueOf(b.value));
  }
  return normalized;
}

function symbolicEigenvector2x2(a, lambda) {
  if (a.rows.length !== 2 || a.rows[0].length !== 2) return null;
  const [[a00, a01], [a10, a11]] = a.rows;
  if (!matrixCellZero(a10)) {
    return [matrixCellSimplify(mkSub(lambda, a11)), matrixCellSimplify(a10)];
  }
  if (!matrixCellZero(a01)) {
    return [matrixCellSimplify(a01), matrixCellSimplify(mkSub(lambda, a00))];
  }
  return null;
}

function matEigenvalsNode(a) {
  return dictNode(matrixEigenData(a).map((entry) => [entry.value, R(BigInt(entry.multiplicity))]));
}

function matEigenvectsNode(a) {
  const data = matrixEigenData(a);
  const rows = ratMatRows(a);
  const result = [];
  for (const { value: lambda, multiplicity } of data) {
    let vectors;
    if (rows && lambda.k === "rat") {
      const rationalLambda = { n: lambda.n, d: lambda.d };
      const shifted = rows.map((row, i) => row.map((cell, j) =>
        i === j ? ratSub(cell, rationalLambda) : cell));
      vectors = ratMatNullspace(shifted).map((vector) =>
        matNode(vector.map((cell) => [R(cell.n, cell.d)])));
    } else {
      const direct = symbolicEigenvector2x2(a, lambda);
      if (direct) {
        vectors = [matNode(direct.map((cell) => [cell]))];
      } else {
        const shifted = a.rows.map((row, i) => row.map((cell, j) =>
          i === j ? matrixCellSimplify(mkSub(cell, lambda)) : cell));
        vectors = symbolicMatNullspaceRows(shifted).map((vector) =>
          matNode(vector.map((cell) => [cell])));
      }
    }
    result.push(tupNode([lambda, R(BigInt(multiplicity)), listNode(vectors)]));
  }
  return listNode(result);
}

function matDiagonalizeNode(a) {
  const data = matrixEigenData(a);
  const n = a.rows.length;
  const rows = ratMatRows(a);
  const columns = [];
  const diagonal = [];
  for (const { value: lambda, multiplicity } of data) {
    let vectors;
    if (rows && lambda.k === "rat") {
      const rationalLambda = { n: lambda.n, d: lambda.d };
      const shifted = rows.map((row, i) => row.map((cell, j) =>
        i === j ? ratSub(cell, rationalLambda) : cell));
      vectors = ratMatNullspace(shifted);
    } else {
      const direct = symbolicEigenvector2x2(a, lambda);
      if (direct) vectors = [direct];
      else {
        const shifted = a.rows.map((row, i) => row.map((cell, j) =>
          i === j ? matrixCellSimplify(mkSub(cell, lambda)) : cell));
        vectors = symbolicMatNullspaceRows(shifted);
      }
    }
    for (const vector of vectors) {
      if (columns.length < n) columns.push(vector);
      diagonal.push(lambda);
    }
    void multiplicity;
  }
  if (columns.length !== n) fail("cas_operation_error", { operation: "diagonalize" });
  const p = matNode(columns[0].map((_, i) => columns.map((column) =>
    column[i].k ? column[i] : R(column[i].n, column[i].d))));
  const d = matNode(diagonal.map((value, i) =>
    Array.from({ length: n }, (_, j) => i === j ? value : R(0n))));
  return tupNode([p, d]);
}

function ratToNode(value) {
  return R(value.n, value.d);
}

// Charpolisinin rasyonel kökleri; çözülemeyen dereceli kısımlar için ikinci
// dereceden kök formülü. SymPy'nin RootOf/radikal gösterimleri web'de yoktur.
function eigenvalsFromCharpoly(coefficients) {
  // ratMatCharpoly döndürür: [1, c1, ..., cn] (azalan dereceler).
  // Polinom yardımcıları ise [c0, c1, ...] (artan dereceler) bekler.
  let poly = [...coefficients].reverse().map((c) => ({ ...c }));
  while (poly.length > 1 && poly[poly.length - 1].n === 0n) poly.pop();
  const roots = [];
  const addRoot = (value, multiplicity) => {
    const existing = roots.find((entry) => ratCompare(entry.value, value) === 0);
    if (existing) existing.multiplicity += multiplicity;
    else roots.push({ value, multiplicity });
  };
  let guard = 0;
  while (poly.length > 2 && guard < 64) {
    guard += 1;
    const candidates = rationalRootCandidates(poly);
    let found = null;
    for (const candidate of candidates) {
      const value = polyEvalRat(poly, candidate);
      if (value.n === 0n) { found = candidate; break; }
    }
    if (!found) break;
    addRoot(found, 1);
    const { quotient } = polyDivideByLinear(poly, found);
    poly = trimPoly(quotient);
  }
  if (poly.length === 2) {
    addRoot(ratDiv(ratNeg(poly[0]), poly[1]), 1);
    poly = [ONE_RAT];
  } else if (poly.length === 3) {
    const [c, b, a] = poly;
    const discriminant = ratSub(ratMul(b, b), ratMul(R(4n), ratMul(a, c)));
    if (discriminant.n >= 0n) {
      const rootNum = perfectRoot(discriminant.n, 2n);
      const rootDen = perfectRoot(discriminant.d, 2n);
      if (rootNum !== null && rootDen !== null) {
        const sqrtD = { n: rootNum, d: rootDen };
        addRoot(ratDiv(ratAdd(ratNeg(b), sqrtD), ratMul(R(2n), a)), 1);
        addRoot(ratDiv(ratSub(ratNeg(b), sqrtD), ratMul(R(2n), a)), 1);
      }
    }
  }
  const seen = new Set();
  return roots
    .filter((entry) => {
      const key = `${entry.value.n}/${entry.value.d}`;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    })
    .sort((a, b) => ratCompare(a.value, b.value));
}

function renderMatrixNode(node) {
  if (node.rows.length === 1) {
    return `Matrix([[${node.rows[0].map((cell) => nodeToString(cell)).join(", ")}]])`;
  }
  const texts = node.rows.map((row) => row.map((cell) => nodeToString(cell)));
  const cols = Math.max(...node.rows.map((row) => row.length));
  const widths = Array.from({ length: cols }, (_, j) =>
    Math.max(...texts.map((row) => (row[j] ?? "").length)),
  );
  const padded = node.rows.map((row, i) =>
    row.map((_, j) => (texts[i][j] ?? "").padStart(widths[j])),
  );
  const body = padded.map((row) => `[${row.join(", ")}]`).join(",\n");
  return `Matrix([\n${body}])`;
}

// Oturuma yeniden ayrıştırılabilir metin: tek satır matrix() biçiminde,
// diğerleri satır dizisi literali.
function matrixInputText(node) {
  if (!isMat(node)) return nodeToString(node);
  if (node.rows.length === 1) {
    return `matrix(${node.rows[0].map((cell) => nodeToString(cell)).join(", ")})`;
  }
  return `(${node.rows.map((row) => `(${row.map((cell) => nodeToString(cell)).join(", ")})`).join(", ")})`;
}

// ---------------------------------------------------------------------------
// Konteyner, permütasyon, polinom ve tarih düğümleri
// ---------------------------------------------------------------------------

const listNode = (items) => ({ k: "list", items });
const tupNode = (items) => ({ k: "tuple", items });
const dictNode = (entries) => ({ k: "dict", entries });
const setNode = (items) => ({ k: "set", items });
const familyNode = (expressions, varName) => ({ k: "family", expressions, varName });
const condsetNode = (varName, equationText, domain = "Complexes") => ({
  k: "condset",
  varName,
  equationText,
  domain,
});

// PurePoly gösterimi: PurePoly(lambda^2 - 5*lambda - 2, lambda, domain='ZZ')
function charpolyNode(coefficients) {
  return { k: "poly", coefficients, variable: "lambda" };
}

function renderPolyTerm(coefficient, degree, first) {
  const sign = coefficient.n < 0n ? "-" : first ? "" : "+";
  const magnitude = coefficient.n < 0n ? { n: -coefficient.n, d: coefficient.d } : coefficient;
  let factor;
  if (degree === 0) {
    factor = ratToString(magnitude);
  } else if (ratIsOne(magnitude)) {
    factor = "";
  } else {
    factor = `${ratToString(magnitude)}*`;
  }
  const variable = degree === 0 ? "" : degree === 1 ? "lambda" : `lambda^${degree}`;
  return { sign, text: `${sign}${factor}${variable}` };
}

function renderSymbolicCharpolyNode(node) {
  const coefficients = node.coefficients;
  const degree = coefficients.length - 1;
  const symbols = new Set();
  for (const coefficient of coefficients) {
    if (coefficient.k) coefficient && freeSymbols(coefficient).forEach((name) => symbols.add(name));
  }
  let body = "";
  for (let index = 0; index <= degree; index += 1) {
    const coefficient = coefficients[index];
    if (matrixCellZero(coefficient)) continue;
    const power = degree - index;
    let negative = false;
    let magnitude = coefficient;
    if (coefficient.k === "rat" && coefficient.n < 0n) {
      negative = true;
      magnitude = R(-coefficient.n, coefficient.d);
    } else {
      const sign = splitSign(coefficient);
      if (sign.negative && sign.body.k !== "add") {
        negative = true;
        magnitude = sign.body;
      }
    }
    const variable = power === 0 ? "" : power === 1 ? "lambda" : `lambda^${power}`;
    let term;
    if (power === 0) {
      term = magnitude.k === "add" ? `(${nodeToString(magnitude)})` : nodeToString(magnitude);
    } else {
      const one = rationalValueOf(magnitude);
      const coefficientText = one && ratIsOne(one) ? "" :
        `${magnitude.k === "add" ? `(${nodeToString(magnitude)})` : nodeToString(magnitude)}*`;
      term = `${coefficientText}${variable}`;
    }
    if (!body) body = `${negative ? "- " : ""}${term}`;
    else body += ` ${negative ? "-" : "+"} ${term}`;
  }
  if (!body) body = "0";
  let domain;
  if (symbols.size) domain = `ZZ[${[...symbols].sort().join(",")}]`;
  else domain = coefficients.every((coefficient) => coefficient.k === "rat" && coefficient.d === 1n) ? "ZZ" : "QQ";
  return `PurePoly(${body}, lambda, domain='${domain}')`;
}

function renderCharpolyNode(node) {
  const coefficients = node.coefficients;
  if (coefficients.some((coefficient) => coefficient.k)) return renderSymbolicCharpolyNode(node);
  const degree = coefficients.length - 1;
  let body = "";
  for (let index = 0; index <= degree; index += 1) {
    const coefficient = coefficients[index];
    if (coefficient.n === 0n) continue;
    const negative = coefficient.n < 0n;
    const magnitude = negative ? { n: -coefficient.n, d: coefficient.d } : coefficient;
    const power = degree - index;
    let term;
    if (power === 0) term = ratToString(magnitude);
    else {
      const variable = power === 1 ? "lambda" : `lambda^${power}`;
      term = ratIsOne(magnitude) ? variable : `${ratToString(magnitude)}*${variable}`;
    }
    if (!body) body = `${negative ? "- " : ""}${term}`;
    else body += ` ${negative ? "-" : "+"} ${term}`;
  }
  if (!body) body = "0";
  const domain = coefficients.every((c) => ratIsInteger(c)) ? "ZZ" : "QQ";
  return `PurePoly(${body}, lambda, domain='${domain}')`;
}

// Permütasyon: cycle listesi + dize biçimi. SymPy ile aynı çarpım sırası
// (a*b: önce a, sonra b uygulanır).
const permNode = (cycles, size) => ({ k: "perm", cycles, size });
const permIdentity = () => permNode([], 0);

function permFromCycles(cycles) {
  const size = cycles.reduce((max, cycle) => Math.max(max, ...cycle), -1) + 1;
  if (size > MAX_PERMUTATION_DEGREE) fail("cas_limit", { limit: MAX_PERMUTATION_DEGREE });
  const array = Array.from({ length: size }, (_, i) => i);
  for (const cycle of cycles) {
    if (cycle.length < 2) continue;
    for (let i = 0; i < cycle.length; i += 1) {
      array[cycle[i]] = cycle[(i + 1) % cycle.length];
    }
  }
  return { node: permNode(cycles, size), array };
}

function permFromArray(array) {
  const seen = new Array(array.length).fill(false);
  const cycles = [];
  for (let i = 0; i < array.length; i += 1) {
    if (seen[i] || array[i] === i) continue;
    const cycle = [];
    let cursor = i;
    while (!seen[cursor]) {
      seen[cursor] = true;
      cycle.push(cursor);
      cursor = array[cursor];
    }
    cycles.push(cycle);
  }
  return permNode(cycles, array.length);
}

function permMultiply(a, b) {
  const left = isPerm(a) ? a : permFromCycles([a.cycles[0] ?? []]).node;
  const right = isPerm(b) ? b : permFromCycles([b.cycles[0] ?? []]).node;
  const size = Math.max(left.size, right.size);
  const leftArray = permArray(left, size);
  const rightArray = permArray(right, size);
  const result = Array.from({ length: size }, (_, i) => rightArray[leftArray[i]]);
  return permFromArray(result);
}

function permPowNode(node, expNode) {
  const exp = rationalValueOf(expNode);
  if (!exp || !ratIsInteger(exp)) fail("cas_operation_error", { operation: "**" });
  const array = permArray(node, node.size);
  const result = new Array(node.size);
  for (const cycle of node.cycles) {
    const length = BigInt(cycle.length);
    const shift = Number(((exp.n % length) + length) % length);
    for (let i = 0; i < cycle.length; i += 1) {
      result[cycle[i]] = cycle[(i + shift) % cycle.length];
    }
  }
  for (let i = 0; i < node.size; i += 1) {
    if (result[i] === undefined) result[i] = array[i];
  }
  return permFromArray(result);
}

function permArray(node, size = node.size) {
  const array = Array.from({ length: size }, (_, i) => i);
  for (const cycle of node.cycles) {
    for (let i = 0; i < cycle.length; i += 1) {
      array[cycle[i]] = cycle[(i + 1) % cycle.length];
    }
  }
  return array;
}

const isPerm = (node) => !!node && node.k === "perm";

function renderPermNode(node) {
  if (!node.cycles.length) return node.size > 0 ? `(${node.size - 1})` : "()";
  return node.cycles.map((cycle) => `(${cycle.join(" ")})`).join("");
}

// Tarih / süre düğümleri (d"..." literalleri).
function invalidDateInput() {
  fail("calculator_input", { parameter: "date", expected: "a date, datetime, or duration" });
}

function dateNode(y, m, d) {
  if (![y, m, d].every(Number.isInteger) || y < 1 || y > 9999 ||
      m < 1 || m > 12 || d < 1 || d > daysInMonth(y, m)) invalidDateInput();
  return { k: "date", y, m, d };
}

function datetimeNode(y, m, d, H, M, S, microsecond = 0, tzOffset = null) {
  dateNode(y, m, d);
  if (![H, M, S, microsecond].every(Number.isInteger) ||
      H < 0 || H > 23 || M < 0 || M > 59 || S < 0 || S > 59 ||
      microsecond < 0 || microsecond >= 1000000 ||
      (tzOffset !== null && (!Number.isInteger(tzOffset) || Math.abs(tzOffset) > 1439))) {
    invalidDateInput();
  }
  return { k: "datetime", y, m, d, H, M, S, microsecond, tzOffset };
}
const MICROSECONDS_PER_SECOND = 1000000n;
const MICROSECONDS_PER_DAY = 86400000000n;
const DURATION_UNIT_FACTORS = Object.assign(Object.create(null), {
  milliseconds: 1000n,
  seconds: MICROSECONDS_PER_SECOND,
  minutes: 60000000n,
  hours: 3600000000n,
  days: MICROSECONDS_PER_DAY,
  weeks: 604800000000n,
});
const MAX_DURATION_DAYS = 999999999n;

const durationFromMicros = (microseconds) => ({
  k: "dur", seconds: Number(microseconds) / 1000000, microseconds,
});

function durationDayCount(microseconds) {
  let days = microseconds / MICROSECONDS_PER_DAY;
  if (microseconds < 0n && microseconds % MICROSECONDS_PER_DAY !== 0n) days -= 1n;
  return days;
}

function durationInRange(microseconds) {
  const days = durationDayCount(microseconds);
  return days >= -MAX_DURATION_DAYS && days <= MAX_DURATION_DAYS;
}

function checkedDurationFromMicros(microseconds) {
  if (!durationInRange(microseconds)) fail("overflow");
  return durationFromMicros(microseconds);
}

const durationMicros = (node) => node.microseconds ?? roundMicroseconds(node.seconds);

// CPython's timedelta constructor decomposes each float component into an
// exact integer part and a fractional part, accumulates those in a fixed
// unit order, and rounds the combined leftover microseconds half-to-even.
// Keeping that detail matters at values such as 1.9999995 seconds.
function cRound(value) {
  return value < 0 ? -Math.round(-value) : Math.round(value);
}

function durationFromParts(parts) {
  let total = 0n;
  let leftover = 0;
  for (const unit of ["milliseconds", "seconds", "minutes", "hours", "days", "weeks"]) {
    if (!parts.has(unit)) continue;
    const amount = parts.get(unit);
    if (!Number.isFinite(amount)) return null;
    const factor = DURATION_UNIT_FACTORS[unit];
    const intpart = Math.trunc(amount);
    const fracpart = amount - intpart;
    try {
      total += BigInt(intpart) * factor;
    } catch {
      return null;
    }
    if (fracpart === 0) continue;
    const scaled = Number(factor) * fracpart;
    const scaledInt = Math.trunc(scaled);
    const scaledFrac = scaled - scaledInt;
    try {
      total += BigInt(scaledInt);
    } catch {
      return null;
    }
    leftover += scaledFrac;
  }
  if (leftover !== 0) {
    let whole = cRound(leftover);
    if (Math.abs(whole - leftover) === 0.5) {
      const odd = (total & 1n) === 1n ? 1 : 0;
      whole = 2 * cRound((leftover + odd) * 0.5) - odd;
    }
    if (!Number.isFinite(whole)) return null;
    try {
      total += BigInt(whole);
    } catch {
      return null;
    }
  }
  if (!durationInRange(total)) return null;
  return durationFromMicros(total);
}

function roundMicroseconds(seconds) {
  const duration = durationFromParts(new Map([["seconds", Number(seconds)]]));
  if (!duration) invalidDateInput();
  return duration.microseconds;
}
const durationNode = (seconds) => durationFromMicros(roundMicroseconds(seconds));
function pad2(value) {
  return String(value).padStart(2, "0");
}

function renderDateNode(node) {
  return `${String(node.y).padStart(4, "0")}-${pad2(node.m)}-${pad2(node.d)}`;
}

function renderDatetimeNode(node) {
  const microsecond = node.microsecond ?? 0;
  if (node.H === 0 && node.M === 0 && node.S === 0 && microsecond === 0 &&
      (node.tzOffset === null || node.tzOffset === undefined)) return renderDateNode(node);
  let text = `${renderDateNode(node)} ${pad2(node.H)}:${pad2(node.M)}:${pad2(node.S)}`;
  if (microsecond) text += `.${String(microsecond).padStart(6, "0")}`;
  if (node.tzOffset !== null && node.tzOffset !== undefined) {
    const offset = Math.abs(node.tzOffset);
    text += `${node.tzOffset < 0 ? "-" : "+"}${pad2(Math.floor(offset / 60))}:${pad2(offset % 60)}`;
  }
  return text;
}

function renderDurationNode(node) {
  const total = durationMicros(node);
  let days = total / MICROSECONDS_PER_DAY;
  if (total < 0n && total % MICROSECONDS_PER_DAY !== 0n) days -= 1n;
  let remaining = total - days * MICROSECONDS_PER_DAY;
  const hours = remaining / 3600000000n;
  remaining -= hours * 3600000000n;
  const minutes = remaining / 60000000n;
  remaining -= minutes * 60000000n;
  const seconds = remaining / MICROSECONDS_PER_SECOND;
  const microseconds = remaining % MICROSECONDS_PER_SECOND;
  let timeText = `${hours}:${pad2(minutes)}:${pad2(seconds)}`;
  if (microseconds) timeText += `.${String(microseconds).padStart(6, "0")}`;
  if (days === 0n) return timeText;
  return `${days} day${days === 1n || days === -1n ? "" : "s"}, ${timeText}`;
}

function isDateNode(node) {
  return !!node && (node.k === "date" || node.k === "datetime");
}

function isDateOrDurationNode(node) {
  return isDateNode(node) || isDurationNode(node);
}

function isDurationNode(node) {
  return !!node && node.k === "dur";
}

function containsDurationLiteral(node) {
  if (!node || typeof node !== "object") return false;
  if (node.k === "dur") return true;
  if (node.k === "add") return node.terms.some(containsDurationLiteral);
  if (node.k === "mul") return node.factors.some(containsDurationLiteral);
  if (node.k === "pow") return containsDurationLiteral(node.base) || containsDurationLiteral(node.exp);
  if (node.k === "fn") return node.args.some(containsDurationLiteral);
  return false;
}

function parseTimePart(text, allowTimezone = true) {
  let body = String(text).trim().toLowerCase();
  let tzOffset = null;
  if (allowTimezone) {
    const zone = /(z|[+-]\d{2}:?\d{2})\s*$/.exec(body);
    if (zone) {
      const suffix = zone[1];
      if (suffix === "z") tzOffset = 0;
      else {
        const offset = /^([+-])(\d{2}):?(\d{2})$/.exec(suffix);
        const hours = Number(offset[2]);
        const minutes = Number(offset[3]);
        if (hours > 23 || minutes > 59) invalidDateInput();
        tzOffset = (offset[1] === "-" ? -1 : 1) * (hours * 60 + minutes);
      }
      body = body.slice(0, zone.index).trim();
    }
  }
  // Python's reference grammar accepts AM/PM only on colon forms, not on
  // dotted forms such as ``2.30pm``.
  let match = /^(\d{1,2})(?::(\d{2}))?(?::(\d{2}))?\s*(am|pm)?$/.exec(body);
  const marker = match?.[4] ?? null;
  if (!match) match = /^(\d{1,2})\.(\d{2})(?:\.(\d{2}))?$/.exec(body);
  if (!match) return null;
  let hour = Number(match[1]);
  const minute = match[2] ? Number(match[2]) : 0;
  const second = match[3] ? Number(match[3]) : 0;
  if (marker) {
    if (hour < 1 || hour > 12) invalidDateInput();
    if (marker === "pm" && hour < 12) hour += 12;
    else if (marker === "am" && hour === 12) hour = 0;
  }
  return { H: hour, M: minute, S: second, tzOffset };
}

function parseDateAndTime(text) {
  const match = /^(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T]+(.+))?$/.exec(text);
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  if (!match[4]) return dateNode(year, month, day);
  const time = parseTimePart(match[4]);
  if (!time) return null;
  return datetimeNode(year, month, day, time.H, time.M, time.S, 0, time.tzOffset);
}

function dateMicroseconds(node) {
  let total = BigInt(dateToEpochDay(node)) * MICROSECONDS_PER_DAY;
  if (node.k === "date") return total;
  total += BigInt(node.H) * 3600000000n;
  total += BigInt(node.M) * 60000000n;
  total += BigInt(node.S) * MICROSECONDS_PER_SECOND;
  total += BigInt(node.microsecond ?? 0);
  total -= BigInt(node.tzOffset ?? 0) * 60000000n;
  return total;
}

function dateFromMicroseconds(total, tzOffset = null) {
  let days = total / MICROSECONDS_PER_DAY;
  if (total < 0n && total % MICROSECONDS_PER_DAY !== 0n) days -= 1n;
  let within = total - days * MICROSECONDS_PER_DAY;
  const { y, m, d } = epochDayToDate(Number(days));
  const H = Number(within / 3600000000n);
  within -= BigInt(H) * 3600000000n;
  const M = Number(within / 60000000n);
  within -= BigInt(M) * 60000000n;
  const S = Number(within / MICROSECONDS_PER_SECOND);
  const microsecond = Number(within % MICROSECONDS_PER_SECOND);
  if (H === 0 && M === 0 && S === 0 && microsecond === 0 && tzOffset === null) {
    return dateNode(y, m, d);
  }
  return datetimeNode(y, m, d, H, M, S, microsecond, tzOffset);
}

function numericDurationFromDays(node) {
  const value = numericValueOf(node);
  if (value === null || !Number.isFinite(value)) fail("overflow");
  const duration = durationFromParts(new Map([["days", value]]));
  if (!duration) fail("overflow");
  return duration;
}

function addDurationToDate(node, duration) {
  if (!durationInRange(durationMicros(duration))) fail("overflow");
  const offset = BigInt(node.tzOffset ?? 0) * 60000000n;
  let result;
  try {
    result = dateFromMicroseconds(dateMicroseconds(node) + durationMicros(duration) + offset,
      node.tzOffset ?? null);
  } catch (error) {
    if (error instanceof CalcError && error.code === "calculator_input") fail("overflow");
    throw error;
  }
  if (node.tzOffset !== null && node.tzOffset !== undefined) result.tzOffset = node.tzOffset;
  return result;
}

function dateDifference(left, right) {
  const aware = (node) => node.k === "datetime" && node.tzOffset !== null && node.tzOffset !== undefined;
  if (aware(left) !== aware(right)) fail("overflow");
  return R(dateMicroseconds(left) - dateMicroseconds(right), MICROSECONDS_PER_DAY);
}

function dateToEpochDay(node) {
  // UTC takvimi; yerel saat dilimi tarih aritmetiğini etkilemez.
  const value = new Date(0);
  value.setUTCHours(0, 0, 0, 0);
  value.setUTCFullYear(node.y, node.m - 1, node.d);
  return Math.floor(value.getTime() / 86400000);
}

function epochDayToDate(day) {
  const value = new Date(day * 86400000);
  return { y: value.getUTCFullYear(), m: value.getUTCMonth() + 1, d: value.getUTCDate() };
}

function dateAddDays(node, days) {
  const { y, m, d } = epochDayToDate(dateToEpochDay(node) + Math.trunc(days));
  return dateNode(y, m, d);
}

// ---------------------------------------------------------------------------
// Matris ve permütasyon fonksiyonları
// ---------------------------------------------------------------------------

function applyMatrixFunction(name, args) {
  const arity = (min, max = min) => {
    if (args.length < min || args.length > max) {
      fail("cas_function_arguments", { function: name });
    }
  };
  switch (name) {
    case "matrix": {
      if (args.length === 1 && isMat(args[0])) return args[0];
      if (args.length > MAX_CAS_MATRIX_DIMENSION) fail("cas_limit", { limit: MAX_CAS_MATRIX_DIMENSION });
      if (args.some((arg) => isMat(arg))) fail("cas_function_error", { function: name });
      return matNode([args]);
    }
    case "det": arity(1); return matDetNode(args[0]);
    case "trace": arity(1); return matTraceNode(args[0]);
    case "rank": arity(1); return matRankNode(args[0]);
    case "inv": case "inverse": arity(1); return matInverseNode(args[0]);
    case "eigenvals": arity(1); return matEigenvalsNode(args[0]);
    case "eigenvects": arity(1); return matEigenvectsNode(args[0]);
    case "charpoly": arity(1); return matCharpolyNode(args[0]);
    case "rref": arity(1); return matRrefNode(args[0]);
    case "nullspace": arity(1); return matNullspaceNode(args[0]);
    case "pinv": arity(1); return matPinvNode(args[0]);
    case "norm": arity(1); return matNormNode(args[0]);
    case "diagonalize": arity(1); return matDiagonalizeNode(args[0]);
    case "transpose": arity(1); return matTransposeNode(args[0]);
    default: fail("cas_unknown_function", { function: name });
  }
}

function applyPermFunction(name, args) {
  if (args.length < 2) fail("cas_function_arguments", { function: name });
  const numbers = [];
  for (const arg of args) {
    const value = ratOfNode(arg);
    if (!value || !ratIsInteger(value) || value.n < 0n) {
      fail("cas_function_error", { function: name });
    }
    numbers.push(Number(value.n));
  }
  if (new Set(numbers).size !== numbers.length) {
    fail("cas_function_error", { function: name });
  }
  if (Math.max(...numbers) >= MAX_PERMUTATION_DEGREE) {
    fail("cas_limit", { limit: MAX_PERMUTATION_DEGREE });
  }
  return permFromCycles([numbers]).node;
}

// ---------------------------------------------------------------------------
// Özel fonksiyonlar (SymPy ile aynı tam değerler; diğerleri gösterimsiz)
// ---------------------------------------------------------------------------

function factorialBigInt(value) {
  let result = 1n;
  for (let k = 2n; k <= value; k += 1n) result *= k;
  return result;
}

function binomialBigInt(n, k) {
  if (k < 0n || k > n) return 0n;
  let result = 1n;
  for (let i = 1n; i <= k; i += 1n) result = (result * (n - k + i)) / i;
  return result;
}

// Akiyama–Tanigawa: SymPy'nin B1 = +1/2 konvansiyonu.
function bernoulliList(count) {
  const values = [R(1n)];
  for (let m = 1; m < count; m += 1) {
    let sum = R(0n);
    for (let k = 0; k < m; k += 1) {
      sum = ratAdd(sum, ratMul(R(binomialBigInt(BigInt(m + 1), BigInt(k))), values[k]));
    }
    const value = ratNeg(ratDiv(sum, R(BigInt(m + 1))));
    values.push(value);
  }
  return values;
}

const BERNOULLI = bernoulliList(64);

function bernoulliValue(n) {
  if (n < 0 || n >= BERNOULLI.length) return null;
  // SymPy B1 = +1/2; iç yineleme B1 = -1/2 kullanır.
  return n === 1 ? ratNeg(BERNOULLI[n]) : BERNOULLI[n];
}

function fibonacciBigInt(n) {
  let a = 0n;
  let b = 1n;
  for (let i = 0n; i < n; i += 1n) [a, b] = [b, a + b];
  return a;
}

function lucasBigInt(n) {
  let a = 2n;
  let b = 1n;
  for (let i = 0n; i < n; i += 1n) [a, b] = [b, a + b];
  return a;
}

function harmonicValue(n) {
  let sum = ZERO_RAT;
  for (let k = 1n; k <= BigInt(n); k += 1n) sum = ratAdd(sum, { n: 1n, d: k });
  return sum;
}

// zeta(2m) = (-1)^(m+1) B_{2m} (2pi)^(2m) / (2 (2m)!)
function zetaEven(m) {
  const b = bernoulliValue(2 * m);
  const sign = m % 2 === 0 ? -1n : 1n;
  const numerator = b.n * sign * (2n ** BigInt(2 * m));
  const denominator = 2n * factorialBigInt(BigInt(2 * m)) * b.d;
  const coefficient = rat(numerator, denominator);
  const power = mkPow(C("pi"), R(BigInt(2 * m)));
  return mkMul([R(coefficient.n, coefficient.d), power]);
}

function zetaNegative(n) {
  // zeta(-n) = -B_{n+1}/(n+1)
  const b = bernoulliValue(n + 1);
  const value = ratDiv(ratNeg(b), R(BigInt(n + 1)));
  return R(value.n, value.d);
}

function gammaRational(value) {
  if (ratIsInteger(value)) {
    const n = value.n;
    if (n <= 0n) return C("zoo");
    return R(factorialBigInt(n - 1n));
  }
  if (value.d === 2n) {
    const twice = value.n; // 2*x
    if (twice > 0n) {
      const m = (twice - 1n) / 2n; // x = m + 1/2
      const coefficient = ratDiv(
        { n: factorialBigInt(2n * m), d: 1n },
        { n: (4n ** m) * factorialBigInt(m), d: 1n },
      );
      return mkMul([R(coefficient.n, coefficient.d), mkPow(C("pi"), R(1n, 2n))]);
    }
    // gamma(x+1) = x*gamma(x) -> gamma(x) = gamma(x+1)/x
    const shifted = gammaRational({ n: value.n + 2n, d: 2n });
    if (shifted.k === "const" && shifted.name === "zoo") return shifted;
    return mkDiv(shifted, R(value.n, value.d));
  }
  return null;
}

function zetaValue(value) {
  if (!ratIsInteger(value)) return null;
  const n = value.n;
  if (n === 1n) return C("zoo");
  if (n === 0n) return R(-1n, 2n);
  if (n > 0n && n % 2n === 0n) return zetaEven(Number(n / 2n));
  if (n < 0n && (-n) % 2n === 1n) return zetaNegative(Number(-n));
  if (n < 0n && (-n) % 2n === 0n) return R(0n);
  return null;
}

function evalSpecialFunction(name, args) {
  const arity = (min, max = min) => {
    if (args.length < min || args.length > max) {
      fail("cas_function_arguments", { function: name });
    }
  };
  const unevaluated = () => ({ k: "fn", name, args });
  switch (name) {
    case "gamma": {
      arity(1);
      const value = ratOfNode(args[0]);
      if (!value) return unevaluated();
      const result = gammaRational(value);
      return result ?? unevaluated();
    }
    case "factorial2": {
      arity(1);
      const value = ratOfNode(args[0]);
      if (!value || !ratIsInteger(value) || value.n < -1n) return unevaluated();
      let result = 1n;
      for (let k = value.n; k > 0n; k -= 2n) result *= k;
      return R(result);
    }
    case "erf": case "erfc": case "erfi": {
      arity(1);
      const arg = args[0];
      if (arg.k === "const" && arg.name === "oo") {
        if (name === "erf") return R(1n);
        if (name === "erfc") return R(0n);
        return C("oo");
      }
      if (arg.k === "const" && arg.name === "zoo") {
        if (name === "erf") return R(-1n);
        if (name === "erfc") return R(2n);
        return C("zoo");
      }
      const value = ratOfNode(arg);
      if (value && value.n === 0n) {
        if (name === "erfc") return R(1n);
        return R(0n);
      }
      if (value && value.n < 0n && name !== "erfc") {
        return mkMul([R(-1n), mkFn(name, [R(-value.n, value.d)])]);
      }
      if (value && value.n < 0n && name === "erfc") {
        return mkSub(R(2n), mkFn("erfc", [R(-value.n, value.d)]));
      }
      return unevaluated();
    }
    case "besselj": case "besseli": case "besselk": case "bessely": {
      arity(2);
      const order = ratOfNode(args[0]);
      const point = ratOfNode(args[1]);
      if (order && point && point.n === 0n) {
        if (order.n === 0n) {
          if (name === "besselj" || name === "besseli") return R(1n);
          if (name === "besselk") return C("oo");
          return mkMul([R(-1n), C("oo")]);
        }
        if (order.n > 0n) {
          if (name === "bessely") return C("zoo");
          return R(0n);
        }
      }
      return unevaluated();
    }
    case "airyai": case "airybi": {
      arity(1);
      const point = ratOfNode(args[0]);
      if (point && point.n === 0n) {
        if (name === "airyai") {
          return mkDiv(mkPow(R(3n), R(1n, 3n)), mkMul([R(3n), mkFn("gamma", [R(2n, 3n)])]));
        }
        return mkDiv(mkPow(R(3n), R(5n, 6n)), mkMul([R(3n), mkFn("gamma", [R(2n, 3n)])]));
      }
      return unevaluated();
    }
    case "zeta": {
      arity(1, 2);
      const value = ratOfNode(args[0]);
      if (!value) return unevaluated();
      return zetaValue(value) ?? unevaluated();
    }
    case "loggamma": {
      arity(1);
      const value = ratOfNode(args[0]);
      if (value && ratIsInteger(value) && value.n >= 1n) {
        return mkFn("log", [R(factorialBigInt(value.n - 1n))]);
      }
      if (value && ratIsInteger(value) && value.n <= 0n) return C("oo");
      return unevaluated();
    }
    case "stieltjes": {
      arity(1, 2);
      const order = ratOfNode(args[0]);
      if (order && order.n === 0n) return C("EulerGamma");
      return unevaluated();
    }
    case "digamma": {
      arity(1);
      const value = ratOfNode(args[0]);
      if (value && ratIsInteger(value) && value.n >= 1n) {
        const h = harmonicValue(Number(value.n) - 1);
        return mkAdd([R(h.n, h.d), mkMul([R(-1n), C("EulerGamma")])]);
      }
      return { k: "fn", name: "polygamma", args: [R(0n), ...args] };
    }
    case "polygamma": {
      arity(2);
      const order = ratOfNode(args[0]);
      const point = ratOfNode(args[1]);
      if (order && point && ratIsInteger(order) && order.n >= 0n &&
          ratIsInteger(point) && point.n >= 1n) {
        const m = Number(order.n);
        const n = Number(point.n);
        if (m === 0) {
          const h = harmonicValue(n - 1);
          return mkAdd([R(h.n, h.d), mkMul([R(-1n), C("EulerGamma")])]);
        }
        const zeta = zetaValue(R(BigInt(m + 1))) ?? mkFn("zeta", [R(BigInt(m + 1))]);
        let generalizedHarmonic = R(0n);
        for (let k = 1; k < n; k += 1) {
          generalizedHarmonic = ratAdd(generalizedHarmonic,
            ratPowInt(R(BigInt(k)), -BigInt(m + 1)));
        }
        const sign = m % 2 === 1 ? 1n : -1n;
        const coefficient = ratMul(R(sign), R(factorialBigInt(BigInt(m))));
        return mkMul([R(coefficient.n, coefficient.d), mkSub(zeta, R(generalizedHarmonic.n, generalizedHarmonic.d))]);
      }
      return unevaluated();
    }
    case "beta": {
      arity(2);
      const a = ratOfNode(args[0]);
      const b = ratOfNode(args[1]);
      if (a && b) {
        const ga = gammaRational(a);
        const gb = gammaRational(b);
        const gab = gammaRational(ratAdd(a, b));
        if (ga && gb && gab && [ga, gb, gab].every((value) => value.k === "rat")) {
          return mkDiv(mkMul([ga, gb]), gab);
        }
      }
      return unevaluated();
    }
    case "bernoulli": {
      arity(1, 2);
      const value = ratOfNode(args[0]);
      if (!value || !ratIsInteger(value)) return unevaluated();
      const result = bernoulliValue(Number(value.n));
      return result ? R(result.n, result.d) : unevaluated();
    }
    case "fibonacci": {
      arity(1, 2);
      const value = ratOfNode(args[0]);
      if (!value || !ratIsInteger(value) || value.n < 0n) return unevaluated();
      return R(fibonacciBigInt(value.n));
    }
    case "lucas": {
      arity(1, 2);
      const value = ratOfNode(args[0]);
      if (!value || !ratIsInteger(value) || value.n < 0n) return unevaluated();
      return R(lucasBigInt(value.n));
    }
    case "harmonic": {
      arity(1, 2);
      const value = ratOfNode(args[0]);
      if (!value || !ratIsInteger(value) || value.n < 0n) return unevaluated();
      const sum = harmonicValue(Number(value.n));
      return R(sum.n, sum.d);
    }
    case "chebyshevt": case "chebyshevu": case "legendre": case "hermite": case "laguerre": {
      arity(name === "laguerre" ? 2 : 2);
      const n = ratOfNode(args[0]);
      if (!n || !ratIsInteger(n) || n.n < 0n) return unevaluated();
      return orthogonalPolynomial(name, Number(n.n), args[1]);
    }
    case "assoc_legendre": {
      arity(3);
      const n = ratOfNode(args[0]);
      const m = ratOfNode(args[1]);
      if (!n || !m || !ratIsInteger(n) || !ratIsInteger(m)) return unevaluated();
      if (args[2].k !== "sym") return unevaluated();
      return assocLegendre(Number(n.n), Number(m.n), args[2], args[2].name);
    }
    case "min": case "max": {
      if (args.length < 1) fail("cas_function_arguments", { function: name });
      const values = args.map(ratOfNode);
      if (values.every((value) => value)) {
        let best = values[0];
        for (const value of values.slice(1)) {
          if ((name === "min" && ratCompare(value, best) < 0) || (name === "max" && ratCompare(value, best) > 0)) best = value;
        }
        return R(best.n, best.d);
      }
      return unevaluated();
    }
    case "factorint": {
      arity(1);
      const value = ratOfNode(args[0]);
      if (!value || !ratIsInteger(value)) fail("integer_expected");
      const factors = factorintBigInt(value.n);
      if (value.n < 0n) factors.unshift([-1n, 1]);
      return dictNode(factors.map(([prime, exponent]) => [R(prime), R(BigInt(exponent))]));
    }
    case "nsimplify": {
      arity(1, 2);
      if (args[0].k === "const" && args[0].name === "pi") return C("pi");
      const value = ratOfNode(args[0]);
      if (value) {
        const reconstructed = approximateRational(value);
        return reconstructed ? R(reconstructed.n, reconstructed.d) : R(value.n, value.d);
      }
      return args[0];
    }
    case "chop": {
      arity(1, 2);
      const value = ratOfNode(args[0]);
      if (value && value.n === 0n) return R(0n);
      return args[0];
    }
    case "resultant": {
      arity(3);
      return resultantNode(args[0], args[1], requireSymbol(args[2], "resultant"));
    }
    case "periodicity": {
      arity(2);
      const period = periodicityOf(args[0], requireSymbol(args[1], "periodicity"));
      if (period === null) fail("cas_function_error", { function: name });
      return period;
    }
    default:
      return unevaluated();
  }
}

function approximateRational(value) {
  const target = Number(value.n) / Number(value.d);
  if (!Number.isFinite(target) || Math.abs(target) > 1e12) return null;
  let x = target;
  let previousNumerator = 0n;
  let numerator = 1n;
  let previousDenominator = 1n;
  let denominator = 0n;
  for (let iteration = 0; iteration < 24; iteration += 1) {
    const digit = Math.floor(x);
    if (!Number.isFinite(digit) || Math.abs(digit) > 1e9) break;
    const nextNumerator = BigInt(digit) * numerator + previousNumerator;
    const nextDenominator = BigInt(digit) * denominator + previousDenominator;
    if (nextDenominator > 1000000n || nextDenominator <= 0n) break;
    const candidate = rat(nextNumerator, nextDenominator);
    const error = Math.abs(target - Number(candidate.n) / Number(candidate.d));
    if (error <= 1e-12 * Math.max(1, Math.abs(target))) return candidate;
    previousNumerator = numerator;
    numerator = nextNumerator;
    previousDenominator = denominator;
    denominator = nextDenominator;
    const fraction = x - digit;
    if (Math.abs(fraction) < 1e-15) break;
    x = 1 / fraction;
  }
  return null;
}

function factorintBigInt(value) {
  let n = value < 0n ? -value : value;
  const factors = [];
  for (let p = 2n; p * p <= n && p < 1000000n; p += 1n) {
    if (n % p !== 0n) continue;
    let exponent = 0;
    while (n % p === 0n) { n /= p; exponent += 1; }
    factors.push([p, exponent]);
  }
  if (n > 1n) factors.push([n, 1]);
  return factors;
}

function orthogonalPolynomial(name, n, x) {
  // T0=1, T1=x; U0=1, U1=2x; P0=1, P1=x; H0=1, H1=2x; L0=1, L1=1-x
  let a = R(1n);
  let b = R(1n);
  if (n === 0) return b;
  if (name === "chebyshevt") b = x;
  else if (name === "chebyshevu") b = mkMul([R(2n), x]);
  else if (name === "legendre") b = x;
  else if (name === "hermite") b = mkMul([R(2n), x]);
  else b = mkSub(R(1n), x);
  if (n === 1) return b;
  for (let k = 1; k < n; k += 1) {
    let next;
    if (name === "chebyshevt") next = mkSub(mkMul([R(2n), x, b]), a);
    else if (name === "chebyshevu") next = mkSub(mkMul([R(2n), x, b]), a);
    else if (name === "legendre") next = mkDiv(mkSub(mkMul([R(2n * BigInt(k) + 1n), x, b]), mkMul([R(BigInt(k)), a])), R(BigInt(k + 1)));
    else if (name === "hermite") next = mkSub(mkMul([R(2n), x, b]), mkMul([R(2n * BigInt(k)), a]));
    else next = mkDiv(mkSub(mkMul([R(2n * BigInt(k) + 1n), x, b]), mkMul([R(BigInt(k + 1)), a])), R(BigInt(k + 1)));
    a = b;
    b = next;
  }
  return b;
}

function assocLegendre(n, m, x, variable = "x") {
  // P_n^m(x) = (-1)^m (1-x^2)^(m/2) d^m/dx^m P_n(x)
  if (m < 0 || m > n) return R(0n);
  let result = orthogonalPolynomial("legendre", n, x);
  for (let k = 0; k < m; k += 1) result = diffNode(result, variable);
  const sign = m % 2 === 1 ? R(-1n) : R(1n);
  return mkMul([sign, mkPow(mkSub(R(1n), mkPow(x, R(2n))), R(BigInt(m), 2n)), result]);
}

function resultantNode(p, q, varName) {
  const polyP = polyFromNode(p, varName);
  const polyQ = polyFromNode(q, varName);
  if (!polyP || !polyQ) fail("cas_function_error", { function: "resultant" });
  const m = polyP.length - 1;
  const n = polyQ.length - 1;
  if (m < 0 || n < 0) fail("cas_function_error", { function: "resultant" });
  const size = m + n;
  const matrix = Array.from({ length: size }, () => Array.from({ length: size }, () => ZERO_RAT));
  const fill = (coefficients, degree, startRow, rows) => {
    for (let r = 0; r < rows; r += 1) {
      for (let c = 0; c < degree + 1; c += 1) {
        matrix[startRow + r][r + c] = coefficients[degree - c];
      }
    }
  };
  fill(polyP, m, 0, n);
  fill(polyQ, n, n, m);
  return R(ratMatDet(matrix).n, ratMatDet(matrix).d);
}

function polyFromNode(node, varName) {
  const vars = [varName];
  const poly = nodeToPoly(node, vars);
  if (!poly) return null;
  return polyUnivariate(poly, varName);
}

function periodicityOf(node, varName) {
  // sin(a*x+b), cos(a*x+b), tan(a*x+b) için periyot.
  if (node.k !== "fn" || !["sin", "cos", "tan"].includes(node.name)) return null;
  const arg = node.args[0];
  const slope = linearSlope(arg, varName);
  if (!slope) return null;
  const slopeRat = ratOfNode(slope);
  if (!slopeRat || slopeRat.n === 0n) return null;
  const periodSlope = slopeRat.n < 0n ? R(-slopeRat.n, slopeRat.d) : slope;
  if (node.name === "tan") return mkDiv(C("pi"), periodSlope);
  return mkDiv(mkMul([R(2n), C("pi")]), periodSlope);
}

// ---------------------------------------------------------------------------
// Kaynak hazırlama: LaTeX, tarih, matris, permütasyon ve sınırlı çağrılar
// ---------------------------------------------------------------------------

function splitTopLevelText(text, separator) {
  const parts = [];
  let depth = 0;
  let start = 0;
  let index = 0;
  while (index < text.length) {
    const ch = text[index];
    if (ch === '"') {
      index += 1;
      while (index < text.length && text[index] !== '"') index += 1;
    } else if (ch === "(" || ch === "[") {
      depth += 1;
    } else if (ch === ")" || ch === "]") {
      depth -= 1;
    } else if (ch === separator && depth === 0) {
      parts.push(text.slice(start, index));
      start = index + 1;
    }
    index += 1;
  }
  parts.push(text.slice(start));
  return parts;
}

function matrixRowsFromText(source) {
  const stripped = source.trim();
  if (stripped.length < 6 || stripped[0] !== "(" || stripped[stripped.length - 1] !== ")") {
    return null;
  }
  const rowParts = splitTopLevelText(stripped.slice(1, -1), ",");
  if (rowParts.length < 2) return null;
  const rows = [];
  for (const row of rowParts) {
    const trimmed = row.trim();
    if (trimmed.length < 2 || trimmed[0] !== "(" || trimmed[trimmed.length - 1] !== ")") {
      return null;
    }
    const cells = splitTopLevelText(trimmed.slice(1, -1), ",");
    if (!cells.length || cells.some((cell) => !cell.trim())) fail("cas_invalid_matrix");
    rows.push(cells.map((cell) => cell.trim()));
  }
  if (rows.some((row) => row.length !== rows[0].length)) fail("cas_matrix_shape");
  if (rows.length > MAX_CAS_MATRIX_DIMENSION || rows[0].length > MAX_CAS_MATRIX_DIMENSION) {
    fail("cas_limit", { limit: MAX_CAS_MATRIX_DIMENSION });
  }
  return rows;
}

function freshPlaceholder(prefix, scope, text, nodes) {
  let index = 0;
  let placeholder = `${prefix}_${index}`;
  const taken = new Set([...Object.keys(scope.values), ...(scope.nodes ? [...scope.nodes.keys()] : [])]);
  while (taken.has(placeholder) || nodes.has(placeholder) || text.toLowerCase().includes(placeholder)) {
    index += 1;
    placeholder = `${prefix}_${index}`;
  }
  return placeholder;
}

function mergeNodes(scope, additions) {
  const merged = new Map(scope.nodes ? [...scope.nodes] : []);
  for (const [key, value] of additions) merged.set(key, value);
  return merged;
}

function replaceMatrixLiterals(source, scope, budget) {
  const candidates = [];
  const stack = [];
  let index = 0;
  while (index < source.length) {
    const ch = source[index];
    if (ch === '"') {
      index += 1;
      while (index < source.length && source[index] !== '"') index += 1;
      index += 1;
      continue;
    }
    if (ch === "(") {
      const isCall = /[A-Za-z_][A-Za-z0-9_]*\s*$/.test(source.slice(0, index));
      stack.push({ index, isCall });
    } else if (ch === ")" && stack.length) {
      const opening = stack.pop();
      if (opening.isCall) { index += 1; continue; }
      const start = opening.index;
      const rows = matrixRowsFromText(source.slice(start, index + 1));
      if (rows) {
        while (candidates.length && candidates[candidates.length - 1].start > start) candidates.pop();
        candidates.push({ start, end: index + 1, rows });
      }
    }
    index += 1;
  }
  if (!candidates.length) return { text: source, nodes: new Map() };
  let text = source;
  const nodes = new Map();
  for (let i = candidates.length - 1; i >= 0; i -= 1) {
    const candidate = candidates[i];
    const placeholder = freshPlaceholder("casmatrix", scope, text, nodes);
    const cellScope = { ...scope, nodes: mergeNodes(scope, nodes) };
    const rows = candidate.rows.map((row) =>
      row.map((cell) => parseCasText(cell, cellScope, budget)),
    );
    nodes.set(placeholder, matNode(rows));
    text = text.slice(0, candidate.start) + placeholder + text.slice(candidate.end);
  }
  return { text, nodes };
}

const MONTH_NAMES = Object.assign(Object.create(null), {
  january: 1, jan: 1, february: 2, feb: 2, march: 3, mar: 3,
  april: 4, apr: 4, may: 5, june: 6, jun: 6, july: 7, jul: 7,
  august: 8, aug: 8, september: 9, sep: 9, sept: 9,
  october: 10, oct: 10, november: 11, nov: 11, december: 12, dec: 12,
  ocak: 1, "şubat": 2, subat: 2, mart: 3, nisan: 4, "mayıs": 5, mayis: 5,
  haziran: 6, temmuz: 7, "ağustos": 8, agustos: 8, "eylül": 9, eylul: 9,
  ekim: 10, "kasım": 11, kasim: 11, "aralık": 12, aralik: 12,
});

const WEEKDAY_NAMES = Object.assign(Object.create(null), {
  monday: 1, mon: 1, pazartesi: 1,
  tuesday: 2, tue: 2, tues: 2, "salı": 2, sali: 2,
  wednesday: 3, wed: 3, "çarşamba": 3, carsamba: 3,
  thursday: 4, thu: 4, thur: 4, thurs: 4, "perşembe": 4, persembe: 4,
  friday: 5, fri: 5, cuma: 5,
  saturday: 6, sat: 6, cumartesi: 6,
  sunday: 0, sun: 0, pazar: 0,
});

function todayParts() {
  const now = new Date();
  return { y: now.getUTCFullYear(), m: now.getUTCMonth() + 1, d: now.getUTCDate() };
}

function nowParts() {
  const now = new Date();
  return { ...todayParts(), H: now.getUTCHours(), M: now.getUTCMinutes(), S: now.getUTCSeconds(),
    microsecond: now.getUTCMilliseconds() * 1000 };
}

function parseDateText(text) {
  // ISO and numeric date regexes are case-sensitive in the Python reference:
  // uppercase T is a separator, lowercase t is not. Keep that original text
  // for those formats; use the folded copy for names and relative phrases.
  const literalSource = String(text).trim().normalize("NFC").replace(/İ/g, "i");
  const source = literalSource.toLowerCase().replace(/i̇/g, "i");
  if (!source) invalidDateInput();
  const today = todayParts();
  const midnight = () => dateNode(today.y, today.m, today.d);
  const currentDateTime = () => {
    const now = nowParts();
    return datetimeNode(now.y, now.m, now.d, now.H, now.M, now.S, now.microsecond);
  };

  if (["today", "bugun", "bugün"].includes(source)) return midnight();
  if (["tomorrow", "yarin", "yarın"].includes(source)) return dateAddDays(midnight(), 1);
  if (["yesterday", "dun", "dün"].includes(source)) return dateAddDays(midnight(), -1);
  if (["now", "simdi", "şimdi"].includes(source)) return currentDateTime();
  if (["next week", "a week", "gelecek hafta", "bir hafta"].includes(source)) return dateAddDays(midnight(), 7);
  if (["last week", "gecen hafta", "geçen hafta"].includes(source)) return dateAddDays(midnight(), -7);
  if (["next month", "gelecek ay", "bir ay"].includes(source)) return shiftDate(today, 1, "month", 1);
  if (["last month", "gecen ay", "geçen ay"].includes(source)) return shiftDate(today, 1, "month", -1);

  const weekday = /^(next|last|gelecek|geçen)\s+([a-zçğıöşü]+)$/.exec(source);
  if (weekday && Object.hasOwn(WEEKDAY_NAMES, weekday[2])) {
    const current = new Date(Date.UTC(today.y, today.m - 1, today.d)).getUTCDay();
    const target = WEEKDAY_NAMES[weekday[2]];
    const forward = ["next", "gelecek"].includes(weekday[1]);
    const delta = forward ? (target - current + 7) % 7 || 7 : -((current - target + 7) % 7 || 7);
    return dateAddDays(midnight(), delta);
  }

  let relative = /^(?:in|after)\s+(.+)$/.exec(source);
  let sign = 1;
  if (!relative) { relative = /^(.+?)\s+(?:ago|once|önce)$/.exec(source); sign = -1; }
  if (!relative) { relative = /^(.+?)\s+sonra$/.exec(source); sign = 1; }
  if (relative) {
    let body = relative[1].trim();
    if (["a", "an", "bir"].includes(body)) body = "1 day";
    const duration = parseDurationText(body);
    if (duration) {
      const micros = durationMicros(duration);
      const wholeDays = micros > 0n && micros % MICROSECONDS_PER_DAY === 0n;
      try {
        return addDurationToDate(wholeDays ? midnight() : currentDateTime(),
          checkedDurationFromMicros(BigInt(sign) * micros));
      } catch (error) {
        if (error instanceof CalcError && error.code === "overflow") invalidDateInput();
        throw error;
      }
    }
  }

  const iso = parseDateAndTime(literalSource);
  if (iso) return iso;

  let match = /^(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})(?:[ T]+(.+))?$/.exec(literalSource);
  if (match) {
    let year = Number(match[3]);
    if (year < 100) year += year < 70 ? 2000 : 1900;
    const time = match[4] ? parseTimePart(match[4]) : null;
    if (match[4] && !time) invalidDateInput();
    return time ? datetimeNode(year, Number(match[2]), Number(match[1]), time.H, time.M, time.S, 0, time.tzOffset)
      : dateNode(year, Number(match[2]), Number(match[1]));
  }

  match = /^(\d{1,2})\s+([a-zçğıöşü]+)\s+(\d{4})(?:\s+(.+))?$/.exec(source);
  if (match && Object.hasOwn(MONTH_NAMES, match[2])) {
    const time = match[4] ? parseTimePart(match[4]) : null;
    if (match[4] && !time) invalidDateInput();
    return time ? datetimeNode(Number(match[3]), MONTH_NAMES[match[2]], Number(match[1]), time.H, time.M, time.S, 0, time.tzOffset)
      : dateNode(Number(match[3]), MONTH_NAMES[match[2]], Number(match[1]));
  }
  match = /^([a-zçğıöşü]+)\s+(\d{1,2}),?\s+(\d{4})(?:\s+(.+))?$/.exec(source);
  if (match && Object.hasOwn(MONTH_NAMES, match[1])) {
    const time = match[4] ? parseTimePart(match[4]) : null;
    if (match[4] && !time) invalidDateInput();
    return time ? datetimeNode(Number(match[3]), MONTH_NAMES[match[1]], Number(match[2]), time.H, time.M, time.S, 0, time.tzOffset)
      : dateNode(Number(match[3]), MONTH_NAMES[match[1]], Number(match[2]));
  }

  const bareTime = parseTimePart(source, false);
  if (bareTime) {
    const now = nowParts();
    return datetimeNode(now.y, now.m, now.d, bareTime.H, bareTime.M, bareTime.S);
  }

  const duration = parseDurationText(source);
  if (duration !== null) return duration;
  invalidDateInput();
}

function shiftDate(parts, amount, unit, sign) {
  const delta = sign * amount;
  if (unit === "day") return dateAddDays(dateNode(parts.y, parts.m, parts.d), delta);
  if (unit === "week") return dateAddDays(dateNode(parts.y, parts.m, parts.d), delta * 7);
  if (unit === "month") {
    const total = parts.y * 12 + (parts.m - 1) + delta;
    const y = Math.floor(total / 12);
    const m = (total % 12) + 1;
    return dateNode(y, m, Math.min(parts.d, daysInMonth(y, m)));
  }
  return dateNode(parts.y + delta, parts.m, parts.d);
}

function daysInMonth(y, m) {
  if (!Number.isInteger(y) || !Number.isInteger(m) || m < 1 || m > 12) return 0;
  if (m === 2) return y % 4 === 0 && (y % 100 !== 0 || y % 400 === 0) ? 29 : 28;
  return [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1];
}

const DURATION_UNITS = Object.assign(Object.create(null), {
  day: "days", days: "days", "gün": "days", gun: "days",
  week: "weeks", weeks: "weeks", hafta: "weeks",
  hour: "hours", hours: "hours", saat: "hours",
  minute: "minutes", minutes: "minutes", min: "minutes", dakika: "minutes",
  second: "seconds", seconds: "seconds", sec: "seconds", saniye: "seconds",
  millisecond: "milliseconds", milliseconds: "milliseconds", ms: "milliseconds", milisaniye: "milliseconds",
});

function parseDurationText(text) {
  const source = String(text).trim().toLowerCase().replace(/İ/g, "i").replace(/i̇/g, "i");
  const pattern = /(\d+(?:\.\d+)?)\s*([a-zçğıöşü]+)/g;
  const parts = new Map();
  let matched = false;
  let covered = 0;
  for (const match of source.matchAll(pattern)) {
    if (source.slice(covered, match.index).replace(/^[ ,]+|[ ,]+$/g, "")) return null;
    const unit = DURATION_UNITS[match[2]];
    if (unit === undefined) return null;
    const amount = Number(match[1]);
    if (!Number.isFinite(amount)) return null;
    const total = (parts.get(unit) ?? 0) + amount;
    if (!Number.isFinite(total)) return null;
    parts.set(unit, total);
    matched = true;
    covered = match.index + match[0].length;
  }
  if (!matched || source.slice(covered).replace(/^[ ,]+|[ ,]+$/g, "")) return null;
  return durationFromParts(parts);
}

function parseLatexNode(source, scope, budget) {
  let converted;
  try {
    converted = latexToCas(source);
  } catch {
    fail("invalid_expression");
  }
  return parseCasText(converted, scope, budget);
}

function replaceLatexSegments(source, scope, budget) {
  let text = "";
  let cursor = 0;
  let index = 0;
  const nodes = new Map();
  while (index < source.length) {
    if (source[index] !== "$" || source[index - 1] === "\\") { index += 1; continue; }
    const double = source[index + 1] === "$";
    const delimiter = double ? "$$" : "$";
    const start = index + delimiter.length;
    let end = source.indexOf(delimiter, start);
    if (end < 0) { index += 1; continue; }
    const content = source.slice(start, end);
    if (!content.trim()) { index = end + delimiter.length; continue; }
    const value = parseLatexNode(content, scope, budget);
    const placeholder = freshPlaceholder("caslatex", scope, source, nodes);
    nodes.set(placeholder, value);
    text += source.slice(cursor, index) + placeholder;
    index = end + delimiter.length;
    cursor = index;
  }
  text += source.slice(cursor);
  return { text, nodes };
}

function replaceParseLatexCalls(source, scope, budget) {
  let text = source;
  const nodes = new Map();
  // Çift ve tek tırnaklı parse_latex("...") / parse_latex('...') çağrıları.
  const patterns = [
    /\bparse_latex\s*\(\s*"((?:\\.|[^"\\])*)"\s*\)/gi,
    /\bparse_latex\s*\(\s*'((?:\\.|[^'\\])*)'\s*\)/gi,
  ];
  for (const pattern of patterns) {
    let match;
    while ((match = pattern.exec(text))) {
      const raw = match[1];
      const content = raw.replace(/\\(["'\\])/g, "$1");
      const value = parseLatexNode(content, scope, budget);
      const placeholder = freshPlaceholder("caslatexcall", scope, text, nodes);
      nodes.set(placeholder, value);
      text = text.slice(0, match.index) + placeholder + text.slice(match.index + match[0].length);
      pattern.lastIndex = match.index + placeholder.length;
    }
  }
  return { text, nodes };
}

function replaceDatetimeLiterals(source, scope, budget) {
  let text = "";
  let index = 0;
  let cursor = 0;
  const nodes = new Map();
  while (index < source.length) {
    const ch = source[index];
    const isLiteral = (ch === "d" || ch === "D") && source[index + 1] === '"' &&
      (index === 0 || !/[a-z0-9_]/i.test(source[index - 1]));
    if (!isLiteral) {
      index += 1;
      continue;
    }
    let end = index + 2;
    while (end < source.length && source[end] !== '"') end += 1;
    if (end >= source.length) break;
    const content = source.slice(index + 2, end);
    const value = parseDateText(content);
    const placeholder = freshPlaceholder("casdatetime", scope, source, nodes);
    nodes.set(placeholder, value);
    text += source.slice(cursor, index) + placeholder;
    index = end + 1;
    cursor = index;
  }
  text += source.slice(cursor);
  return { text, nodes };
}

function replacePermutationCycles(source, scope) {
  const pattern = /\((\d+(?:\s+\d+)+)\)/g;
  let text = "";
  let cursor = 0;
  let previousEnd = -1;
  const nodes = new Map();
  for (const match of source.matchAll(pattern)) {
    const numbers = match[1].trim().split(/\s+/).map(Number);
    if (new Set(numbers).size !== numbers.length) {
      fail("cas_function_error", { function: "permutation" });
    }
    if (Math.max(...numbers) >= MAX_PERMUTATION_DEGREE) {
      fail("cas_limit", { limit: MAX_PERMUTATION_DEGREE });
    }
    const placeholder = freshPlaceholder("casperm", scope, source, nodes);
    nodes.set(placeholder, permFromCycles([numbers]).node);
    text += source.slice(cursor, match.index);
    if (match.index === previousEnd) text += "*";
    text += placeholder;
    cursor = match.index + match[0].length;
    previousEnd = cursor;
  }
  text += source.slice(cursor);
  return { text, nodes };
}

function prepareSource(source, scope, budget) {
  let text = convertCasSquareBrackets(source);
  let nodes = new Map();
  const apply = (result) => {
    text = result.text;
    nodes = mergeNodes({ nodes }, result.nodes);
  };
  apply(replaceParseLatexCalls(text, scope, budget));
  apply(replaceLatexSegments(text, scope, budget));
  apply(replaceDatetimeLiterals(text, scope, budget));
  apply(replacePermutationCycles(text, scope));
  apply(replaceMatrixLiterals(text, scope, budget));
  return { text, scope: { ...scope, nodes: mergeNodes(scope, nodes) } };
}

function parseCasText(text, scope, budget = null) {
  const prepared = prepareSource(text, scope, budget);
  return parseCasExpression(prepared.text, prepared.scope, budget);
}
