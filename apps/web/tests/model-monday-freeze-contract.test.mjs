import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const workspaceUrl = new URL(
  "../app/components/BacktestCenterWorkspace.tsx",
  import.meta.url,
);
const stylesUrl = new URL("../app/globals.css", import.meta.url);

test("exposes the immutable six-criterion Monday research freeze", async () => {
  const [workspace, styles] = await Promise.all([
    readFile(workspaceUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  assert.match(workspace, /\/api\/v1\/research\/model-monday-freeze/);
  assert.match(workspace, /\/api\/v1\/research\/model-monday-freeze\/finalize/);
  assert.match(workspace, /rejected_consensus_only/);
  assert.match(workspace, /intraday_model_changes_allowed/);
  assert.match(workspace, /model-monday-criteria/);
  assert.match(workspace, /opposing_evidence/);
  assert.match(workspace, /risk_items/);
  assert.match(styles, /\.model-monday-freeze/);
  assert.match(styles, /\.model-monday-items/);
});
