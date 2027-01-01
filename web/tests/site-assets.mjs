/**
 * Yayın artefaktı denetimi: aşamalı site klasöründe (GitHub Pages `_site`)
 * HTML'in başvurduğu her yerel varlık ve bu varlıkların göreli `import`
 * zinciri gerçekten bulunuyor mu kontrol eder.
 *
 * Sayfalar iş akışı yalnızca `index.html` ve `js/` klasörünü kopyalar; elle
 * tutulan bir dosya listesi yeni bir modülü sessizce dışarıda bırakabilir.
 * Bu betik, kopyalanan ağacın kendi içinde tutarlı olduğunu doğrular.
 *
 * Kullanım: node web/tests/site-assets.mjs <site-root>
 * (varsayılan `<site-root>` = `web`). Hatalı varlıklar konsola yazılır ve
 * süreç 1 koduyla çıkar.
 */
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

const HTML_ATTR = /\b(?:src|href)\s*=\s*["']([^"']+)["']/gi;
const IMPORT_FROM = /\bfrom\s*["']([^"']+)["']/g;
const BARE_IMPORT = /\bimport\s*["']([^"']+)["']/g;

/** `http:`, `https:`, `//`, `#` ve `data:` gibi dış başvurular yerel değildir. */
export function isLocalReference(url) {
  const text = url.trim();
  if (!text || text.startsWith("#")) return false;
  if (/^[a-z][a-z0-9+.-]*:/i.test(text)) return false;
  return !text.startsWith("//");
}

/** HTML içindeki yerel `src`/`href` başvurularını döndürür. */
export function htmlReferences(html) {
  const refs = [];
  for (const match of html.matchAll(HTML_ATTR)) {
    const url = match[1].split(/[?#]/)[0];
    if (isLocalReference(url)) refs.push(url);
  }
  return refs;
}

/** JS kaynağındaki göreli `import`/`export ... from` hedeflerini döndürür. */
export function moduleReferences(source) {
  const refs = [];
  for (const pattern of [IMPORT_FROM, BARE_IMPORT]) {
    for (const match of source.matchAll(pattern)) {
      const spec = match[1];
      if (spec.startsWith("./") || spec.startsWith("../")) refs.push(spec);
    }
  }
  return refs;
}

function toUrlPath(root, absolute) {
  return relative(root, absolute).split(sep).join("/");
}

/**
 * Site kökünü denetler. Döndürülen nesne `{missing, checked}` biçimindedir:
 * `missing` yerel başvurular ama dosyası olmayan yolları, `checked` ise
 * doğrulanan dosya sayısını içerir. Kendi kendine yeten, yan etkisiz.
 */
export function checkSiteAssets(root = "web") {
  const rootDir = resolve(root);
  const index = join(rootDir, "index.html");
  const missing = [];
  if (!existsSync(index)) return { missing: ["index.html"], checked: 0 };

  const queue = htmlReferences(readFileSync(index, "utf8")).map((url) =>
    join(rootDir, url),
  );
  const seen = new Set();
  let checked = 1; // index.html'in kendisi de doğrulanmış sayılır.
  while (queue.length) {
    const absolute = queue.shift();
    if (seen.has(absolute)) continue;
    seen.add(absolute);
    const url = toUrlPath(rootDir, absolute);
    if (!existsSync(absolute) || !statSync(absolute).isFile()) {
      missing.push(url);
      continue;
    }
    checked += 1;
    if (!absolute.endsWith(".js") && !absolute.endsWith(".mjs")) continue;
    const base = dirname(absolute);
    for (const spec of moduleReferences(readFileSync(absolute, "utf8"))) {
      queue.push(resolve(base, spec));
    }
  }
  return { missing, checked };
}

/** `web/js` ağacındaki modülleri döndürür (aşamalama listesi için). */
export function jsModules(root = "web") {
  const dir = join(resolve(root), "js");
  if (!existsSync(dir)) return [];
  return readdirSync(dir)
    .filter((name) => name.endsWith(".js") || name.endsWith(".mjs"))
    .sort()
    .map((name) => `js/${name}`);
}

const invokedDirectly =
  process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url);

if (invokedDirectly) {
  const root = process.argv[2] ?? "web";
  const { missing, checked } = checkSiteAssets(root);
  if (missing.length) {
    console.error(
      `Eksik site varlıkları (${root}): ${missing.join(", ")}\n` +
        "Pages iş akışı yalnızca index.html ve js/ ağacını kopyalar; " +
        "başvurulan dosyanın aşamalama adımına eklendiğinden emin olun.",
    );
    process.exit(1);
  }
  console.log(`Site varlıkları tamam: ${checked} dosya (${relative(process.cwd(), resolve(root)) || "."}).`);
}
