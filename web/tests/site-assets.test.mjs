/**
 * Site varlık denetiminin kendisi: Pages artefaktı eksik dosya içeriyorsa
 * yayın adımı durmalı. Testler gerçek `web/` ağacını ve geçici bir kopyayı
 * denetler.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import {
  checkSiteAssets, htmlReferences, isLocalReference, jsModules, moduleReferences,
} from "./site-assets.mjs";

test("harici ve çapa başvuruları yerel sayılmaz", () => {
  assert.equal(isLocalReference("https://example.com/x.css"), false);
  assert.equal(isLocalReference("//cdn.example.com/x.js"), false);
  assert.equal(isLocalReference("#top"), false);
  assert.equal(isLocalReference("data:text/plain,hi"), false);
  assert.equal(isLocalReference("./js/app.js"), true);
  assert.equal(isLocalReference("js/app.js"), true);
});

test("HTML ve modül başvuruları ayrıştırılır", () => {
  const html = [
    '<link href="https://x/a.css">',
    '<script src="./js/app.js?v=2"></script>',
    '<a href="#top">yukarı</a>',
  ].join("");
  assert.deepEqual(htmlReferences(html), ["./js/app.js"]);

  const source = [
    'import { a } from "./a.js";',
    'import "./b.js";',
    'import c from "paket";',
    'export * from "../c.js";',
  ].join("\n");
  assert.deepEqual(moduleReferences(source).sort(), ["../c.js", "./a.js", "./b.js"]);
});

test("yayın ağacındaki tüm yerel varlıklar bulunur", () => {
  // Yeni kipler (karmaşık, ondalık, CAS, birim, araçlar) ayrı modüllerdir;
  // hepsi index.html'den göreli import zinciriyle erişilebilir olmalı.
  assert.deepEqual(jsModules("web"), [
    "js/app.js",
    "js/cas.js",
    "js/complex.js",
    "js/decimal.js",
    "js/engine.js",
    "js/latex.js",
    "js/tools.js",
    "js/units.js",
  ]);
  const { missing, checked } = checkSiteAssets("web");
  assert.deepEqual(missing, []);
  assert.ok(checked >= 9, "index.html ve sekiz modül denetlenir");
});

test("eksik modül veya varlık eksik olarak bildirilir", () => {
  const root = mkdtempSync(join(tmpdir(), "site-assets-"));
  try {
    mkdirSync(join(root, "js"));
    writeFileSync(
      join(root, "index.html"),
      '<script type="module" src="./js/app.js"></script>',
    );
    writeFileSync(join(root, "js", "app.js"), 'import "./engine.js";\n');
    assert.deepEqual(checkSiteAssets(root).missing, ["js/engine.js"]);

    writeFileSync(join(root, "js", "engine.js"), "export const x = 1;\n");
    assert.deepEqual(checkSiteAssets(root).missing, []);

    writeFileSync(
      join(root, "index.html"),
      '<script type="module" src="./js/app.js"></script><link href="style.css">',
    );
    assert.deepEqual(checkSiteAssets(root).missing, ["style.css"]);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
