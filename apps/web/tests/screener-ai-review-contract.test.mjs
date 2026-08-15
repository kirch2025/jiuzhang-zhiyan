import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const workspaceUrl = new URL(
  "../app/components/ScreenerWorkspace.tsx",
  import.meta.url,
);
const stylesUrl = new URL("../app/globals.css", import.meta.url);

test("keeps AI review inside the screener and preserves the manual boundary", async () => {
  const [workspace, styles] = await Promise.all([
    readFile(workspaceUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  assert.match(workspace, /AI二次复核/);
  assert.match(workspace, /近期稳定性/);
  assert.match(workspace, /最多1次契约修复/);
  assert.match(workspace, /\/screener\/evaluations\/\$\{evaluation\.run_id\}\/ai-review/);
  assert.match(workspace, /\/ai-review\/status/);
  assert.match(workspace, /target_count: aiReviewTarget/);
  assert.match(workspace, /后端连续排名/);
  assert.match(workspace, /重试当前候选池/);
  assert.match(workspace, /稳定性门禁通过/);
  assert.match(workspace, /原排名 \{item\.original_rank\}/);
  assert.match(workspace, /政策证据/);
  assert.match(workspace, /不允许模型自行推断/);
  assert.match(workspace, /凭据、账户、持仓、订单和成交未发送给模型/);
  assert.match(workspace, /系统不创建、路由或提交券商订单/);
  assert.match(styles, /\.screener-ai-review-table/);
  assert.match(styles, /\.screener-ai-review-progress/);
});
