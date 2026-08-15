import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const workspaceUrl = new URL(
  "../app/components/BacktestCenterWorkspace.tsx",
  import.meta.url,
);
const stylesUrl = new URL("../app/globals.css", import.meta.url);

test("exposes a frozen Friday baseline and a manual Monday observation pool", async () => {
  const [workspace, styles] = await Promise.all([
    readFile(workspaceUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  assert.match(workspace, /模型晋级/);
  assert.match(workspace, /V1\.4冻结基线与V1\.5单变量候选/);
  assert.match(workspace, /执行AI二次复核/);
  assert.match(workspace, /\/api\/v1\/research\/model-friday-action\/prepare/);
  assert.match(workspace, /\/api\/v1\/research\/model-friday-action\/ai-review/);
  assert.match(workspace, /\/api\/v1\/data\/sync\/jobs\/\$\{queued\.job_id\}/);
  assert.match(workspace, /AI复核已进入耐久队列/);
  assert.match(workspace, /严格Top30交集/);
  assert.match(workspace, /扩展共识池/);
  assert.match(workspace, /仅人工研究 · 不生成交易指令/);
  assert.match(workspace, /repeat_run_block_reason/);
  assert.match(workspace, /同截止日已冻结/);
  assert.match(styles, /\.model-promotion-workbench/);
  assert.match(styles, /\.model-consensus-table/);
});
