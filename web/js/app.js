/**
 * Web arayüzü: motoru (engine.js) bir oturum olarak sarar, tuş takımı ve
 * geçmiş/değişken panellerini bağlar. Oturum durumu localStorage'da saklanır.
 */
import {
  Session, formatResult, formatIntegerBases, FUNCTIONS, CONSTANTS, CalcError,
  MAX_EXPRESSION_LENGTH, validatePrecisionOption, validateNumberStyle,
} from "./engine.js";
import { TOOL_SPECS, runTool } from "./tools.js";
import { Decimal } from "./decimal.js";

const STORAGE_KEY = "faridasadov-calculator-web-v1";

const $ = (id) => document.getElementById(id);
const exprInput = $("expr");
const previewEl = $("preview");
const resultEl = $("result");
const basesEl = $("bases");
const errorEl = $("error");
const historyEl = $("history");
const varsEl = $("vars");
const examplesEl = $("examples");
const angleToggle = $("angleToggle");
const basesToggle = $("basesToggle");
const guideEl = $("guide");
const guideToggle = $("guideToggle");
const complexToggle = $("complexToggle");
const decimalToggle = $("decimalToggle");
const casToggle = $("casToggle");
const precisionField = $("precisionField");
const precisionInput = $("precisionInput");
const styleSelect = $("styleSelect");
const bitWidthField = $("bitWidthField");
const bitWidthSelect = $("bitWidthSelect");
const toolChips = $("toolChips");
const toolForm = $("toolForm");
const toolResult = $("toolResult");
const toolHint = $("toolHint");

// Mobil cihazlarda tuş takımı ifade kutusuna odaklanmadan çalışır; böylece
// sanal klavye açılmaz ve sayfa ifade satırına kaydırılmaz. Masaüstünde odak
// korunur, böylece fiziksel klavyeyle yazmaya devam edilebilir.
const coarsePointer = (() => {
  if (typeof window === "undefined") return false;
  if (typeof window.matchMedia === "function" && window.matchMedia("(pointer: coarse)").matches) {
    return true;
  }
  if (typeof window.ontouchstart !== "undefined") return true;
  return typeof navigator !== "undefined" && navigator.maxTouchPoints > 0;
})();
let caretOffset = 0; // Odak dışıyken imleç konumunu hatırlar.

function focusForTyping() {
  if (!coarsePointer) exprInput.focus();
}

function syncCaretFromInput() {
  if (document.activeElement === exprInput && typeof exprInput.selectionStart === "number") {
    caretOffset = exprInput.selectionStart;
  }
}

function placeCaret(offset) {
  caretOffset = Math.max(0, Math.min(offset, exprInput.value.length));
  if (document.activeElement === exprInput && typeof exprInput.setSelectionRange === "function") {
    exprInput.setSelectionRange(caretOffset, caretOffset);
  }
}

function currentSelection() {
  const focused = document.activeElement === exprInput;
  const start = focused && typeof exprInput.selectionStart === "number"
    ? exprInput.selectionStart
    : caretOffset;
  const end = focused && typeof exprInput.selectionEnd === "number"
    ? exprInput.selectionEnd
    : start;
  return [start, end];
}

// ---------------------------------------------------------------------------
// Oturum ve kalıcılık
// ---------------------------------------------------------------------------

// Kalıcı verinin sınırları Python tarafındaki session dosya sınırlarını
// (persistence.py: 5 MB, koleksiyon başına 10 000 öğe) yansıtır. Bozuk
// kayıtlar bütün oturumu silmek yerine tek tek atlanır.
const MAX_STORED_ITEMS = 10000;
const MAX_STORED_HISTORY_ITEMS = 100;
const MAX_STORED_RAW_CHARS = 5000000;
const MAX_STORED_BIGINT_DIGITS = 400000;
const MAX_STORED_STRING_LENGTH = 2000000;
const MAX_PERSIST_CHARS = 4000000;
const INVALID_STORED_VALUE = Symbol("invalid-stored-value");
const RESERVED_STORED_NAMES = new Set([
  ...Object.keys(CONSTANTS), ...Object.keys(FUNCTIONS), "ans", "who", "who_ls",
]);
const VALID_STORED_NAME_RE = /^[A-Za-zÀ-ɏµμΜ][A-Za-zÀ-ɏµμΜ0-9̇]*$/u;

function normalizeStoredName(name) {
  return name.normalize("NFC").replace(/İ/g, "i").replace(/i̇/g, "i").toLowerCase();
}

// BigInt ondalık metni önbelleği: aynı büyük değer her hesaplamada
// yeniden saklanırken ondalık dönüşümün (binlerce basamak) tekrarı önlenir.
// Önbellek toplam karakter sayısıyla sınırlıdır.
const bigintTextCache = new Map();
let bigintTextCacheChars = 0;

function bigintText(value) {
  const cached = bigintTextCache.get(value);
  if (cached !== undefined) return cached;
  const text = value.toString();
  if (text.length <= MAX_STORED_BIGINT_DIGITS) {
    bigintTextCache.set(value, text);
    bigintTextCacheChars += text.length;
    while (bigintTextCacheChars > MAX_PERSIST_CHARS && bigintTextCache.size > 1) {
      const oldest = bigintTextCache.keys().next().value;
      bigintTextCacheChars -= bigintTextCache.get(oldest).length;
      bigintTextCache.delete(oldest);
    }
  }
  return text;
}

/** Kodlanmadan önce yaklaşık JSON boyutu (bütçe denetimi için). */
function approxEncodedSize(value) {
  if (typeof value === "bigint") {
    return Math.ceil(value.toString(2).length * 0.30103) + 18;
  }
  if (typeof value === "string") return value.length + 16;
  return 32;
}

function encodeValue(value) {
  if (typeof value === "bigint") {
    const v = bigintText(value);
    return v.length <= MAX_STORED_BIGINT_DIGITS ? { t: "bi", v } : null;
  }
  if (typeof value === "string") {
    return value.length <= MAX_STORED_STRING_LENGTH ? { t: "s", v: value } : null;
  }
  if (typeof value === "number" && Number.isFinite(value)) return { t: "n", v: value };
  return null;
}

/** Kodlanmış değerin JSON boyutuna yaklaşık karakter sayısı. */
function encodedApproxSize(entry) {
  const v = entry.t === "n" ? String(entry.v) : entry.v;
  return v.length + 16;
}

/**
 * Saklanmış değeri çözer; biçim dışı ya da bozuksa `INVALID_STORED_VALUE`
 * döner (çağıran kaydı atlar). Eski davranış bozuk sayıları 0'a ve bozuk
 * BigInt dizgisinde tüm oturumu silmeye yol açıyordu.
 */
function decodeValue(entry) {
  try {
    if (!entry || typeof entry !== "object" || Array.isArray(entry)) {
      return INVALID_STORED_VALUE;
    }
    if (entry.t === "n") {
      return typeof entry.v === "number" && Number.isFinite(entry.v)
        ? entry.v
        : INVALID_STORED_VALUE;
    }
    if (entry.t === "bi") {
      if (typeof entry.v !== "string" || entry.v.length > MAX_STORED_BIGINT_DIGITS ||
          !/^-?\d+$/.test(entry.v)) {
        return INVALID_STORED_VALUE;
      }
      return BigInt(entry.v);
    }
    if (entry.t === "s") {
      return typeof entry.v === "string" && entry.v.length <= MAX_STORED_STRING_LENGTH
        ? entry.v
        : INVALID_STORED_VALUE;
    }
    return INVALID_STORED_VALUE;
  } catch {
    return INVALID_STORED_VALUE;
  }
}

let session = new Session();
let historyItems = []; // [{expr, result}]
let showBases = false;
let lastResultText = "";
// Son sayısal sonuç; taban anahtarı çevrildiğinde gösterim yeniden
// hesaplama yapılmadan bu değerden üretilir.
let lastValue = null;
// Kip: "standard" | "complex" | "decimal" | "cas" — üçü birbirini dışlar
// (Python CLI'daki --complex / --precision / --cas kurallarıyla aynı).
let mode = "standard";
let precision = 50;
let numberStyle = "point";
let basesBitWidth = null;
let activeToolId = TOOL_SPECS[0].id;
// Kip değişimlerinde kaybolmaması için değişkenlerin taşınabilir kopyası:
// bir kip uyumsuz bir değeri (ör. CAS'taki sembolik metni ondalık kipte)
// düşürse bile sonraki kip geçişinde yeniden kullanılabilir.
const variableArchive = new Map();

function persist() {
  let variables = [];
  let ans = null;
  try {
    let used = 128;
    for (const [name, value] of session.variables) {
      if (variables.length && used + approxEncodedSize(value) > MAX_PERSIST_CHARS) break;
      const encoded = encodeValue(value);
      if (encoded === null) continue;
      variables.push([name, encoded]);
      used += name.length + encodedApproxSize(encoded);
    }
    ans = session.ans === null ? null : encodeValue(session.ans);
    if (ans !== null) used += encodedApproxSize(ans);
    const storedHistoryItems = historyItems
      .slice(-MAX_STORED_HISTORY_ITEMS)
      .map((item) => ({ expr: item.expr, result: item.result }));
    let historyItemsSize = 0;
    for (const item of storedHistoryItems) {
      historyItemsSize += item.expr.length + item.result.length + 16;
    }
    while (storedHistoryItems.length > 1 &&
           used + historyItemsSize > MAX_PERSIST_CHARS) {
      const dropped = storedHistoryItems.shift();
      historyItemsSize -= dropped.expr.length + dropped.result.length + 16;
    }
    used += historyItemsSize;
    // En yeni geçmişten başlayarak bütçeye sığanları sakla; devasa geçmiş
    // (örn. 10 000 faktöriyel) JSON dizgisi kurulmadan önce budanır.
    const reversedHistory = [];
    for (let i = session.history.length - 1; i >= 0; i -= 1) {
      if (reversedHistory.length >= MAX_STORED_ITEMS) break;
      if (reversedHistory.length &&
          used + approxEncodedSize(session.history[i]) > MAX_PERSIST_CHARS) {
        break;
      }
      const encoded = encodeValue(session.history[i]);
      if (encoded === null) continue;
      const size = encodedApproxSize(encoded);
      if (used + size > MAX_PERSIST_CHARS) break;
      reversedHistory.push(encoded);
      used += size;
    }
    const data = {
      angleUnit: session.angleUnit,
      mode,
      precision,
      numberStyle,
      basesBitWidth,
      variables,
      ans,
      historyValues: reversedHistory.reverse(),
      historyItems: storedHistoryItems,
      showBases,
    };
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(data));
    } catch {
      // Kota aşılırsa geçmişi atıp değişkenler/ans ile yeniden dene.
      try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify({
          ...data, historyValues: [], historyItems: [],
        }));
      } catch {
        // Saklama başarısızsa oturum bellek içinde devam eder.
      }
    }
  } catch {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({
        angleUnit: session.angleUnit,
        numberStyle,
        basesBitWidth,
        variables,
        ans,
        historyValues: [],
        historyItems: [],
        showBases,
      }));
    } catch {
      // localStorage kullanılamıyorsa oturum bellek içinde devam eder.
    }
  }
}

function restore() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return;
    if (typeof raw !== "string" || raw.length > MAX_STORED_RAW_CHARS) return;
    const data = JSON.parse(raw);
    if (!data || typeof data !== "object" || Array.isArray(data)) return;
    mode = ["complex", "decimal", "cas"].includes(data.mode) ? data.mode : "standard";
    precision = Number.isInteger(data.precision) && data.precision >= 2 && data.precision <= 1000
      ? data.precision
      : 50;
    try {
      numberStyle = validateNumberStyle(data.numberStyle);
    } catch {
      numberStyle = "point";
    }
    basesBitWidth = [8, 16, 32, 64].includes(data.basesBitWidth) ? data.basesBitWidth : null;
    const restored = new Session({
      angleUnit: data.angleUnit === "degrees" ? "degrees" : "radians",
      precision: mode === "decimal" ? precision : null,
      complex: mode === "complex",
      cas: mode === "cas",
      numberStyle,
    });
    if (Array.isArray(data.variables)) {
      for (const entry of data.variables.slice(0, MAX_STORED_ITEMS)) {
        if (!Array.isArray(entry) || entry.length !== 2) continue;
        const [rawName, encoded] = entry;
        if (typeof rawName !== "string") continue;
        const name = normalizeStoredName(rawName);
        if (!VALID_STORED_NAME_RE.test(name) || RESERVED_STORED_NAMES.has(name)) continue;
        const value = decodeValue(encoded);
        if (value === INVALID_STORED_VALUE) continue;
        restored.variables.set(name, value);
      }
    }
    if (data.ans !== null && data.ans !== undefined) {
      const ans = decodeValue(data.ans);
      restored.ans = ans === INVALID_STORED_VALUE ? null : ans;
    } else {
      restored.ans = null;
    }
    if (Array.isArray(data.historyValues)) {
      const entries = data.historyValues.slice(-MAX_STORED_ITEMS);
      for (const entry of entries) {
        const value = decodeValue(entry);
        if (value !== INVALID_STORED_VALUE) restored.history.push(value);
      }
    }
    session = restored;
    if (Array.isArray(data.historyItems)) {
      historyItems = data.historyItems
        .slice(-MAX_STORED_HISTORY_ITEMS)
        .filter((item) => item !== null && typeof item === "object" && !Array.isArray(item) &&
          typeof item.expr === "string" && typeof item.result === "string" &&
          item.expr.length <= MAX_STORED_STRING_LENGTH &&
          item.result.length <= MAX_STORED_STRING_LENGTH)
        .map((item) => ({ expr: item.expr, result: item.result }));
    }
    showBases = data.showBases === true;
  } catch {
    mode = "standard";
    precision = 50;
    numberStyle = "point";
    basesBitWidth = null;
    session = new Session();
    historyItems = [];
    showBases = false;
  }
}

/**
 * Bir değeri hedef kipe taşınabilir biçime çevirir; taşınamıyorsa `null`
 * döner (çağıran kaydı atlar). Kip değişimi kullanıcının açık eylemidir:
 * uyumlu değerler korunur, uyumsuz olanlar (ör. CAS'taki sembolik metinler
 * ondalık kipte) sessizce düşer.
 */
function convertForMode(value, targetMode) {
  if (value === null || value === undefined) return null;
  if (targetMode === "decimal") {
    if (typeof value === "bigint") return Decimal.fromBigInt(value);
    if (typeof value === "number") return Number.isFinite(value) ? Decimal.fromNumber(value) : null;
    if (typeof value === "object" && value.kind === "decimal") return value;
    if (typeof value === "string") {
      // CAS kipinden gelen sayısal metinler ("7", "2.5") geri çözülür;
      // sembolik metinler ("x + 1") çözülemez ve düşer.
      try {
        return Decimal.fromString(value);
      } catch {
        return null;
      }
    }
    return null;
  }
  if (targetMode === "complex") {
    if (typeof value === "number") return Number.isFinite(value) ? value : null;
    if (typeof value === "bigint") {
      const numeric = Number(value);
      return Number.isFinite(numeric) ? numeric : null;
    }
    if (typeof value === "object" && typeof value.re === "number") return value;
    if (typeof value === "string" && value.trim()) {
      const numeric = Number(value);
      return Number.isFinite(numeric) ? numeric : null;
    }
    return null;
  }
  if (targetMode === "cas") {
    // CAS oturumu değerleri sembolik metin olarak saklar: sayılar en kısa
    // yazımlarıyla metne çevrilir (7 → "7", 2.5 → "2.5").
    if (typeof value === "string") return value;
    if (typeof value === "number") return Number.isFinite(value) ? String(value) : null;
    if (typeof value === "bigint") return value.toString();
    if (typeof value === "object" && value.kind === "decimal") return value.toCalcText();
    return null;
  }
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "bigint" || typeof value === "string") return value;
  return null;
}

/**
 * Etkin kipe göre yeni bir motor oturumu kurar; kiple uyumlu değişkenler,
 * `ans` ve geçmiş korunur (kip değişimi uyumlu hesap geçmişini silmez).
 */
function isPortableValue(value) {
  if (typeof value === "number") return Number.isFinite(value);
  if (typeof value === "bigint" || typeof value === "string") return true;
  if (value && typeof value === "object") {
    return value.kind === "decimal" || typeof value.re === "number";
  }
  return false;
}

/** Oturum değişkenlerini arşive tazeler; `del` ile silinen adlar düşer. */
function archiveVariables(beforeNames) {
  for (const [name, value] of session.variables) {
    if (isPortableValue(value)) variableArchive.set(name, value);
  }
  for (const name of [...variableArchive.keys()]) {
    if (!session.variables.has(name) && beforeNames.has(name)) variableArchive.delete(name);
  }
}

function rebuildSession() {
  const previous = session;
  const next = new Session({
    angleUnit: previous.angleUnit,
    precision: mode === "decimal" ? precision : null,
    complex: mode === "complex",
    cas: mode === "cas",
    numberStyle,
  });
  const source = variableArchive.size ? variableArchive : previous.variables;
  for (const [name, value] of source) {
    const converted = convertForMode(value, mode);
    if (converted !== null) next.variables.set(name, converted);
  }
  const answer = convertForMode(previous.ans, mode);
  next.ans = answer === null ? null : answer;
  next.history = previous.history
    .map((value) => convertForMode(value, mode))
    .filter((value) => value !== null);
  next.casFunctions = mode === "cas" ? (previous.casFunctions ?? new Map()) : new Map();
  next.lastAssignment = previous.lastAssignment;
  next.lastInfo = false;
  session = next;
}

/** Kip çipi: aynı kipe tekrar tıklamak standart kipe döner. */
function setMode(next) {
  mode = mode === next ? "standard" : next;
  rebuildSession();
  persist();
  renderModes();
  clearResultState();
  focusForTyping();
}

// ---------------------------------------------------------------------------
// Gösterim
// ---------------------------------------------------------------------------

function renderAngleToggle() {
  const degrees = session.angleUnit === "degrees";
  angleToggle.textContent = degrees ? "DEG" : "RAD";
  angleToggle.setAttribute("aria-pressed", String(degrees));
  angleToggle.title = degrees ? "Açı birimi: derece" : "Açı birimi: radyan";
}

function renderBasesToggle() {
  basesToggle.setAttribute("aria-pressed", String(showBases));
}

function renderHistory() {
  historyEl.replaceChildren();
  $("historyEmpty").style.display = historyItems.length ? "none" : "";
  for (const item of [...historyItems].reverse()) {
    const li = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    const exprDiv = document.createElement("div");
    exprDiv.className = "h-expr";
    exprDiv.textContent = item.expr;
    const resDiv = document.createElement("div");
    resDiv.className = "h-res";
    resDiv.textContent = item.result;
    button.append(exprDiv, resDiv);
    button.addEventListener("click", () => {
      exprInput.value = item.expr;
      clearResultState();
      if (coarsePointer) {
        placeCaret(item.expr.length);
      } else {
        exprInput.focus();
        exprInput.select();
      }
    });
    li.append(button);
    historyEl.append(li);
  }
}

function renderVars() {
  varsEl.replaceChildren();
  const entries = [...session.variables.entries()].sort(([a], [b]) => a.localeCompare(b));
  $("varsEmpty").style.display = entries.length ? "none" : "";
  $("varsCount").textContent = entries.length ? `(${entries.length})` : "";
  for (const [name, value] of entries) {
    const li = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    let text;
    try { text = formatResult(value); } catch { text = String(value); }
    button.textContent = `${name} = ${text}`;
    button.title = "İfadeye ekle";
    button.addEventListener("click", () => insertText(name));
    li.append(button);
    varsEl.append(li);
  }
}

function renderModes() {
  const chips = { complex: complexToggle, decimal: decimalToggle, cas: casToggle };
  for (const [key, button] of Object.entries(chips)) {
    button.setAttribute("aria-pressed", String(mode === key));
  }
  precisionField.hidden = mode !== "decimal";
  const text = String(precision);
  if (precisionInput.value !== text) precisionInput.value = text;
  if (styleSelect.value !== numberStyle) styleSelect.value = numberStyle;
  bitWidthField.hidden = !showBases;
  const widthText = basesBitWidth === null ? "" : String(basesBitWidth);
  if (bitWidthSelect.value !== widthText) bitWidthSelect.value = widthText;
}

function renderAll() {
  renderAngleToggle();
  renderBasesToggle();
  renderModes();
  renderHistory();
  renderVars();
}

// ---------------------------------------------------------------------------
// Hesaplama
// ---------------------------------------------------------------------------

// Taban gösterimi için bit sınırı: çok büyük tam sayılarda (örn. 10000!)
// onaltılık/ikilik metin yüz binlerce karakter olur ve düzeni bozar. Sınırın
// üzerindeki değerlerde tam metin yerine kısa bir özet gösterilir.
const MAX_BASE_BITS = 256;

function bitLengthOf(value) {
  if (typeof value === "bigint") return (value < 0n ? -value : value).toString(2).length;
  return BigInt(Math.abs(value)).toString(2).length;
}

function showBasesFor(value) {
  if (!showBases || value === null || value === undefined) return "";
  const integral =
    (typeof value === "number" && Number.isInteger(value)) || typeof value === "bigint";
  if (!integral) return "";
  const bits = bitLengthOf(value);
  if (bits > MAX_BASE_BITS) {
    return `${bits} bit: taban gösterimi ${MAX_BASE_BITS} bit üzerinde kısaltıldı`;
  }
  try {
    return formatIntegerBases(value, { bitWidth: basesBitWidth });
  } catch {
    return "";
  }
}

/**
 * Sonuç alanını sıfırlar: sonuç, hata, taban gösterimi ve kopyalanabilir
 * son sonuç metnini temizler (ifade kutusunu dokunmaz). Örnek/geçmiş
 * tıklaması gibi ifade değiştiren yollar tarafından kullanılır, böylece
 * eski sonuç/hata yeni girdiye taşınmaz veya kopyalanamaz.
 */
function clearResultState() {
  resultEl.textContent = "";
  basesEl.textContent = "";
  errorEl.textContent = "";
  lastResultText = "";
  lastValue = null;
  // İfade kutusu dışarıdan değiştiyse (örnek/geçmiş tıklaması, kip değişimi)
  // önizleme yeni girdiye göre yeniden hesaplanır.
  updatePreview();
}

/**
 * Hesaplama alanını tamamen sıfırlar: ifade ile son sonuç alanını birlikte
 * temizler. Her tam temizleme yolu (Esc, temizleme tuşu) burası kullanılır,
 * böylece "temizlenen" bir sonuç kopyalanamaz.
 */
function clearState() {
  exprInput.value = "";
  placeCaret(0);
  clearResultState();
}

// ---------------------------------------------------------------------------
// Canlı önizleme (Enter'a basmadan, oturumu değiştirmeden)
// ---------------------------------------------------------------------------

/**
 * Gerçek oturumun sığ kopyası: aynı kip/ayarlarla yeni bir `Session`, içine
 * değişkenler, `ans`, geçmiş ve CAS fonksiyon/düğüm/varsayım haritalarının
 * kopyaları konur. Önizleme değerlendirmesi bu kopyada çalışır; atama,
 * `ans`/geçmiş kaydı ve fonksiyon tanımı kopyada kalır, gerçek oturum
 * (değişkenler, `ans`, geçmiş, localStorage) hiç değişmez. Python CLI'daki
 * `_NumericPreviewSession`/`_SymbolicPreviewSession` karşılığıdır.
 */
function makePreviewSession() {
  const preview = new Session({
    angleUnit: session.angleUnit,
    precision: session.precision,
    complex: session.complex,
    cas: session.cas,
    numberStyle: session.numberStyle,
  });
  preview.variables = new Map(session.variables);
  preview.ans = session.ans;
  preview.history = session.history.slice();
  if (session.casFunctions) preview.casFunctions = new Map(session.casFunctions);
  if (session.casNodes) preview.casNodes = new Map(session.casNodes);
  if (session.casAssumptions) preview.casAssumptions = new Map(session.casAssumptions);
  return preview;
}

/**
 * İfade otomatik denklem çözümüne mi gider? Python CLI'daki
 * `_preview_solves_equation` ile aynı kural: ilk `=`'in sol tarafı düz bir
 * tanımlayıcı değilse (veya boş/`_` ile başlıyorsa) denklemdir. Denklemler
 * önizlenmez: çözücü her tuşta çalıştırılmaz ve toolbar/result satırı
 * çözülmüş metni göstermek için değildir. `f(x) := …` tanımları da bu
 * kurala düşer (sol taraf `f(x) :` düz ad değildir) ve atlanır.
 */
function previewSolvesEquation(expression) {
  const equals = expression.indexOf("=");
  if (equals < 0) return false;
  const target = expression.slice(0, equals).trim();
  if (!target || target.startsWith("_")) return false;
  return !/^[A-Za-zÀ-ɏµμΜ][A-Za-zÀ-ɏµμΜ0-9̇]*$/u.test(target);
}

/**
 * Geçerli ifadenin önizleme metnini döner; önizlenecek bir şey yoksa `null`.
 * Boş, eksik/geçersiz, `?` sorgusu, denklem, `who`/`del` ifadeleri ve rapor
 * nesneleri önizlenmez (Python CLI'daki `_preview_result` kuralları).
 * Değerlendirme kopya oturumda yapılır, gerçek oturum değişmez.
 */
function previewTextFor(expression) {
  if (!expression.trim()) return null;
  if (expression.length > MAX_EXPRESSION_LENGTH) return null;
  if (expression.trimEnd().endsWith("?")) return null;
  if (previewSolvesEquation(expression)) return null;
  const trimmed = expression.trim();
  const bare = trimmed.endsWith("?") ? trimmed.slice(0, -1).trim() : trimmed;
  if (/^(who|who_ls)$/i.test(bare)) return null;
  if (/^del\s+\S+$/i.test(trimmed)) return null;
  let value;
  try {
    const previewSession = makePreviewSession();
    value = previewSession.evaluate(expression);
    if (previewSession.lastInfo) return null;
  } catch {
    // Yazarken eksik/geçersiz ön ekler normaldir; önizleme gösterilmez.
    return null;
  }
  if (value !== null && typeof value === "object" && value.__calcReport === true) {
    return null;
  }
  try {
    return formatResult(value);
  } catch {
    return null;
  }
}

/** İfade kutusundaki metnin canlı önizlemesini satıra yazar (yoksa temizler). */
function updatePreview() {
  if (!previewEl) return;
  const text = previewTextFor(exprInput.value);
  previewEl.textContent = text === null ? "" : `Önizleme: ${text}`;
}

function calculate() {
  const expr = exprInput.value;
  const namesBefore = new Set(session.variables.keys());
  errorEl.textContent = "";
  basesEl.textContent = "";
  if (!expr.trim()) {
    resultEl.textContent = "";
    lastResultText = "";
    updatePreview();
    return;
  }
  let value;
  try {
    value = session.evaluate(expr);
  } catch (err) {
    // Motor hataları yerelleştirilmiş CalcError iletileridir; beklenmedik
    // iç hatalar ziyaretçiye ham (İngilizce) ileti olarak yansıtılmaz.
    errorEl.textContent = err instanceof CalcError ? err.message : "Geçersiz ifade";
    resultEl.textContent = "";
    lastResultText = "";
    lastValue = null;
    updatePreview();
    return;
  }
  let text;
  try {
    text = formatResult(value);
  } catch (err) {
    errorEl.textContent = err instanceof CalcError ? err.message : "Geçersiz ifade";
    resultEl.textContent = "";
    lastResultText = "";
    lastValue = null;
    updatePreview();
    return;
  }
  if (session.lastInfo) {
    // who/who_ls gibi bilgi sorguları: sonuç gösterilir ama sayısal sonuç
    // değildir. Girdiye zincirlenmez, geçmişe yazılmaz ve taban gösterimi
    // üretilmez; boş liste "(yok)" olarak gösterilir.
    const info = text.trim() ? text : "(yok)";
    resultEl.textContent = info;
    lastResultText = info;
    basesEl.textContent = "";
    lastValue = null;
    renderVars();
    persist();
    updatePreview();
    return;
  }
  const shown = session.lastAssignment ? `${session.lastAssignment} = ${text}` : text;
  resultEl.textContent = shown;
  lastResultText = text;
  lastValue = value;
  basesEl.textContent = showBasesFor(value);
  archiveVariables(namesBefore);
  historyItems.push({ expr: expr.trim(), result: shown });
  if (historyItems.length > 100) historyItems = historyItems.slice(-100);
  persist();
  renderHistory();
  renderVars();
  // Zincirleme hesap için sonuç girdiye konur (ans da oturumda saklıdır).
  exprInput.value = text;
  placeCaret(text.length);
  updatePreview();
  focusForTyping();
}

function insertText(text) {
  syncCaretFromInput();
  const [start, end] = currentSelection();
  exprInput.value = exprInput.value.slice(0, start) + text + exprInput.value.slice(end);
  placeCaret(start + text.length);
  updatePreview();
  focusForTyping();
}

// ---------------------------------------------------------------------------
// Tuş takımı ve fonksiyonlar
// ---------------------------------------------------------------------------

const FUNCTION_BUTTONS = [
  ["sin(", "sin"], ["cos(", "cos"], ["tan(", "tan"],
  ["asin(", "asin"], ["acos(", "acos"], ["atan(", "atan"], ["atan2(", "atan2"],
  ["√(", "√"], ["sqrt(", "sqrt"], ["x²", "²"], ["xʸ", "**"], ["°", "°"],
  ["ln(", "ln"], ["log(", "log"], ["log2(", "log2"], ["eˣ", "exp("],
  ["abs(", "abs"], ["floor(", "floor"], ["ceil(", "ceil"], ["round(", "round"],
  ["min(", "min"], ["max(", "max"], ["gcd(", "gcd"], ["lcm(", "lcm"],
  ["mean(", "mean"], ["median(", "median"], ["ncr(", "ncr"], ["npr(", "npr"],
  ["hypot(", "hypot"], ["sum(", "sum"], ["mod", "%"],
];

const KEYPAD = [
  [{ label: "C", action: "clear", cls: "danger", aria: "Temizle" },
   { label: "⌫", action: "backspace", aria: "Sil" },
   { label: "(", insert: "(" }, { label: ")", insert: ")" },
   { label: "÷", insert: "/", cls: "op" }],
  [{ label: "7", insert: "7" }, { label: "8", insert: "8" }, { label: "9", insert: "9" },
   { label: "%", insert: "%", cls: "op" }, { label: "!", insert: "!", cls: "op" }],
  [{ label: "4", insert: "4" }, { label: "5", insert: "5" }, { label: "6", insert: "6" },
   { label: "×", insert: "*", cls: "op" }, { label: "π", insert: "pi", cls: "op" }],
  [{ label: "1", insert: "1" }, { label: "2", insert: "2" }, { label: "3", insert: "3" },
   { label: "−", insert: "-", cls: "op" }, { label: "e", insert: "e", cls: "op" }],
  [{ label: "0", insert: "0" }, { label: ".", insert: "." }, { label: ",", insert: "," },
   { label: "+", insert: "+", cls: "op" }, { label: "=", action: "equals", cls: "equals", aria: "Hesapla" }],
];

function buildButtons() {
  const funcs = $("funcs");
  for (const [label, insert] of FUNCTION_BUTTONS) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    button.addEventListener("click", () => insertText(insert));
    funcs.append(button);
  }
  const keypad = $("keypad");
  for (const row of KEYPAD.flat()) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = row.label;
    if (row.cls) button.className = row.cls;
    if (row.aria) button.setAttribute("aria-label", row.aria);
    button.addEventListener("click", () => {
      if (row.action === "equals") calculate();
      else if (row.action === "clear") {
        clearState();
        placeCaret(0);
        focusForTyping();
      } else if (row.action === "backspace") {
        syncCaretFromInput();
        const [start, end] = currentSelection();
        if (start === end && start > 0) {
          exprInput.value = exprInput.value.slice(0, start - 1) + exprInput.value.slice(start);
          placeCaret(start - 1);
        } else {
          exprInput.value = exprInput.value.slice(0, start) + exprInput.value.slice(end);
          placeCaret(start);
        }
        updatePreview();
        focusForTyping();
      } else if (row.insert) {
        insertText(row.insert);
      }
    });
    keypad.append(button);
  }
}

const EXAMPLES = [
  "2(3+4)! + sqrt(16)",
  "100 + 10%",
  "sin(90°) + cos(0)",
  "r = 7",
  "pi*r^2",
  "gcd(1071, 462)",
  "mean(12, 7, 5, 9, 21)",
  "2KB + 3MB",
  "to_binary(255)",
  "ans + 1",
];

function buildExamples() {
  for (const example of EXAMPLES) {
    const li = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = example;
    button.addEventListener("click", () => {
      exprInput.value = example;
      clearResultState();
      placeCaret(example.length);
      focusForTyping();
    });
    li.append(button);
    examplesEl.append(li);
  }
}

// ---------------------------------------------------------------------------
// Çevrimdışı araçlar
// ---------------------------------------------------------------------------

function buildToolChips() {
  toolChips.replaceChildren();
  for (const spec of TOOL_SPECS) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = spec.label;
    button.setAttribute("role", "tab");
    button.setAttribute("aria-selected", String(spec.id === activeToolId));
    button.addEventListener("click", () => {
      activeToolId = spec.id;
      for (const child of toolChips.children) child.setAttribute("aria-selected", "false");
      button.setAttribute("aria-selected", "true");
      toolHint.textContent = spec.hint;
      renderToolForm();
      toolResult.replaceChildren();
    });
    toolChips.append(button);
  }
  const active = TOOL_SPECS.find((spec) => spec.id === activeToolId) ?? TOOL_SPECS[0];
  toolHint.textContent = active.hint;
}

// Aktif aracın alan girdileri: form yeniden kurulduğunda sıfırlanır.
const toolInputs = new Map();

function renderToolForm() {
  const spec = TOOL_SPECS.find((item) => item.id === activeToolId) ?? TOOL_SPECS[0];
  toolForm.replaceChildren();
  toolInputs.clear();
  for (const field of spec.fields) {
    const label = document.createElement("label");
    const id = `tool-${spec.id}-${field.key}`;
    if (field.type === "checkbox") {
      label.className = "check";
      const input = document.createElement("input");
      input.type = "checkbox";
      input.id = id;
      input.checked = Boolean(field.default);
      toolInputs.set(field.key, input);
      const caption = document.createElement("span");
      caption.textContent = field.label;
      label.append(input, caption);
      toolForm.append(label);
      continue;
    }
    const caption = document.createElement("span");
    caption.textContent = field.label;
    label.append(caption);
    if (field.type === "select") {
      const select = document.createElement("select");
      select.id = id;
      toolInputs.set(field.key, select);
      for (const [value, text] of field.options) {
        const option = document.createElement("option");
        option.value = value;
        option.textContent = text;
        option.selected = value === field.default;
        select.append(option);
      }
      label.append(select);
    } else {
      const input = document.createElement("input");
      input.id = id;
      input.type = field.type === "int" || field.type === "number" ? "number" : field.type;
      input.value = String(field.default ?? "");
      input.step = field.type === "int" ? "1" : "any";
      toolInputs.set(field.key, input);
      label.append(input);
    }
    toolForm.append(label);
  }
  const submit = document.createElement("button");
  submit.type = "submit";
  submit.textContent = "Hesapla";
  toolForm.append(submit);
}

function collectToolValues(spec) {
  const values = {};
  for (const field of spec.fields) {
    const element = toolInputs.get(field.key) ?? $(`tool-${spec.id}-${field.key}`);
    if (!element) continue;
    values[field.key] = field.type === "checkbox" ? Boolean(element.checked) : element.value;
  }
  return values;
}

function runActiveTool(event) {
  if (event && typeof event.preventDefault === "function") event.preventDefault();
  const spec = TOOL_SPECS.find((item) => item.id === activeToolId) ?? TOOL_SPECS[0];
  toolResult.replaceChildren();
  let result;
  try {
    result = runTool(spec.id, collectToolValues(spec));
  } catch (err) {
    const note = document.createElement("p");
    note.className = "tool-error";
    note.textContent = err instanceof CalcError ? err.message : "Hesap yapılamadı";
    toolResult.append(note);
    return;
  }
  const list = document.createElement("dl");
  list.className = "rows";
  for (const [label, value] of result.rows) {
    const wrapper = document.createElement("div");
    const term = document.createElement("dt");
    term.textContent = label;
    const detail = document.createElement("dd");
    detail.textContent = value;
    wrapper.append(term, detail);
    list.append(wrapper);
  }
  toolResult.append(list);
  if (!result.table) return;
  const wrap = document.createElement("div");
  wrap.className = "table-wrap";
  const table = document.createElement("table");
  const head = document.createElement("thead");
  const headRow = document.createElement("tr");
  for (const column of result.table.columns) {
    const cell = document.createElement("th");
    cell.textContent = column;
    headRow.append(cell);
  }
  head.append(headRow);
  table.append(head);
  const body = document.createElement("tbody");
  for (const row of result.table.rows) {
    const tableRow = document.createElement("tr");
    for (const value of row) {
      const cell = document.createElement("td");
      cell.textContent = value;
      tableRow.append(cell);
    }
    body.append(tableRow);
  }
  table.append(body);
  wrap.append(table);
  toolResult.append(wrap);
}

// ---------------------------------------------------------------------------
// Olaylar ve başlatma
// ---------------------------------------------------------------------------

exprInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    calculate();
  } else if (event.key === "Escape") {
    clearState();
    focusForTyping();
  }
});

// İfade kutusu odaktayken imleç konumu izlenir; böylece odak başka bir yere
// geçtiğinde (ör. tuş takımı) metin doğru yerden eklenir/silinir.
for (const type of ["focus", "click", "keyup", "input"]) {
  exprInput.addEventListener(type, syncCaretFromInput);
}

// Canlı önizleme: yazıldıkça (Enter'a basmadan) geçerli ifadenin sonucu
// satırda görünür; oturum değişmez (bkz. makePreviewSession).
exprInput.addEventListener("input", updatePreview);

angleToggle.addEventListener("click", () => {
  session.angleUnit = session.angleUnit === "degrees" ? "radians" : "degrees";
  persist();
  renderAngleToggle();
  updatePreview();
});

complexToggle.addEventListener("click", () => setMode("complex"));
decimalToggle.addEventListener("click", () => setMode("decimal"));
casToggle.addEventListener("click", () => setMode("cas"));

precisionInput.addEventListener("change", () => {
  try {
    precision = validatePrecisionOption(Number(precisionInput.value));
    precisionInput.value = String(precision);
    errorEl.textContent = "";
    if (mode === "decimal") rebuildSession();
    persist();
    updatePreview();
  } catch (err) {
    precisionInput.value = String(precision);
    errorEl.textContent = err instanceof CalcError ? err.message : "Geçersiz basamak sayısı";
  }
});

styleSelect.addEventListener("change", () => {
  try {
    numberStyle = validateNumberStyle(styleSelect.value);
    styleSelect.value = numberStyle;
    errorEl.textContent = "";
    rebuildSession();
    persist();
    updatePreview();
  } catch (err) {
    styleSelect.value = numberStyle;
    errorEl.textContent = err instanceof CalcError ? err.message : "Geçersiz sayı biçimi";
  }
});

bitWidthSelect.addEventListener("change", () => {
  const parsed = bitWidthSelect.value === "" ? null : Number(bitWidthSelect.value);
  basesBitWidth = [8, 16, 32, 64].includes(parsed) ? parsed : null;
  bitWidthSelect.value = basesBitWidth === null ? "" : String(basesBitWidth);
  persist();
  basesEl.textContent = showBasesFor(lastValue);
});

toolForm.addEventListener("submit", runActiveTool);

basesToggle.addEventListener("click", () => {
  showBases = !showBases;
  persist();
  renderBasesToggle();
  renderModes();
  // Geçerli sonucun taban gösterimi hemen tazelenir; yeniden hesaplama
  // gerekmez ve sonuç yoksa alan boş kalır.
  basesEl.textContent = showBasesFor(lastValue);
});

$("copyBtn").addEventListener("click", async () => {
  const text = lastResultText || resultEl.textContent;
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
    $("copyBtn").textContent = "Kopyalandı ✓";
    setTimeout(() => { $("copyBtn").textContent = "Kopyala"; }, 1500);
  } catch {
    // Pano erişilemezse sessizce geç.
  }
});

// ---------------------------------------------------------------------------
// Özellikler ve kullanım kılavuzu
// ---------------------------------------------------------------------------

function setGuideOpen(open) {
  guideEl.hidden = !open;
  guideToggle.textContent = open ? "Kılavuzu gizle" : "Kılavuz";
  guideToggle.setAttribute("aria-expanded", String(open));
}

guideToggle.addEventListener("click", () => {
  const open = guideEl.hidden;
  setGuideOpen(open);
  if (open && typeof guideEl.scrollIntoView === "function") {
    guideEl.scrollIntoView({ behavior: "smooth", block: "start" });
  }
});

// Kılavuzdaki örnek ifadelere (data-expr) tıklanınca ifade kutusuna eklenir.
guideEl.addEventListener("click", (event) => {
  const target = event.target && typeof event.target.closest === "function"
    ? event.target.closest("[data-expr]")
    : null;
  if (!target) return;
  const expr = target.getAttribute("data-expr");
  if (expr) insertText(expr);
});

setGuideOpen(true);
restore();
buildButtons();
buildExamples();
buildToolChips();
renderToolForm();
renderAll();
updatePreview();
focusForTyping();
