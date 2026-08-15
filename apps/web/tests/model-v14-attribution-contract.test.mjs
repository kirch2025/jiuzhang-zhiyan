import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";

const workspace = fs.readFileSync(
  new URL("../app/components/BacktestCenterWorkspace.tsx", import.meta.url),
  "utf8",
);
const styles = fs.readFileSync(new URL("../app/globals.css", import.meta.url), "utf8");
const service = fs.readFileSync(
  new URL("../../api/app/model_v15_improvement_service.py", import.meta.url),
  "utf8",
);

test("promotion workbench exposes the immutable V1.4 attribution", () => {
  assert.match(workspace, /十分位、Top20与组合传导归因/);
  assert.match(workspace, /十分位严格单调/);
  assert.match(workspace, /第21—30名超额/);
  assert.match(workspace, /亏损来源分级/);
  assert.match(workspace, /未训练、未改模型、未改组合/);
  assert.match(styles, /\.model-v14-attribution/);
  assert.match(styles, /\.model-decile-chart/);
  assert.match(service, /model_v14_economic_attribution_snapshot/);
});
