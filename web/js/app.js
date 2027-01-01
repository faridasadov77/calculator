/**
 * Web arayüzü: motoru (engine.js) bir oturum olarak sarar, tuş takımı ve
 * geçmiş/değişken panellerini bağlar. Oturum durumu localStorage'da saklanır.
 */
import { Session, formatResult, formatIntegerBases } from "./engine.js";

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

// ---------------------------------------------------------------------------
// Oturum ve kalıcılık
// ---------------------------------------------------------------------------

function encodeValue(value) {
  if (typeof value === "bigint") return { t: "bi", v: value.toString() };
  if (typeof value === "string") return { t: "s", v: value };
  if (typeof value === "number") return { t: "n", v };
  return { t: "n", v: 0 };
}

function decodeValue(entry) {
  if (!entry || typeof entry !== "object") return 0;
  if (entry.t === "bi") return BigInt(entry.v);
  if (entry.t === "s") return String(entry.v);
  return Number(entry.v);
}

let session = new Session();
let historyItems = []; // [{expr, result}]
let showBases = false;
let lastResultText = "";

function persist() {
  try {
    const data = {
      angleUnit: session.angleUnit,
      variables: [...session.variables.entries()].map(([k, v]) => [k, encodeValue(v)]),
      ans: session.ans === null ? null : encodeValue(session.ans),
      historyValues: session.history.map(encodeValue),
      historyItems: historyItems.slice(-100),
      showBases,
    };
    localStorage.setItem(STORAGE_KEY, JSON.stringify(data));
  } catch {
    // localStorage kullanılamıyorsa oturum bellek içinde devam eder.
  }
}

function restore() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return;
    const data = JSON.parse(raw);
    session = new Session({ angleUnit: data.angleUnit === "degrees" ? "degrees" : "radians" });
    for (const [name, entry] of data.variables ?? []) {
      session.variables.set(name, decodeValue(entry));
    }
    session.ans = data.ans === null || data.ans === undefined ? null : decodeValue(data.ans);
    session.history = (data.historyValues ?? []).map(decodeValue);
    historyItems = Array.isArray(data.historyItems) ? data.historyItems : [];
    showBases = Boolean(data.showBases);
  } catch {
    session = new Session();
    historyItems = [];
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
    errorEl.textContent = err?.message ?? String(err);
    resultEl.textContent = "";
    lastResultText = "";
    return;
  }
  let text;
  try {
    text = formatResult(value);
  } catch (err) {
    errorEl.textContent = err?.message ?? String(err);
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

restore();
buildButtons();
buildExamples();
renderAll();
exprInput.focus();
