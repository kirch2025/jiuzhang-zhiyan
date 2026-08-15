import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const hookUrl = new URL("../app/components/useTargetQuotes.ts", import.meta.url);
const cockpitUrl = new URL(
  "../app/components/QuantCommandCenter.tsx",
  import.meta.url,
);
const screenerUrl = new URL(
  "../app/components/ScreenerWorkspace.tsx",
  import.meta.url,
);

test("target quotes disclose provider time evidence and hide stale values from consumers", async () => {
  const [hook, cockpit, screener] = await Promise.all([
    readFile(hookUrl, "utf8"),
    readFile(cockpitUrl, "utf8"),
    readFile(screenerUrl, "utf8"),
  ]);

  assert.match(hook, /source_event_time/);
  assert.match(hook, /received_at/);
  assert.match(hook, /transport_latency_ms/);
  assert.match(hook, /来源时间未核验/);
  assert.match(hook, /pollMilliseconds = 60_000/);
  assert.match(hook, /filter\(\(item\) => item\.status === "ready"\)/);
  assert.match(cockpit, /targetQuoteFreshnessLabel/);
  assert.match(screener, /本分钟最新\{evaluationQuoteBatch\.realtime_count\}/);
  assert.doesNotMatch(cockpit, /实时 ¥\$\{Number\(liveQuote\.price\)/);
});
