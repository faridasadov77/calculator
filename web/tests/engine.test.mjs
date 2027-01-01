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
  assert.equal(s.lastInfo, true);
  // who ans/geçmişi değiştirmez: bilgi sorgusu işaretlenir.
  assert.equal(s.evaluate("1 + 1"), 2);
  assert.equal(s.lastInfo, false);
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

test("bilimsel BigInt çıktısı yeniden girildiğinde tam değeri korur", () => {
  const s = new Session();
  const exact = s.evaluate("171!");
  const text = formatResult(exact);
  assert.match(text, /e\+309$/);
  // Zincirleme: biçimlenmiş metin float'a çevrilmeden BigInt'e döner.
  assert.equal(s.evaluate(text), exact);
  assert.equal(formatResult(s.evaluate(text)), text);

  // Negatif ve üs işleci sonuçları da aynı yoldan geçer.
  const negative = new Session();
  assert.equal(negative.evaluate(formatResult(negative.evaluate("-171!"))), -exact);
  const power = new Session();
  assert.equal(power.evaluate("10**20"), 1e20); // float aralığında sayı kalır
  assert.equal(power.evaluate("1e+20"), 1e20);
});

test("aşırı büyük hazır bilgiler taşmadan reddedilir", () => {
  // Boyut sınırı olmadan bu hazır bilgi dev bir BigInt ayırmaya çalışırdı.
  assert.throws(
    () => evaluateExpression("1e999999999"),
    (e) => e instanceof CalcError && e.code === "overflow",
  );
  // binary64 aralığını aşan ama sınır içinde kalan tam hazır bilgiler kesindir.
  assert.equal(evaluateExpression("1e309"), 10n ** 309n);
});

test("del silinen değeri döndürür (boolean değil)", () => {
  const s = new Session();
  assert.equal(s.evaluate("x = 5"), 5);
  assert.equal(s.evaluate("del x"), 5);
  assert.equal(s.lastAssignment, null);
  assert.equal(formatResult(5), "5"); // app.js calculate yolu: taşma olmamalı
  assert.throws(() => s.evaluate("x"), (e) => e.code === "unknown_name");

  const textSession = new Session();
  textSession.evaluate("y = to_binary(5)");
  assert.equal(textSession.evaluate("del y"), "0b101");

  const bigSession = new Session();
  const big = bigSession.evaluate("b = 171!");
  assert.equal(typeof big, "bigint");
  assert.equal(bigSession.evaluate("del b"), big);

  const ansSession = new Session();
  ansSession.evaluate("2 + 3");
  assert.equal(ansSession.evaluate("del ans"), 5);
  assert.throws(() => ansSession.evaluate("ans"), (e) => e.code === "unknown_name");
  assert.throws(() => ansSession.evaluate("del ans"), (e) => e.code === "unknown_name");
});

test("formatResult sayı olmayan değerde CalcError verir", () => {
  assert.throws(
    () => formatResult(true),
    (e) => e instanceof CalcError && e.code === "invalid_expression",
  );
});

test("BigInt ile karışık aritmetik TypeError yerine değer üretir", () => {
  const big = evaluateExpression("171!");
  assert.equal(evaluateExpression("171! + 1"), big + 1n);
  assert.equal(evaluateExpression("171! - 1"), big - 1n);
  assert.equal(evaluateExpression("171! * 2"), big * 2n);
  assert.equal(evaluateExpression("171! / 2"), big / 2n);
  assert.equal(evaluateExpression("171! // 2"), big / 2n);
  assert.equal(evaluateExpression("171! % 2"), 0n);
  assert.equal(evaluateExpression("-171!"), -big);
  // Ondalık float ile karışım: büyüklük korunur, kesir 1'den küçük kayıpla.
  const plusHalf = evaluateExpression("171! + 1.5");
  assert.ok(plusHalf > big && plusHalf < big + 2n);
  assert.equal(formatResult(evaluateExpression("171! % 2.5")), "0");
  assert.ok(evaluateExpression("171! // 2.5") > 0n);
  // Küçük BigInt değerlerinde kesirli sonuç float olarak korunur.
  assert.equal(evaluateExpression("(171! - 171! + 1) / 2"), 0.5);
  assert.equal(evaluateExpression("(171! - 171! + 2) * 1.5"), 3n);
  const tiny = evaluateExpression("1 / 171!");
  assert.equal(typeof tiny, "number");
  assert.ok(Math.abs(tiny - 8.0579003964431e-310) / 8.0579003964431e-310 < 1e-9);
});

test("negatif BigInt tam bölmede aşağı yuvarlanır", () => {
  assert.equal(evaluateExpression("(0 - (171! - 171!) - 7) // 2"), -4n);
  assert.equal(evaluateExpression("(0 - (171! - 171!) - 7) % 2"), 1n);
  assert.equal(evaluateExpression("(0 - 171!) // 2"), -(evaluateExpression("171!") / 2n));
});

test("BigInt fonksiyonları TypeError yerine değer ya da CalcError üretir", () => {
  const big = evaluateExpression("171!");
  const relClose = (actual, expected) => {
    assert.ok(Math.abs(actual - expected) / Math.abs(expected) < 1e-12, `${actual} ~ ${expected}`);
  };
  assert.equal(evaluateExpression("abs(171!)"), big);
  assert.equal(evaluateExpression("abs(0 - 171!)"), big);
  relClose(evaluateExpression("sqrt(171!)"), 3.5228086383135656e154);
  relClose(evaluateExpression("cbrt(171!)"), 1.0746310095320336e103);
  relClose(evaluateExpression("log2(171!)"), 1026.7873054426123);
  relClose(evaluateExpression("ln(171!)"), 711.71472580229);
  relClose(evaluateExpression("log(171!)"), 309.09377810522045);
  relClose(evaluateExpression("log(171!, 10)"), 309.09377810522045);
  relClose(evaluateExpression("171! ** 0.5"), 3.5228086383135656e154);
  relClose(evaluateExpression("(171!) ** -1"), 8.0579003964432e-310);
  assert.throws(
    () => evaluateExpression("exp(171!)"),
    (e) => e instanceof CalcError && e.code === "overflow",
  );
  assert.equal(evaluateExpression("chop(171!)"), big);
  assert.equal(evaluateExpression("gcd(171!, 2)"), 2);
  assert.equal(evaluateExpression("lcm(171!, 2)"), big);
  assert.equal(evaluateExpression("floor(171!)"), big);
  assert.equal(evaluateExpression("min(171!, 2)"), 2);
  assert.equal(evaluateExpression("max(171!, 2)"), big);
  assert.equal(evaluateExpression("hypot(171!, 1)"), big);
  assert.equal(evaluateExpression("sum(171!, 1)"), big + 1n);
  assert.equal(evaluateExpression("product(171!, 2)"), big * 2n);
  const mean = evaluateExpression("mean(171!, 2)");
  assert.ok(mean * 2n >= big && mean * 2n <= big + 2n);
  assert.equal(evaluateExpression("median(171!, 1, 2)"), 2);
  assert.equal(typeof evaluateExpression("171!%"), "bigint");
  assert.doesNotThrow(() => evaluateExpression("171!°"));
  assert.equal(evaluateExpression("2.5 ** (171! - 171! + 2)"), 6.25);
});

test("Unicode ondalık haneler ASCII'ye çevrilir", () => {
  assert.equal(evaluateExpression("\u0665+\u0665"), 10); // Arapça-Hint ٥
  assert.equal(evaluateExpression("\u06F5+\u06F5"), 10); // Genişletilmiş Arapça ۵
  assert.equal(evaluateExpression("\u096B+\u096B"), 10); // Devanagari ५
  assert.equal(evaluateExpression("\uFF15+\uFF15"), 10); // Tam genişlik ５
  assert.equal(evaluateExpression("\u{1D7D9}\u{1D7DA}+\u{1D7DB}"), 15); // 𝟙𝟚+𝟛 (astral)
  assert.equal(evaluateExpression("\u0665.\u0665*2"), 11);
});

test("negatif tabanlı gösterimler geçerli bir sözcüktür", () => {
  assert.equal(evalText("to_binary(-5)"), "-0b101");
  assert.equal(evalText("to_hex(-255)"), "-0xff");
  assert.equal(evalText("to_octal(-8)"), "-0o10");
  assert.equal(evalText("to_binary(0)"), "0b0");
  // app.js sonucu girdiye zincirler; sonuç yeniden değerlendirilebilmeli.
  assert.equal(evaluateExpression(evalText("to_binary(-5)")), -5);
  assert.equal(evaluateExpression(evalText("to_hex(-255)")), -255);
  assert.equal(evaluateExpression(evalText("to_octal(-8)")), -8);
});

test("asin/acos tanım kümesi dışı domain hatası verir", () => {
  const code = (expr) => {
    try {
      evaluateExpression(expr);
      return null;
    } catch (err) {
      assert.ok(err instanceof CalcError);
      return err.code;
    }
  };
  assert.equal(code("asin(2)"), "domain");
  assert.equal(code("acos(2)"), "domain");
  assert.equal(code("asin(-2)"), "domain");
  assert.ok(close(evaluateExpression("asin(1)"), Math.PI / 2));
});

test("bozuk önekli sayılar invalid_number verir", () => {
  for (const [expr, literal] of [["0x", "0x"], ["0b2", "0b2"], ["0o8", "0o8"], ["0b102", "0b102"]]) {
    assert.throws(
      () => evaluateExpression(expr),
      (e) => e instanceof CalcError && e.code === "invalid_number" && e.details.literal === literal,
      expr,
    );
  }
  assert.equal(evaluateExpression("0xFF"), 255);
  // Bağlı değişken harfi öneke galip gelir: x tanımlıyken 0x = 0*x.
  const s = new Session();
  s.evaluate("x = 5");
  assert.equal(s.evaluate("0x"), 0);
});

test("mikro önekleri µ ve μ tokenizer'dan geçer", () => {
  assert.ok(close(evaluateExpression("1\u00B5"), 1e-6)); // µ MICRO SIGN
  assert.ok(close(evaluateExpression("1\u03BC"), 1e-6)); // μ GREEK SMALL MU
  assert.ok(close(evaluateExpression("2\u03BC"), 2e-6));
});

test("kaydırma sınırı 1023'ü aşınca her iki yönde taşma verir", () => {
  const code = (expr) => {
    try {
      evaluateExpression(expr);
      return null;
    } catch (err) {
      assert.ok(err instanceof CalcError);
      return err.code;
    }
  };
  assert.equal(code("8>>2000"), "overflow");
  assert.equal(code("8>>1024"), "overflow");
  assert.equal(code("1<<1024"), "overflow");
  assert.equal(code("8<<-1"), "domain");
  assert.equal(evaluateExpression("8>>1023"), 0);
  assert.ok(Number.isFinite(evaluateExpression("1<<1023")));
});

test("dizgi değerli değişkenler invalid_name_value verir", () => {
  const s = new Session();
  s.evaluate("x = to_binary(5)");
  for (const [expr, name] of [["x", "x"], ["x + 1", "x"], ["ans", "ans"], ["_1", "_1"], ["_", "_"]]) {
    assert.throws(
      () => s.evaluate(expr),
      (e) => e instanceof CalcError && e.code === "invalid_name_value" && e.details.name === name,
      expr,
    );
  }
});

test("prototip anahtarları fonksiyon/sabit sanılmaz", () => {
  const code = (expr) => {
    try {
      evaluateExpression(expr);
      return null;
    } catch (err) {
      assert.ok(err instanceof CalcError, `${expr}: ${err}`);
      return err.code;
    }
  };
  for (const expr of ["constructor(1)", "toString(1)", "valueOf(1)", "hasOwnProperty(1)", "constructor", "toString"]) {
    assert.equal(code(expr), "unknown_name", expr);
  }
  assert.equal(code("__proto__"), "invalid_character");
  // Aynı adlar gerçekten değişken olarak atanabilir.
  const s = new Session();
  s.evaluate("constructor = 5");
  assert.equal(s.evaluate("constructor"), 5);
  assert.equal(Object.getPrototypeOf(s.names()), null);
});

test("büyük üsler ayırmadan önce overflow verir", () => {
  for (const expr of ["2**1000!", "(171!)**171!", "2**(171!)"]) {
    assert.throws(
      () => evaluateExpression(expr),
      (e) => e instanceof CalcError && e.code === "overflow",
      expr,
    );
  }
  const big = evaluateExpression("171!");
  assert.equal(evaluateExpression("(171!)**2"), big * big);
  assert.equal(evaluateExpression("2**100"), 2 ** 100);
});
