// Parite külliyatının JS tarafı tek başına da denetlenir: her ifade ya bir
// değer (sonlu number / bigint / string) ya da CalcError üretmelidir; ham
// TypeError/RangeError gibi motor dışı hatalar regression sayılır.
// Python ile karşılaştırma için bkz. `parity_check.py`.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { CalcError, formatResult } from "../js/engine.js";
import { runCase } from "./parity-runner.mjs";

const corpus = JSON.parse(
  readFileSync(new URL("./parity-corpus.json", import.meta.url), "utf8"),
);

test("parite külliyatı JS tarafında motor dışı hata sızdırmaz", () => {
  assert.ok(corpus.length >= 100, `külliyat ${corpus.length} ifade içeriyor`);
  for (const testCase of corpus) {
    let result;
    try {
      result = runCase(testCase);
    } catch (error) {
      assert.fail(`${JSON.stringify(testCase)}: beklenmedik hata ${error}`);
    }
    if (result.status === "error") {
      assert.ok(result.code, `${testCase.expr}: CalcError kodu yok (${result.name})`);
      assert.notEqual(result.name, "TypeError", testCase.expr);
      assert.notEqual(result.name, "RangeError", testCase.expr);
    } else {
      assert.ok(
        ["number", "bigint", "string"].includes(result.kind),
        `${testCase.expr}: beklenmedik değer türü ${result.kind}`,
      );
      assert.equal(typeof result.text, "string", testCase.expr);
    }
  }
});

test("Session değerleri formatResult ile gösterilebilir", async () => {
  const { Session } = await import("../js/engine.js");
  const session = new Session();
  session.evaluate("x = 5");
  assert.equal(formatResult(session.evaluate("del x")), "5");
  assert.equal(session.lastAssignment, null);
});
