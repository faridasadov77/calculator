// Çevrimdışı araçlar: Python tarafındaki `calculator-tools` alt komutlarının
// tarayıcıda, ağ olmadan çalışan karşılıkları. Her araç `TOOL_SPECS` içinde
// alan şemasıyla tanımlanır; arayüz bu şemadan formu üretir, `runTool` sonucu
// satırlar ve isteğe bağlı bir tablo olarak döndürür.
//
// Sayısal hesaplar `decimal.js` üzerinden yapılır (Python'daki DECIMAL_CONTEXT:
// 50 basamak, yuvarlama half-even; para birimi girdileri/çıktıları kuruşa
// half-up yuvarlanır). Çıktılar metin olarak üretilir; Python'un
// `str(Decimal)` biçiminden farklı olarak sonda sıfırlar sadeleştirilir.

import { CalcError } from "./engine.js";
import {
  Decimal,
  decAdd,
  decDiv,
  decMul,
  decSqrt,
  decSub,
  quantizeDecimal,
} from "./decimal.js";

const TOOL_PRECISION = 50;
const PI = Decimal.fromString("3.1415926535897932384626433832795028841971693993751");
const CENT = new Decimal(1n, -2);

const MAX_LOAN_TERM_MONTHS = 1200;
const MAX_COMPOUNDING_PERIODS = 100000;
const MAX_PASSWORD_LENGTH = 1024;
const MAX_RANDOM_COUNT = 10000;
const MAX_RANDOM_BITS = 4096;

// ---------------------------------------------------------------------------
// Sayı yardımcıları
// ---------------------------------------------------------------------------

function ctx(prec = TOOL_PRECISION) {
  return { prec, rounding: "half-even" };
}

function D(value) {
  return value instanceof Decimal ? value : Decimal.fromString(String(value));
}

function fromInt(value) {
  return new Decimal(BigInt(value), 0);
}

/** Python `str(Decimal)` benzeri düz gösterim; `fracDigits` taban basamak sayısı. */
function plainText(dec, fracDigits = null) {
  const negative = dec.coeff < 0n;
  let digits = (negative ? -dec.coeff : dec.coeff).toString();
  let exp = dec.exp;
  if (fracDigits !== null && exp > -fracDigits) {
    // Değeri koruyarak `fracDigits` basamaklı gösterime geç.
    digits += "0".repeat(exp + fracDigits);
    exp = -fracDigits;
  }
  if (exp >= 0) return `${negative ? "-" : ""}${digits}${"0".repeat(exp)}`;
  const point = digits.length + exp;
  const text = point > 0
    ? `${digits.slice(0, point)}.${digits.slice(point)}`
    : `0.${"0".repeat(-point)}${digits}`;
  return `${negative ? "-" : ""}${text}`;
}

function money(dec) {
  const rounded = quantizeDecimal(dec, -2, "half-up");
  return rounded.coeff === 0n ? new Decimal(0n, -2) : rounded;
}

function moneyText(dec) {
  return plainText(money(dec), 2);
}

function quantize(dec, exp) {
  return quantizeDecimal(dec, exp, "half-up");
}

function decimalInput(value, parameter, options = {}) {
  if (typeof value === "boolean" || value === null || value === undefined || value === "") {
    throw new CalcError("calculator_input", { parameter, expected: "a finite real number" });
  }
  let dec;
  try {
    dec = value instanceof Decimal ? value : Decimal.fromString(String(value).trim());
  } catch {
    throw new CalcError("calculator_input", { parameter, expected: "a finite real number" });
  }
  if (options.minimum !== undefined) {
    const lower = D(options.minimum);
    const cmp = dec.compare(lower);
    if (options.minimumExclusive ? cmp <= 0 : cmp < 0) {
      const relation = options.minimumExclusive ? "greater than" : "at least";
      throw new CalcError("calculator_input", { parameter, expected: `${relation} ${plainText(lower)}` });
    }
  }
  if (options.maximum !== undefined) {
    const upper = D(options.maximum);
    if (dec.compare(upper) > 0) {
      throw new CalcError("calculator_input", { parameter, expected: `at most ${plainText(upper)}` });
    }
  }
  return dec;
}

function integerInput(value, parameter, options = {}) {
  if (typeof value === "boolean" || value === null || value === undefined || value === "") {
    throw new CalcError("calculator_input", { parameter, expected: "an integer" });
  }
  const text = String(value).trim();
  if (!/^[+-]?\d+$/.test(text)) {
    throw new CalcError("calculator_input", { parameter, expected: "an integer" });
  }
  const number = Number(text);
  if (!Number.isSafeInteger(number)) {
    throw new CalcError("calculator_input", { parameter, expected: "an integer" });
  }
  if (options.minimum !== undefined && number < options.minimum) {
    throw new CalcError("calculator_input", { parameter, expected: `at least ${options.minimum}` });
  }
  if (options.maximum !== undefined && number > options.maximum) {
    throw new CalcError("calculator_input", { parameter, expected: `at most ${options.maximum}` });
  }
  return number;
}

function booleanInput(value, parameter) {
  if (typeof value !== "boolean") {
    throw new CalcError("calculator_input", { parameter, expected: "a boolean" });
  }
  return value;
}

function maxDecimal(...values) {
  let best = values[0];
  for (const value of values.slice(1)) if (value.compare(best) > 0) best = value;
  return best;
}

function row(label, value) {
  return [label, value];
}

// ---------------------------------------------------------------------------
// Finans
// ---------------------------------------------------------------------------

function loanPaymentAmount(principal, rate, months) {
  const work = ctx(TOOL_PRECISION + 15);
  const monthlyRate = decDiv(rate, fromInt(1200), work);
  const discount = decDiv(fromInt(1), decAdd(fromInt(1), monthlyRate, work), work);
  let annuity = fromInt(0);
  for (let index = 0; index < months; index += 1) {
    annuity = decMul(decAdd(annuity, fromInt(1), work), discount, work);
  }
  const unrounded = decDiv(principal, annuity, work);
  const zeroRatePayment = decDiv(principal, fromInt(months), work);
  return maxDecimal(money(unrounded), money(zeroRatePayment), money(CENT));
}

function loanTool(values) {
  const principal = money(decimalInput(values.principal, "principal", { minimum: 0, minimumExclusive: true }));
  if (principal.coeff === 0n) {
    throw new CalcError("calculator_input", { parameter: "principal", expected: "at least one cent" });
  }
  const rate = decimalInput(values.annual_rate_percent, "annual_rate_percent", { minimum: 0 });
  const months = integerInput(values.term_months, "term_months", { minimum: 1, maximum: MAX_LOAN_TERM_MONTHS });
  const extra = money(decimalInput(values.extra_monthly_payment ?? "0", "extra_monthly_payment", { minimum: 0 }));
  const monthlyPayment = loanPaymentAmount(principal, rate, months);
  const work = ctx();
  const monthlyRate = decDiv(rate, fromInt(1200), work);
  let balance = principal;
  const schedule = [];
  for (let period = 1; period <= months; period += 1) {
    const interest = money(decMul(balance, monthlyRate, work));
    const amountDue = money(decAdd(balance, interest, work));
    const scheduled = decAdd(monthlyPayment, extra, work);
    const payment = period === months || scheduled.compare(amountDue) >= 0 ? amountDue : scheduled;
    if (payment.compare(interest) <= 0) {
      throw new CalcError("calculator_input", {
        parameter: "annual_rate_percent",
        expected: "a payment greater than the accrued interest",
      });
    }
    let principalPaid = money(decSub(payment, interest, work));
    balance = money(decSub(balance, principalPaid, work));
    if (balance.coeff < 0n) balance = new Decimal(0n, -2);
    if (balance.coeff === 0n) {
      let paid = fromInt(0);
      for (const entry of schedule) paid = decAdd(paid, entry.principal, work);
      principalPaid = money(decSub(principal, paid, work));
      balance = new Decimal(0n, -2);
      schedule.push({
        period,
        payment: money(decAdd(principalPaid, interest, work)),
        principal: principalPaid,
        interest,
        balance,
      });
      break;
    }
    schedule.push({ period, payment, principal: principalPaid, interest, balance });
  }
  let totalPaid = fromInt(0);
  let totalInterest = fromInt(0);
  for (const entry of schedule) {
    totalPaid = decAdd(totalPaid, entry.payment, work);
    totalInterest = decAdd(totalInterest, entry.interest, work);
  }
  const rows = [
    row("Kredi tutarı", moneyText(principal)),
    row("Yıllık faiz (%)", plainText(rate)),
    row("Vade (ay)", String(months)),
    row("Aylık taksit", moneyText(monthlyPayment)),
    row("Ek aylık ödeme", moneyText(extra)),
    row("Toplam ödeme", moneyText(totalPaid)),
    row("Toplam faiz", moneyText(totalInterest)),
    row("Yapılan ödeme sayısı", String(schedule.length)),
  ];
  const table = values.schedule
    ? {
        columns: ["Ay", "Taksit", "Ana para", "Faiz", "Bakiye"],
        rows: schedule.map((entry) => [
          String(entry.period),
          moneyText(entry.payment),
          moneyText(entry.principal),
          moneyText(entry.interest),
          moneyText(entry.balance),
        ]),
      }
    : null;
  return { rows, table };
}

function compoundTool(values) {
  const initial = money(decimalInput(values.principal, "principal", { minimum: 0 }));
  const rate = decimalInput(values.annual_rate_percent, "annual_rate_percent", { minimum: 0 });
  const years = integerInput(values.years, "years", { minimum: 0, maximum: 10000 });
  const frequency = integerInput(values.compounds_per_year ?? 12, "compounds_per_year", { minimum: 1, maximum: 365 });
  const contribution = money(decimalInput(values.contribution_per_period ?? "0", "contribution_per_period", { minimum: 0 }));
  const timing = String(values.contribution_timing ?? "end").toLowerCase();
  if (timing !== "beginning" && timing !== "end") {
    throw new CalcError("calculator_input", { parameter: "contribution_timing", expected: "'beginning' or 'end'" });
  }
  const periods = years * frequency;
  if (periods > MAX_COMPOUNDING_PERIODS) {
    throw new CalcError("calculator_input", { parameter: "years", expected: `at most ${MAX_COMPOUNDING_PERIODS} total periods` });
  }
  const work = ctx();
  const periodicRate = decDiv(rate, fromInt(100 * frequency), work);
  const growth = decAdd(fromInt(1), periodicRate, work);
  let balance = initial;
  for (let index = 0; index < periods; index += 1) {
    if (timing === "beginning") balance = decAdd(balance, contribution, work);
    balance = decMul(balance, growth, work);
    if (timing === "end") balance = decAdd(balance, contribution, work);
  }
  const futureValue = money(balance);
  const totalContributions = money(decMul(contribution, fromInt(periods), work));
  const interestEarned = money(decSub(decSub(futureValue, initial, work), totalContributions, work));
  return {
    rows: [
      row("Ana para", moneyText(initial)),
      row("Yıllık faiz (%)", plainText(rate)),
      row("Yıl", String(years)),
      row("Bileşikleme / yıl", String(frequency)),
      row("Dönem başına katkı", moneyText(contribution)),
      row("Katkı zamanı", timing === "beginning" ? "dönem başı" : "dönem sonu"),
      row("Toplam katkı", moneyText(totalContributions)),
      row("Gelecek değer", moneyText(futureValue)),
      row("Kazanılan faiz", moneyText(interestEarned)),
      row("Dönem sayısı", String(periods)),
    ],
    table: null,
  };
}

function simpleInterestTool(values) {
  const initial = money(decimalInput(values.principal, "principal", { minimum: 0 }));
  const rate = decimalInput(values.annual_rate_percent, "annual_rate_percent", { minimum: 0 });
  const years = decimalInput(values.years, "years", { minimum: 0 });
  const work = ctx();
  const factor = decAdd(fromInt(1), decDiv(decMul(rate, years, work), fromInt(100), work), work);
  const futureValue = money(decMul(initial, factor, work));
  const interestEarned = money(decSub(futureValue, initial, work));
  return {
    rows: [
      row("Ana para", moneyText(initial)),
      row("Yıllık faiz (%)", plainText(rate)),
      row("Süre (yıl)", plainText(years)),
      row("Kazanılan faiz", moneyText(interestEarned)),
      row("Gelecek değer", moneyText(futureValue)),
    ],
    table: null,
  };
}

function salesTaxTool(values) {
  const amount = money(decimalInput(values.subtotal, "subtotal", { minimum: 0 }));
  const rate = decimalInput(values.tax_rate_percent, "tax_rate_percent", { minimum: 0 });
  const work = ctx();
  const tax = money(decDiv(decMul(amount, rate, work), fromInt(100), work));
  const total = money(decAdd(amount, tax, work));
  return {
    rows: [
      row("Ara toplam", moneyText(amount)),
      row("Vergi oranı (%)", plainText(rate)),
      row("Vergi tutarı", moneyText(tax)),
      row("Toplam", moneyText(total)),
    ],
    table: null,
  };
}

function discountTool(values) {
  const amount = money(decimalInput(values.price, "price", { minimum: 0 }));
  const rate = decimalInput(values.discount_percent, "discount_percent", { minimum: 0, maximum: 100 });
  const work = ctx();
  const discount = money(decDiv(decMul(amount, rate, work), fromInt(100), work));
  const finalPrice = money(decSub(amount, discount, work));
  return {
    rows: [
      row("Orijinal fiyat", moneyText(amount)),
      row("İndirim (%)", plainText(rate)),
      row("İndirim tutarı", moneyText(discount)),
      row("Ödenecek", moneyText(finalPrice)),
    ],
    table: null,
  };
}

function tipTool(values) {
  const amount = money(decimalInput(values.bill, "bill", { minimum: 0 }));
  const rate = decimalInput(values.tip_percent, "tip_percent", { minimum: 0 });
  const people = integerInput(values.people ?? 1, "people", { minimum: 1, maximum: 100000 });
  const work = ctx();
  const tip = money(decDiv(decMul(amount, rate, work), fromInt(100), work));
  const total = money(decAdd(amount, tip, work));
  const perPerson = money(decDiv(total, fromInt(people), work));
  return {
    rows: [
      row("Hesap", moneyText(amount)),
      row("Bahşiş (%)", plainText(rate)),
      row("Bahşiş tutarı", moneyText(tip)),
      row("Toplam", moneyText(total)),
      row("Kişi sayısı", String(people)),
      row("Kişi başı", moneyText(perPerson)),
    ],
    table: null,
  };
}

// ---------------------------------------------------------------------------
// Sağlık
// ---------------------------------------------------------------------------

const ACTIVITY_FACTORS = {
  sedentary: "1.2",
  light: "1.375",
  moderate: "1.55",
  active: "1.725",
  very_active: "1.9",
};

function bmiTool(values) {
  const weight = decimalInput(values.weight_kg, "weight_kg", { minimum: 0, minimumExclusive: true });
  const height = decimalInput(values.height_m, "height_m", { minimum: 0, minimumExclusive: true });
  const work = ctx();
  const heightSquared = decMul(height, height, work);
  const rawBmi = decDiv(weight, heightSquared, work);
  const value = quantize(rawBmi, -2);
  const minimumWeight = quantize(decMul(D("18.5"), heightSquared, work), -1);
  const maximumWeight = quantize(decMul(D("24.9"), heightSquared, work), -1);
  let category;
  if (rawBmi.compare(D("18.5")) < 0) category = "underweight";
  else if (rawBmi.compare(D("25")) < 0) category = "normal";
  else if (rawBmi.compare(D("30")) < 0) category = "overweight";
  else category = "obesity";
  const labels = {
    underweight: "zayıf",
    normal: "normal",
    overweight: "fazla kilolu",
    obesity: "obez",
  };
  return {
    rows: [
      row("VKİ", plainText(value, 2)),
      row("Kategori", labels[category]),
      row("Sağlıklı alt sınır (kg)", plainText(minimumWeight, 1)),
      row("Sağlıklı üst sınır (kg)", plainText(maximumWeight, 1)),
    ],
    table: null,
  };
}

function caloriesTool(values) {
  const weight = decimalInput(values.weight_kg, "weight_kg", { minimum: 0, minimumExclusive: true });
  const height = decimalInput(values.height_cm, "height_cm", { minimum: 0, minimumExclusive: true });
  const age = integerInput(values.age_years, "age_years", { minimum: 0, maximum: 130 });
  const sex = String(values.sex ?? "").toLowerCase();
  if (sex !== "female" && sex !== "male") {
    throw new CalcError("calculator_input", { parameter: "sex", expected: "'female' or 'male'" });
  }
  const level = String(values.activity_level ?? "sedentary").toLowerCase();
  if (!Object.hasOwn(ACTIVITY_FACTORS, level)) {
    throw new CalcError("calculator_input", { parameter: "activity_level", expected: "a known activity level" });
  }
  const adjustment = sex === "male" ? fromInt(5) : fromInt(-161);
  const work = ctx();
  let bmr = decAdd(
    decAdd(decMul(fromInt(10), weight, work), decMul(D("6.25"), height, work), work),
    decAdd(decMul(fromInt(-5), fromInt(age), work), adjustment, work),
    work,
  );
  bmr = quantize(bmr, 0);
  if (bmr.compare(fromInt(0)) <= 0) {
    throw new CalcError("calculator_input", {
      parameter: "weight_kg, height_cm, age_years",
      expected: "a positive BMR estimate for these inputs",
    });
  }
  const factor = D(ACTIVITY_FACTORS[level]);
  const tdee = quantize(decMul(bmr, factor, work), 0);
  return {
    rows: [
      row("Bazal metabolizma (kcal/gün)", plainText(bmr, 0)),
      row("Günlük ihtiyaç (kcal/gün)", plainText(tdee, 0)),
      row("Aktivite düzeyi", level),
      row("Aktivite katsayısı", plainText(factor)),
    ],
    table: null,
  };
}

// ---------------------------------------------------------------------------
// Geometri
// ---------------------------------------------------------------------------

function circleTool(values) {
  const radius = decimalInput(values.radius, "radius", { minimum: 0 });
  const work = ctx();
  const diameter = decMul(fromInt(2), radius, work);
  const circumference = decMul(decMul(fromInt(2), PI, work), radius, work);
  const area = decMul(decMul(PI, radius, work), radius, work);
  return {
    rows: [
      row("Yarıçap", plainText(radius)),
      row("Çap", plainText(diameter)),
      row("Çevre", plainText(circumference)),
      row("Alan", plainText(area)),
    ],
    table: null,
  };
}

function triangleTool(values) {
  const a = decimalInput(values.side_a, "side_a", { minimum: 0, minimumExclusive: true });
  const b = decimalInput(values.side_b, "side_b", { minimum: 0, minimumExclusive: true });
  const c = decimalInput(values.side_c, "side_c", { minimum: 0, minimumExclusive: true });
  const work = ctx();
  if (
    decAdd(a, b, work).compare(c) <= 0 ||
    decAdd(a, c, work).compare(b) <= 0 ||
    decAdd(b, c, work).compare(a) <= 0
  ) {
    throw new CalcError("calculator_input", { parameter: "sides", expected: "the strict triangle inequality" });
  }
  const perimeter = decAdd(decAdd(a, b, work), c, work);
  const semiperimeter = decDiv(perimeter, fromInt(2), work);
  const digits = Math.max(...[a, b, c].map((part) => part.coeff.toString().replace("-", "").length));
  const areaWork = ctx(Math.max(TOOL_PRECISION, digits) + 8);
  const sorted = [a, b, c].sort((left, right) => right.compare(left));
  const [longest, middle, shortest] = sorted;
  const product = decMul(
    decMul(
      decAdd(longest, decAdd(middle, shortest, areaWork), areaWork),
      decSub(shortest, decSub(longest, middle, areaWork), areaWork),
      areaWork,
    ),
    decMul(
      decAdd(shortest, decSub(longest, middle, areaWork), areaWork),
      decAdd(longest, decSub(middle, shortest, areaWork), areaWork),
      areaWork,
    ),
    areaWork,
  );
  const area = decDiv(decSqrt(product, areaWork), fromInt(4), areaWork);
  let kind;
  if (a.equals(b) && b.equals(c)) kind = "equilateral";
  else if (a.equals(b) || a.equals(c) || b.equals(c)) kind = "isosceles";
  else kind = "scalene";
  const kinds = { equilateral: "eşkenar", isosceles: "ikizkenar", scalene: "çeşitkenar" };
  return {
    rows: [
      row("Kenarlar", `${plainText(a)}, ${plainText(b)}, ${plainText(c)}`),
      row("Çevre", plainText(perimeter)),
      row("Yarı çevre", plainText(semiperimeter)),
      row("Alan", plainText(area)),
      row("Tür", kinds[kind]),
    ],
    table: null,
  };
}

// ---------------------------------------------------------------------------
// Tarih ve saat
// ---------------------------------------------------------------------------

const MONTH_NAMES = {
  ocak: 1, subat: 2, şubat: 2, mart: 3, nisan: 4, mayis: 5, mayıs: 5, haziran: 6,
  temmuz: 7, agustos: 8, ağustos: 8, eylul: 9, eylül: 9, ekim: 10, kasim: 11, kasım: 11,
  aralik: 12, aralık: 12,
};

function daysInMonth(year, month) {
  return new Date(Date.UTC(year, month, 0)).getUTCDate();
}

function makeDate(year, month, day) {
  if (!Number.isInteger(year) || !Number.isInteger(month) || !Number.isInteger(day)) return null;
  if (year < 1 || year > 9999 || month < 1 || month > 12 || day < 1) return null;
  if (day > daysInMonth(year, month)) return null;
  return { y: year, m: month, d: day };
}

function parseDateText(text, parameter = "value") {
  const raw = String(text ?? "").trim();
  let parts = null;
  let match = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(raw);
  if (match) parts = [Number(match[1]), Number(match[2]), Number(match[3])];
  if (!parts) {
    match = /^(\d{1,2})[./](\d{1,2})[./](\d{4})$/.exec(raw);
    if (match) parts = [Number(match[3]), Number(match[2]), Number(match[1])];
  }
  if (!parts) {
    match = /^(\d{4})[./](\d{1,2})[./](\d{1,2})$/.exec(raw);
    if (match) parts = [Number(match[1]), Number(match[2]), Number(match[3])];
  }
  if (!parts) {
    match = /^(\d{1,2})\s+([^\s]+)\s+(\d{4})$/u.exec(raw);
    if (match) {
      const month = MONTH_NAMES[match[2].toLocaleLowerCase("tr")];
      if (month) parts = [Number(match[3]), month, Number(match[1])];
    }
  }
  const date = parts ? makeDate(parts[0], parts[1], parts[2]) : null;
  if (!date) {
    throw new CalcError("calculator_input", { parameter, expected: "a valid date (YYYY-MM-DD)" });
  }
  return date;
}

function dateToUtc(date) {
  return Date.UTC(date.y, date.m - 1, date.d);
}

function utcToDate(millis) {
  const value = new Date(millis);
  return { y: value.getUTCFullYear(), m: value.getUTCMonth() + 1, d: value.getUTCDate() };
}

function compareDates(left, right) {
  return dateToUtc(left) - dateToUtc(right);
}

function addMonths(date, months) {
  const monthIndex = date.y * 12 + date.m - 1 + months;
  const year = Math.floor(monthIndex / 12);
  const month = (monthIndex % 12) + 1;
  if (year < 1 || year > 9999) throw new CalcError("overflow");
  const day = Math.min(date.d, daysInMonth(year, month));
  return { y: year, m: month, d: day };
}

function formatDate(date) {
  const pad = (value) => String(value).padStart(2, "0");
  return `${String(date.y).padStart(4, "0")}-${pad(date.m)}-${pad(date.d)}`;
}

function ageTool(values) {
  const birth = parseDateText(values.birth_date, "birth_date");
  const now = new Date();
  const today = { y: now.getUTCFullYear(), m: now.getUTCMonth() + 1, d: now.getUTCDate() };
  const reference = values.as_of ? parseDateText(values.as_of, "as_of") : today;
  if (compareDates(reference, birth) < 0) {
    throw new CalcError("calculator_input", { parameter: "as_of", expected: "on or after birth_date" });
  }
  let years = reference.y - birth.y;
  let anniversary = addMonths(birth, years * 12);
  if (compareDates(anniversary, reference) > 0) {
    years -= 1;
    anniversary = addMonths(birth, years * 12);
  }
  let months = (reference.y - anniversary.y) * 12 + reference.m - anniversary.m;
  let monthMark = addMonths(anniversary, months);
  if (compareDates(monthMark, reference) > 0) {
    months -= 1;
    monthMark = addMonths(anniversary, months);
  }
  const days = Math.round((dateToUtc(reference) - dateToUtc(monthMark)) / 86400000);
  const totalDays = Math.round((dateToUtc(reference) - dateToUtc(birth)) / 86400000);
  return {
    rows: [
      row("Doğum tarihi", formatDate(birth)),
      row("Referans tarih", formatDate(reference)),
      row("Yaş", `${years} yıl ${months} ay ${days} gün`),
      row("Yıl", String(years)),
      row("Ay", String(months)),
      row("Gün", String(days)),
      row("Toplam gün", String(totalDays)),
    ],
    table: null,
  };
}

function daysBetweenTool(values) {
  const start = parseDateText(values.start, "start");
  const end = parseDateText(values.end, "end");
  const days = Math.round((dateToUtc(end) - dateToUtc(start)) / 86400000);
  return {
    rows: [
      row("Başlangıç", formatDate(start)),
      row("Bitiş", formatDate(end)),
      row("Gün", String(days)),
    ],
    table: null,
  };
}

function parseTimeText(text, parameter) {
  const raw = String(text ?? "").trim();
  const match = /^(\d{1,2}):(\d{2})(?::(\d{2}))?$/.exec(raw);
  if (!match) throw new CalcError("calculator_input", { parameter, expected: "a time (HH:MM)" });
  const hours = Number(match[1]);
  const minutes = Number(match[2]);
  const seconds = match[3] ? Number(match[3]) : 0;
  if (hours > 23 || minutes > 59 || seconds > 59) {
    throw new CalcError("calculator_input", { parameter, expected: "a time (HH:MM)" });
  }
  return ((hours * 60 + minutes) * 60 + seconds) * 1000000;
}

function timeDurationTool(values) {
  const startUs = parseTimeText(values.start, "start");
  let endUs = parseTimeText(values.end, "end");
  const overnight = booleanInput(values.overnight ?? false, "overnight");
  const crossesMidnight = endUs < startUs;
  if (crossesMidnight) {
    if (!overnight) {
      throw new CalcError("calculator_input", {
        parameter: "end",
        expected: "not earlier than start, or enable overnight",
      });
    }
    endUs += 86400 * 1000000;
  }
  const durationUs = endUs - startUs;
  const wholeSeconds = Math.floor(durationUs / 1000000);
  const microseconds = durationUs % 1000000;
  const hours = Math.floor(wholeSeconds / 3600);
  const minutes = Math.floor((wholeSeconds % 3600) / 60);
  const seconds = wholeSeconds % 60;
  const work = ctx();
  const totalSeconds = decDiv(fromInt(durationUs), fromInt(1000000), work);
  const totalHours = quantize(decDiv(totalSeconds, fromInt(3600), work), -4);
  return {
    rows: [
      row("Saat", String(hours)),
      row("Dakika", String(minutes)),
      row("Saniye", String(seconds)),
      row("Mikrosaniye", String(microseconds)),
      row("Toplam saniye", plainText(totalSeconds)),
      row("Toplam saat", plainText(totalHours, 4)),
      row("Gece yarısını aşıyor mu", crossesMidnight ? "evet" : "hayır"),
    ],
    table: null,
  };
}

function dateAddTool(values) {
  const start = parseDateText(values.value, "value");
  const yearDelta = integerInput(values.years ?? 0, "years", { minimum: -1000000, maximum: 1000000 });
  const monthDelta = integerInput(values.months ?? 0, "months", { minimum: -12000000, maximum: 12000000 });
  const weekDelta = integerInput(values.weeks ?? 0, "weeks", { minimum: -1000000000, maximum: 1000000000 });
  const dayDelta = integerInput(values.days ?? 0, "days", { minimum: -7000000000, maximum: 7000000000 });
  const shifted = addMonths(start, yearDelta * 12 + monthDelta);
  const millis = dateToUtc(shifted) + (weekDelta * 7 + dayDelta) * 86400000;
  const result = utcToDate(millis);
  if (result.y < 1 || result.y > 9999) throw new CalcError("overflow");
  return {
    rows: [
      row("Başlangıç", formatDate(start)),
      row("Sonuç", formatDate(result)),
      row("Toplam gün farkı", String(Math.round((millis - dateToUtc(start)) / 86400000))),
    ],
    table: null,
  };
}

// ---------------------------------------------------------------------------
// Yakıt, ağ, parola, rastgele
// ---------------------------------------------------------------------------

function fuelTool(values) {
  const distance = decimalInput(values.distance_km, "distance_km", { minimum: 0 });
  const consumption = decimalInput(values.consumption_l_per_100km, "consumption_l_per_100km", { minimum: 0 });
  const price = decimalInput(values.price_per_liter, "price_per_liter", { minimum: 0 });
  const work = ctx();
  const liters = decDiv(decMul(distance, consumption, work), fromInt(100), work);
  const rawCost = decMul(liters, price, work);
  const total = money(rawCost);
  const costPerKm = distance.compare(fromInt(0)) > 0
    ? quantize(decDiv(rawCost, distance, work), -4)
    : fromInt(0);
  const roundedLiters = quantize(liters, -3);
  return {
    rows: [
      row("Mesafe (km)", plainText(distance)),
      row("Tüketim (L/100 km)", plainText(consumption)),
      row("Yakıt fiyatı (L)", plainText(price)),
      row("Yakıt (L)", plainText(roundedLiters, 3)),
      row("Toplam maliyet", moneyText(total)),
      row("Km başına maliyet", plainText(costPerKm, 4)),
    ],
    table: null,
  };
}

function parseIpv4(text) {
  const parts = text.split(".");
  if (parts.length !== 4) return null;
  let value = 0n;
  for (const part of parts) {
    if (!/^\d{1,3}$/.test(part)) return null;
    const octet = Number(part);
    if (octet > 255) return null;
    value = (value << 8n) | BigInt(octet);
  }
  return value;
}

function formatIpv4(value) {
  const octets = [];
  for (let shift = 24n; shift >= 0n; shift -= 8n) octets.push(String((value >> shift) & 0xffn));
  return octets.join(".");
}

function parseIpv6(text) {
  if (!text.includes(":")) return null;
  const doubleIndex = text.indexOf("::");
  let groups;
  if (doubleIndex >= 0) {
    if (text.indexOf("::", doubleIndex + 2) >= 0) return null;
    const head = text.slice(0, doubleIndex);
    const tail = text.slice(doubleIndex + 2);
    const headParts = head ? head.split(":") : [];
    const tailParts = tail ? tail.split(":") : [];
    const missing = 8 - headParts.length - tailParts.length;
    if (missing < 1) return null;
    groups = [...headParts, ...new Array(missing).fill("0"), ...tailParts];
  } else {
    groups = text.split(":");
    if (groups.length !== 8) return null;
  }
  let value = 0n;
  for (const group of groups) {
    if (!/^[0-9a-fA-F]{1,4}$/.test(group)) return null;
    value = (value << 16n) | BigInt(parseInt(group, 16));
  }
  return value;
}

function formatIpv6(value) {
  const groups = [];
  for (let index = 7; index >= 0; index -= 1) {
    groups.push(Number((value >> BigInt(index * 16)) & 0xffffn));
  }
  // En uzun sıfır grubu dizisini "::" ile sıkıştır.
  let bestStart = -1;
  let bestLength = 0;
  let index = 0;
  while (index < 8) {
    if (groups[index] !== 0) {
      index += 1;
      continue;
    }
    let end = index;
    while (end < 8 && groups[end] === 0) end += 1;
    if (end - index > bestLength) {
      bestStart = index;
      bestLength = end - index;
    }
    index = end;
  }
  const hex = groups.map((group) => group.toString(16));
  if (bestLength < 2) return hex.join(":");
  const head = hex.slice(0, bestStart).join(":");
  const tail = hex.slice(bestStart + bestLength).join(":");
  return `${head}::${tail}`;
}

function subnetTool(values) {
  const address = String(values.address ?? "").trim();
  const strict = booleanInput(values.strict ?? false, "strict");
  const slash = address.lastIndexOf("/");
  if (slash < 0) throw new CalcError("calculator_input", { parameter: "address", expected: "a valid CIDR network" });
  const hostText = address.slice(0, slash);
  const prefixText = address.slice(slash + 1);
  if (!/^\d{1,3}$/.test(prefixText)) {
    throw new CalcError("calculator_input", { parameter: "address", expected: "a valid CIDR network" });
  }
  const prefix = Number(prefixText);
  const ipv4 = parseIpv4(hostText);
  const ipv6 = ipv4 === null ? parseIpv6(hostText) : null;
  if (ipv4 === null && ipv6 === null) {
    throw new CalcError("calculator_input", { parameter: "address", expected: "a valid CIDR network" });
  }
  const version = ipv4 !== null ? 4 : 6;
  const bits = version === 4 ? 32 : 128;
  if (prefix > bits) throw new CalcError("calculator_input", { parameter: "address", expected: "a valid CIDR network" });
  const hostBits = BigInt(bits - prefix);
  const mask = ((1n << BigInt(bits)) - 1n) ^ ((1n << hostBits) - 1n);
  const host = ipv4 !== null ? ipv4 : ipv6;
  const network = host & mask;
  if (strict && network !== host) {
    throw new CalcError("calculator_input", { parameter: "address", expected: "a valid CIDR network" });
  }
  const count = 1n << hostBits;
  let first = network;
  let last = network + count - 1n;
  let usable = count;
  let broadcast = null;
  if (version === 4) {
    if (prefix <= 30) {
      usable = count - 2n;
      first += 1n;
      last -= 1n;
    }
    broadcast = formatIpv4(network + count - 1n);
  } else if (prefix <= 126) {
    usable = count - 1n;
    first += 1n;
  }
  const format = version === 4 ? formatIpv4 : formatIpv6;
  return {
    rows: [
      row("Ağ", `${format(network)}/${prefix}`),
      row("Sürüm", `IPv${version}`),
      row("Ağ adresi", format(network)),
      row("Ağ maskesi", format(mask)),
      row("Önek uzunluğu", `/${prefix}`),
      row("Adres sayısı", count.toString()),
      row("Kullanılabilir adres", usable.toString()),
      row("İlk adres", format(first)),
      row("Son adres", format(last)),
      row("Yayın adresi", broadcast ?? "—"),
    ],
    table: null,
  };
}

function randomBelow(bits) {
  // crypto tabanlı, taraflı olmayan [0, 2^bits) rastgele sayı.
  const bytes = Math.ceil(bits / 8);
  const buffer = new Uint8Array(bytes);
  crypto.getRandomValues(buffer);
  let value = 0n;
  for (const byte of buffer) value = (value << 8n) | BigInt(byte);
  const excess = BigInt(bytes * 8 - bits);
  return excess > 0n ? value >> excess : value;
}

function randomBelowBound(bound) {
  // [0, bound) aralığında reddetme örneklemeli (taraflı olmayan) seçim.
  if (bound <= 1n) return 0n;
  const bits = bound.toString(2).length;
  const limit = (1n << BigInt(bits)) - ((1n << BigInt(bits)) % bound);
  for (;;) {
    const value = randomBelow(bits);
    if (value < limit) return value % bound;
  }
}

function passwordTool(values) {
  const length = integerInput(values.length ?? 20, "length", { minimum: 8, maximum: MAX_PASSWORD_LENGTH });
  const useLower = booleanInput(values.lowercase ?? true, "lowercase");
  const useUpper = booleanInput(values.uppercase ?? true, "uppercase");
  const useDigits = booleanInput(values.digits ?? true, "digits");
  const useSymbols = booleanInput(values.symbols ?? false, "symbols");
  const groups = [];
  if (useLower) groups.push("abcdefghijklmnopqrstuvwxyz");
  if (useUpper) groups.push("ABCDEFGHIJKLMNOPQRSTUVWXYZ");
  if (useDigits) groups.push("0123456789");
  if (useSymbols) groups.push("!@#$%^&*()-_=+[]{};:,.?");
  if (!groups.length) {
    throw new CalcError("calculator_input", { parameter: "character_classes", expected: "at least one enabled class" });
  }
  const alphabet = groups.join("");
  const characters = groups.map((group) => group[Number(randomBelowBound(BigInt(group.length)))]);
  while (characters.length < length) {
    characters.push(alphabet[Number(randomBelowBound(BigInt(alphabet.length)))]);
  }
  for (let index = characters.length - 1; index > 0; index -= 1) {
    const swap = Number(randomBelowBound(BigInt(index + 1)));
    [characters[index], characters[swap]] = [characters[swap], characters[index]];
  }
  return { rows: [row("Parola", characters.join(""))], table: null };
}

function randomTool(values) {
  const lower = integerInput(values.minimum, "minimum");
  const upper = integerInput(values.maximum, "maximum");
  const count = integerInput(values.count ?? 1, "count", { minimum: 1, maximum: MAX_RANDOM_COUNT });
  if (lower > upper) {
    throw new CalcError("calculator_input", { parameter: "minimum", expected: "no greater than maximum" });
  }
  const width = BigInt(upper) - BigInt(lower) + 1n;
  if (width.toString(2).length > MAX_RANDOM_BITS) {
    throw new CalcError("calculator_input", { parameter: "range", expected: `at most ${MAX_RANDOM_BITS} bits` });
  }
  const drawn = [];
  for (let index = 0; index < count; index += 1) {
    drawn.push((BigInt(lower) + randomBelowBound(width)).toString());
  }
  return {
    rows: [row("Aralık", `${lower} – ${upper}`), row("Adet", String(count)), row("Değerler", drawn.join(", "))],
    table: null,
  };
}

// ---------------------------------------------------------------------------
// Araç tanımları (arayüz formu bu şemadan üretilir)
// ---------------------------------------------------------------------------

export const TOOL_SPECS = [
  {
    id: "loan",
    label: "Kredi taksit hesabı",
    hint: "Aylık taksit, toplam faiz ve isteğe bağlı ödeme planı.",
    fields: [
      { key: "principal", label: "Kredi tutarı", type: "number", default: "100000" },
      { key: "annual_rate_percent", label: "Yıllık faiz (%)", type: "number", default: "12" },
      { key: "term_months", label: "Vade (ay)", type: "int", default: "24" },
      { key: "extra_monthly_payment", label: "Ek aylık ödeme", type: "number", default: "0" },
      { key: "schedule", label: "Ödeme planını göster", type: "checkbox", default: false },
    ],
    run: loanTool,
  },
  {
    id: "compound",
    label: "Bileşik faiz",
    hint: "Dönemsel katkılarla gelecek değer projeksiyonu.",
    fields: [
      { key: "principal", label: "Ana para", type: "number", default: "10000" },
      { key: "annual_rate_percent", label: "Yıllık faiz (%)", type: "number", default: "5" },
      { key: "years", label: "Yıl", type: "int", default: "10" },
      { key: "compounds_per_year", label: "Bileşikleme / yıl", type: "int", default: "12" },
      { key: "contribution_per_period", label: "Dönem başına katkı", type: "number", default: "0" },
      {
        key: "contribution_timing",
        label: "Katkı zamanı",
        type: "select",
        default: "end",
        options: [["end", "dönem sonu"], ["beginning", "dönem başı"]],
      },
    ],
    run: compoundTool,
  },
  {
    id: "simple-interest",
    label: "Basit faiz",
    hint: "Ana para × oran × süre.",
    fields: [
      { key: "principal", label: "Ana para", type: "number", default: "1000" },
      { key: "annual_rate_percent", label: "Yıllık faiz (%)", type: "number", default: "5" },
      { key: "years", label: "Süre (yıl)", type: "number", default: "3" },
    ],
    run: simpleInterestTool,
  },
  {
    id: "sales-tax",
    label: "KDV / satış vergisi",
    hint: "Vergi dahil fiyat.",
    fields: [
      { key: "subtotal", label: "Ara toplam", type: "number", default: "100" },
      { key: "tax_rate_percent", label: "Vergi oranı (%)", type: "number", default: "20" },
    ],
    run: salesTaxTool,
  },
  {
    id: "discount",
    label: "İndirim",
    hint: "Yüzde indirimli fiyat.",
    fields: [
      { key: "price", label: "Fiyat", type: "number", default: "100" },
      { key: "discount_percent", label: "İndirim (%)", type: "number", default: "15" },
    ],
    run: discountTool,
  },
  {
    id: "tip",
    label: "Bahşiş ve hesap bölme",
    hint: "Bahşiş, toplam ve kişi başı tutar.",
    fields: [
      { key: "bill", label: "Hesap", type: "number", default: "50" },
      { key: "tip_percent", label: "Bahşiş (%)", type: "number", default: "15" },
      { key: "people", label: "Kişi sayısı", type: "int", default: "2" },
    ],
    run: tipTool,
  },
  {
    id: "bmi",
    label: "Vücut kitle indeksi",
    hint: "VKİ, kategori ve sağlıklı kilo aralığı.",
    fields: [
      { key: "weight_kg", label: "Kilo (kg)", type: "number", default: "70" },
      { key: "height_m", label: "Boy (m)", type: "number", default: "1.75" },
    ],
    run: bmiTool,
  },
  {
    id: "calories",
    label: "Kalori ihtiyacı",
    hint: "Mifflin–St Jeor bazal metabolizma ve günlük ihtiyaç.",
    fields: [
      { key: "weight_kg", label: "Kilo (kg)", type: "number", default: "70" },
      { key: "height_cm", label: "Boy (cm)", type: "number", default: "175" },
      { key: "age_years", label: "Yaş", type: "int", default: "30" },
      { key: "sex", label: "Cinsiyet", type: "select", default: "female", options: [["female", "kadın"], ["male", "erkek"]] },
      {
        key: "activity_level",
        label: "Aktivite düzeyi",
        type: "select",
        default: "sedentary",
        options: [
          ["sedentary", "hareketsiz"],
          ["light", "hafif"],
          ["moderate", "orta"],
          ["active", "aktif"],
          ["very_active", "çok aktif"],
        ],
      },
    ],
    run: caloriesTool,
  },
  {
    id: "age",
    label: "Yaş hesabı",
    hint: "Doğum tarihinden referans tarihe yaş.",
    fields: [
      { key: "birth_date", label: "Doğum tarihi", type: "date", default: "1990-05-17" },
      { key: "as_of", label: "Referans tarih (boş = bugün)", type: "date", default: "" },
    ],
    run: ageTool,
  },
  {
    id: "days-between",
    label: "İki tarih arası gün",
    hint: "İşaretli gün farkı.",
    fields: [
      { key: "start", label: "Başlangıç", type: "date", default: "2024-01-01" },
      { key: "end", label: "Bitiş", type: "date", default: "2024-12-31" },
    ],
    run: daysBetweenTool,
  },
  {
    id: "time-duration",
    label: "Saat arası süre",
    hint: "İki saat okuması arasındaki süre (gece yarısı desteği).",
    fields: [
      { key: "start", label: "Başlangıç saati", type: "time", default: "22:30" },
      { key: "end", label: "Bitiş saati", type: "time", default: "06:15" },
      { key: "overnight", label: "Gece yarısını aşabilir", type: "checkbox", default: true },
    ],
    run: timeDurationTool,
  },
  {
    id: "date-add",
    label: "Tarihe gün/ay ekleme",
    hint: "Ay sonu sıkıştırmasıyla takvim aritmetiği.",
    fields: [
      { key: "value", label: "Tarih", type: "date", default: "2024-01-31" },
      { key: "years", label: "Yıl", type: "int", default: "0" },
      { key: "months", label: "Ay", type: "int", default: "1" },
      { key: "weeks", label: "Hafta", type: "int", default: "0" },
      { key: "days", label: "Gün", type: "int", default: "0" },
    ],
    run: dateAddTool,
  },
  {
    id: "circle",
    label: "Daire",
    hint: "Çap, çevre ve alan.",
    fields: [{ key: "radius", label: "Yarıçap", type: "number", default: "5" }],
    run: circleTool,
  },
  {
    id: "triangle",
    label: "Üçgen",
    hint: "Çevre, yarı çevre, Kahan düzeniyle alan ve tür.",
    fields: [
      { key: "side_a", label: "Kenar a", type: "number", default: "3" },
      { key: "side_b", label: "Kenar b", type: "number", default: "4" },
      { key: "side_c", label: "Kenar c", type: "number", default: "5" },
    ],
    run: triangleTool,
  },
  {
    id: "fuel",
    label: "Yakıt maliyeti",
    hint: "Yolculuk yakıt tüketimi ve maliyeti.",
    fields: [
      { key: "distance_km", label: "Mesafe (km)", type: "number", default: "300" },
      { key: "consumption_l_per_100km", label: "Tüketim (L/100 km)", type: "number", default: "7.5" },
      { key: "price_per_liter", label: "Yakıt fiyatı", type: "number", default: "1.5" },
    ],
    run: fuelTool,
  },
  {
    id: "subnet",
    label: "Alt ağ (CIDR)",
    hint: "IPv4/IPv6 ağ adresi, maske ve kullanılabilir adresler.",
    fields: [
      { key: "address", label: "CIDR adresi", type: "text", default: "192.168.1.10/24" },
      { key: "strict", label: "Katı mod (ağ adresi tam olmalı)", type: "checkbox", default: false },
    ],
    run: subnetTool,
  },
  {
    id: "password",
    label: "Parola üretici",
    hint: "Her etkin sınıftan en az bir karakter içeren parola.",
    fields: [
      { key: "length", label: "Uzunluk", type: "int", default: "20" },
      { key: "lowercase", label: "Küçük harf", type: "checkbox", default: true },
      { key: "uppercase", label: "Büyük harf", type: "checkbox", default: true },
      { key: "digits", label: "Rakam", type: "checkbox", default: true },
      { key: "symbols", label: "Sembol", type: "checkbox", default: false },
    ],
    run: passwordTool,
  },
  {
    id: "random",
    label: "Rastgele tam sayı",
    hint: "Kapsayıcı aralıkta taraflı olmayan rastgele sayılar.",
    fields: [
      { key: "minimum", label: "Alt sınır", type: "int", default: "1" },
      { key: "maximum", label: "Üst sınır", type: "int", default: "100" },
      { key: "count", label: "Adet", type: "int", default: "5" },
    ],
    run: randomTool,
  },
];

export function findTool(id) {
  return TOOL_SPECS.find((spec) => spec.id === id) ?? null;
}

/** Bir aracı şema değerleriyle çalıştırır: `{ rows, table }`. */
export function runTool(id, values) {
  const spec = findTool(id);
  if (!spec) throw new CalcError("calculator_input", { parameter: "tool", expected: "a known calculator tool" });
  return spec.run(values ?? {});
}

export const TOOL_LIMITS = {
  MAX_LOAN_TERM_MONTHS,
  MAX_COMPOUNDING_PERIODS,
  MAX_PASSWORD_LENGTH,
  MAX_RANDOM_COUNT,
  MAX_RANDOM_BITS,
};