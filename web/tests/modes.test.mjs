// Kip çipleri, hassasiyet kutusu ve çevrimdışı araç panelinin arayüz
// bağlantısı: sahte DOM + sahte localStorage ile gerçek app.js yüklenir.
// Amaç, motor testlerinin görmediği kablolamayı (çip → oturum, form → araç,
// araç → tablo, kalıcılık) doğrulamaktır.
// Çalıştırma: `node --test web/tests/modes.test.mjs`
import { test } from "node:test";
import assert from "node:assert/strict";

const STORAGE_KEY = "faridasadov-calculator-web-v1";

class FakeElement {
  constructor(tagName = "div") {
    this.tagName = String(tagName).toUpperCase();
    this.children = [];
    this.style = {};
    this.attributes = {};
    this.listeners = {};
    this._text = "";
    this.value = "";
    this.checked = false;
    this.hidden = false;
    this.id = "";
    this.selectionStart = 0;
    this.selectionEnd = 0;
  }

  set textContent(value) {
    this._text = String(value);
    this.children = [];
  }

  get textContent() {
    return this.children.length ? this.children.map((child) => child.textContent).join("") : this._text;
  }

  append(...nodes) {
    this.children.push(...nodes);
  }

  replaceChildren(...nodes) {
    this.children = [...nodes];
    this._text = "";
  }

  setAttribute(name, value) {
    this.attributes[name] = String(value);
  }

  getAttribute(name) {
    return name in this.attributes ? this.attributes[name] : null;
  }

  addEventListener(type, handler) {
    (this.listeners[type] ??= []).push(handler);
  }

  dispatch(type, event = {}) {
    for (const handler of this.listeners[type] ?? []) handler(event);
  }

  focus() {}

  select() {
    this.selectionStart = 0;
    this.selectionEnd = this.value.length;
  }

  setSelectionRange(start, end) {
    this.selectionStart = start;
    this.selectionEnd = end;
  }
}

let scenario = 0;

async function loadApp(storage) {
  const registry = new Map();
  const byId = (id) => {
    if (!registry.has(id)) registry.set(id, new FakeElement(id === "expr" ? "input" : "div"));
    return registry.get(id);
  };
  globalThis.document = { getElementById: byId, createElement: (tag) => new FakeElement(tag) };
  globalThis.localStorage = storage;
  await import(`../js/app.js?modes=${++scenario}`);
  return byId;
}

function memoryStorage() {
  const map = new Map();
  return {
    map,
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => map.set(key, String(value)),
    removeItem: (key) => map.delete(key),
  };
}

function press(dom, expr) {
  const input = dom("expr");
  input.value = expr;
  input.dispatch("keydown", { key: "Enter", preventDefault() {} });
  return { result: dom("result").textContent, error: dom("error").textContent };
}

function toolField(form, toolId, key) {
  for (const label of form.children) {
    for (const child of label.children) {
      if (child.id === `tool-${toolId}-${key}`) return child;
    }
  }
  throw new Error(`araç alanı bulunamadı: ${toolId}.${key}`);
}

test("kip çipleri birbirini dışlar ve hassasiyet kutusu yalnızca ondalıkta görünür", async () => {
  const dom = await loadApp(memoryStorage());
  const cas = dom("casToggle");
  const decimal = dom("decimalToggle");
  const complex = dom("complexToggle");

  assert.equal(cas.getAttribute("aria-pressed"), "false");
  assert.equal(dom("precisionField").hidden, true);

  cas.dispatch("click");
  assert.equal(cas.getAttribute("aria-pressed"), "true");
  assert.equal(decimal.getAttribute("aria-pressed"), "false");
  assert.deepEqual(press(dom, "x^2 - 5*x + 6 = 0"), { result: "[2, 3]", error: "" });

  decimal.dispatch("click");
  assert.equal(decimal.getAttribute("aria-pressed"), "true");
  assert.equal(cas.getAttribute("aria-pressed"), "false");
  assert.equal(dom("precisionField").hidden, false);
  // Varsayılan 50 basamak: 1/3 elli adet 3 basamağıyla yazılır.
  assert.deepEqual(press(dom, "1/3"), { result: `0.${"3".repeat(50)}`, error: "" });

  complex.dispatch("click");
  assert.equal(complex.getAttribute("aria-pressed"), "true");
  assert.equal(decimal.getAttribute("aria-pressed"), "false");
  assert.equal(dom("precisionField").hidden, true);
  assert.deepEqual(press(dom, "(1+2i)^2"), { result: "-3+4i", error: "" });

  // Aynı çipe tekrar tıklamak standart kipe döner.
  complex.dispatch("click");
  assert.equal(complex.getAttribute("aria-pressed"), "false");
  assert.deepEqual(press(dom, "1 km to mi").result.startsWith("0.62137119"), true);
});

test("hassasiyet kutusu 2–1000 aralığını doğrular ve geçersiz değeri geri alır", async () => {
  const dom = await loadApp(memoryStorage());
  dom("decimalToggle").dispatch("click");
  const input = dom("precisionInput");

  input.value = "10";
  input.dispatch("change");
  assert.deepEqual(press(dom, "1/3"), { result: "0.3333333333", error: "" });

  input.value = "1";
  input.dispatch("change");
  assert.equal(input.value, "10");
  assert.match(dom("error").textContent, /2 ile 1000/);

  input.value = "1001";
  input.dispatch("change");
  assert.equal(input.value, "10");

  input.value = "2";
  input.dispatch("change");
  assert.deepEqual(press(dom, "2/3"), { result: "0.67", error: "" });
});

test("kip değişimi uyumlu değerleri korur, uyumsuz olanları düşürür", async () => {
  const storage = memoryStorage();
  const dom = await loadApp(storage);

  press(dom, "a = 7");
  press(dom, "b = 2.5");
  dom("casToggle").dispatch("click");
  // CAS kipinde sayılar sembolik metne çevrilir: `a` 7 olarak çözülür.
  assert.deepEqual(press(dom, "a + 1"), { result: "8", error: "" });

  dom("decimalToggle").dispatch("click");
  // Ondalık kipine sayısal değerler Decimal olarak taşınır.
  assert.deepEqual(press(dom, "b * 2"), { result: "5", error: "" });
  assert.deepEqual(press(dom, "a + 1"), { result: "8", error: "" });

  // `del` ile silinen ad arşivden de düşer: sonraki kip geçişinde geri gelmez.
  press(dom, "del a");
  dom("casToggle").dispatch("click");
  dom("decimalToggle").dispatch("click");
  assert.deepEqual(press(dom, "a + 1"), { result: "", error: "Bilinmeyen fonksiyon veya sabit: 'a'" });
});

test("araç paneli: şemadan form kurulur, sonuç satırları ve ödeme planı çizilir", async () => {
  const dom = await loadApp(memoryStorage());
  const form = dom("toolForm");
  const chips = dom("toolChips");

  assert.equal(chips.children.length >= 15, true);
  assert.equal(chips.children[0].getAttribute("aria-selected"), "true");
  // Kredi aracı: 5 alan + gönder düğmesi.
  assert.equal(form.children.length, 6);

  toolField(form, "loan", "principal").value = "100000";
  toolField(form, "loan", "annual_rate_percent").value = "12";
  toolField(form, "loan", "term_months").value = "24";
  toolField(form, "loan", "schedule").checked = true;
  form.dispatch("submit", { preventDefault() {} });

  const out = dom("toolResult");
  const rows = out.children[0];
  const rendered = rows.children.map((row) => row.children.map((cell) => cell.textContent));
  const asObject = Object.fromEntries(rendered);
  assert.equal(asObject["Aylık taksit"], "4707.35");
  assert.equal(asObject["Toplam ödeme"], "112976.34");
  assert.equal(asObject["Yapılan ödeme sayısı"], "24");

  const table = out.children[1].children[0];
  const body = table.children[1];
  assert.equal(body.children.length, 24);
  assert.deepEqual(
    body.children[0].children.map((cell) => cell.textContent),
    ["1", "4707.35", "3707.35", "1000.00", "96292.65"],
  );

  // Hatalı girdi kırmızı not olarak gösterilir, tablo çizilmez.
  toolField(form, "loan", "principal").value = "0";
  form.dispatch("submit", { preventDefault() {} });
  assert.equal(out.children.length, 1);
  assert.match(out.children[0].textContent, /principal/);
});

test("araç seçimi formu değiştirir ve önceki sonucu temizler", async () => {
  const dom = await loadApp(memoryStorage());
  const chips = dom("toolChips");
  const form = dom("toolForm");

  const bmiChip = chips.children.find((child) => child.textContent === "Vücut kitle indeksi");
  bmiChip.dispatch("click");
  assert.equal(bmiChip.getAttribute("aria-selected"), "true");
  assert.equal(chips.children[0].getAttribute("aria-selected"), "false");
  // VKİ aracının iki alanı + gönder düğmesi.
  assert.equal(form.children.length, 3);

  toolField(form, "bmi", "weight_kg").value = "70";
  toolField(form, "bmi", "height_m").value = "1.75";
  form.dispatch("submit", { preventDefault() {} });
  const rendered = dom("toolResult").children[0].children
    .map((row) => row.children.map((cell) => cell.textContent));
  const asObject = Object.fromEntries(rendered);
  assert.equal(asObject["VKİ"], "22.86");
  assert.equal(asObject["Kategori"], "normal");
});

test("kip ve basamak localStorage'a yazılır ve geri yüklenir", async () => {
  const storage = memoryStorage();
  const dom = await loadApp(storage);
  dom("decimalToggle").dispatch("click");
  dom("precisionInput").value = "12";
  dom("precisionInput").dispatch("change");
  press(dom, "1/7");

  const saved = JSON.parse(storage.map.get(STORAGE_KEY));
  assert.equal(saved.mode, "decimal");
  assert.equal(saved.precision, 12);

  // Yeni bir sayfa yüklemesi aynı depolamayla aynı kipi geri yükler.
  const reloaded = await loadApp(storage);
  assert.equal(reloaded("decimalToggle").getAttribute("aria-pressed"), "true");
  assert.equal(reloaded("precisionField").hidden, false);
  assert.equal(reloaded("precisionInput").value, "12");
  assert.deepEqual(press(reloaded, "1/7").result, "0.142857142857");
});

test("sayı biçimi seçimi oturumu yeniler, saklanır ve geri yüklenir", async () => {
  const storage = memoryStorage();
  const dom = await loadApp(storage);
  assert.equal(dom("styleSelect").value, "point");

  dom("styleSelect").value = "comma";
  dom("styleSelect").dispatch("change");
  assert.equal(press(dom, "1,5").result, "1.5");
  assert.equal(press(dom, "max(1;2)").result, "2");

  const saved = JSON.parse(storage.map.get(STORAGE_KEY));
  assert.equal(saved.numberStyle, "comma");

  const reloaded = await loadApp(storage);
  assert.equal(reloaded("styleSelect").value, "comma");
  assert.equal(press(reloaded, "2,5").result, "2.5");
});

test("geçersiz sayı biçimi hatası gösterilir ve seçim geri alınır", async () => {
  const dom = await loadApp(memoryStorage());
  dom("styleSelect").value = "nokta";
  dom("styleSelect").dispatch("change");
  assert.equal(dom("styleSelect").value, "point");
  assert.notEqual(dom("error").textContent, "");
});

test("bit genişliği seçimi taban gösterimini doldurur ve saklanır", async () => {
  const storage = memoryStorage();
  const dom = await loadApp(storage);
  assert.equal(dom("bitWidthField").hidden, true);

  dom("basesToggle").dispatch("click");
  assert.equal(dom("bitWidthField").hidden, false);
  press(dom, "255");
  const unpadded = dom("bases").textContent;
  assert.ok(unpadded.includes("11111111"), unpadded);

  dom("bitWidthSelect").value = "8";
  dom("bitWidthSelect").dispatch("change");
  const padded = dom("bases").textContent;
  assert.ok(padded.includes("11111111"), padded);
  press(dom, "5");
  const five = dom("bases").textContent;
  assert.ok(five.includes("00000101"), five);

  const saved = JSON.parse(storage.map.get(STORAGE_KEY));
  assert.equal(saved.basesBitWidth, 8);

  const reloaded = await loadApp(storage);
  assert.equal(reloaded("bitWidthSelect").value, "8");
  press(reloaded, "5");
  assert.ok(reloaded("bases").textContent.includes("00000101"), reloaded("bases").textContent);
});
