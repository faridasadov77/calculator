/**
 * Birim dönüşümleri: Python `units.convert_units` modülünün web portu.
 *
 * Birimler ortak bir referans birime `değer * ölçek + ofset` ile eşlenir;
 * ölçek ve ofsetler ondalık dizgilerden tam rasyonel kesirler olarak
 * kurulur (sıcaklıkta 32 °F → 0 °C gibi tam sadeleşmeler korunur).
 * Sonuç, istenen anlamlı basamak sayısına (varsayılan 50) yuvarlanmış
 * bir `Decimal`'dir.
 */
import { CalcError } from "./engine.js";
import {
  Decimal,
  decAdd,
  decDiv,
  decMul,
  roundToPrecision,
  validatePrecision,
} from "./decimal.js";

const fail = (code, details) => {
  throw new CalcError(code, details);
};

const DEFAULT_PRECISION = 50;
const GUARD_DIGITS = 24;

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

/** `"0.0254"`, `"5/18"`, `"1"` gibi bir ölçek dizgisini kesre çevirir. */
function parseFraction(text) {
  const [numText, denText] = String(text).split("/");
  let numerator;
  let denominator;
  if (denText !== undefined) {
    numerator = BigInt(numText);
    denominator = BigInt(denText);
  } else {
    const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(numText);
    if (!match) throw new Error(`geçersiz birim ölçeği: ${text}`);
    const [, sign, intPart, fracPart = ""] = match;
    numerator = BigInt(`${sign}${intPart}${fracPart}`);
    denominator = 10n ** BigInt(fracPart.length);
  }
  if (denominator === 0n) throw new Error("sıfır birim ölçeği");
  if (denominator < 0n) {
    numerator = -numerator;
    denominator = -denominator;
  }
  const gcd = bigGcd(numerator, denominator);
  return { n: numerator / gcd, d: denominator / gcd };
}

const LINEAR_UNITS = {
  length: {
    mm: "0.001", cm: "0.01", m: "1", km: "1000", in: "0.0254",
    ft: "0.3048", yd: "0.9144", mi: "1609.344",
  },
  mass: {
    mg: "0.000001", g: "0.001", kg: "1", t: "1000", oz: "0.028349523125",
    lb: "0.45359237", ton_us: "907.18474",
  },
  time: { ms: "0.001", s: "1", min: "60", h: "3600", day: "86400" },
  volume: {
    mL: "0.001", L: "1", m3: "1000", in3: "0.016387064", ft3: "28.316846592",
    tsp_us: "0.00492892159375", tbsp_us: "0.01478676478125", fl_oz_us: "0.0295735295625",
    cup_us: "0.2365882365", pt_us: "0.473176473", qt_us: "0.946352946", gal_us: "3.785411784",
  },
  area: {
    mm2: "0.000001", cm2: "0.0001", m2: "1", km2: "1000000", ha: "10000",
    acre: "4046.8564224", in2: "0.00064516", ft2: "0.09290304", yd2: "0.83612736",
    mi2: "2589988.110336",
  },
  energy: {
    J: "1", kJ: "1000", MJ: "1000000", cal: "4.184", kcal: "4184",
    Wh: "3600", kWh: "3600000", MWh: "3600000000", BTU: "1055.05585262",
  },
  power: { W: "1", kW: "1000", MW: "1000000", hp: "745.69987158227022", PS: "735.49875" },
  pressure: {
    Pa: "1", kPa: "1000", MPa: "1000000", bar: "100000", mbar: "100",
    atm: "101325", psi: "6894.757293168361", mmHg: "133.322387415",
  },
  frequency: { Hz: "1", kHz: "1000", MHz: "1000000", GHz: "1000000000" },
  data: {
    bit: "0.125", B: "1", kB: "1000", KB: "1024", KiB: "1024", MB: "1048576",
    MiB: "1048576", GB: "1073741824", GiB: "1073741824", TB: "1099511627776",
    TiB: "1099511627776",
  },
  speed: { "m/s": "1", "km/h": "5/18", mph: "0.44704" },
};

const UNIT_DATA = new Map();
for (const [dimension, units] of Object.entries(LINEAR_UNITS)) {
  for (const [unit, scale] of Object.entries(units)) {
    UNIT_DATA.set(unit, { dimension, scale: parseFraction(scale), offset: { n: 0n, d: 1n } });
  }
}
UNIT_DATA.set("K", { dimension: "temperature", scale: { n: 1n, d: 1n }, offset: { n: 0n, d: 1n } });
UNIT_DATA.set("C", { dimension: "temperature", scale: { n: 1n, d: 1n }, offset: parseFraction("273.15") });
UNIT_DATA.set("F", {
  dimension: "temperature",
  scale: { n: 5n, d: 9n },
  offset: { n: 45967n * 5n, d: 900n },
});

const ALIASES = {
  "°C": "C",
  "°F": "F",
  l: "L",
  ml: "mL",
  "m³": "m3",
  "m^3": "m3",
  "m²": "m2",
  "m^2": "m2",
  "km²": "km2",
  "km^2": "km2",
  "cm²": "cm2",
  "cm^2": "cm2",
  "mm²": "mm2",
  "mm^2": "mm2",
  "in²": "in2",
  "in^2": "in2",
  "ft²": "ft2",
  "ft^2": "ft2",
  "yd²": "yd2",
  "yd^2": "yd2",
  "mi²": "mi2",
  "mi^2": "mi2",
  tsp: "tsp_us",
  tbsp: "tbsp_us",
  "fl oz": "fl_oz_us",
  cup: "cup_us",
  pt: "pt_us",
  qt: "qt_us",
  bits: "bit",
};

/** Birim adını (alias çözerek) kanonik kayda çevirir. */
export function resolveUnit(name) {
  const canonical = String(name).trim();
  const key = Object.hasOwn(ALIASES, canonical) ? ALIASES[canonical] : canonical;
  if (!UNIT_DATA.has(key)) fail("unknown_unit", { unit: name });
  return { key, ...UNIT_DATA.get(key) };
}

/** UI açılır listeleri için boyut → birim adları (tanım sırası korunur). */
export const UNIT_DIMENSIONS = [
  ...Object.entries(LINEAR_UNITS).map(([dimension, units]) => ({
    dimension,
    units: Object.keys(units),
  })),
  { dimension: "temperature", units: ["K", "C", "F"] },
];

export const UNIT_ALIASES = ALIASES;

function toDecimalValue(value) {
  if (value instanceof Decimal) return value;
  if (typeof value === "bigint") return Decimal.fromBigInt(value);
  if (typeof value === "number") {
    if (!Number.isFinite(value)) fail("domain");
    return Decimal.fromNumber(value);
  }
  fail("domain");
}

/**
 * Sonlu bir gerçek değeri aynı boyuttaki birimler arasında tam birim
 * tanımlarıyla dönüştürür. Sonuç `precision` (varsayılan 50) anlamlı
 * basamaklı bir `Decimal`'dir; sıcaklık birimleri mutlak okuma değerleridir.
 */
export function convertUnits(value, source, target, { precision = null } = {}) {
  const digits = validatePrecision(precision) ?? DEFAULT_PRECISION;
  const sourceUnit = resolveUnit(source);
  const targetUnit = resolveUnit(target);
  if (sourceUnit.dimension !== targetUnit.dimension) {
    fail("incompatible_units", { source: String(source), target: String(target) });
  }
  const number = toDecimalValue(value);
  const ctx = { prec: digits, rounding: "half-even" };
  const work = { prec: digits + GUARD_DIGITS, rounding: "half-even" };

  // scale = sourceScale / targetScale, offset = (sourceOffset - targetOffset) / targetScale
  const scale = {
    n: sourceUnit.scale.n * targetUnit.scale.d,
    d: sourceUnit.scale.d * targetUnit.scale.n,
  };
  const offsetNumerator =
    sourceUnit.offset.n * targetUnit.offset.d - targetUnit.offset.n * sourceUnit.offset.d;
  const offsetDenominator = sourceUnit.offset.d * targetUnit.offset.d;
  const offset = {
    n: offsetNumerator * targetUnit.scale.d,
    d: offsetDenominator * targetUnit.scale.n,
  };

  const denominator = lcmPositive(scale.d, offset.d);
  const factor = scale.n * (denominator / scale.d);
  const shift = offset.n * (denominator / offset.d);

  const factorDecimal = Decimal.fromBigInt(factor);
  const shiftDecimal = Decimal.fromBigInt(shift);
  const denominatorDecimal = Decimal.fromBigInt(denominator);
  const numerator = decAdd(decMul(number, factorDecimal, work), shiftDecimal, work);
  const converted = decDiv(numerator, denominatorDecimal, work);
  const result = roundToPrecision(converted, digits, "half-even");
  if (result.coeff === 0n && (converted.coeff !== 0n || (shift === 0n && number.coeff !== 0n))) {
    fail("underflow");
  }
  return result.coeff === 0n ? new Decimal(0n, 0) : result;
}

function lcmPositive(a, b) {
  if (a === b) return a;
  return (a / bigGcd(a, b)) * b;
}