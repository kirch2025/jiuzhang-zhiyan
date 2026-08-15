import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const commandCenter = readFileSync(
  new URL("../app/components/QuantCommandCenter.tsx", import.meta.url),
  "utf8",
);
const backtest = readFileSync(
  new URL("../app/components/BacktestCenterWorkspace.tsx", import.meta.url),
  "utf8",
);
const styles = readFileSync(new URL("../app/globals.css", import.meta.url), "utf8");

test("V1.4 trial keeps shadow and manual pilot identities separate", () => {
  assert.match(commandCenter, /V14-TOP30-FWD-R1/);
  assert.match(commandCenter, /V14-MICRO-PILOT-R1/);
  assert.match(commandCenter, /model_trial_plan_id/);
  assert.match(commandCenter, /\/api\/v1\/research\/model-v14-forward-trial/);
  assert.match(commandCenter, /微型试用只积累人工操作与风险纪律记录/);
  assert.match(backtest, /Top30科学影子与人工微型试用已分轨/);
  assert.match(backtest, /3个不重叠窗口/);
  assert.match(styles, /\.manual-v14-trial-panel/);
  assert.match(styles, /\.model-v14-forward-trial/);
});
