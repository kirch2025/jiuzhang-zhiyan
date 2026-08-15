import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const componentUrl = new URL(
  "../app/components/ResearchModelEvidenceStrip.tsx",
  import.meta.url,
);
const headerUrl = new URL("../app/components/ResearchPageHeader.tsx", import.meta.url);
const screenerUrl = new URL("../app/components/ScreenerWorkspace.tsx", import.meta.url);
const strategyUrl = new URL(
  "../app/components/ExecutablePortfolioWorkspace.tsx",
  import.meta.url,
);
const strategyHeaderUrl = new URL(
  "../app/components/StrategyResearchHeader.tsx",
  import.meta.url,
);
const stylesUrl = new URL("../app/globals.css", import.meta.url);

const sharedWorkspaceFiles = [
  "DataGovernanceWorkspace.tsx",
  "FactorWorkspace.tsx",
  "ExecutablePortfolioWorkspace.tsx",
  "BacktestCenterWorkspace.tsx",
  "PortfolioRiskWorkspace.tsx",
  "ScreenerWorkspace.tsx",
  "JiuzhangAiWorkspace.tsx",
];

test("shares one objective model evidence contract across the research chain", async () => {
  const [component, header, styles, ...workspaces] = await Promise.all([
    readFile(componentUrl, "utf8"),
    readFile(headerUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
    ...sharedWorkspaceFiles.map((file) =>
      readFile(new URL(`../app/components/${file}`, import.meta.url), "utf8"),
    ),
  ]);

  assert.match(component, /\/api\/v1\/research\/model-evidence/);
  assert.match(component, /工程 \/ 数据/);
  assert.match(component, /统计 \/ 经济/);
  assert.match(component, /LightGBM目标主模型/);
  assert.match(component, /promotion_gate/);
  assert.match(component, /Array\.isArray\(evidence\.promotion_gate\.criteria\)/);
  assert.match(component, /已禁止渲染推断性状态/);
  assert.match(component, /暂未达到晋级条件/);
  assert.match(component, /gateDetail/);
  assert.match(component, /自动替换关闭 · 自动交易关闭/);
  assert.match(header, /showModelEvidence/);
  assert.match(styles, /\.research-model-evidence-strip/);
  for (const workspace of workspaces) assert.match(workspace, /showModelEvidence/);
});

test("does not present a research candidate as an already released ranking model", async () => {
  const [screener, strategy, strategyHeader] = await Promise.all([
    readFile(screenerUrl, "utf8"),
    readFile(strategyUrl, "utf8"),
    readFile(strategyHeaderUrl, "utf8"),
  ]);

  assert.match(screener, /primary_model_state\.active_for_ranking/);
  assert.match(screener, /主模型尚未发布/);
  assert.match(screener, /尚未发布主排序 · 执行时使用线性因子显式降级/);
  assert.match(strategy, /V1\.3候选未晋级/);
  assert.match(strategyHeader, /V1\.3 历史候选结论/);
  assert.match(strategyHeader, /不代表当前系统不可用/);
  assert.doesNotMatch(strategy, /label: "治理状态"/);
});
