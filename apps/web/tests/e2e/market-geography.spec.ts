import { expect, test, type Page } from "@playwright/test";
import { createHash } from "node:crypto";

const session = {
  user: {
    id: "00000000-0000-4000-8000-000000000001",
    username: "browser-auditor",
    display_name: "浏览器核查",
    role_code: "quant_researcher",
    role_name: "量化研究员",
    permissions: ["research.execute"],
    must_change_password: false,
  },
  csrf_token: "browser-csrf-token",
  expires_at: "2026-08-14T12:00:00Z",
};

const heatmap = {
  status: "ok",
  trade_date: "2026-08-13",
  latest_price_date: "2026-08-13",
  latest_size_date: "2026-08-13",
  latest_inputs_aligned: true,
  classification: "security_master.current_industry",
  stock_count: 2,
  industry_count: 1,
  unclassified_stock_count: 0,
  price_sources: ["postgresql"],
  size_sources: ["postgresql"],
  industries: [
    {
      name: "电子",
      stock_count: 2,
      amount: "300000000",
      circulating_market_value: "5000000000",
      stocks: [
        { ts_code: "000001.SZ", name: "测试一", close: "10", pct_change: "1.2", amount: "100000000", circulating_market_value: "2000000000" },
        { ts_code: "000002.SZ", name: "测试二", close: "20", pct_change: "-0.8", amount: "200000000", circulating_market_value: "3000000000" },
      ],
    },
  ],
};

const geography = {
  status: "ok",
  calculation_version: "company-geography-v1.0",
  universe: "currently_listed_a_share",
  classification: "security_company_profile_snapshot.latest_valid",
  availability_scope: "current_reference_snapshot",
  observed_on: "2026-08-13",
  oldest_observed_on: "2026-08-13",
  universe_count: 2,
  classified_count: 2,
  mapped_count: 2,
  unclassified_count: 0,
  coverage_ratio: "1.0000",
  mapped_coverage_ratio: "1.0000",
  region_count: 1,
  city_count: 2,
  sources: ["tushare"],
  regions: [
    {
      code: "44",
      name: "广东",
      full_name: "广东省",
      company_count: 2,
      city_count: 2,
      cities: [
        { name: "深圳", company_count: 1, security_codes: ["000001.SZ"] },
        { name: "广州", company_count: 1, security_codes: ["000002.SZ"] },
      ],
    },
  ],
  other_locations: [],
  evidence_boundary: "仅展示当前有效公司资料快照。",
};

const provinceNames = [
  "北京", "天津", "河北", "山西", "内蒙古", "辽宁", "吉林", "黑龙江",
  "上海", "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南",
  "湖北", "湖南", "广东", "广西", "海南", "重庆", "四川", "贵州",
  "云南", "西藏", "陕西", "甘肃", "青海", "宁夏", "新疆", "台湾",
  "香港", "澳门",
];
const syntheticApprovedSvg = [
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 700 500">',
  ...provinceNames.map((name, index) => {
    const x = (index % 7) * 100 + 8;
    const y = Math.floor(index / 7) * 95 + 8;
    return `<rect name="${name}" x="${x}" y="${y}" width="84" height="78" />`;
  }),
  "</svg>",
].join("");
const syntheticApprovedSha256 = createHash("sha256")
  .update(syntheticApprovedSvg)
  .digest("hex");

const fullGeography = {
  ...geography,
  universe_count: provinceNames.length * 20,
  classified_count: provinceNames.length * 20,
  mapped_count: provinceNames.length * 20,
  coverage_ratio: "1.0000",
  mapped_coverage_ratio: "1.0000",
  region_count: provinceNames.length,
  city_count: provinceNames.length,
  regions: provinceNames.map((name, index) => ({
    code: String(index + 1).padStart(2, "0"),
    name,
    full_name: name,
    company_count: (index + 1) * 20,
    city_count: 1,
    cities: [
      {
        name: `${name}测试城市`,
        company_count: (index + 1) * 20,
        security_codes: [],
      },
    ],
  })),
};

async function routeMarketApis(page: Page, geographyPayload = geography) {
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    const payload =
      path === "/api/v1/auth/me" ? session
        : path === "/api/v1/market/heatmap" ? heatmap
          : path === "/api/v1/market/company-geography" ? geographyPayload
            : path === "/api/v1/market/factor-style" ? { status: "unavailable", trade_date: null, source: "none", boundary: "test", items: [] }
              : undefined;
    if (payload === undefined) {
      await route.fulfill({ status: 503, contentType: "application/json", body: "{}" });
      return;
    }
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(payload) });
  });
}

test("authenticated market geography supports province and city drilldown", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await routeMarketApis(page);
  await page.route("**/maps/china-provinces/asset-manifest.json", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ schema_version: "china-province-map-asset-v1", enabled: false }),
    });
  });

  await page.goto("/market");

  await expect(page.getByRole("heading", { name: "行情中心" })).toBeVisible();
  await expect(page.getByText("地图资产门禁待通过 · 当前使用省级区块图")).toBeVisible();
  const map = page.getByRole("group", { name: "全国省级公司数量区块地图" });
  await expect(map).toBeVisible();
  const province = map.getByRole("button", { name: "广东 2", exact: true });
  await province.click();
  await expect(province).toHaveAttribute("aria-pressed", "true");
  const city = page.getByRole("button", { name: /深圳.*1家/ });
  await city.click();
  await expect(city).toHaveAttribute("aria-pressed", "true");

  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= document.documentElement.clientWidth,
    ),
  ).toBe(true);
  if (process.env.JZ_VISUAL_QA === "1") {
    await page.screenshot({
      path: testInfo.outputPath("company-geography-desktop.png"),
      fullPage: true,
    });
  }

  await page.setViewportSize({ width: 560, height: 900 });
  await page.locator("#company-geography").scrollIntoViewIfNeeded();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= document.documentElement.clientWidth,
    ),
  ).toBe(true);
  await expect(map).toBeVisible();
  if (process.env.JZ_VISUAL_QA === "1") {
    await page.locator("#company-geography").screenshot({
      path: testInfo.outputPath("company-geography-mobile.png"),
    });
  }
});

test("public-release SVG activates the lazy ECharts map and keyboard fallback", async ({ page }) => {
  await page.setViewportSize({ width: 1200, height: 900 });
  await routeMarketApis(page);
  await page.route("**/maps/china-provinces/asset-manifest.json", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        schema_version: "china-province-map-asset-v1",
        enabled: true,
        usage_mode: "public_release",
        format: "svg",
        map_name: "china-provinces-e2e-approved",
        asset_path: "/maps/china-provinces/test-approved.svg",
        asset_version: "e2e-fixture-v1",
        sha256: syntheticApprovedSha256,
        region_names: provinceNames,
        source: {
          authority: "E2E测试资产",
          title: "仅用于自动化测试",
          url: "https://example.invalid/test-map",
        },
        license: {
          title: "测试许可",
          url: "https://example.invalid/test-license",
        },
        approval: {
          status: "approved",
          public_release_approved: true,
          review_number: "E2E-TEST-ONLY",
          reviewed_on: "2026-08-14",
          permitted_use: "仅用于自动化测试",
        },
      }),
    });
  });
  await page.route("**/maps/china-provinces/test-approved.svg", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "image/svg+xml",
      body: syntheticApprovedSvg,
    });
  });

  await page.goto("/market");

  await expect(page.getByText("审图资产已启用 · E2E-TEST-ONLY")).toBeVisible();
  await expect(page.locator(".company-geography-approved-map canvas")).toBeVisible();
  await expect(page.getByRole("group", { name: "全国省级公司数量区块地图" })).toHaveCount(0);
  await page.getByText("键盘选择省级地区").click();
  const keyboardSelector = page.getByRole("group", { name: "全国省级地区键盘选择器" });
  const guangdong = keyboardSelector.getByRole("button", { name: "广东 2", exact: true });
  await guangdong.click();
  await expect(guangdong).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("广东城市排行")).toBeVisible();
});

test("personal-research GeoJSON renders the real province map", async ({ page }, testInfo) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.addInitScript(() => {
    window.localStorage.setItem("jiuzhang-display-mode", "dark");
  });
  await routeMarketApis(page, fullGeography);

  await page.goto("/market");

  const mapShell = page.locator(".company-geography-approved-map");
  const islandInset = page.getByText("南海诸岛 · 示意", { exact: true });
  await expect(page.getByText("个人研究地图已启用 · 本地GeoJSON")).toBeVisible();
  await expect(mapShell.locator("canvas")).toBeVisible();
  await expect(mapShell).toHaveCSS("height", "430px");
  await expect(islandInset).toBeVisible();
  await expect(page.getByRole("group", { name: "全国省级公司数量区块地图" })).toHaveCount(0);
  const desktopMapBox = await mapShell.boundingBox();
  const desktopInsetBox = await islandInset.boundingBox();
  expect(desktopMapBox).not.toBeNull();
  expect(desktopInsetBox).not.toBeNull();
  expect(desktopInsetBox!.x).toBeGreaterThanOrEqual(desktopMapBox!.x);
  expect(desktopInsetBox!.y).toBeGreaterThanOrEqual(desktopMapBox!.y);
  expect(desktopInsetBox!.x + desktopInsetBox!.width).toBeLessThanOrEqual(
    desktopMapBox!.x + desktopMapBox!.width,
  );
  expect(desktopInsetBox!.y + desktopInsetBox!.height).toBeLessThanOrEqual(
    desktopMapBox!.y + desktopMapBox!.height,
  );
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= document.documentElement.clientWidth,
    ),
  ).toBe(true);
  if (process.env.JZ_VISUAL_QA === "1") {
    await page.locator("#company-geography").screenshot({
      path: testInfo.outputPath("company-geography-real-map-desktop.png"),
    });
  }

  await page.setViewportSize({ width: 1000, height: 900 });
  await page.locator("#company-geography").scrollIntoViewIfNeeded();
  await page.waitForTimeout(250);
  await expect(mapShell).toHaveCSS("height", "430px");
  await expect(mapShell.locator("canvas")).toBeVisible();
  await expect(islandInset).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= document.documentElement.clientWidth,
    ),
  ).toBe(true);
  if (process.env.JZ_VISUAL_QA === "1") {
    await page.locator("#company-geography").screenshot({
      path: testInfo.outputPath("company-geography-real-map-medium.png"),
    });
  }

  await page.setViewportSize({ width: 560, height: 900 });
  await page.locator("#company-geography").scrollIntoViewIfNeeded();
  await page.waitForTimeout(250);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= document.documentElement.clientWidth,
    ),
  ).toBe(true);
  await expect(mapShell).toHaveCSS("height", "360px");
  await expect(mapShell.locator("canvas")).toBeVisible();
  await expect(islandInset).toBeVisible();
  await expect(page.getByText("UNHANDLED SCRIPT ERROR")).toHaveCount(0);
  expect(pageErrors).toEqual([]);
  if (process.env.JZ_VISUAL_QA === "1") {
    await page.locator("#company-geography").screenshot({
      path: testInfo.outputPath("company-geography-real-map-mobile.png"),
    });
  }
});
