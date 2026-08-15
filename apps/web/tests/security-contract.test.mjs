import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const headersSource = readFileSync(
  new URL("../build/security-headers.ts", import.meta.url),
  "utf8",
);
const workerSource = readFileSync(
  new URL("../worker/index.ts", import.meta.url),
  "utf8",
);
const viteSource = readFileSync(
  new URL("../vite.config.ts", import.meta.url),
  "utf8",
);

test("web responses carry the production browser security baseline", () => {
  for (const header of [
    "Content-Security-Policy",
    "X-Content-Type-Options",
    "X-Frame-Options",
    "Referrer-Policy",
    "Permissions-Policy",
    "Strict-Transport-Security",
  ]) {
    assert.match(headersSource, new RegExp(header));
  }
  assert.match(workerSource, /withWebSecurityHeaders\(await handler\.fetch/);
  assert.match(workerSource, /withWebSecurityHeaders\(response, request\)/);
});

test("local Vite responses use the development-safe header policy", () => {
  assert.match(viteSource, /headers: developmentWebSecurityHeaders/);
  assert.match(viteSource, /preview:/);
});
