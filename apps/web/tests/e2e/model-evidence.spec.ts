import { expect, test, type Page } from "@playwright/test";

const session = {
  user: {
    id: "00000000-0000-4000-8000-000000000002",
    username: "model-evidence-auditor",
    display_name: "模型证据核查",
    role_code: "quant_researcher",
    role_name: "量化研究员",
    permissions: ["research.execute"],
    must_change_password: false,
  },
  csrf_token: "model-evidence-csrf",
  expires_at: "2026-08-14T12:00:00Z",
};

const evidence = {
  generated_at: "2026-08-14T10:00:00Z",
  evidence_cutoff: "2026-08-11",
  factor_trade_date: "2026-08-11",
  execution_status: "ready",
  data_evidence_status: "ready",
  statistical_evidence_status: "promising",
  economic_evidence_status: "not_proven",
  release_status: "not_released",
  confidence: "medium",
  promotion_gate: {
    status: "not_eligible",
    eligible_for_manual_release: false,
    window_count: 2,
    succeeded_window_count: 2,
    current_model_run_matched: false,
    criteria: [
      {
        key: "current-model-run",
        label: "current frozen model",
        status: "insufficient",
        observed: false,
        threshold: "latest successful stability batch must bind the current model run",
        detail: "The fixture intentionally represents a research candidate that is not eligible for release.",
      },
    ],
    next_action: "Accumulate current-model non-overlapping windows before manual release review.",
  },
  summary: "LightGBM研究候选 · 统计排序证据较好 · 成本后经济效果尚未证明",
  primary_model: {
    algorithm_code: "lightgbm_lambdarank",
    algorithm_name: "LightGBM LambdaRank 20日",
    declared_role: "primary",
    registry_role: "challenger",
    research_status: "research_ready",
    latest_verdict: "promising",
    artifact_status: "research_candidate",
    model_version: "jz-lightgbm_lambdarank-research-v1.3",
    active_for_ranking: false,
  },
  auxiliary_models: [],
  comparison: { items: [] },
  automatic_model_replacement_allowed: false,
  automatic_execution_allowed: false,
  usage_boundary: "仅研究与人工决策。",
};

async function routeEvidenceApis(page: Page) {
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/v1/auth/me") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(session),
      });
      return;
    }
    if (path === "/api/v1/research/model-evidence") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(evidence),
      });
      return;
    }
    await route.fulfill({ status: 503, contentType: "application/json", body: "{}" });
  });
}

test("seven research tabs share the same objective three-model evidence strip", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await routeEvidenceApis(page);

  for (const path of [
    "/data-governance",
    "/factors",
    "/strategies",
    "/backtests",
    "/portfolio",
    "/screener",
    "/ai",
  ]) {
    await page.goto(path);
    const strip = page.getByRole("region", { name: "三模型统一研究证据" });
    await expect(strip).toBeVisible();
    await expect(strip.getByText("主排序未发布", { exact: true })).toBeVisible();
    await expect(strip.getByText("经济效果未证明", { exact: true })).toBeVisible();
    await expect(strip.getByText("仅研究与人工决策", { exact: true })).toBeVisible();
  }
});
