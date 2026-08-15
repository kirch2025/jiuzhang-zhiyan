import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";

const workspace = fs.readFileSync(
  new URL("../app/components/BacktestCenterWorkspace.tsx", import.meta.url),
  "utf8",
);
const styles = fs.readFileSync(new URL("../app/globals.css", import.meta.url), "utf8");

test("model promotion workbench exposes the controlled V1.5 experiment", () => {
  assert.match(workspace, /运行V1\.5单变量实验/);
  assert.match(workspace, /20日主模型 \/ 60日辅助模型分时钟/);
  assert.match(workspace, /当前九项晋级工作台/);
  assert.match(workspace, /V1\.4三个非重叠窗口/);
  assert.match(workspace, /LightGBM \/ XGBoost暴露分歧/);
  assert.match(workspace, /95–100%/);
  assert.match(styles, /\.model-v15-panel/);
  assert.match(styles, /\.model-disagreement-panel/);
});
