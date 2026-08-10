import assert from "node:assert/strict";
import test from "node:test";

import {
  formatApiErrorPayload,
  normalizeAshareTsCode,
} from "../app/lib/apiContract.mjs";

test("normalizes six-digit Shanghai and Shenzhen A-share codes", () => {
  assert.equal(normalizeAshareTsCode("001289"), "001289.SZ");
  assert.equal(normalizeAshareTsCode("300750"), "300750.SZ");
  assert.equal(normalizeAshareTsCode("600000"), "600000.SH");
  assert.equal(normalizeAshareTsCode("688011.sh"), "688011.SH");
});

test("renders FastAPI validation details without object coercion", () => {
  const message = formatApiErrorPayload(
    {
      detail: [
        {
          type: "string_pattern_mismatch",
          loc: ["body", "ts_code"],
          msg: "String should match pattern",
          input: "001289",
        },
      ],
    },
    "预交易门禁执行失败",
  );
  assert.equal(
    message,
    "证券代码格式不正确，请输入6位沪深A股代码，例如 001289 或 001289.SZ",
  );
  assert.doesNotMatch(message, /\[object Object\]/);
});

test("preserves readable API business errors and safe fallbacks", () => {
  assert.equal(
    formatApiErrorPayload({ detail: "可用现金不足" }, "提交失败"),
    "可用现金不足",
  );
  assert.equal(formatApiErrorPayload({}, "提交失败"), "提交失败");
});
