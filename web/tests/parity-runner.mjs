// JS tarafı parite koşucusu: stdin'den NDJSON durumları okur, her biri için
// taze bir Session ile önce `setup` ifadelerini sonra `expr` alanını
// değerlendirir ve sonucu NDJSON olarak yazar. Python tarafındaki
// `parity_check.py` bu protokolle iki motoru karşılaştırır.
//
// Girdi:  {"expr": "...", "setup": ["..."], "angleUnit": "radians"}
// Çıktı: {"status": "value", "kind": "number|bigint|string", "text": "...",
//         "digits": "<tam sayı basamakları, yalnızca bigint>"}
//     ya da {"status": "error", "code": "...", "name": "...", "message": "..."}
import { readFileSync } from "node:fs";
import { Session, formatResult } from "../js/engine.js";

const corpus = JSON.parse(
  readFileSync(new URL("./parity-corpus.json", import.meta.url), "utf8"),
);

export function runCase(testCase) {
  const session = new Session({ angleUnit: testCase.angleUnit ?? "radians" });
  for (const setupExpr of testCase.setup ?? []) {
    session.evaluate(setupExpr);
  }
  try {
    const value = session.evaluate(testCase.expr);
    const result = {
      status: "value",
      kind: typeof value,
      text: formatResult(value),
    };
    if (typeof value === "bigint") result.digits = value.toString();
    return result;
  } catch (error) {
    return {
      status: "error",
      code: error?.code ?? null,
      name: error?.constructor?.name ?? "Error",
      message: error?.message ?? String(error),
    };
  }
}

import { pathToFileURL } from "node:url";

const isMainModule =
  process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href;

if (isMainModule && process.argv.includes("--list")) {
  process.stdout.write(`${JSON.stringify(corpus)}\n`);
} else if (isMainModule) {
  const input = readFileSync(0, "utf8");
  const output = [];
  for (const line of input.split("\n")) {
    if (!line.trim()) continue;
    output.push(JSON.stringify(runCase(JSON.parse(line))));
  }
  if (output.length) process.stdout.write(`${output.join("\n")}\n`);
}
