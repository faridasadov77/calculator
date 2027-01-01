/**
 * Web arayüzü: motoru (engine.js) bir oturum olarak sarar, tuş takımı ve
 * geçmiş/değişken panellerini bağlar. Oturum durumu localStorage'da saklanır.
 */
import {
  Session, formatResult, formatIntegerBases, FUNCTIONS, CONSTANTS, CalcError,
} from "./engine.js";

const STORAGE_KEY = "faridasadov-calculator-web-v1";

const $ = (id) => document.getElementById(id);
const exprInput = $("expr");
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
    const restored = new Session({
      angleUnit: data.angleUnit === "degrees" ? "degrees" : "radians",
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
    session = new Session();
    historyItems = [];
    showBases = false;
  }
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
      exprInput.focus();
      exprInput.select();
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

function renderAll() {
  renderAngleToggle();
  renderBasesToggle();
  renderHistory();
  renderVars();
}

// ---------------------------------------------------------------------------
// Hesaplama
// ---------------------------------------------------------------------------

function showBasesFor(value) {
  if (!showBases) return "";
  const integral =
    (typeof value === "number" && Number.isInteger(value)) || typeof value === "bigint";
  if (!integral) return "";
  try {
    return formatIntegerBases(value);
  } catch {
    return "";
  }
}

function calculate() {
  const expr = exprInput.value;
  errorEl.textContent = "";
  basesEl.textContent = "";
  if (!expr.trim()) {
    resultEl.textContent = "";
    lastResultText = "";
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
    return;
  }
  let text;
  try {
    text = formatResult(value);
  } catch (err) {
    errorEl.textContent = err instanceof CalcError ? err.message : "Geçersiz ifade";
    resultEl.textContent = "";
    lastResultText = "";
    return;
  }
  const shown = session.lastAssignment ? `${session.lastAssignment} = ${text}` : text;
  resultEl.textContent = shown;
  lastResultText = text;
  basesEl.textContent = showBasesFor(value);
  historyItems.push({ expr: expr.trim(), result: shown });
  if (historyItems.length > 100) historyItems = historyItems.slice(-100);
  persist();
  renderHistory();
  renderVars();
  // Zincirleme hesap için sonuç girdiye konur (ans da oturumda saklıdır).
  exprInput.value = text;
  exprInput.focus();
  exprInput.setSelectionRange(text.length, text.length);
}

function insertText(text) {
  const start = exprInput.selectionStart ?? exprInput.value.length;
  const end = exprInput.selectionEnd ?? exprInput.value.length;
  exprInput.value = exprInput.value.slice(0, start) + text + exprInput.value.slice(end);
  const caret = start + text.length;
  exprInput.focus();
  exprInput.setSelectionRange(caret, caret);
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
        exprInput.value = "";
        resultEl.textContent = "";
        basesEl.textContent = "";
        errorEl.textContent = "";
        lastResultText = "";
        exprInput.focus();
      } else if (row.action === "backspace") {
        const start = exprInput.selectionStart ?? exprInput.value.length;
        const end = exprInput.selectionEnd ?? exprInput.value.length;
        if (start === end && start > 0) {
          exprInput.value = exprInput.value.slice(0, start - 1) + exprInput.value.slice(start);
          exprInput.setSelectionRange(start - 1, start - 1);
        } else {
          exprInput.value = exprInput.value.slice(0, start) + exprInput.value.slice(end);
          exprInput.setSelectionRange(start, start);
        }
        exprInput.focus();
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
      exprInput.focus();
    });
    li.append(button);
    examplesEl.append(li);
  }
}

// ---------------------------------------------------------------------------
// Olaylar ve başlatma
// ---------------------------------------------------------------------------

exprInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    calculate();
  } else if (event.key === "Escape") {
    exprInput.value = "";
    resultEl.textContent = "";
    basesEl.textContent = "";
    errorEl.textContent = "";
    exprInput.focus();
  }
});

angleToggle.addEventListener("click", () => {
  session.angleUnit = session.angleUnit === "degrees" ? "radians" : "degrees";
  persist();
  renderAngleToggle();
});

basesToggle.addEventListener("click", () => {
  showBases = !showBases;
  persist();
  renderBasesToggle();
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
renderAll();
exprInput.focus();
