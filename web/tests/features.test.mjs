// Yeni kiplerin testleri: ondalık hassasiyet, karmaşık sayılar, birim
// dönüşümü, sembolik CAS ve çevrimdışı araçlar. Her grup Python/CLI
// tarafındaki karşılığıyla aynı sözleşmeyi (değer ya da hata kodu) doğrular.
// Çalıştırma: `node --test web/tests/features.test.mjs`
import { test } from "node:test";
import assert from "node:assert/strict";

import { Session, formatResult, validatePrecisionOption } from "../js/engine.js";
import { TOOL_SPECS, runTool, findTool } from "../js/tools.js";

function value(options, expr, setup = []) {
  const session = new Session(options);
  for (const step of setup) session.evaluate(step);
  return formatResult(session.evaluate(expr));
}

function error(options, expr, setup = []) {
  const session = new Session(options);
  for (const step of setup) session.evaluate(step);
  try {
    session.evaluate(expr);
  } catch (err) {
    return err;
  }
  throw new Error(`Hata bekleniyordu: ${expr}`);
}

// ---------------------------------------------------------------------------
// Ondalık hassasiyet
// ---------------------------------------------------------------------------

test("ondalık kip: kesirler ve yuvarlama Python ile aynı", () => {
  assert.equal(value({ precision: 10 }, "1/3"), "0.3333333333");
  assert.equal(value({ precision: 10 }, "0.1 + 0.2"), "0.3");
  assert.equal(value({ precision: 10 }, "2/3"), "0.6666666667");
  assert.equal(value({ precision: 2 }, "2/3"), "0.67");
  assert.equal(value({ precision: 2 }, "1/8"), "0.12");
  assert.equal(value({ precision: 5 }, "1/3 + 1/6"), "0.5");
  assert.equal(value({ precision: 10 }, "1/3 * 3"), "0.9999999999");
});

test("ondalık kip: kök, üs ve aşkın fonksiyonlar", () => {
  assert.equal(value({ precision: 20 }, "sqrt(2)"), "1.4142135623730950488");
  assert.equal(value({ precision: 20 }, "sqrt(2)^2"), "2");
  assert.equal(value({ precision: 30 }, "ln(2)"), "0.693147180559945309417232121458");
  assert.equal(value({ precision: 20 }, "exp(1)"), "2.7182818284590452354");
  assert.equal(value({ precision: 10 }, "log(8, 2)"), "3");
  assert.equal(value({ precision: 10 }, "cbrt(27)"), "3");
  assert.equal(value({ precision: 10 }, "1e-400"), "1e-400");
  assert.equal(value({ precision: 10 }, "10**400").startsWith("1e+400"), true);
});

test("ondalık kip: taban/bit ve istatistik işlemleri korunur", () => {
  assert.equal(value({ precision: 10 }, "-7//2"), "-4");
  assert.equal(value({ precision: 10 }, "-7%2"), "1");
  assert.equal(value({ precision: 10 }, "popcount(7)"), "3");
  assert.equal(value({ precision: 10 }, "5&3"), "1");
  assert.equal(value({ precision: 10 }, "to_binary(5)"), "0b101");
  assert.equal(value({ precision: 10 }, "median(1,2,3,4)"), "2.5");
  assert.equal(value({ precision: 10 }, "ncr(10,3)"), "120");
  assert.equal(value({ precision: 10 }, "round(2.5)"), "2");
  assert.equal(value({ precision: 10 }, "round(3.5)"), "4");
});

test("ondalık kip: hata kodları", () => {
  assert.equal(error({ precision: 10 }, "1/0").code, "division_zero");
  assert.equal(error({ precision: 10 }, "5.5 & 3").code, "integer_expected");
  assert.equal(error({ precision: 10 }, "(-8)**(1/3)").code, "complex_power");
});

test("basamak sayısı 2–1000 arasında doğrulanır", () => {
  assert.equal(validatePrecisionOption(null), null);
  assert.equal(validatePrecisionOption(2), 2);
  assert.equal(validatePrecisionOption(1000), 1000);
  assert.throws(() => validatePrecisionOption(1), (err) => err.code === "precision_range");
  assert.throws(() => validatePrecisionOption(1001), (err) => err.code === "precision_range");
  assert.throws(() => validatePrecisionOption(2.5), (err) => err.code === "precision_range");
  assert.throws(() => new Session({ precision: 1 }), (err) => err.code === "precision_range");
});

// ---------------------------------------------------------------------------
// Karmaşık sayılar
// ---------------------------------------------------------------------------

test("karmaşık kip: temel aritmetik ve fonksiyonlar", () => {
  assert.equal(value({ complex: true }, "i"), "0+1i");
  assert.equal(value({ complex: true }, "1/i"), "0-1i");
  assert.equal(value({ complex: true }, "sqrt(-1)"), "0+1i");
  assert.equal(value({ complex: true }, "sqrt(-4)"), "0+2i");
  assert.equal(value({ complex: true }, "(1+2i)^2"), "-3+4i");
  assert.equal(value({ complex: true }, "(1+2i)^3"), "-11-2i");
  assert.equal(value({ complex: true }, "2i*i"), "-2+0i");
  assert.equal(value({ complex: true }, "abs(3+4i)"), "5+0i");
  assert.equal(value({ complex: true }, "ln(-1)"), "0+3.141592653589793i");
  assert.equal(value({ complex: true }, "exp(i*pi)"), "-1+1.2246467991473532e-16i");
});

test("karmaşık kip: hata kodları", () => {
  assert.equal(error({ complex: true }, "(0+0i)^-1").code, "division_zero");
  assert.equal(error({ complex: true }, "ln(0)").code, "domain");
  assert.equal(error({ complex: true }, "exp(1000)").code, "overflow");
  assert.equal(error({ complex: true }, "log(8, 2)").code, "complex_unsupported");
});

test("kipler birbirini dışlar: karmaşık kipte ondalık basamak yok", () => {
  const session = new Session({ complex: true, precision: null });
  assert.equal(session.precision, null);
  assert.equal(session.complex, true);
});

// ---------------------------------------------------------------------------
// Birim dönüşümü
// ---------------------------------------------------------------------------

test("birim dönüşümü: uzunluk, sıcaklık, enerji", () => {
  assert.equal(value({}, "1 km to mi"), "0.62137119223733396961743418436331822158593812137119");
  assert.equal(value({}, "32 F to C"), "0");
  assert.equal(value({}, "1 kWh to J"), "3600000");
  assert.equal(value({}, "1 m → ft"), "3.2808398950131233595800524934383202099737532808399");
  assert.equal(value({}, "2+3 km to m"), "5000");
  assert.equal(value({}, "1 kg to lb"), "2.2046226218487758072297380134502703385420702733602");
});

test("birim dönüşümü: atama ve değişkenle kullanım", () => {
  const session = new Session();
  assert.equal(
    formatResult(session.evaluate("x = 5 km to mi")),
    "3.106855961186669848087170921816591107929690606856",
  );
  assert.equal(session.lastAssignment, "x");
  // Standart kipte Decimal değişken binary64'e indirgenir (sonuç 15-16 basamak).
  assert.equal(formatResult(session.evaluate("x * 2")), "6.2137119223733395");
  // Ondalık kipte tam basamaklar korunur.
  const decimal = new Session({ precision: 20 });
  decimal.evaluate("x = 5 km to mi");
  assert.equal(formatResult(decimal.evaluate("x * 2")), "6.2137119223733396962");
  // Birim soneki olan değişken adı da çalışır.
  const other = new Session();
  other.evaluate("r = 2");
  assert.equal(
    formatResult(other.evaluate("r km to mi")),
    "1.2427423844746679392348683687266364431718762427424",
  );
});

test("birim dönüşümü: hatalar ve normal kipten ayrım", () => {
  assert.equal(error({}, "1 km to kg").code, "incompatible_units");
  // Birim olmayan sağ taraf dönüşüm sayılmaz; ifade normal yoldan ayrıştırılır.
  assert.equal(error({}, "1 km to banana").code, "unknown_name");
  // Fonksiyon adları "to" içeriyorsa dönüşüm tetiklenmez.
  assert.equal(value({}, "to_binary(5)"), "0b101");
});

// ---------------------------------------------------------------------------
// Sembolik CAS
// ---------------------------------------------------------------------------

test("CAS: cebir, çarpanlara ayırma, sadeleştirme", () => {
  assert.equal(value({ cas: true }, "2*x + 3*x"), "5*x");
  assert.equal(value({ cas: true }, "expand((x + 1)^3)"), "x^3 + 3*x^2 + 3*x + 1");
  assert.equal(value({ cas: true }, "factor(x^4 - 1)"), "(x + 1)*(x - 1)*(x^2 + 1)");
  assert.equal(value({ cas: true }, "simplify((x^2 - 1)/(x - 1))"), "x + 1");
  assert.equal(value({ cas: true }, "trigsimp(sin(x)^2 + cos(x)^2)"), "1");
});

test("CAS: türev, integral, limit, seri", () => {
  assert.equal(value({ cas: true }, "diff(x^3 + 2*x, x)"), "3*x^2 + 2");
  assert.equal(value({ cas: true }, "diff(sin(x)*x, x)"), "x*cos(x) + sin(x)");
  assert.equal(value({ cas: true }, "integrate(x^2, x)"), "x^3/3");
  assert.equal(value({ cas: true }, "integrate(1/x, x)"), "log(x)");
  assert.equal(value({ cas: true }, "integrate(1/(x^2 + 1), x)"), "atan(x)");
  assert.equal(value({ cas: true }, "limit(sin(x)/x, x, 0)"), "1");
  assert.equal(value({ cas: true }, "limit((x^2 - 1)/(x - 1), x, 1)"), "2");
  assert.equal(value({ cas: true }, "limit(1/x, x, 0)"), "oo");
  assert.equal(value({ cas: true }, "series(exp(x), x, 0, 4)"), "1 + x + x^2/2 + x^3/6 + O(x^4)");
});

test("CAS: denklem çözme ve üstel denklemler", () => {
  assert.equal(value({ cas: true }, "x^2 - 5*x + 6 = 0"), "[2, 3]");
  assert.equal(value({ cas: true }, "solve(x^2 - 2 = 0, x)"), "[-sqrt(2), sqrt(2)]");
  assert.equal(value({ cas: true }, "solve(x^3 - 6*x^2 + 11*x - 6, x)"), "[1, 2, 3]");
  assert.equal(value({ cas: true }, "solve(x^2 + 1, x)"), "[I, -I]");
  assert.equal(value({ cas: true }, "solve(2^x = 8, x)"), "[3]");
  assert.equal(value({ cas: true }, "nsolve(x^2 - 2, x, 1)"), "1.41421356237310");
});

test("CAS: fonksiyon tanımı, atama, analiz raporu ve geçmiş", () => {
  const session = new Session({ cas: true });
  assert.equal(formatResult(session.evaluate("f(a, b) := a^2 + b")), "f(a, b) := a^2 + b");
  assert.equal(session.lastAssignment, "f");
  assert.equal(formatResult(session.evaluate("f(2, 3)")), "7");
  assert.equal(formatResult(session.evaluate("n = 5")), "5");
  assert.equal(formatResult(session.evaluate("n*2")), "10");
  const report = session.evaluate("x^2 - 4?");
  assert.equal(session.lastInfo, true);
  assert.match(report, /expression: x\^2 - 4/);
  assert.match(report, /factored: \(x \+ 2\)\*\(x - 2\)/);
  assert.match(report, /solutions: \[-2, 2\]/);
  // Soru raporu oturum değerini değiştirmez: ans hâlâ son hesaplanan değerdir.
  assert.equal(session.ans, "x^2 - 4");
});

test("CAS: hata kodları", () => {
  assert.equal(error({ cas: true }, "solve(x^2 + 1 = 0, y)").code, "cas_operation_error");
  assert.equal(error({ cas: true }, "limit(x, x, 0, \"?\")").code, "cas_invalid_direction");
  assert.equal(error({ cas: true }, "f(x) := ").code, "cas_invalid_function_definition");
  assert.equal(error({ cas: true }, "sin(x) := 1").code, "cas_reserved_name");
});

// ---------------------------------------------------------------------------
// Çevrimdışı araçlar
// ---------------------------------------------------------------------------

test("araçlar: kredi, faiz, vergi, indirim, bahşiş Python ile aynı sayılar", () => {
  const loan = runTool("loan", { principal: "100000", annual_rate_percent: "12", term_months: "24", schedule: true });
  const loanRows = Object.fromEntries(loan.rows);
  assert.equal(loanRows["Aylık taksit"], "4707.35");
  assert.equal(loanRows["Toplam ödeme"], "112976.34");
  assert.equal(loanRows["Toplam faiz"], "12976.34");
  assert.equal(loanRows["Yapılan ödeme sayısı"], "24");
  assert.equal(loan.table.rows.length, 24);
  assert.deepEqual(loan.table.rows[0], ["1", "4707.35", "3707.35", "1000.00", "96292.65"]);
  assert.deepEqual(loan.table.rows.at(-1), ["24", "4707.29", "4660.68", "46.61", "0.00"]);

  const compound = Object.fromEntries(runTool("compound", {
    principal: "10000", annual_rate_percent: "5", years: "10",
  }).rows);
  assert.equal(compound["Gelecek değer"], "16470.09");
  assert.equal(compound["Kazanılan faiz"], "6470.09");

  const simple = Object.fromEntries(runTool("simple-interest", {
    principal: "1000", annual_rate_percent: "5", years: "3",
  }).rows);
  assert.equal(simple["Gelecek değer"], "1150.00");
  assert.equal(simple["Kazanılan faiz"], "150.00");

  const tax = Object.fromEntries(runTool("sales-tax", { subtotal: "100", tax_rate_percent: "20" }).rows);
  assert.equal(tax["Toplam"], "120.00");

  const discount = Object.fromEntries(runTool("discount", { price: "100", discount_percent: "15" }).rows);
  assert.equal(discount["Ödenecek"], "85.00");

  const tip = Object.fromEntries(runTool("tip", { bill: "50", tip_percent: "15", people: "3" }).rows);
  assert.equal(tip["Kişi başı"], "19.17");
});

test("araçlar: sağlık, geometri, yakıt", () => {
  const bmi = Object.fromEntries(runTool("bmi", { weight_kg: "70", height_m: "1.75" }).rows);
  assert.equal(bmi["VKİ"], "22.86");
  assert.equal(bmi["Kategori"], "normal");
  assert.equal(bmi["Sağlıklı alt sınır (kg)"], "56.7");

  const calories = Object.fromEntries(runTool("calories", {
    weight_kg: "70", height_cm: "175", age_years: "30", sex: "female", activity_level: "moderate",
  }).rows);
  assert.equal(calories["Bazal metabolizma (kcal/gün)"], "1483");
  assert.equal(calories["Günlük ihtiyaç (kcal/gün)"], "2299");

  const circle = Object.fromEntries(runTool("circle", { radius: "5" }).rows);
  assert.equal(circle["Çevre"], "31.415926535897932384626433832795028841971693993751");

  const triangle = Object.fromEntries(runTool("triangle", { side_a: "3", side_b: "4", side_c: "5" }).rows);
  assert.equal(triangle["Alan"], "6");
  assert.equal(triangle["Tür"], "çeşitkenar");

  const fuel = Object.fromEntries(runTool("fuel", {
    distance_km: "300", consumption_l_per_100km: "7.5", price_per_liter: "1.5",
  }).rows);
  assert.equal(fuel["Yakıt (L)"], "22.500");
  assert.equal(fuel["Toplam maliyet"], "33.75");
  assert.equal(fuel["Km başına maliyet"], "0.1125");
});

test("araçlar: tarih ve saat", () => {
  const days = Object.fromEntries(runTool("days-between", { start: "2024-01-01", end: "2024-12-31" }).rows);
  assert.equal(days["Gün"], "365");

  const added = Object.fromEntries(runTool("date-add", {
    value: "2024-01-31", years: "0", months: "1", weeks: "0", days: "0",
  }).rows);
  assert.equal(added["Sonuç"], "2024-02-29");

  const duration = Object.fromEntries(runTool("time-duration", {
    start: "22:30", end: "06:15", overnight: true,
  }).rows);
  assert.equal(duration["Toplam saat"], "7.7500");
  assert.equal(duration["Gece yarısını aşıyor mu"], "evet");

  const age = Object.fromEntries(runTool("age", { birth_date: "1990-05-17", as_of: "2024-03-01" }).rows);
  assert.equal(age["Yaş"], "33 yıl 9 ay 13 gün");
  assert.equal(age["Toplam gün"], "12342");
  // 29 Şubat doğumlular: Python'un _add_months sıkıştırmasıyla aynı sonuç
  // (2024 artık yıl olduğu için 24. yıl dönümü 29 Şubat'a denk gelir).
  const leap = Object.fromEntries(runTool("age", { birth_date: "2000-02-29", as_of: "2024-02-28" }).rows);
  assert.equal(leap["Yaş"], "23 yıl 12 ay 0 gün");
  assert.equal(leap["Toplam gün"], "8765");
});

test("araçlar: alt ağ, parola, rastgele sayı", () => {
  const ipv4 = Object.fromEntries(runTool("subnet", { address: "192.168.1.10/24", strict: false }).rows);
  assert.equal(ipv4["Ağ"], "192.168.1.0/24");
  assert.equal(ipv4["Kullanılabilir adres"], "254");
  assert.equal(ipv4["Yayın adresi"], "192.168.1.255");

  const ipv6 = Object.fromEntries(runTool("subnet", { address: "2001:db8::/32", strict: false }).rows);
  assert.equal(ipv6["Ağ maskesi"], "ffff:ffff::");
  assert.equal(ipv6["İlk adres"], "2001:db8::1");

  const password = Object.fromEntries(runTool("password", {
    length: "24", lowercase: true, uppercase: true, digits: true, symbols: true,
  }).rows);
  assert.equal(password["Parola"].length, 24);
  assert.match(password["Parola"], /[a-z]/);
  assert.match(password["Parola"], /[A-Z]/);
  assert.match(password["Parola"], /[0-9]/);
  assert.match(password["Parola"], /[!@#$%^&*()\-_=+\[\]{};:,.?]/);

  const random = Object.fromEntries(runTool("random", { minimum: "1", maximum: "6", count: "20" }).rows);
  const drawn = random["Değerler"].split(", ").map(Number);
  assert.equal(drawn.length, 20);
  assert.ok(drawn.every((value) => value >= 1 && value <= 6));
});

test("araçlar: doğrulama hataları calculator_input döndürür", () => {
  assert.throws(
    () => runTool("triangle", { side_a: "1", side_b: "1", side_c: "3" }),
    (err) => err.code === "calculator_input" && err.details.parameter === "sides",
  );
  assert.throws(
    () => runTool("loan", { principal: "0", annual_rate_percent: "5", term_months: "12" }),
    (err) => err.code === "calculator_input" && err.details.parameter === "principal",
  );
  assert.throws(
    () => runTool("password", { length: "4", lowercase: true }),
    (err) => err.code === "calculator_input" && err.details.parameter === "length",
  );
  assert.throws(
    () => runTool("random", { minimum: "5", maximum: "1" }),
    (err) => err.code === "calculator_input" && err.details.parameter === "minimum",
  );
  assert.throws(() => runTool("yok", {}), (err) => err.code === "calculator_input");
});

test("araç şeması: her araç benzersiz kimlik ve alan anahtarına sahip", () => {
  const ids = new Set();
  for (const spec of TOOL_SPECS) {
    assert.ok(!ids.has(spec.id), `yinelenen araç: ${spec.id}`);
    ids.add(spec.id);
    assert.equal(findTool(spec.id), spec);
    assert.ok(spec.fields.length > 0, `${spec.id} alanları boş`);
    const keys = new Set(spec.fields.map((field) => field.key));
    assert.equal(keys.size, spec.fields.length, `${spec.id} yinelenen alan`);
    for (const field of spec.fields) {
      assert.ok(["number", "int", "text", "date", "time", "select", "checkbox"].includes(field.type));
      if (field.type === "select") assert.ok(field.options.length > 0);
    }
  }
  assert.ok(ids.size >= 15, "beklenen araç sayısı");
});
// ---------------------------------------------------------------------------
// CAS: yeni işlemler ve toplamlar (Python SymbolicSession paritesi)
// ---------------------------------------------------------------------------

test("CAS: together/powsimp/powdenest/radsimp/sqrtdenest/logcombine/expand_trig/collect", () => {
  assert.equal(value({ cas: true }, "together(1/x + 1/y)"), "(x + y)/(x*y)");
  assert.equal(value({ cas: true }, "together(sin(x)/x + 1/x)"), "(sin(x) + 1)/x");
  assert.equal(value({ cas: true }, "powsimp((x^2)^3)"), "x^6");
  assert.equal(value({ cas: true }, "powsimp(x^x * x)"), "x^(x + 1)");
  assert.equal(value({ cas: true }, "powsimp(exp(x)*exp(2*x))"), "exp(3*x)");
  assert.equal(value({ cas: true }, "powdenest((x^2)^(1/2))"), "sqrt(x^2)");
  assert.equal(value({ cas: true }, "powdenest((exp(x))^2)"), "exp(2*x)");
  assert.equal(value({ cas: true }, "radsimp(1/(1 + sqrt(2)))"), "-1 + sqrt(2)");
  assert.equal(value({ cas: true }, "radsimp(2/(3 + sqrt(5)))"), "(3 - sqrt(5))/2");
  assert.equal(value({ cas: true }, "sqrtdenest(sqrt(5 + 2*sqrt(6)))"), "sqrt(2) + sqrt(3)");
  assert.equal(value({ cas: true }, "logcombine(2*log(x))"), "2*log(x)");
  assert.equal(value({ cas: true }, "expand_trig(sin(x)*cos(x))"), "sin(2*x)/2");
  assert.match(value({ cas: true }, "collect(x*y + x^2*y, y)"), /^y\*/);
});

test("CAS: summation geometrik, harmonik ve polinom toplamları", () => {
  assert.equal(value({ cas: true }, "summation(1/2^k, (k, 1, oo))"), "1");
  assert.equal(value({ cas: true }, "summation(1/2^k, (k, 0, oo))"), "2");
  assert.equal(value({ cas: true }, "summation(k/2^k, (k, 1, oo))"), "2");
  assert.equal(value({ cas: true }, "summation(1/k, (k, 1, oo))"), "oo");
  assert.equal(value({ cas: true }, "summation(1/k^2, (k, 1, oo))"), "pi^2/6");
  assert.equal(value({ cas: true }, "summation(k, (k, 1, 5))"), "15");
  assert.equal(value({ cas: true }, "summation(k, (k, 1, n))"), "n^2/2 + n/2");
  assert.equal(value({ cas: true }, "summation(k^2, (k, 1, n))"), "n^3/3 + n^2/2 + n/6");
});

test("CAS: genişletilmiş türevler ve özel fonksiyonlar", () => {
  assert.equal(value({ cas: true }, "diff(sec(x), x)"), "tan(x)*sec(x)");
  assert.equal(value({ cas: true }, "diff(csc(x), x)"), "-cot(x)*csc(x)");
  assert.equal(value({ cas: true }, "diff(coth(x), x)"), "-1/sinh(x)^2");
  assert.equal(value({ cas: true }, "diff(asinh(x), x)"), "1/sqrt(x^2 + 1)");
  assert.equal(value({ cas: true }, "diff(acosh(x), x)"), "1/(sqrt(x + 1)*sqrt(x - 1))");
  assert.equal(value({ cas: true }, "diff(erfc(x), x)"), "-2*exp(-x^2)/sqrt(pi)");
  assert.equal(value({ cas: true }, "sinc(0)"), "1");
  assert.equal(value({ cas: true }, "sinc(pi)"), "0");
  assert.equal(value({ cas: true }, "gamma(5)"), "24");
  assert.equal(value({ cas: true }, "fibonacci(10)"), "55");
  assert.equal(value({ cas: true }, "catalan()"), "Catalan"); // Python çıplak catalan'da function_parenthesis verir
  assert.equal(value({ cas: true }, "root(27, 3)"), "3");
  assert.equal(value({ cas: true }, "rf(5, 3)"), "210");
  assert.equal(value({ cas: true }, "conjugate(1 + 2*i)"), "1 - 2*I");
  assert.equal(value({ cas: true }, "arg(1 + 2*i)"), "atan(2)");
  assert.equal(value({ cas: true }, "re(3 + 4*i)"), "3");
  assert.equal(value({ cas: true }, "im(3 + 4*i)"), "4");
});

test("CAS: hipergeometrik argüman hataları Python kodlarıyla aynı", () => {
  assert.equal(error({ cas: true }, "hyper((1, 1), (2,), x)").code, "cas_invalid_matrix");
  assert.equal(error({ cas: true }, "hyper(1, 2, x)").code, "invalid_number");
});
