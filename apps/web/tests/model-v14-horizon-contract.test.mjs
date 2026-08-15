import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";

const workspace = fs.readFileSync(
  new URL("../app/components/BacktestCenterWorkspace.tsx", import.meta.url),
  "utf8",
);
const styles = fs.readFileSync(new URL("../app/globals.css", import.meta.url), "utf8");
const stateService = fs.readFileSync(
  new URL("../../api/app/model_v15_improvement_service.py", import.meta.url),
  "utf8",
);

test("promotion workbench renders the preregistered V1.4 horizon comparison", () => {
  assert.match(workspace, /V1\.4组合周期对齐验收/);
  assert.match(workspace, /10日调仓 → 20日调仓/);
  assert.match(workspace, /共享日模型分数、排名与Top30完全一致/);
  assert.match(workspace, /已观察重放，不是新封存测试/);
  assert.match(workspace, /未训练 · 未调参 · 不授权交易/);
  assert.match(styles, /\.model-horizon-comparison/);
  assert.match(styles, /\.model-horizon-scoreboard/);
  assert.match(stateService, /backtest_v14_horizon_comparison/);
});
