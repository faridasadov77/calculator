// Motor testleri: `node --test web/tests/engine.test.mjs`
// Beklenen değerler Python motorunun (faridasadov_calculator) varsayılan
// float davranışıyla karşılaştırılarak doğrulanmıştır.
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  Session,
  evaluateExpression,
  formatResult,
  formatIntegerBases,
  CalcError,
} from "../js/engine.js";

const evalText = (expr, options) => formatResult(evaluateExpression(expr, options));
const close = (a, b, eps = 1e-12) => Math.abs(a - b) <= eps * Math.max(1, Math.abs(b));

test("temel aritmetik ve öncelik", () => {
  assert.equal(evalText("2+3*4"), "14");
  assert.equal(evalText("(2+3)*4"), "20");
  assert.equal(evalText("2**3**2"), "512"); // sağ-birleşimli üs
  assert.equal(evalText("-2**2"), "-4");
  assert.equal(evalText("10//3"), "3");
  assert.equal(evalText("-7//2"), "-4");
  assert.equal(evalText("-7%2"), "1"); // Python işaret kuralı
  assert.equal(evalText("0.1+0.2"), "0.30000000000000004");
});

test("örtük çarpma", () => {
  assert.equal(evalText("2(3+4)"), "14");
  assert.equal(evalText("(1+2)(3+4)"), "21");
  assert.ok(close(evaluateExpression("2pi"), 2 * Math.PI));
  assert.equal(evalText("3²"), "9");
  assert.equal(evalText("10⁻²"), "0.01");
});

test("yüzde, faktöriyel, derece ve karekök", () => {
  assert.equal(evalText("50%"), "0.5");
  assert.equal(evalText("100+10%"), "110");
  assert.equal(evalText("100-10%"), "90");
  assert.equal(evalText("200*10%"), "20");
  assert.equal(evalText("5!"), "120");
  assert.equal(evalText("√9+1"), "4");
  assert.ok(close(evaluateExpression("sin(90°)"), 1));
  assert.ok(close(evaluateExpression("30deg"), Math.PI / 6));
});

test("fonksiyonlar", () => {
  assert.equal(evalText("log(1000)"), "3");
  assert.equal(evalText("log(8,2)"), "3");
  assert.equal(evalText("log2(8)"), "3");
  assert.equal(evalText("gcd(12,18,30)"), "6");
  assert.equal(evalText("lcm(4,6,8)"), "24");
  assert.equal(evalText("ncr(10,3)"), "120");
  assert.equal(evalText("npr(5,2)"), "20");
  assert.equal(evalText("mean(1,2,3,4)"), "2.5");
  assert.equal(evalText("median(3,1,2)"), "2");
  assert.ok(close(evaluateExpression("stdev(2,4,4,4,5,5,7,9)"), 2.138089935299395));
  assert.equal(evalText("hypot(3,4)"), "5");
  assert.ok(close(evaluateExpression("atan2(1,1)"), Math.PI / 4));
  assert.equal(evalText("round(2.5)"), "2"); // banker's rounding
  assert.equal(evalText("round(3.5)"), "4");
  assert.equal(evalText("bin2int(101)"), "5");
  assert.equal(evalText("popcount(7)"), "3");
});

test("bit işlemleri ve birimler", () => {
  assert.equal(evalText("5&3"), "1");
  assert.equal(evalText("5|2"), "7");
  assert.equal(evalText("5^^3"), "6");
  assert.equal(evalText("1<<4"), "16");
  assert.equal(evalText("~5"), "-6");
  assert.equal(evalText("2KB"), "2048");
  assert.equal(evalText("1k"), "1000");
  assert.equal(evalText("4MB-32KB"), "4161536");
});

test("radyan/derece modu", () => {
  assert.ok(close(evaluateExpression("sin(90)", { angleUnit: "degrees" }), 1));
  assert.ok(close(evaluateExpression("asin(1)", { angleUnit: "degrees" }), 90));
});

test("görüntüleme fonksiyonları", () => {
  assert.equal(evalText("to_binary(5)"), "0b101");
  assert.equal(evalText("to_hex(255)"), "0xff");
  assert.equal(evalText("to_octal(8)"), "0o10");
  assert.equal(evalText("to_signed(255,8)"), "-1");
  assert.equal(evalText("twos_complement(5,8)"), "251");
});

test("hata kodları", () => {
  const code = (expr) => {
    try {
      evaluateExpression(expr);
      return null;
    } catch (err) {
      assert.ok(err instanceof CalcError);
      return err.code;
    }
  };
  assert.equal(code("10/0"), "division_zero");
  assert.equal(code("sqrt(-1)"), "sqrt_domain");
  assert.equal(code("ln(0)"), "ln_domain");
  assert.equal(code("0**-1"), "zero_power");
  assert.equal(code("(-8)**(1/3)"), "complex_power");
  assert.equal(code("tan(pi/2)"), "tan_pole");
  assert.equal(code("bilinmeyen(1)"), "unknown_name");
  assert.equal(code("2+"), "missing_operand");
  assert.equal(code("(2+3"), "parenthesis");
  assert.equal(code("1,000"), "separator");
  assert.equal(code("gcd(12)"), "function_arity");
});

test("oturum: atama, ans, _n, who, del", () => {
  const s = new Session();
  assert.equal(s.evaluate("x = 5"), 5);
  assert.equal(s.lastAssignment, "x");
  assert.equal(s.evaluate("x*2"), 10);
  assert.equal(s.evaluate("ans+1"), 11);
  assert.equal(s.evaluate("_1"), 5);
  assert.equal(s.evaluate("who"), "x, ans");
  s.evaluate("del x");
  assert.throws(() => s.evaluate("x"), (e) => e.code === "unknown_name");
  assert.throws(() => s.evaluate("pi = 3"), (e) => e.code === "reserved_name");
});

test("formatlama", () => {
  assert.equal(formatResult(8), "8");
  assert.equal(formatResult(1e21), "1e+21");
  assert.equal(formatResult(0.00001), "1e-05");
  assert.equal(formatIntegerBases(255), "255 = 0xff = 0b11111111");
  assert.equal(formatIntegerBases(-5), "-5 = -0x5 = -0b101");
});

test("büyük tam sayılar BigInt ile taşınır", () => {
  const v = evaluateExpression("20!");
  assert.equal(typeof v, "number"); // float yolu
  const big = evaluateExpression("171!");
  assert.equal(typeof big, "bigint");
  assert.ok(big.toString().startsWith("1241018070217667823424840524103103992616605577501"));
});
