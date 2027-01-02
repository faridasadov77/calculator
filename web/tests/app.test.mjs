// app.js arayüz testleri: sahte DOM + sahte localStorage ile gerçek modül
// yüklenir; hesaplama, `del`, bozuk/taşan kalıcılık kaydı geri yükleme ve
// kota aşımında yedek saklama yolları doğrulanır.
// Çalıştırma: `node --test web/tests/app.test.mjs`
import { test } from "node:test";
import assert from "node:assert/strict";
import { evaluateExpression } from "../js/engine.js";

const STORAGE_KEY = "faridasadov-calculator-web-v1";

class FakeElement {
  constructor(tagName = "div") {
    this.tagName = tagName.toUpperCase();
    this.children = [];
    this.style = {};
    this.attributes = {};
    this.listeners = {};
    this._text = "";
    this.value = "";
    this.selectionStart = 0;
    this.selectionEnd = 0;
  }

  set textContent(value) {
    this._text = String(value);
    this.children = [];
  }

  get textContent() {
    if (this.children.length) {
      return this.children.map((child) => child.textContent).join("");
    }
    return this._text;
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

  focus() {
    // Gerçek tarayıcıda odak, sanal klavyeyi açan ve sayfayı kaydıran
    // eylemdir; testlerde çağrı sayısı izlenir.
    if (globalThis.document) globalThis.document.activeElement = this;
    this.focusCount = (this.focusCount ?? 0) + 1;
  }

  select() {
    this.selectionStart = 0;
    this.selectionEnd = this.value.length;
  }

  setSelectionRange(start, end) {
    this.selectionStart = start;
    this.selectionEnd = end;
  }
}

class FakeStorage {
  constructor() {
    this.map = new Map();
    this.limit = Infinity;
  }

  getItem(key) {
    return this.map.has(key) ? this.map.get(key) : null;
  }

  setItem(key, value) {
    const text = String(value);
    if (text.length > this.limit) {
      const error = new Error("quota exceeded");
      error.name = "QuotaExceededError";
      throw error;
    }
    this.map.set(key, text);
  }

  removeItem(key) {
    this.map.delete(key);
  }
}

let scenarioCounter = 0;

async function loadApp(storage) {
  const registry = new Map();
  const byId = (id) => {
    if (!registry.has(id)) registry.set(id, new FakeElement(id === "expr" ? "input" : "div"));
    return registry.get(id);
  };
  globalThis.document = {
    getElementById: byId,
    createElement: (tag) => new FakeElement(tag),
  };
  globalThis.localStorage = storage;
  // Sorgu dizesi her senaryoda modülün yeniden çalışmasını sağlar.
  await import(`../js/app.js?scenario=${++scenarioCounter}`);
  return { byId };
}

function pressEnter(dom, expr) {
  const input = dom.byId("expr");
  input.value = expr;
  input.selectionStart = expr.length;
  input.selectionEnd = expr.length;
  input.dispatch("keydown", { key: "Enter", preventDefault() {} });
}

function pressEnterOnCurrentInput(dom) {
  dom.byId("expr").dispatch("keydown", { key: "Enter", preventDefault() {} });
}

function typeInput(dom, expr) {
  const input = dom.byId("expr");
  input.value = expr;
  input.selectionStart = expr.length;
  input.selectionEnd = expr.length;
  input.dispatch("input");
}

test("hesaplama geçmişi ve değişkenleri günceller; del paneli tazeler", async () => {
  const storage = new FakeStorage();
  const dom = await loadApp(storage);

  pressEnter(dom, "x = 5");
  assert.equal(dom.byId("result").textContent, "x = 5");
  assert.equal(dom.byId("error").textContent, "");
  assert.equal(dom.byId("vars").children.length, 1);
  assert.equal(dom.byId("vars").children[0].textContent, "x = 5");
  assert.equal(dom.byId("history").children.length, 1);
  assert.equal(dom.byId("expr").value, "5"); // sonuç zincirleme için girdide

  pressEnter(dom, "del x");
  assert.equal(dom.byId("result").textContent, "5");
  assert.equal(dom.byId("error").textContent, "");
  assert.equal(dom.byId("vars").children.length, 0);
  assert.equal(dom.byId("varsEmpty").style.display, "");

  const stored = JSON.parse(storage.getItem(STORAGE_KEY));
  assert.deepEqual(stored.variables, []);
  assert.deepEqual(stored.ans, { t: "n", v: 5 });

  pressEnter(dom, "x");
  assert.match(dom.byId("error").textContent, /Bilinmeyen/);
  assert.equal(dom.byId("result").textContent, "");
});

test("negatif to_binary sonucu zincirlenerek yeniden hesaplanabilir", async () => {
  const dom = await loadApp(new FakeStorage());
  pressEnter(dom, "to_binary(-5)");
  assert.equal(dom.byId("result").textContent, "-0b101");
  assert.equal(dom.byId("expr").value, "-0b101");
  pressEnterOnCurrentInput(dom);
  assert.equal(dom.byId("result").textContent, "-5");
});

test("büyük BigInt sonucu zincirlenerek yeniden hesaplanabilir", async () => {
  const dom = await loadApp(new FakeStorage());
  pressEnter(dom, "171!");
  const text = dom.byId("result").textContent;
  assert.match(text, /e\+309$/);
  assert.equal(dom.byId("expr").value, text);
  pressEnterOnCurrentInput(dom);
  assert.equal(dom.byId("result").textContent, text);
});

test("Esc temizledikten sonra Kopya eski sonucunu kopyalamaz", async () => {
  const dom = await loadApp(new FakeStorage());
  pressEnter(dom, "2 + 3");
  assert.equal(dom.byId("result").textContent, "5");

  // Sahte pano: yazılacak metin kaydedilir. `navigator` Node'da yalnızca
  // okuma dahilindeki bir özellik olduğundan defineProperty kullanılır.
  let copied = null;
  const fakeNavigator = {
    clipboard: { writeText: async (text) => { copied = text; } },
  };
  const originalDescriptor = Object.getOwnPropertyDescriptor(globalThis, "navigator");
  Object.defineProperty(globalThis, "navigator", {
    value: fakeNavigator,
    configurable: true,
    writable: true,
  });
  try {
    dom.byId("expr").dispatch("keydown", { key: "Escape", preventDefault() {} });
    assert.equal(dom.byId("result").textContent, "");
    assert.equal(dom.byId("error").textContent, "");
    dom.byId("copyBtn").dispatch("click");
    // Kopya işlemi async; bir mikrotask beklenir.
    await Promise.resolve();
    await Promise.resolve();
    assert.equal(copied, null, "temiz durumda panoya hiçbir şey yazılmadı");
  } finally {
    if (originalDescriptor) {
      Object.defineProperty(globalThis, "navigator", originalDescriptor);
    } else {
      delete globalThis.navigator;
    }
  }
});

test("hata durumunda örnek tıklama eski hatayı temizler", async () => {
  const dom = await loadApp(new FakeStorage());
  pressEnter(dom, "bilinmeyen(1)");
  assert.match(dom.byId("error").textContent, /Bilinmeyen/);

  const exampleButton = dom.byId("examples").children[0].children[0];
  exampleButton.dispatch("click");
  assert.equal(dom.byId("expr").value, "2(3+4)! + sqrt(16)");
  assert.equal(dom.byId("error").textContent, "");
  assert.equal(dom.byId("result").textContent, "");
});

test("hata durumunda geçmiş tıklama eski hatayı temizler", async () => {
  const dom = await loadApp(new FakeStorage());
  pressEnter(dom, "2 + 3");
  assert.equal(dom.byId("result").textContent, "5");
  pressEnter(dom, "bilinmeyen(1)");
  assert.match(dom.byId("error").textContent, /Bilinmeyen/);

  const historyButton = dom.byId("history").children[0].children[0];
  historyButton.dispatch("click");
  assert.equal(dom.byId("expr").value, "2 + 3");
  assert.equal(dom.byId("error").textContent, "");
  assert.equal(dom.byId("result").textContent, "");
});

test("taban anahtarı geçerli sonucu yeniden hesaplamadan tazeler", async () => {
  const dom = await loadApp(new FakeStorage());
  pressEnter(dom, "255");
  assert.equal(dom.byId("result").textContent, "255");
  assert.equal(dom.byId("bases").textContent, "");

  dom.byId("basesToggle").dispatch("click");
  assert.equal(dom.byId("bases").textContent, "255 = 0xff = 0b11111111");
  assert.equal(dom.byId("result").textContent, "255"); // sonuç yeniden hesaplanmadı

  dom.byId("basesToggle").dispatch("click");
  assert.equal(dom.byId("bases").textContent, "");
});

test("çok büyük tam sayılarda taban gösterimi kısaltılır", async () => {
  const dom = await loadApp(new FakeStorage());
  pressEnter(dom, "10000!");
  dom.byId("basesToggle").dispatch("click");
  const bases = dom.byId("bases").textContent;
  assert.equal(bases, "118459 bit: taban gösterimi 256 bit üzerinde kısaltıldı");
  assert.ok(bases.length < 200, "DOM'a yüz binlerce karakter yazılmaz");
});

test("küçük tam sayılarda taban gösterimi kısaltılmaz", async () => {
  const dom = await loadApp(new FakeStorage());
  pressEnter(dom, "20!");
  dom.byId("basesToggle").dispatch("click");
  const bases = dom.byId("bases").textContent;
  assert.match(bases, /^2432902008176640000 = 0x/);
});

test("boş oturumda who bilgi gösterir, zincirlemez ve geçmişe yazmaz", async () => {
  const dom = await loadApp(new FakeStorage());
  pressEnter(dom, "who");
  assert.equal(dom.byId("result").textContent, "(yok)");
  assert.equal(dom.byId("error").textContent, "");
  assert.equal(dom.byId("history").children.length, 0);
  // Bilgi sorgusu girdiye zincirlenmez, yazılan komut korunur.
  assert.equal(dom.byId("expr").value, "who");
  assert.equal(dom.byId("bases").textContent, "");
});

test("dolu oturumda who yalnızca adları listeler, ans ve geçmişi bozmaz", async () => {
  const dom = await loadApp(new FakeStorage());
  pressEnter(dom, "x = 5");
  const historyBefore = dom.byId("history").children.length;
  pressEnter(dom, "who");
  assert.equal(dom.byId("result").textContent, "x, ans");
  assert.equal(dom.byId("history").children.length, historyBefore);
  assert.equal(dom.byId("expr").value, "who");

  // who sonrası ans hâlâ 5; zincirleme için temiz bir ifade yazılabilir.
  pressEnter(dom, "ans + 1");
  assert.equal(dom.byId("result").textContent, "6");
});

test("bozuk saklama kayıtları oturumun geri kalanını silmez", async () => {
  const storage = new FakeStorage();
  storage.setItem(STORAGE_KEY, JSON.stringify({
    angleUnit: "degrees",
    showBases: "yes",
    variables: [
      ["good", { t: "n", v: 7 }],
      ["badbig", { t: "bi", v: "abc" }],
      ["bad name?", { t: "n", v: 1 }],
      ["pi", { t: "n", v: 3 }],
      ["word", { t: "s", v: "0b101" }],
      ["big", { t: "bi", v: evaluateExpression("171!").toString() }],
    ],
    ans: { t: "n", v: 10 },
    historyValues: [
      { t: "n", v: 1 },
      { t: "bi", v: "nope" },
      { t: "n", v: 3 },
      { t: "s", v: "0b101" },
    ],
    historyItems: [
      { expr: "1+1", result: "2" },
      { expr: 123, result: "x" },
      null,
      { expr: "2+2", result: "4" },
    ],
  }));

  const dom = await loadApp(storage);
  const varTexts = dom.byId("vars").children.map((li) => li.textContent);
  assert.equal(varTexts.length, 3);
  assert.ok(varTexts.some((text) => text.startsWith("good = 7")), varTexts.join(" | "));
  assert.ok(varTexts.some((text) => text.startsWith("word = 0b101")), varTexts.join(" | "));
  assert.ok(varTexts.some((text) => text.startsWith("big = 1.241018070217667823424840524103103992616605577501")), varTexts.join(" | "));
  assert.equal(dom.byId("history").children.length, 2);
  assert.equal(dom.byId("basesToggle").attributes["aria-pressed"], "false");

  pressEnter(dom, "good + 1");
  assert.equal(dom.byId("result").textContent, "8");

  pressEnter(dom, "word");
  assert.match(dom.byId("error").textContent, /sonlu bir gerçek sayı/);
});

test("geri yüklemede geçmiş 10000 kayda sınırlanır", async () => {
  const storage = new FakeStorage();
  const historyValues = Array.from({ length: 20000 }, (_, i) => ({ t: "n", v: i }));
  storage.setItem(STORAGE_KEY, JSON.stringify({
    angleUnit: "radians",
    variables: [],
    ans: null,
    historyValues,
    historyItems: [],
    showBases: false,
  }));

  const dom = await loadApp(storage);
  pressEnter(dom, "_1");
  assert.equal(dom.byId("result").textContent, "10000");
});

test("aynı büyük BigInt değeri saklamada doğru yinelenir", async () => {
  const storage = new FakeStorage();
  const dom = await loadApp(storage);
  pressEnter(dom, "171!");
  pressEnter(dom, "171!");
  pressEnter(dom, "2 + 2");
  const stored = JSON.parse(storage.getItem(STORAGE_KEY));
  const bigEntries = stored.historyValues.filter((entry) => entry.t === "bi");
  assert.equal(bigEntries.length, 2);
  assert.equal(bigEntries[0].v, bigEntries[1].v);
  assert.ok(bigEntries[0].v.startsWith("1241018070217667823424840524103103992616605577501"));
  assert.deepEqual(stored.historyValues.at(-1), { t: "n", v: 4 });
});

test("kılavuz gizlenebilir/gösterilebilir ve örnek ifadeler eklenebilir", async () => {
  const dom = await loadApp(new FakeStorage());
  const guide = dom.byId("guide");
  const toggle = dom.byId("guideToggle");

  assert.equal(toggle.textContent, "Kılavuzu gizle");
  toggle.dispatch("click");
  assert.equal(guide.hidden, true);
  assert.equal(toggle.textContent, "Kılavuz");
  toggle.dispatch("click");
  assert.equal(guide.hidden, false);
  assert.equal(toggle.textContent, "Kılavuzu gizle");

  const example = new FakeElement("code");
  example.setAttribute("data-expr", "sqrt(25)");
  example.closest = (selector) => (selector === "[data-expr]" ? example : null);
  guide.dispatch("click", { target: example });
  assert.equal(dom.byId("expr").value, "sqrt(25)");
});

test("mobilde tuş takımı ifade kutusuna odaklanmaz (klavye açılmaz)", async () => {
  // pointer: coarse -> dokunmatik cihaz; tuş takımı sanal klavyeyi
  // açtırmamalı ve sayfayı ifade satırına kaydırmamalıdır.
  globalThis.window = { matchMedia: () => ({ matches: true }) };
  try {
    const dom = await loadApp(new FakeStorage());
    const input = dom.byId("expr");
    assert.equal(input.focusCount ?? 0, 0, "sayfa yüklenirken odaklanmaz");
    const keypad = dom.byId("keypad");
    const press = (label) => {
      const button = keypad.children.find((child) => child.textContent === label);
      assert.ok(button, `${label} tuşu bulunur`);
      button.dispatch("click");
    };

    press("7");
    press("8");
    assert.equal(input.value, "78");
    assert.equal(input.focusCount ?? 0, 0, "rakam tuşları odaklanmaz");

    press("=");
    assert.equal(input.value, "78");
    assert.equal(dom.byId("result").textContent, "78");
    assert.equal(input.focusCount ?? 0, 0, "eşittir tuşu odaklanmaz");

    press("⌫");
    assert.equal(input.value, "7");
    assert.equal(input.focusCount ?? 0, 0, "silme tuşu odaklanmaz");

    press("C");
    assert.equal(input.value, "");
    assert.equal(input.focusCount ?? 0, 0, "temizleme tuşu odaklanmaz");
  } finally {
    delete globalThis.window;
  }
});

test("masaüstünde tuş takımı odak korur", async () => {
  const dom = await loadApp(new FakeStorage());
  const input = dom.byId("expr");
  assert.ok((input.focusCount ?? 0) > 0, "başlangıçta odak ifade kutusundadır");
  const before = input.focusCount;
  const keypad = dom.byId("keypad");
  const seven = keypad.children.find((child) => child.textContent === "7");
  seven.dispatch("click");
  assert.equal(input.value, "7");
  assert.ok(input.focusCount > before, "rakam tuşu odak kaybolmadan çalışır");
});

test("kota aşımında saklama geçmişsiz yedekle yeniden denenir", async () => {
  const storage = new FakeStorage();
  storage.limit = 600;
  const dom = await loadApp(storage);

  for (let i = 1; i <= 30; i += 1) {
    pressEnter(dom, `${i} + ${i}`);
    assert.equal(dom.byId("error").textContent, "");
  }
  assert.equal(dom.byId("result").textContent, "60");

  const stored = JSON.parse(storage.getItem(STORAGE_KEY));
  assert.deepEqual(stored.historyValues, []);
  assert.deepEqual(stored.historyItems, []);
  assert.deepEqual(stored.ans, { t: "n", v: 60 });
});

test("canlı önizleme: yazarken sonucu gösterir, oturumu değiştirmez", async () => {
  const storage = new FakeStorage();
  const dom = await loadApp(storage);

  pressEnter(dom, "x = 5");
  const before = storage.getItem(STORAGE_KEY);
  const historyBefore = dom.byId("history").children.length;

  typeInput(dom, "2 + 3 * 4");
  assert.equal(dom.byId("preview").textContent, "Önizleme: 14");
  assert.equal(dom.byId("result").textContent, "x = 5");
  assert.equal(dom.byId("history").children.length, historyBefore);
  assert.equal(storage.getItem(STORAGE_KEY), before);

  // Atama önizlemesi değişkeni commitlemez.
  typeInput(dom, "y = x * 2");
  assert.equal(dom.byId("preview").textContent, "Önizleme: 10");
  assert.equal(dom.byId("vars").children.length, 1);
  assert.equal(storage.getItem(STORAGE_KEY), before);

  // `ans` ve geçmiş önizlemede okunur ama değişmez.
  pressEnter(dom, "2 + 2");
  typeInput(dom, "ans * 10");
  assert.equal(dom.byId("preview").textContent, "Önizleme: 40");
  assert.equal(JSON.parse(storage.getItem(STORAGE_KEY)).ans.v, 4);
});

test("canlı önizleme: eksik, geçersiz, sorgu ve denklemlerde gösterilmez", async () => {
  const storage = new FakeStorage();
  const dom = await loadApp(storage);

  for (const expr of ["", "   ", "2 +", "sqrt(", "1 / 0", "x + 1 = 0", "2+3?", "who", "del x"]) {
    typeInput(dom, expr);
    assert.equal(dom.byId("preview").textContent, "", `önizleme olmamalı: ${expr}`);
  }
});

test("canlı önizleme: kip değişimi ve basamak ayarını izler", async () => {
  const storage = new FakeStorage();
  const dom = await loadApp(storage);

  typeInput(dom, "1 / 3");
  assert.match(dom.byId("preview").textContent, /^Önizleme: 0\.3333/);

  dom.byId("decimalToggle").dispatch("click");
  const precision = dom.byId("precisionInput");
  precision.value = "40";
  precision.dispatch("change");
  assert.equal(dom.byId("preview").textContent, `Önizleme: 0.${"3".repeat(40)}`);
});
