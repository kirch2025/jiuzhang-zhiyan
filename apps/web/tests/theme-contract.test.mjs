import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const appShellUrl = new URL("../app/components/AppShell.tsx", import.meta.url);
const globalSecuritySearchUrl = new URL(
  "../app/components/GlobalSecuritySearch.tsx",
  import.meta.url,
);
const settingsUrl = new URL("../app/SettingsPage.tsx", import.meta.url);
const manualAccountSettingsUrl = new URL(
  "../app/components/ManualAccountSettings.tsx",
  import.meta.url,
);
const layoutUrl = new URL("../app/layout.tsx", import.meta.url);
const authGateUrl = new URL(
  "../app/components/ApplicationAuthGate.tsx",
  import.meta.url,
);
const loginPageUrl = new URL("../app/LoginPage.tsx", import.meta.url);
const changePasswordPageUrl = new URL(
  "../app/ChangePasswordPage.tsx",
  import.meta.url,
);
const userAccessSettingsUrl = new URL(
  "../app/components/UserAccessSettings.tsx",
  import.meta.url,
);
const auditTrailSettingsUrl = new URL(
  "../app/components/AuditTrailSettings.tsx",
  import.meta.url,
);
const dashboardUrl = new URL("../app/Dashboard.tsx", import.meta.url);
const foundationOverviewUrl = new URL(
  "../app/components/FoundationOverview.tsx",
  import.meta.url,
);
const marketTreemapUrl = new URL(
  "../app/components/MarketTreemap.tsx",
  import.meta.url,
);
const marketRegimeCenterUrl = new URL(
  "../app/components/MarketRegimeCenter.tsx",
  import.meta.url,
);
const marketTechnicalBreadthUrl = new URL(
  "../app/components/MarketTechnicalBreadth.tsx",
  import.meta.url,
);
const quantCommandCenterUrl = new URL(
  "../app/components/QuantCommandCenter.tsx",
  import.meta.url,
);
const manualAccountCommandChartUrl = new URL(
  "../app/components/ManualAccountCommandChart.tsx",
  import.meta.url,
);
const securityResearchDrawerUrl = new URL(
  "../app/components/SecurityResearchDrawer.tsx",
  import.meta.url,
);
const chartsUrl = new URL("../app/components/QuantCharts.tsx", import.meta.url);
const workspacesUrl = new URL("../app/components/ResearchWorkspace.tsx", import.meta.url);
const credentialsUrl = new URL("../app/components/CredentialSettings.tsx", import.meta.url);
const marketWorkspaceUrl = new URL("../app/components/MarketWorkspace.tsx", import.meta.url);
const companyGeographyUrl = new URL(
  "../app/components/CompanyGeographyMap.tsx",
  import.meta.url,
);
const companyGeographyChartUrl = new URL(
  "../app/components/CompanyGeographyEChart.tsx",
  import.meta.url,
);
const approvedProvinceMapAssetUrl = new URL(
  "../app/components/ApprovedProvinceMapAsset.ts",
  import.meta.url,
);
const provinceMapManifestUrl = new URL(
  "../public/maps/china-provinces/asset-manifest.json",
  import.meta.url,
);
const marketDragonTigerUrl = new URL("../app/components/MarketDragonTigerPanel.tsx", import.meta.url);
const crossAssetMacroUrl = new URL("../app/components/CrossAssetMacroPanel.tsx", import.meta.url);
const screenerWorkspaceUrl = new URL(
  "../app/components/ScreenerWorkspace.tsx",
  import.meta.url,
);
const governanceWorkspaceUrl = new URL(
  "../app/components/DataGovernanceWorkspace.tsx",
  import.meta.url,
);
const factorWorkspaceUrl = new URL(
  "../app/components/FactorWorkspace.tsx",
  import.meta.url,
);
const researchPageHeaderUrl = new URL(
  "../app/components/ResearchPageHeader.tsx",
  import.meta.url,
);
const researchDecisionBarUrl = new URL(
  "../app/components/ResearchDecisionBar.tsx",
  import.meta.url,
);
const factorResearchChartsUrl = new URL(
  "../app/components/FactorResearchCharts.tsx",
  import.meta.url,
);
const linearModelWorkspaceUrl = new URL(
  "../app/components/LinearModelWorkspace.tsx",
  import.meta.url,
);
const turnoverControlWorkspaceUrl = new URL(
  "../app/components/TurnoverControlWorkspace.tsx",
  import.meta.url,
);
const scoreStabilityWorkspaceUrl = new URL(
  "../app/components/ScoreStabilityWorkspace.tsx",
  import.meta.url,
);
const executablePortfolioWorkspaceUrl = new URL(
  "../app/components/ExecutablePortfolioWorkspace.tsx",
  import.meta.url,
);
const brokerExecutionPanelUrl = new URL(
  "../app/components/BrokerExecutionPanel.tsx",
  import.meta.url,
);
const riskMonitorPanelUrl = new URL(
  "../app/components/RiskMonitorPanel.tsx",
  import.meta.url,
);
const portfolioRiskWorkspaceUrl = new URL(
  "../app/components/PortfolioRiskWorkspace.tsx",
  import.meta.url,
);
const jiuzhangAiWorkspaceUrl = new URL(
  "../app/components/JiuzhangAiWorkspace.tsx",
  import.meta.url,
);
const forwardAdvancementPanelUrl = new URL(
  "../app/components/ForwardAdvancementPanel.tsx",
  import.meta.url,
);
const forwardContinuationPanelUrl = new URL(
  "../app/components/ForwardContinuationPanel.tsx",
  import.meta.url,
);
const forwardStabilityPanelUrl = new URL(
  "../app/components/ForwardStabilityPanel.tsx",
  import.meta.url,
);
const strategyResearchHeaderUrl = new URL(
  "../app/components/StrategyResearchHeader.tsx",
  import.meta.url,
);
const strategyAiDrawerUrl = new URL(
  "../app/components/StrategyAiDrawer.tsx",
  import.meta.url,
);
const tradeabilityWorkspaceUrl = new URL(
  "../app/components/TradeabilityWorkspace.tsx",
  import.meta.url,
);
const backtestCenterWorkspaceUrl = new URL(
  "../app/components/BacktestCenterWorkspace.tsx",
  import.meta.url,
);
const automationSettingsUrl = new URL(
  "../app/components/AutomationSettings.tsx",
  import.meta.url,
);
const stylesUrl = new URL("../app/globals.css", import.meta.url);

test("supports dark, light and system display modes", async () => {
  const [appShell, settings, layout, styles] = await Promise.all([
    readFile(appShellUrl, "utf8"),
    readFile(settingsUrl, "utf8"),
    readFile(layoutUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  assert.match(appShell, /type ThemeMode = "dark" \| "light" \| "system"/);
  assert.match(appShell, /jiuzhang-display-mode/);
  assert.match(appShell, /prefers-color-scheme: dark/);
  assert.match(appShell, /DATA \/ RESEARCH/);
  assert.match(appShell, /researchSnapshot\.dates\.price_date/);
  assert.match(appShell, /compactDate\(researchSnapshot\.as_of_date\)/);
  assert.match(settings, /data-testid=\{`theme-\$\{option\.value\}`\}/);
  assert.match(settings, /theme-preview-rail/);
  assert.match(settings, /display-preview-content/);
  assert.match(styles, /\.theme-preview\.light/);
  assert.match(styles, /\.theme-preview\.system/);
  assert.match(styles, /\[data-theme="light"\] \.cross-asset-panel/);
  assert.match(styles, /\[data-theme="light"\] \.cross-asset-header/);
  assert.match(styles, /\[data-theme="light"\] \.broker-board/);
  assert.match(styles, /\[data-theme="light"\] \.backtest-center-workspace/);
  assert.match(styles, /\[data-theme="light"\] \.backtest-proposal-zone/);
  assert.match(styles, /\[data-theme="light"\] \.backtest-ml-operations/);
  assert.match(styles, /\[data-theme="light"\] \.cockpit-dashboard \.market-operations-panel/);
  assert.match(styles, /\[data-theme="light"\] \.cockpit-dashboard \.quant-strategy-card/);
  assert.match(styles, /\[data-theme="light"\] \.cockpit-dashboard \.quant-regime-card/);
  assert.match(styles, /\[data-theme="light"\] \.cockpit-dashboard \.quant-risk-card/);
  assert.doesNotMatch(styles, /#0d1c18 0 48%, #f4f6f3 48%/);
  assert.match(layout, /document\.documentElement\.dataset\.theme/);
  assert.doesNotMatch(layout, /codex-preview/);
});

test("hard-blocks forward orders when point-in-time inputs are incomplete", async () => {
  const panel = await readFile(forwardAdvancementPanelUrl, "utf8");

  assert.match(panel, /\/models\/forward-advancement/);
  assert.match(panel, /未知 ST 不按非 ST 处理/);
  assert.match(panel, /门禁未通过时\s*不生成订单、不推进账户净值/);
  assert.match(panel, /模型不调参、不重训、不升级 LightGBM/);
  assert.doesNotMatch(panel, /自动下单已启用|收益承诺/);
});

test("exposes the PostgreSQL setup fields without echoing a password", async () => {
  const settings = await readFile(settingsUrl, "utf8");

  for (const field of ["host", "port", "username", "password", "database", "sslmode"]) {
    assert.match(settings, new RegExp(`name="${field}"`));
  }
  assert.match(settings, /type="password"/);
  assert.match(settings, /api\/v1\/system\/database\/test/);
  assert.match(settings, /method: "PUT"/);
  assert.match(settings, /数据库配置已加密保存/);
});

test("provides a collapsible sidebar and categorized settings page", async () => {
  const [appShell, settings, manualAccountSettings, styles] = await Promise.all([
    readFile(appShellUrl, "utf8"),
    readFile(settingsUrl, "utf8"),
    readFile(manualAccountSettingsUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  assert.match(appShell, /jiuzhang-sidebar-collapsed/);
  assert.match(appShell, /收缩菜单栏/);
  assert.match(appShell, /href="\/settings"/);
  assert.match(appShell, /brand-mark-glyph/);
  assert.match(appShell, /aria-label="Quant Intelligence"/);
  assert.match(appShell, /<span aria-hidden="true">九<\/span>/);
  for (const group of ["市场与数据", "研究与策略", "组合与智能"]) {
    assert.match(appShell, new RegExp(group));
  }
  assert.match(appShell, /function SidebarNavIcon/);
  assert.match(appShell, /aria-current=\{active === item\.label \? "page" : undefined\}/);
  assert.match(appShell, /<details className=\{`system-health system-health-\$\{systemHealthTone\}`\}>/);
  assert.match(appShell, /className="mobile-nav-button"/);
  assert.match(appShell, /className=\{`sidebar-backdrop \$\{mobileMenuOpen \? "visible" : ""\}`\}/);
  assert.match(styles, /\.brand-copy\s*\{[^}]*width:\s*120px/s);
  assert.match(styles, /\.brand-name\s*\{[^}]*justify-content:\s*space-between/s);
  assert.match(styles, /\.brand-subtitle\s*\{[^}]*text-align-last:\s*justify/s);
  assert.match(styles, /JZ Global Sidebar Navigation V3/);
  assert.match(styles, /\.nav-group-label/);
  assert.match(styles, /\.nav-item\.active::before/);
  assert.match(styles, /\.system-health-panel/);
  assert.match(styles, /@media \(max-width: 760px\)/);
  for (const label of ["配置总览", "外观显示", "数据库", "数据源", "任务调度", "AI模型", "实操账户", "报告通知", "安全审计"]) {
    assert.match(settings, new RegExp(label));
  }
  for (const group of ["控制台", "基础环境", "数据与计算", "业务账户", "治理策略"]) {
    assert.match(settings, new RegExp(group));
  }
  for (const label of ["账户概况", "资金管理", "风险偏好", "策略绑定", "审计记录"]) {
    assert.match(manualAccountSettings, new RegExp(label));
  }
  assert.match(manualAccountSettings, /充值和取现只登记外部券商账户的真实资金变化/);
  assert.match(manualAccountSettings, /自动下单、杠杆与融券永久关闭/);
  assert.match(manualAccountSettings, /Promise\.allSettled/);
  assert.match(manualAccountSettings, /仓位建议按当前可观察净值计算/);
  assert.match(manualAccountSettings, /子视图按各自接口独立核验/);
  assert.match(settings, /CONFIGURATION READINESS/);
  assert.match(settings, /CONFIGURATION MAP/);
  assert.match(settings, /settings-context-bar/);
  assert.match(settings, /aria-controls={`settings-panel-\${tab\.id}`}/);
  assert.match(settings, /window\.history\.replaceState/);
  assert.match(settings, /状态不可用/);
  assert.match(settings, /当前仅展示规划结构，不提供无效表单、假状态或不可追溯的保存操作/);
  assert.match(styles, /\.settings-readiness-grid/);
  assert.match(styles, /container:\s*settings-workspace\s*\/\s*inline-size/);
  assert.match(styles, /@container settings-workspace/);
  assert.match(styles, /\.settings-sidebar-summary/);
  assert.match(styles, /\.database-settings-grid/);
  assert.match(styles, /\.manual-settings-tabs/);
  assert.match(styles, /\.manual-account-modal/);
});

test("configures bounded post-close automation without unbounded polling", async () => {
  const [automation, strategyHeader, styles] = await Promise.all([
    readFile(automationSettingsUrl, "utf8"),
    readFile(strategyResearchHeaderUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  assert.match(automation, /\/system\/automation\/daily-sync/);
  assert.match(automation, /15:30/);
  assert.match(automation, /17:30/);
  assert.match(automation, /休市日不运行/);
  assert.match(automation, /最多两次尝试/);
  assert.match(automation, /不调参、不重训、不启用自动交易/);
  assert.match(automation, /\/system\/task-control/);
  assert.match(automation, /统一任务控制中心/);
  assert.match(automation, /二期控制能力放行门禁/);
  assert.match(automation, /强控制继续锁定/);
  assert.match(automation, /二期受控操作/);
  assert.match(automation, /受控人工补齐/);
  assert.match(automation, /实时刷新与陈旧判定/);
  assert.match(automation, /底层采集/);
  assert.match(automation, /页面检查/);
  assert.match(automation, /盘后资金18:15/);
  assert.match(automation, /次晨两融08:45/);
  assert.match(automation, /force: false/);
  assert.match(automation, /setInterval\(\(\) => void load\(\), 15_000\)/);
  assert.match(automation, /clearInterval\(timer\)/);
  assert.match(strategyHeader, /AUTOMATION_API/);
  assert.match(strategyHeader, /自动.*primary_time/);
  assert.match(styles, /\.automation-boundary/);
  assert.match(styles, /\.task-control-center/);
  assert.match(styles, /\.task-readiness-grid/);
  assert.match(styles, /\.task-action-grid/);
  assert.match(styles, /\.task-refresh-grid/);
  assert.doesNotMatch(automation, /while\s*\(true\)/);
});

test("provides encrypted data-source and multi-provider AI credential forms without embedded keys", async () => {
  const [settings, credentials] = await Promise.all([
    readFile(settingsUrl, "utf8"),
    readFile(credentialsUrl, "utf8"),
  ]);

  assert.match(settings, /DataSourcesSettings/);
  assert.match(settings, /AiModelSettings/);
  for (const field of ["tushare_token", "tdx_access_key", "api_key"]) {
    assert.match(credentials, new RegExp(`name="${field}"`));
  }
  assert.match(credentials, /type="password"/);
  assert.match(credentials, /\/data-sources\/test/);
  assert.match(credentials, /\/ai-model\/test/);
  assert.match(credentials, /\/ai-model\/providers/);
  assert.match(credentials, /openai_compatible/);
  assert.match(credentials, /自定义兼容服务/);
  assert.match(credentials, /加密保存/);
  assert.doesNotMatch(credentials, /[a-f0-9]{40,}/i);
  assert.doesNotMatch(credentials, /TDX-[A-Za-z0-9]{20,}/);
  assert.doesNotMatch(credentials, /tp-[a-z0-9]{20,}/);
});

test("keeps the cockpit professional and blocks unverified business values", async () => {
  const [appShell, dashboard, foundationOverview, quantCommandCenter, manualAccountCommandChart, charts, marketRegimeCenter, workspaces, styles] = await Promise.all([
    readFile(appShellUrl, "utf8"),
    readFile(dashboardUrl, "utf8"),
    readFile(foundationOverviewUrl, "utf8"),
    readFile(quantCommandCenterUrl, "utf8"),
    readFile(manualAccountCommandChartUrl, "utf8"),
    readFile(chartsUrl, "utf8"),
    readFile(marketRegimeCenterUrl, "utf8"),
    readFile(workspacesUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  for (const label of [
    "行情中心",
    "智能选股",
    "因子研究",
    "策略实验室",
    "回测中心",
    "组合与风险",
    "九章AI",
  ]) {
    assert.match(workspaces, new RegExp(label));
  }

  for (const route of [
    "/market",
    "/screener",
    "/factors",
    "/strategies",
    "/backtests",
    "/portfolio",
    "/ai",
  ]) {
    assert.match(appShell, new RegExp(`href: "${route}"`));
  }

  assert.match(dashboard, /可信数据模式/);
  assert.match(dashboard, /人工决策模式 · 自动交易关闭/);
  assert.match(dashboard, /\["01 · DECISION", "人工决策", "账户 · 预算 · 行动", "#strategy-risk-status"\]/);
  assert.match(foundationOverview, /series=\{chartSeries\}/);
  assert.match(foundationOverview, /source: "通达信 TDX"/);
  assert.match(foundationOverview, /regime=\{displayedRegime \?\? marketRegime\}/);
  assert.match(foundationOverview, /onSelectSecurity=\{setSelectedSecurity\}/);
  assert.match(foundationOverview, /useIntradaySnapshot/);
  assert.match(foundationOverview, /intradayMarket\?\.status === "ready"/);
  assert.match(foundationOverview, /capturedAt=\{useIntradaySnapshot \?/);
  assert.match(foundationOverview, /useIntradaySnapshot && intradayMarket\?\.snapshot/);
  assert.match(foundationOverview, /fallback=\{Boolean\(/);
  assert.match(foundationOverview, /cockpit-situation-ribbon/);
  assert.match(foundationOverview, /cockpit-attention-bar/);
  assert.match(foundationOverview, /当前市场关注事项/);
  assert.match(foundationOverview, /核验人工行动/);
  assert.match(foundationOverview, /核验全部快照/);
  assert.match(foundationOverview, /INTRADAY_VERIFICATION_API/);
  assert.match(foundationOverview, /逐只检查交易日、来源、OHLC关系、价格范围及成交量额/);
  assert.match(styles, /\.batch-verification-button/);
  assert.match(foundationOverview, /市场一秒态势摘要/);
  assert.match(quantCommandCenter, /01 · PORTFOLIO COMMAND DECK/);
  assert.doesNotMatch(foundationOverview, /<h2>人工决策与风险<\/h2>/);
  assert.match(foundationOverview, /02 · MARKET PANORAMA/);
  assert.match(foundationOverview, /03 · INDEX LINKAGE/);
  assert.match(foundationOverview, /04 · RESEARCH GOVERNANCE/);
  assert.match(foundationOverview, /05 · DATA FOUNDATION/);
  assert.doesNotMatch(quantCommandCenter, /className="quant-regime-card"/);
  assert.match(quantCommandCenter, /mode === "intraday" && !fallback/);
  assert.match(quantCommandCenter, /收盘 \$\{regime\?\.trade_date/);
  assert.match(marketRegimeCenter, /shadow\.status === "ready"/);
  assert.match(marketRegimeCenter, /\["open", "lunch"\]\.includes\(shadow\.session\)/);
  for (const endpoint of [
    "/models/broker-execution/overview",
    "/models/forward-advancement/overview",
    "/models/risk-monitor",
  ]) {
    assert.match(quantCommandCenter, new RegExp(endpoint));
  }
  for (const label of [
    "人工实操账户",
    "行动、事件与风险",
    "资金流向与拥挤度",
    "事件驱动与研究日历",
  ]) {
    assert.match(quantCommandCenter, new RegExp(label));
  }
  assert.match(quantCommandCenter, /数据契约未验收，不展示数值/);
  assert.match(quantCommandCenter, /研究风控仅预警 · 不自动交易/);
  for (const label of ["决策总览", "资金与交易", "持仓与绩效", "规则与对照"]) {
    assert.match(quantCommandCenter, new RegExp(label));
  }
  assert.match(quantCommandCenter, /manual-account-tabs/);
  assert.match(quantCommandCenter, /manual-command-hero/);
  assert.match(quantCommandCenter, /ManualAccountCommandChart/);
  assert.match(quantCommandCenter, /manual-account-details/);
  assert.match(manualAccountCommandChart, /GaugeChart/);
  assert.match(manualAccountCommandChart, /当前权益仓位/);
  assert.match(manualAccountCommandChart, /总仓位上限/);
  assert.match(manualAccountCommandChart, /renderer: "canvas"/);
  assert.match(quantCommandCenter, /manual-decision-strip/);
  assert.match(quantCommandCenter, /manual-readiness-details/);
  assert.match(quantCommandCenter, /随当前净值动态计算/);
  assert.match(quantCommandCenter, /人工账户是唯一正式绩效口径/);
  assert.match(quantCommandCenter, /充值/);
  assert.match(quantCommandCenter, /取现/);
  assert.match(quantCommandCenter, /人工交易/);
  assert.match(quantCommandCenter, /manual-account-modal/);
  assert.match(quantCommandCenter, /manual-fill-core-grid/);
  assert.match(quantCommandCenter, /manual-fill-fee-grid/);
  assert.match(quantCommandCenter, /manual-fee-summary/);
  assert.match(quantCommandCenter, /manual-fill-actions/);
  assert.match(quantCommandCenter, /系统自动费用 · 由你确认/);
  assert.match(quantCommandCenter, /fee-quote/);
  assert.match(quantCommandCenter, /fee_quote_fingerprint/);
  assert.match(quantCommandCenter, /确认费用并录入成交回报/);
  assert.match(quantCommandCenter, /软预警人工确认理由（必填）/);
  assert.match(quantCommandCenter, /请先填写人工确认理由/);
  assert.match(styles, /\.manual-fill-fee-grid/);
  assert.match(styles, /\.manual-fee-summary/);
  assert.match(styles, /\.manual-pretrade-acknowledgement/);
  assert.match(styles, /\.manual-account-modal \.manual-fill-actions[\s\S]*position:\s*sticky/);
  assert.match(styles, /grid-template-columns:\s*repeat\(3, minmax\(0, 1fr\)\)/);
  assert.match(quantCommandCenter, /实操证据与交易边界/);
  assert.match(quantCommandCenter, /静态证据就绪/);
  assert.match(styles, /\.manual-readiness-details/);
  assert.match(quantCommandCenter, /人工行动/);
  assert.match(quantCommandCenter, /持仓事件/);
  assert.match(quantCommandCenter, /风险告警/);
  assert.match(quantCommandCenter, /position_events/);
  assert.match(quantCommandCenter, /position_event_state/);
  assert.match(quantCommandCenter, /未来45日已知事件/);
  assert.match(quantCommandCenter, /当前持仓与账户活动/);
  assert.match(quantCommandCenter, /manual-account-activity-deck/);
  assert.doesNotMatch(quantCommandCenter, /待完成解禁、减持与财报时点校验/);
  assert.match(quantCommandCenter, /selectedManualAction/);
  assert.match(quantCommandCenter, /\/settings\?tab=manual/);
  assert.match(quantCommandCenter, /市场驾驶舱策略与风险实况/);
  assert.match(quantCommandCenter, /market-operations-header/);
  assert.match(quantCommandCenter, /cockpit-decision-brief/);
  assert.match(quantCommandCenter, /账户决策中枢/);
  assert.match(quantCommandCenter, /资产与仓位/);
  assert.match(quantCommandCenter, /当前优先事项/);
  assert.match(quantCommandCenter, /账户门禁/);
  assert.match(quantCommandCenter, /完成盘前人工确认/);
  assert.match(quantCommandCenter, /broker-cash-confirmation/);
  assert.match(quantCommandCenter, /daily-candidate-freeze/);
  assert.match(quantCommandCenter, /前往实操账户处理/);
  assert.match(quantCommandCenter, /单券预算/);
  assert.match(quantCommandCenter, /资金与事件证据/);
  assert.match(quantCommandCenter, /自动交易永久关闭/);
  assert.match(quantCommandCenter, /\/market\/macro-calendar\/cockpit/);
  assert.match(quantCommandCenter, /今日及未来3个交易日 · 计划日≠数值已发布/);
  assert.match(quantCommandCenter, /macroAttentionLabels/);
  assert.doesNotMatch(quantCommandCenter, /ReservedSlot title="宏观经济日历"/);
  assert.doesNotMatch(quantCommandCenter, /量化作战指挥中心|QUANT OPERATIONS COMMAND/);
  assert.match(quantCommandCenter, /Number\(regime\.top10_amount_share\)\.toFixed\(2\)/);
  assert.doesNotMatch(quantCommandCenter, /includes\("exposure"\)/);
  assert.match(styles, /\.market-operations-panel/);
  assert.match(styles, /\.cockpit-situation-ribbon/);
  assert.match(styles, /\.cockpit-zone-heading/);
  assert.match(styles, /\.quant-command-summary/);
  assert.match(styles, /\.cockpit-decision-brief/);
  assert.match(styles, /\.cockpit-decision-signals/);
  assert.match(styles, /\.cockpit-execution-boundary/);
  assert.match(styles, /\.quant-command-grid/);
  assert.match(styles, /Market cockpit command deck V4/);
  assert.match(styles, /Market cockpit V5 · attention-first command surface/);
  assert.match(styles, /Market cockpit account command center V6/);
  assert.match(styles, /grid-template-areas:\s*"priority boundary"\s*"signals signals"/);
  assert.match(styles, /\.cockpit-attention-bar/);
  assert.match(styles, /grid-template-columns:\s*repeat\(4, minmax\(0, 1fr\)\)/);
  assert.match(styles, /grid-template-areas:\s*"account risk"/);
  assert.match(styles, /\.quant-position-event-list/);
  assert.match(styles, /\.manual-account-activity-deck/);
  assert.match(styles, /Manual account command deck V2/);
  assert.match(styles, /\.manual-command-hero/);
  assert.match(styles, /\.manual-account-allocation-chart/);
  assert.match(styles, /\.manual-account-details/);
  assert.match(styles, /\.manual-readiness-details/);
  assert.match(styles, /\.quant-manual-action-list/);
  assert.match(styles, /\.manual-rating-evidence/);
  assert.match(styles, /\.quant-reserved-slot/);
  assert.match(styles, /\.quant-macro-calendar/);
  assert.doesNotMatch(quantCommandCenter, /北向.{0,20}[+-]?\d+(\.\d+)?亿/);
  assert.doesNotMatch(quantCommandCenter, /美联储|CPI发布|示例事件|模拟资金/);
  assert.match(workspaces, /数据真实性门禁/);
  assert.match(workspaces, /未通过校验不展示数值/);
  assert.match(workspaces, /数据截止：—/);
  assert.match(charts, /renderer: "canvas"/);
  assert.match(charts, /source\.trim\(\)/);
  assert.match(charts, /version\.trim\(\)/);
  assert.match(styles, /--font-ui:/);
  assert.match(styles, /--font-number:/);
  assert.match(styles, /\.module-layout/);
  assert.doesNotMatch(styles, /KaiTi|STKaiti/);
  for (const source of [appShell, dashboard, foundationOverview, charts]) {
    assert.doesNotMatch(source, /3,412\.37|10,896\.21|1\.27万亿|\+12\.60%|82\.4亿/);
  }
});

test("connects market, governance and factor workspaces to real-data APIs", async () => {
  const [appShell, foundationOverview, market, governance, factors, linearModel, turnoverControl, scoreStability, executablePortfolio, brokerExecution, riskMonitor, forwardAdvancement, forwardContinuation, forwardStability, strategyResearchHeader, strategyAiDrawer, tradeability, styles] = await Promise.all([
    readFile(appShellUrl, "utf8"),
    readFile(foundationOverviewUrl, "utf8"),
    readFile(marketWorkspaceUrl, "utf8"),
    readFile(governanceWorkspaceUrl, "utf8"),
    readFile(factorWorkspaceUrl, "utf8"),
    readFile(linearModelWorkspaceUrl, "utf8"),
    readFile(turnoverControlWorkspaceUrl, "utf8"),
    readFile(scoreStabilityWorkspaceUrl, "utf8"),
    readFile(executablePortfolioWorkspaceUrl, "utf8"),
    readFile(brokerExecutionPanelUrl, "utf8"),
    readFile(riskMonitorPanelUrl, "utf8"),
    readFile(forwardAdvancementPanelUrl, "utf8"),
    readFile(forwardContinuationPanelUrl, "utf8"),
    readFile(forwardStabilityPanelUrl, "utf8"),
    readFile(strategyResearchHeaderUrl, "utf8"),
    readFile(strategyAiDrawerUrl, "utf8"),
    readFile(tradeabilityWorkspaceUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  assert.match(appShell, /href: "\/data-governance"/);
  assert.doesNotMatch(appShell, /组合与风险[^\n]+建设中|九章AI[^\n]+建设中/);
  assert.match(appShell, /label: "回测中心"/);
  assert.doesNotMatch(
    `${appShell}\n${foundationOverview}\n${market}\n${governance}\n${factors}`,
    /http:\/\/(?:localhost|127\.0\.0\.1):8000/,
  );
  assert.match(appShell, /\/api\/v1\/system\/ai-model/);
  assert.match(appShell, /\/api\/v1\/system\/data-sources\/tdx-health/);
  assert.match(appShell, /通达信/);
  assert.match(appShell, /通信正常/);
  assert.match(appShell, /通信异常/);
  assert.match(foundationOverview, /\/api\/v1\/market\/indices\/realtime/);
  assert.match(foundationOverview, /上证指数|marketIndices/);
  assert.match(styles, /@keyframes market-ticker-scroll/);
  assert.match(styles, /translateX\(-50%\)/);
  assert.match(appShell, /provider_name/);
  assert.match(appShell, /已配置，当前模型/);
  assert.doesNotMatch(appShell, /api_key[^_]/);
  assert.match(market, /const API_BASE = "\/api\/v1"/);
  assert.match(market, /\/market\/heatmap/);
  assert.match(market, /\/market\/securities/);
  assert.match(market, /research-profile/);
  assert.match(market, /\/daily\?limit=240/);
  assert.match(market, /end_date=/);
  assert.match(market, /不混用跨日数值/);
  assert.match(market, /tradeability_trade_date/);
  assert.match(market, /SecurityCandleChart/);
  assert.match(market, /market_source/);
  assert.match(governance, /const DATA_API = "\/api\/v1\/data"/);
  assert.match(governance, /\/overview/);
  assert.match(governance, /\/sync\/\$\{backfillType\}/);
  assert.match(governance, /"daily-backfill"/);
  assert.match(governance, /"reference-backfill"/);
  assert.match(governance, /"dividend-backfill"/);
  assert.match(governance, /\/sync\/jobs/);
  assert.match(governance, /\/batches/);
  assert.match(governance, /\/quality\/issues/);
  assert.match(factors, /\/factors\/overview/);
  assert.match(factors, /\/factors\/definitions/);
  assert.match(factors, /\/factors\/securities/);
  assert.match(factors, /signal_available_date/);
  assert.match(factors, /observed_tradeable/);
  assert.match(factors, /\/factors\/research\/overview/);
  assert.match(factors, /\/factors\/research\/evaluations/);
  assert.match(factors, /RankIC/);
  assert.match(factors, /市值中性化已启用/);
  assert.match(factors, /mean_industry_neutral_rank_ic/);
  assert.match(factors, /average_industry_coverage/);
  assert.match(factors, /\/factors\/research\/fundamentals/);
  assert.match(linearModel, /\/models\/linear/);
  assert.match(turnoverControl, /\/models\/turnover-control/);
  assert.match(scoreStability, /\/models\/score-stability/);
  assert.match(scoreStability, /五日均分 \+ 20% 替换上限/);
  assert.match(scoreStability, /所有展示均来自 PostgreSQL 审计记录/);
  assert.match(scoreStability, /拒绝晋级/);
  assert.doesNotMatch(scoreStability, /LightGBM|收益承诺/);
  assert.match(executablePortfolio, /\/models\/executable-portfolio/);
  assert.match(executablePortfolio, /卖不掉真实留仓/);
  assert.match(executablePortfolio, /缺数不等于可成交/);
  assert.match(executablePortfolio, /PostgreSQL 执行与拒单证据/);
  assert.match(executablePortfolio, /\/models\/terminal-positions/);
  assert.match(executablePortfolio, /未解决事件不生成实际收益/);
  assert.match(executablePortfolio, /不调参、不升级 LightGBM/);
  assert.match(executablePortfolio, /逐日常驻卖单/);
  assert.match(executablePortfolio, /\/models\/portfolio-nav/);
  assert.match(executablePortfolio, /逐日持仓、现金、成交与双情景净值总账/);
  assert.match(executablePortfolio, /终端回收未知期间不生成正式治理净值/);
  assert.match(executablePortfolio, /已内嵌后复权，不重复增加现金/);
  assert.match(executablePortfolio, /经济单位 · 非券商整手/);
  assert.doesNotMatch(executablePortfolio, /收益承诺|虚构/);
  assert.match(executablePortfolio, /BrokerExecutionPanel/);
  assert.match(brokerExecution, /\/models\/broker-execution/);
  assert.match(brokerExecution, /参考账户资金、整手、税费、滑点与成交容量总账/);
  assert.match(brokerExecution, /不是券商成交单、实盘业绩或投资建议/);
  assert.match(brokerExecution, /无调参 · 无 LightGBM 升级/);
  assert.match(brokerExecution, /broker_execution_daily/);
  assert.doesNotMatch(brokerExecution, /收益承诺|自动下单/);
  assert.match(executablePortfolio, /RiskMonitorPanel/);
  assert.match(riskMonitor, /\/models\/risk-monitor/);
  assert.match(riskMonitor, /历史基线就绪，尚无前瞻业绩/);
  assert.match(riskMonitor, /内部全市场等权代理 · 非官方指数/);
  assert.match(riskMonitor, /主动残差包含交易时点差异 · 不命名为Alpha/);
  assert.match(riskMonitor, /不使用当前行业回填历史/);
  assert.doesNotMatch(riskMonitor, /收益承诺|自动下单已启用/);
  assert.match(executablePortfolio, /ForwardContinuationPanel/);
  assert.match(forwardContinuation, /\/models\/forward-advancement\/overview/);
  assert.match(forwardContinuation, /不调参 · 不重训 · 不升级 LightGBM/);
  assert.match(forwardContinuation, /受治理净值在退市遗留仓位处置前保持空值/);
  assert.match(forwardContinuation, /缺失.*非法/);
  assert.doesNotMatch(forwardContinuation, /收益承诺|自动下单已启用/);
  assert.match(executablePortfolio, /ForwardStabilityPanel/);
  assert.match(executablePortfolio, /StrategyResearchHeader/);
  assert.match(executablePortfolio, /activeView === "overview"/);
  assert.match(executablePortfolio, /activeView === "execution"/);
  assert.match(executablePortfolio, /activeView === "forward"/);
  assert.match(executablePortfolio, /activeView === "risk"/);
  assert.match(executablePortfolio, /activeView === "stability"/);
  assert.match(executablePortfolio, /activeView === "audit"/);
  assert.match(forwardStability, /\/models\/forward-stability/);
  assert.match(forwardStability, /至少累计.*日后才允许判断稳定性/);
  assert.match(forwardStability, /诊断性漂移不等于模型失效/);
  assert.match(forwardStability, /VerifiedTimeSeriesChart/);
  assert.match(forwardStability, /forward_stability_period/);
  assert.match(forwardStability, /仅看观察项/);
  assert.match(forwardStability, /观察差不命名为 Alpha/);
  assert.match(forwardStability, /不得用于自动调参、模型晋级或实盘交易/);
  assert.doesNotMatch(forwardStability, /收益承诺|自动下单已启用/);
  assert.match(strategyResearchHeader, /role="tablist"/);
  assert.match(strategyResearchHeader, /aria-selected=/);
  for (const label of [
    "研究总览",
    "执行与账本",
    "前瞻推进",
    "风险监控",
    "稳定性",
    "审计证据",
  ]) {
    assert.match(strategyResearchHeader, new RegExp(label));
  }
  assert.match(strategyResearchHeader, /ST 状态门禁/);
  assert.match(strategyResearchHeader, /涨跌停门禁/);
  assert.match(strategyResearchHeader, /自动模型替换观察/);
  assert.match(strategyResearchHeader, /不阻断人工实操/);
  assert.match(strategyResearchHeader, /<details className="strategy-lineage-details">/);
  assert.match(strategyResearchHeader, /models\/forward-advancement\/overview/);
  assert.match(strategyResearchHeader, /models\/risk-monitor\/overview/);
  assert.match(strategyResearchHeader, /models\/forward-stability\/overview/);
  assert.match(strategyResearchHeader, /models\/research-freshness/);
  assert.match(strategyResearchHeader, /models\/research-advancement/);
  assert.match(strategyResearchHeader, /行情 \/ 每日指标/);
  assert.match(strategyResearchHeader, /冻结模型评分/);
  assert.match(strategyResearchHeader, /禁止宣称当日策略/);
  assert.match(strategyResearchHeader, /推进至最新/);
  assert.match(strategyResearchHeader, /frozen_weight_fingerprint/);
  assert.match(styles, /\.strategy-freshness-grid/);
  assert.match(strategyResearchHeader, /九章AI解读/);
  assert.match(executablePortfolio, /StrategyAiDrawer/);
  assert.match(strategyAiDrawer, /\/api\/v1\/ai\/strategy-analysis/);
  assert.match(strategyAiDrawer, /结构化证据驱动/);
  assert.match(strategyAiDrawer, /AI模型：\{modelState\?\.provider_name/);
  assert.match(strategyAiDrawer, /证据事实/);
  assert.match(strategyAiDrawer, /研究假设/);
  assert.match(strategyAiDrawer, /后续研究建议/);
  assert.match(strategyAiDrawer, /数据已经更新，建议重新生成/);
  assert.match(strategyAiDrawer, /不自动调参 · 不产生交易指令/);
  assert.doesNotMatch(strategyAiDrawer, /Authorization|Bearer\s|api_key\s*:/);
  assert.match(forwardAdvancement, /逐日输入完整性热力图/);
  assert.match(forwardAdvancement, /data-ready=/);
  assert.match(styles, /\.strategy-command-center/);
  assert.match(styles, /\.strategy-tablist/);
  assert.match(styles, /\.stability-insight-grid/);
  assert.match(styles, /\.drift-track/);
  assert.match(styles, /\.strategy-ai-drawer/);
  assert.match(styles, /\.forward-readiness-visual/);
  assert.match(tradeability, /\/data\/tradeability/);
  assert.match(tradeability, /未知状态保持未知/);
  assert.match(tradeability, /T\+1必须结合账户持仓批次判断/);
  assert.match(tradeability, /禁止模型v1\.3重算/);
  assert.match(tradeability, /当前主数据名称（仅展示）/);
  assert.doesNotMatch(tradeability, /收益承诺|虚构/);
  assert.match(turnoverControl, /排名缓冲组合/);
  assert.match(turnoverControl, /不得宣称为未见测试集/);
  assert.match(turnoverControl, /禁止直接进入实盘或候选发布/);
  assert.doesNotMatch(turnoverControl, /LightGBM|收益承诺/);
  assert.match(linearModel, /训练期双分段同向/);
  assert.match(linearModel, /样本外测试/);
  assert.match(linearModel, /Top100调仓压力诊断/);
  assert.match(linearModel, /缺少历史ST与涨跌停状态/);
  assert.doesNotMatch(linearModel, /LightGBM|收益承诺/);
  assert.doesNotMatch(market, /3,412\.37|10,896\.21|\+12\.60%/);
  assert.doesNotMatch(governance, /3,412\.37|10,896\.21|\+12\.60%/);
});

test("adds governed company geography discovery with a local personal-research map gate", async () => {
  const [market, geography, chart, assetGate, manifestText, styles] = await Promise.all([
    readFile(marketWorkspaceUrl, "utf8"),
    readFile(companyGeographyUrl, "utf8"),
    readFile(companyGeographyChartUrl, "utf8"),
    readFile(approvedProvinceMapAssetUrl, "utf8"),
    readFile(provinceMapManifestUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);
  const manifest = JSON.parse(manifestText);

  assert.match(market, /\/market\/company-geography/);
  assert.match(market, /<CompanyGeographyMap/);
  assert.match(market, /省级地区/);
  assert.match(market, /全部城市/);
  assert.match(geography, /currently_listed_a_share/);
  assert.match(geography, /security_company_profile_snapshot\.latest_valid/);
  assert.match(geography, /不描绘国界或行政区域界线/);
  assert.match(geography, /security_codes/);
  assert.match(geography, /loadApprovedProvinceMapAsset/);
  assert.match(geography, /地图资产门禁待通过/);
  assert.match(chart, /MapChart/);
  assert.match(chart, /registerMap/);
  assert.match(chart, /selectedMode: "single"/);
  assert.match(chart, /company-geography-main-map/);
  assert.match(chart, /company-geography-island-inset/);
  assert.match(chart, /南海诸岛 · 示意/);
  assert.match(assetGate, /SHA-256/);
  assert.match(assetGate, /globalThis\.location\.origin/);
  assert.match(assetGate, /EXPECTED_PROVINCE_REGION_NAMES/);
  assert.match(assetGate, /personal_research/);
  assert.match(assetGate, /validateGeoJson/);
  assert.match(assetGate, /100000_JD/);
  assert.match(assetGate, /insetMapData/);
  assert.match(assetGate, /splitHainanMainIsland/);
  assert.match(chart, /DENSE_REGION_LABELS/);
  assert.match(chart, /COMPACT_REGION_LABELS/);
  assert.match(styles, /\.company-geography-tile-map/);
  assert.match(styles, /\.company-geography-approved-map/);
  assert.match(styles, /\.company-geography-island-inset-label/);
  assert.match(styles, /\.company-geography-keyboard-selector/);
  assert.match(styles, /data-intensity/);
  assert.equal(manifest.enabled, true);
  assert.equal(manifest.usage_mode, "personal_research");
  assert.equal(manifest.format, "geojson");
  assert.equal(manifest.approval.public_release_approved, false);
  assert.match(manifest.asset_path, /^\/maps\/china-provinces\/.*\.geojson$/);
  assert.doesNotMatch(`${geography}${chart}${assetGate}`, /china\.json|geoJSON|fetch\(["']https?:/);
});

test("builds factor research as an evidence-grounded visual laboratory", async () => {
  const [factors, charts, styles] = await Promise.all([
    readFile(factorWorkspaceUrl, "utf8"),
    readFile(factorResearchChartsUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  for (const contract of [
    "FACTOR RESEARCH LAB · EVIDENCE V2",
    "研究诊断",
    "因子全景",
    "方法治理",
    "证据追溯",
    "所选因子研究摘要",
    "五分组单调性",
    "年度 / 季度收益诊断",
    "滚动RankIC与20日均线",
    "IC分布与胜率形态",
    "标签对应因子日截止",
    "定义先验方向",
    "基本面候选因子就绪审计",
    "隔离研究层",
    "未进入选股评分",
  ]) {
    assert.match(factors, new RegExp(contract));
  }
  assert.match(factors, /\/factors\/research\/diagnostics\//);
  assert.match(factors, /\/factors\/research\/fundamentals/);
  assert.match(factors, /不是累计净值/);
  assert.match(factors, /重叠标签不得复合为组合净值/);
  assert.match(charts, /FactorQuintileChart/);
  assert.match(charts, /FactorRollingIcChart/);
  assert.match(charts, /FactorIcDistributionChart/);
  assert.match(charts, /movingAverage\(rankIc, 20\)/);
  assert.match(styles, /\.factor-lab-toolbar/);
  assert.match(factors, /<ResearchPageHeader/);
  assert.match(styles, /\.factor-local-nav/);
  assert.match(styles, /\.factor-decision-strip/);
  assert.match(styles, /\.factor-date-ledger/);
  assert.match(styles, /\.factor-period-grid/);
  assert.doesNotMatch(factors, /分层累计收益曲线|一键运行回测/);
});

test("uses one governed research header across all primary menu pages", async () => {
  const [
    header,
    dashboard,
    market,
    governance,
    factors,
    genericWorkspaces,
    strategies,
    backtests,
    styles,
  ] = await Promise.all([
    readFile(researchPageHeaderUrl, "utf8"),
    readFile(dashboardUrl, "utf8"),
    readFile(marketWorkspaceUrl, "utf8"),
    readFile(governanceWorkspaceUrl, "utf8"),
    readFile(factorWorkspaceUrl, "utf8"),
    readFile(workspacesUrl, "utf8"),
    readFile(executablePortfolioWorkspaceUrl, "utf8"),
    readFile(tradeabilityWorkspaceUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  assert.match(header, /market-research-header research-page-header/);
  assert.match(header, /market-research-header-side/);
  assert.match(header, /POSTGRESQL AUTHORITY/);
  for (const page of [
    dashboard,
    market,
    governance,
    factors,
    genericWorkspaces,
    strategies,
    backtests,
  ]) {
    assert.match(page, /<ResearchPageHeader/);
    assert.doesNotMatch(page, /<header className="module-heading"/);
  }
  assert.match(styles, /\.market-research-header\s*\{[^}]*height:\s*172px/s);
  assert.match(styles, /background-size:\s*78px 100%, 100% 42px/);
  assert.match(styles, /\.market-research-header::after/);
  assert.match(styles, /width:\s*3px/);
  assert.match(styles, /@media \(max-width: 840px\)[\s\S]*\.market-research-header[\s\S]*height:\s*auto/);
});

test("provides one real-data global security command across research menus", async () => {
  const [shell, search, market, styles] = await Promise.all([
    readFile(appShellUrl, "utf8"),
    readFile(globalSecuritySearchUrl, "utf8"),
    readFile(marketWorkspaceUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  assert.match(shell, /active !== "系统设置" \? <GlobalSecuritySearch/);
  assert.doesNotMatch(shell, /ticker-name|ticker-value|数据时钟/);
  assert.match(shell, /aria-label="数据权威状态"/);
  assert.match(shell, /\/api\/v1\/market\/intraday\/state/);
  assert.match(shell, /window\.setInterval\(refresh, 60_000\)/);
  assert.match(shell, /数据基准/);
  assert.match(shell, /证券覆盖/);
  assert.match(shell, /交易状态/);
  assert.match(shell, /质量门禁/);
  assert.match(shell, /证据详情/);
  assert.match(shell, /latest_expected_stock_count/);
  assert.match(shell, /latest_daily_sources/);
  assert.match(shell, /成交 \$\{compactCount\(dataOverview\?\.latest_traded_stock_count\)\}/);
  assert.match(shell, /停牌 \$\{compactCount\(dataOverview\?\.latest_suspended_stock_count\)\}/);
  assert.match(shell, /latest_unclassified_nontrading_stock_count/);
  assert.match(shell, /intradayClock\?\.status === "ready"/);
  assert.match(shell, /TDX未提供逐证券源时间/);
  assert.match(shell, /PostgreSQL有效日线/);
  assert.match(shell, /盘中快照仅作人工参考，不参与收盘研究、因子计算或回测/);
  assert.match(shell, /review_required_impacted_security_count/);
  assert.doesNotMatch(shell, /out_of_scope_quality_issue_count[^\n]+范围外审计/);
  assert.match(search, /\/market\/securities\?/);
  assert.match(search, /list_status:\s*"L"/);
  assert.match(search, /RESULT_LIMIT = 10/);
  assert.match(search, /window\.setTimeout\([\s\S]*200\)/);
  assert.match(search, /placeholder="代码 \/ 名称"/);
  assert.doesNotMatch(search, /placeholder=.*拼音/);
  assert.match(search, /event\.ctrlKey \|\| event\.metaKey/);
  assert.match(search, /role="combobox"/);
  assert.match(search, /role="listbox"/);
  assert.match(search, /\/market\?symbol=/);
  assert.match(market, /URLSearchParams\(window\.location\.search\)/);
  assert.match(market, /\.get\("symbol"\)/);
  assert.match(styles, /\.global-security-search-panel/);
  assert.match(styles, /\.global-security-search-panel > a\[aria-selected="true"\]/);
  assert.match(styles, /linear-gradient\(90deg,[^}]*var\(--accent\)/s);
  assert.match(styles, /\.data-authority-strip/);
  assert.match(styles, /\.data-evidence-panel/);
  assert.match(styles, /grid-template-columns:[\s\S]*minmax\(116px, \.78fr\)/);
});

test("builds data governance as a real-data command center", async () => {
  const [governance, styles] = await Promise.all([
    readFile(governanceWorkspaceUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  for (const section of [
    "DATA GOVERNANCE · AUTHORITATIVE EVIDENCE",
    "当前治理态势",
    "态势与阻断",
    "治理态势与多源链路",
    "多源接入与自动切换",
    "权威数据资产覆盖",
    "同步运行与批次验收",
    "批次血缘与验收明细",
    "质量处置与审计队列",
    "当前范围开放审计队列",
    "问题集中度",
    "历史数据分段回补",
  ]) {
    assert.match(governance, new RegExp(section));
  }
  for (const endpoint of [
    "/overview",
    "/sync/jobs",
    "/batches",
    "/quality/issues",
    "/quality/summary",
    "/data-sources",
    "/data-sources/tdx-health",
  ]) {
    assert.match(governance, new RegExp(endpoint));
  }
  assert.match(governance, /<ResearchPageHeader/);
  assert.match(governance, /accepted \/ candidates/);
  assert.match(governance, /normalized_candidate_count/);
  assert.match(governance, /当前失败/);
  assert.match(governance, /后续成功覆盖/);
  assert.match(governance, /存在局部阻断/);
  assert.match(governance, /out_of_scope_skipped_count/);
  assert.match(governance, /database_size_bytes/);
  assert.match(governance, /latest_trade_date/);
  assert.match(governance, /open_quality_issues/);
  assert.match(governance, /acknowledged_review_required_quality_issue_count/);
  assert.match(governance, /acknowledged_review_impacted_security_count/);
  assert.match(governance, /out_of_scope_quality_issue_count/);
  assert.match(governance, /当前范围开放审计/);
  assert.match(governance, /ISSUE_GUIDANCE/);
  assert.match(governance, /局部阻断/);
  assert.match(governance, /待复核/);
  assert.match(governance, /已复核隔离/);
  assert.match(governance, /范围外审计/);
  assert.match(governance, /默认不强制覆盖/);
  assert.match(governance, /数量不等同于质量评分/);
  assert.match(governance, /className="dg-command-grid"/);
  assert.match(governance, /className="dg-zone-heading"/);
  assert.match(governance, /className="dg-action-summary"/);
  assert.match(styles, /\.dg-command-grid/);
  assert.match(styles, /\.dg-zone-heading/);
  assert.match(styles, /\.dg-action-summary/);
  assert.match(styles, /\.dg-lineage/);
  assert.match(styles, /\.dg-batch-bars/);
  assert.match(styles, /\.dg-control-deck/);
  assert.match(styles, /\.dg-source-list/);
  assert.match(styles, /\.dg-quality-ranking/);
  assert.doesNotMatch(governance, /模拟数据|示例批次|虚构/);
});

test("builds the market center as a real-data research terminal", async () => {
  const [market, dragonTiger, styles] = await Promise.all([
    readFile(marketWorkspaceUrl, "utf8"),
    readFile(marketDragonTigerUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  for (const label of [
    "市场态势",
    "证券发现",
    "个股诊断",
    "行业联动",
    "龙虎榜",
    "跨资产",
    "横截面成交额",
    "成交额加权涨跌",
    "横截面因子暴露",
    "打开完整证据与受控AI解读",
  ]) {
    assert.match(market, new RegExp(label));
  }
  assert.match(market, /MarketHeatmapState/);
  assert.match(market, /current.*industry|当前行业非历史时点分类/);
  assert.match(market, /非官方市场指数/);
  assert.match(market, /不代表方向预测、评级或交易信号/);
  assert.doesNotMatch(market, /个股研究摘要|事件情报|主动买卖资金分档|收盘盘口快照|融资融券趋势/);
  assert.match(market, /\/market\/factor-style/);
  assert.match(market, /全市场当日风格/);
  assert.match(market, /因子风格证据暂不可用，不显示推算值/);
  assert.match(styles, /\.market-research-header/);
  assert.match(styles, /\.market-zone-heading/);
  assert.match(styles, /\.market-command-grid/);
  assert.match(styles, /\.market-pulse-grid/);
  assert.match(styles, /\.market-security-lineage/);
  assert.match(styles, /\.market-universe-table/);
  assert.match(styles, /\.market-industry-ranking/);
  assert.match(dragonTiger, /\/market\/dragon-tiger/);
  assert.match(dragonTiger, /SW2021历史成员关系/);
  assert.match(dragonTiger, /多原因已合并/);
  assert.match(dragonTiger, /不与席位二次相加/);
  assert.match(dragonTiger, /机构专用精确识别/);
  assert.match(dragonTiger, /结构共振与后验观察/);
  assert.match(dragonTiger, /近5日对前5日净额变化/);
  assert.match(dragonTiger, /重复上榜观察/);
  assert.match(dragonTiger, /公开席位活跃度/);
  assert.match(dragonTiger, /成熟.*上涨/);
  assert.match(styles, /\.market-dragon-analysis-grid/);
  assert.match(dragonTiger, /onOpenSecurity/);
  assert.match(styles, /\.market-dragon-panel/);
  assert.match(styles, /\.market-moneyflow-contract/);
  assert.match(styles, /\.market-orderbook-contract/);
  assert.doesNotMatch(market, /平安银行|贵州茅台|宁德时代/);
  assert.doesNotMatch(market, /3,412\.37|10,896\.21|82\.4亿/);
});

test("keeps provider brands out of generic AI business copy", async () => {
  const businessSurfaceUrls = [
    marketWorkspaceUrl,
    marketRegimeCenterUrl,
    workspacesUrl,
    screenerWorkspaceUrl,
    jiuzhangAiWorkspaceUrl,
    strategyAiDrawerUrl,
    securityResearchDrawerUrl,
    loginPageUrl,
    userAccessSettingsUrl,
    new URL("../app/ai/page.tsx", import.meta.url),
  ];
  const sources = await Promise.all(
    businessSurfaceUrls.map((sourceUrl) => readFile(sourceUrl, "utf8")),
  );

  for (const source of sources) {
    assert.doesNotMatch(source, /MiMo/i);
  }

  const credentialSettings = await readFile(credentialsUrl, "utf8");
  assert.match(credentialSettings, /Xiaomi MiMo/);
});

test("provides a complete point-in-time broker gold-list board", async () => {
  const [panel, styles] = await Promise.all([
    readFile(crossAssetMacroUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  assert.match(panel, /\/api\/v1\/market\/broker-recommendations/);
  assert.match(panel, /券商金股完整榜单/);
  assert.match(panel, /全部券商/);
  assert.match(panel, /全部行业/);
  assert.match(panel, /代码 \/ 名称/);
  assert.match(panel, /首次观测/);
  assert.match(panel, /不构成研究评级、目标价、买卖建议或收益预测/);
  assert.match(styles, /\.broker-board-filters/);
  assert.match(styles, /\.broker-board-list/);
});

test("renders a real-data market treemap with drilldown and dual area modes", async () => {
  const [foundationOverview, marketTreemap, marketRegimeCenter, styles] = await Promise.all([
    readFile(foundationOverviewUrl, "utf8"),
    readFile(marketTreemapUrl, "utf8"),
    readFile(marketRegimeCenterUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  assert.match(foundationOverview, /\/api\/v1\/market\/heatmap/);
  assert.match(foundationOverview, /\/api\/v1\/market\/regime/);
  assert.match(foundationOverview, /\/api\/v1\/market\/intraday\/state/);
  assert.match(foundationOverview, /intradayRegimeView/);
  assert.match(foundationOverview, /<MarketRegimeCenter/);
  assert.match(foundationOverview, /onSelectStock=\{setSelectedSecurity\}/);
  assert.match(marketRegimeCenter, /<MarketTreemap/);
  assert.match(marketRegimeCenter, /市场温度/);
  assert.match(marketRegimeCenter, /最近60个交易日/);
  assert.match(marketRegimeCenter, /不代表方向预测/);
  assert.match(marketRegimeCenter, /market-temperature-v1\.0/);
  assert.match(marketRegimeCenter, /缺失分项不静默填补/);
  assert.match(marketRegimeCenter, /TDX盘中横截面/);
  assert.match(marketRegimeCenter, /收盘权威/);
  assert.match(marketRegimeCenter, /评分覆盖70%/);
  assert.match(marketRegimeCenter, /不生成或提交交易指令/);
  assert.match(marketRegimeCenter, /comparable_score/);
  assert.match(marketRegimeCenter, /今日盘中参考/);
  assert.match(marketRegimeCenter, /青色虚线为今日70%同口径参考/);
  assert.match(marketRegimeCenter, /latestAuthority\?\.trade_date/);
  assert.match(marketRegimeCenter, /latestAuthority\?\.comparable_score/);
  assert.doesNotMatch(marketRegimeCenter, /history\.at\(-1\)\?\.trade_date/);
  assert.doesNotMatch(marketRegimeCenter, /MarkPointComponent/);
  assert.doesNotMatch(marketRegimeCenter, /markPoint/);
  assert.doesNotMatch(marketRegimeCenter, /symbol: "pin"/);
  assert.match(styles, /\.market-regime-sourcebar/);
  assert.doesNotMatch(marketRegimeCenter, /aria-label="趋势图时间口径"/);
  assert.doesNotMatch(marketRegimeCenter, /market-regime-history-toggle/);
  assert.match(marketTreemap, /TreemapChart/);
  assert.match(marketTreemap, /nodeClick: "zoomToNode"/);
  assert.match(marketTreemap, /leafDepth: 1/);
  assert.match(marketTreemap, /latest_inputs_aligned/);
  assert.match(marketTreemap, /latest_price_date/);
  assert.match(marketTreemap, /latest_size_date/);
  assert.match(marketTreemap, /成交额/);
  assert.match(marketTreemap, /流通市值/);
  assert.match(marketTreemap, /security_master\.current_industry/);
  assert.match(marketTreemap, /industryLabelFontSize/);
  assert.match(marketTreemap, /stockLabelFontSize/);
  assert.match(marketTreemap, /textBorderWidth: 2/);
  assert.match(marketTreemap, /fontSize: 13/);
  assert.match(styles, /\.market-treemap/);
  assert.match(styles, /\.heatmap-mode-switch/);
  assert.match(styles, /\.market-regime-main/);
  assert.match(styles, /\.market-regime-trend-chart/);
  assert.match(styles, /\.market-regime-sourcebar/);
  assert.doesNotMatch(marketTreemap, /平安银行|贵州茅台|宁德时代/);
  assert.doesNotMatch(marketRegimeCenter, /市场温度\s*62|1\.87万亿/);
});

test("renders gated KDJ breadth and Bollinger industry compression", async () => {
  const [foundationOverview, technicalBreadth, styles] = await Promise.all([
    readFile(foundationOverviewUrl, "utf8"),
    readFile(marketTechnicalBreadthUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  assert.match(foundationOverview, /\/api\/v1\/market\/technical-breadth/);
  assert.match(foundationOverview, /<MarketTechnicalBreadth/);
  assert.match(technicalBreadth, /全市场 K 值分布/);
  assert.match(technicalBreadth, /KDJ\(9,3,3\)/);
  assert.match(technicalBreadth, /K＜20 超卖集中/);
  assert.match(technicalBreadth, /K＞80 过热集中/);
  assert.match(technicalBreadth, /行业布林带宽度热力图/);
  assert.match(technicalBreadth, /BOLL\(20,2\)/);
  assert.match(technicalBreadth, /不足80%/);
  assert.match(technicalBreadth, /不是买卖信号/);
  assert.match(technicalBreadth, /压缩不等于即将上涨/);
  assert.match(styles, /\.kdj-distribution-chart/);
  assert.match(styles, /\.industry-compression-grid/);
  assert.doesNotMatch(technicalBreadth, /平安银行|贵州茅台|宁德时代/);
});

test("opens a real-evidence security drawer from treemap stocks", async () => {
  const [foundationOverview, marketTreemap, drawer, styles] = await Promise.all([
    readFile(foundationOverviewUrl, "utf8"),
    readFile(marketTreemapUrl, "utf8"),
    readFile(securityResearchDrawerUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  assert.match(marketTreemap, /onSelectStock/);
  assert.match(marketTreemap, /nodeType !== "stock"/);
  assert.match(foundationOverview, /SecurityResearchDrawer/);
  assert.match(drawer, /CandlestickChart/);
  assert.match(drawer, /成交额/);
  assert.match(drawer, /intraday-snapshot/);
  assert.match(drawer, /权威日线截至/);
  assert.match(drawer, /quotePhaseLabel/);
  assert.match(drawer, /盘中未收盘/);
  assert.match(drawer, /收盘快照/);
  assert.match(drawer, /ordered\.at\(-1\)\?\.provisional && activeSession/);
  assert.match(drawer, /行情状态/);
  assert.match(drawer, /全量核验已通过/);
  assert.match(styles, /\.security-snapshot-verification-state/);
  assert.match(drawer, /昨收/);
  assert.match(drawer, /VWAP/);
  assert.match(drawer, /分钟K采集契约尚未启用/);
  assert.match(drawer, /MA均线/);
  assert.match(drawer, /BOLL/);
  assert.match(drawer, /MACD/);
  assert.match(drawer, /KDJ/);
  assert.match(drawer, /RSI\(14\)/);
  assert.match(drawer, /FIVE-DIMENSION RESONANCE/);
  assert.match(drawer, /chip-distribution/);
  assert.match(drawer, /筹码成本分布/);
  assert.match(drawer, /收起筹码/);
  assert.match(drawer, /展开筹码/);
  assert.match(drawer, /aria-controls="security-chip-distribution-panel"/);
  assert.match(drawer, /模型估算筹码成本分布/);
  assert.match(drawer, /核心90%/);
  assert.match(drawer, /完整分布/);
  assert.match(drawer, /权威收盘/);
  assert.match(drawer, /成本偏离/);
  assert.match(drawer, /最大模型峰/);
  assert.match(drawer, /90%带宽/);
  assert.match(drawer, /近20个交易日筹码迁移/);
  assert.match(drawer, /chip-history\?window=20/);
  assert.match(drawer, /selectedTradeDate/);
  assert.match(drawer, /onTradeDateSelect/);
  assert.match(drawer, /缺口/);
  assert.match(drawer, /模型获利区/);
  assert.match(drawer, /模型套牢区/);
  assert.match(drawer, /authorityTradeDate === data\.trade_date/);
  assert.match(drawer, /authorityClose=\{bars\.find\(/);
  assert.match(drawer, /item\.trade_date === chipDistribution\.trade_date/);
  assert.match(drawer, /chipDistribution\?\.status === "ready"/);
  assert.match(drawer, /chipDistribution\.distribution\.length > 0/);
  assert.match(styles, /\.security-market-clocks/);
  assert.match(styles, /\.security-intraday-strip/);
  assert.match(styles, /\.security-period-switch/);
  assert.match(styles, /\.security-indicator-toolbar/);
  assert.match(styles, /\.security-resonance-panel/);
  assert.match(styles, /\.security-chip-panel/);
  assert.match(styles, /\.security-chip-range-toggle/);
  assert.match(styles, /\.security-chip-diagnostics/);
  assert.match(styles, /\.security-chip-legend/);
  assert.match(styles, /\.security-chip-history/);
  assert.match(styles, /\.security-chip-visibility-control/);
  assert.match(styles, /data-chip-ready="true"/);
  assert.match(drawer, /research-profile/);
  assert.match(drawer, /end_date=/);
  assert.match(drawer, /security-analysis/);
  assert.match(drawer, /最新因子暴露/);
  assert.match(drawer, /资金与盘口/);
  assert.match(drawer, /技术位置/);
  assert.match(drawer, /%B价格位置/);
  assert.match(drawer, /布林带宽度与压缩状态/);
  assert.match(drawer, /bollinger-20-2-252pct-v1/);
  assert.match(drawer, /低带宽不等于确定性变盘/);
  assert.match(drawer, /不代表估值、反转、突破方向或交易信号/);
  assert.match(drawer, /主动买卖资金分档/);
  assert.match(drawer, /收盘盘口快照/);
  assert.match(drawer, /融资融券趋势/);
  assert.match(drawer, /北向持仓变化/);
  assert.match(drawer, /不根据K线、成交额或涨跌幅生成替代数值/);
  assert.match(drawer, /research-context/);
  assert.match(drawer, /同业联动与相对表现/);
  assert.match(drawer, /主要指数联动/);
  assert.match(drawer, /财务与估值/);
  assert.match(drawer, /\/financials\?as_of=/);
  assert.match(drawer, /最新已知财务摘要/);
  assert.match(drawer, /财务表现趋势/);
  assert.match(drawer, /中报与季报金额为年内累计口径/);
  assert.match(drawer, /历史时点财报账本/);
  assert.match(drawer, /尚未开放的财务能力/);
  assert.match(drawer, /SecurityFinancialTrendChart/);
  assert.match(drawer, /SecurityShareholderPriceVolumeChart/);
  assert.match(drawer, /筹码集中与量价验证/);
  assert.match(drawer, /按公告日进入研究 · 不回填报告期/);
  assert.match(drawer, /至少4点后才绘制趋势/);
  assert.match(drawer, /daily\?limit=260/);
  assert.match(drawer, /财务证据读取失败/);
  assert.match(drawer, /重新读取财务证据/);
  assert.match(drawer, /横截面与252日历史分位/);
  assert.match(drawer, /20日量化研究评级/);
  assert.match(drawer, /强烈买入/);
  assert.match(drawer, /暂不评级/);
  assert.match(drawer, /仅供量化研究 · 人工决策 · 不自动下单/);
  assert.match(styles, /\.security-quant-rating/);
  assert.match(drawer, /research-radar/);
  assert.match(drawer, /五维研究画像/);
  assert.match(drawer, /不计算综合总分/);
  assert.match(drawer, /生产评分关闭/);
  assert.match(drawer, /已验证公司事件/);
  assert.match(drawer, /待数据契约/);
  assert.match(drawer, /未验证的资金、龙虎榜、研报和产业链数据不会用占位数值填充/);
  assert.match(styles, /\.security-percent-b-meter/);
  assert.match(styles, /\.security-bandwidth-sparkline/);
  assert.match(drawer, /ST状态/);
  assert.match(drawer, /涨跌停状态/);
  assert.match(drawer, /不产生交易指令/);
  assert.match(drawer, /生成综合研判/);
  assert.match(drawer, /AI综合研判预计进度/);
  assert.match(drawer, /预计进度/);
  assert.doesNotMatch(drawer, /生成标准解读|更新标准解读/);
  assert.match(drawer, /analysis_mode/);
  assert.match(drawer, /综合证据覆盖/);
  assert.match(drawer, /最多约3600字/);
  assert.match(drawer, /基础数据与图形归纳|EVIDENCE SYNTHESIS/);
  assert.match(drawer, /当下市场大势结合|MARKET CONTEXT/);
  assert.match(drawer, /深度研判与逻辑推演|LOGIC & SCENARIOS/);
  assert.match(drawer, /五星综合评定/);
  assert.match(drawer, /星级由冻结量化证据锁定/);
  assert.match(drawer, /核心逻辑链/);
  assert.match(drawer, /三情景条件矩阵/);
  assert.match(styles, /\.security-ai-coverage/);
  assert.match(styles, /\.security-ai-action-buttons/);
  assert.match(styles, /\.security-ai-progress/);
  assert.match(styles, /\.security-financial-summary/);
  assert.match(styles, /\.security-financial-trend-chart/);
  assert.match(styles, /\.security-shareholder-trend-chart/);
  assert.match(styles, /\.security-shareholder-trend-summary/);
  assert.match(styles, /\.security-financial-table/);
  assert.match(styles, /\.security-radar-chart/);
  assert.match(styles, /\.security-radar-dimensions/);
  assert.match(styles, /grid-template-columns: repeat\(8, minmax\(0, 1fr\)\)/);
  assert.match(styles, /grid-template-columns: repeat\(4, minmax\(0, 1fr\)\)/);
  assert.doesNotMatch(styles, /min-width:\s*950px/);
  assert.doesNotMatch(styles, /\.security-financial-table\s*\{[^}]*overflow-x:\s*auto/s);
  assert.match(styles, /\.security-deep-dimensions/);
  assert.match(styles, /\.security-deep-scenarios/);
  assert.match(styles, /\.security-comprehensive-report/);
  assert.match(styles, /\.security-rating-verdict/);
  assert.match(styles, /\.security-research-drawer/);
  assert.doesNotMatch(drawer, /Authorization|Bearer\s|api_key\s*:/);
  assert.doesNotMatch(drawer, /平安银行|贵州茅台|宁德时代/);
});

test("builds intelligent screening as a governed factor assembly workflow", async () => {
  const [workspace, shell, styles] = await Promise.all([
    readFile(new URL("../app/components/ScreenerWorkspace.tsx", import.meta.url), "utf8"),
    readFile(new URL("../app/components/AppShell.tsx", import.meta.url), "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  assert.match(workspace, /screener\/configuration/);
  assert.match(workspace, /screener\/evaluate/);
  assert.match(workspace, /MAD 去极值 → Z-Score 标准化/);
  assert.match(workspace, /条件过滤漏斗/);
  assert.match(workspace, /多因子合成器/);
  assert.match(workspace, /快照与模型/);
  assert.match(workspace, /模板选择与候选组装/);
  assert.match(workspace, /研究未放行/);
  assert.match(workspace, /templateView/);
  assert.match(workspace, /按研究状态筛选模板/);
  assert.match(workspace, /template\.holding_period/);
  assert.match(workspace, /template\.core_evidence/);
  assert.match(workspace, /template\.gate_summary/);
  assert.match(workspace, /模板约束研究范围，LightGBM继续负责池内主排序/);
  assert.doesNotMatch(workspace, /"数据未就绪"/);
  assert.match(workspace, /template\.boundary/);
  assert.match(workspace, /activeTemplateBlocked/);
  assert.match(workspace, /研究未放行，不能生成候选池/);
  assert.match(workspace, /evaluationDisabled/);
  assert.match(workspace, /activeTemplateCode === "industry_leader"/);
  assert.match(workspace, /activeTemplateCode !== "industry_leader"/);
  assert.match(workspace, /行业龙头观察池尚未生成/);
  assert.match(workspace, /仅人工决策/);
  assert.match(workspace, /LightGBM LambdaRank/);
  assert.match(workspace, /候选池进入人工复核，不直接进入订单/);
  assert.match(workspace, /系统不创建、路由或提交券商订单/);
  assert.match(workspace, /因子方向交叉诊断/);
  assert.match(workspace, /候选池画像/);
  assert.match(workspace, /因子贡献预览/);
  assert.match(workspace, /不是组合收益归因/);
  assert.match(workspace, /financial-quality/);
  assert.match(workspace, /财报与质量/);
  assert.doesNotMatch(workspace, /导出候选排名/);
  assert.doesNotMatch(workspace, /导出财报核验/);
  assert.match(workspace, /20日龙虎榜/);
  assert.match(workspace, /股东户数变化/);
  assert.match(workspace, /shareholderCountText/);
  assert.match(workspace, /shareholderCountTitle/);
  assert.match(workspace, /该证据不等同机构增减持/);
  assert.match(workspace, /currentBrokerRecommendationLabel/);
  assert.match(workspace, /return count > 0 \? `\$\{count\}家` : "未上榜"/);
  assert.match(workspace, /dragonTigerText/);
  assert.match(workspace, /brokerRecommendationText/);
  assert.match(workspace, /broker_recommendation_brokers \?\? \[\]/);
  assert.match(workspace, /三项同向暴露/);
  assert.match(workspace, /不要求每项因子均为正/);
  assert.match(workspace, /不会以零值或模拟数据补齐/);
  assert.match(workspace, /SecurityResearchDrawer/);
  assert.doesNotMatch(workspace, /平安银行|贵州茅台|宁德时代/);
  assert.doesNotMatch(shell, /智能选股[^\n]+建设中/);
  assert.match(styles, /\.screener-builder-grid/);
  assert.match(styles, /\.screener-command-grid/);
  assert.match(styles, /\.screener-command-grid article\.is-model strong/);
  assert.match(styles, /\.screener-zone-heading/);
  assert.match(styles, /\.screener-evaluation-workspace/);
  assert.match(styles, /\.screener-manual-boundary/);
  assert.match(styles, /\.screener-results-panel \{ order: 2/);
  assert.match(styles, /\.screener-venn/);
  assert.match(styles, /\.screener-funnel > div\.is-final/);
  assert.match(styles, /\.screener-funnel > div:not\(:last-child\)::after/);
  assert.match(styles, /\.screener-results-table/);
  assert.match(styles, /\.screener-financial-summary/);
  assert.match(styles, /\.screener-export-button/);
  assert.match(styles, /\.screener-intersection-summary/);
  assert.match(styles, /\.screener-template-filters/);
  assert.match(styles, /\.screener-template-meta/);
  assert.match(styles, /\.screener-template-card\.is-selected/);
});

test("builds tradeability as an evidence-grounded active-defense workspace", async () => {
  const [workspace, styles] = await Promise.all([
    readFile(tradeabilityWorkspaceUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  assert.match(workspace, /\$\{API_BASE\}\/defense/);
  assert.match(workspace, /动态流动性策略/);
  assert.match(workspace, /近30日门禁覆盖趋势/);
  assert.match(workspace, /证据能力矩阵/);
  assert.match(workspace, /阻断原因链/);
  assert.match(workspace, /全天一字涨停|一字涨停/);
  assert.match(workspace, /T\+1必须结合账户持仓批次判断/);
  assert.match(workspace, /盘口深度和封板时间戳在数据契约完成前不会用日线代替/);
  assert.match(styles, /\.trade-defense-command-grid/);
  assert.match(styles, /\.trade-defense-reasons/);
  assert.doesNotMatch(workspace, /平安银行|贵州茅台|宁德时代/);
});

test("keeps five core research workspaces on one decision-first visual contract", async () => {
  const [
    decisionBar,
    factor,
    strategy,
    backtest,
    portfolio,
    ai,
    strategyHeader,
    styles,
  ] = await Promise.all([
    readFile(researchDecisionBarUrl, "utf8"),
    readFile(factorWorkspaceUrl, "utf8"),
    readFile(executablePortfolioWorkspaceUrl, "utf8"),
    readFile(backtestCenterWorkspaceUrl, "utf8"),
    readFile(portfolioRiskWorkspaceUrl, "utf8"),
    readFile(jiuzhangAiWorkspaceUrl, "utf8"),
    readFile(strategyResearchHeaderUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  assert.match(decisionBar, /research-decision-bar/);
  assert.match(decisionBar, /research-decision-grid/);
  for (const workspace of [factor, strategy, backtest, portfolio, ai]) {
    assert.match(workspace, /ResearchDecisionBar/);
  }
  assert.match(factor, /不自动入池、不自动交易/);
  assert.match(strategy, /自动买卖永久关闭/);
  assert.match(strategyHeader, /完整门禁与时效详情/);
  assert.match(backtest, /相同日期、门禁、成本和账户规则/);
  assert.match(portfolio, /不自动再平衡、不自动下单/);
  assert.match(ai, /不直连数据库、不运行未验收代码/);
  assert.match(styles, /\.research-decision-bar/);
  assert.match(styles, /\.research-decision-grid/);
  assert.match(styles, /\.research-decision-bar\s*\{[^}]*margin:\s*18px 0/s);
  assert.match(styles, /@media \(max-width: 760px\)[\s\S]*\.research-decision-bar\s*\{\s*margin:\s*14px 0/);
  assert.match(styles, /--font-display:\s*var\(--font-ui\)/);
  assert.match(styles, /--font-mono:\s*var\(--font-number\)/);
  assert.match(styles, /--type-section-title:\s*22px/);
  assert.match(styles, /Institutional workspace typography contract/);
  assert.match(strategy, /strategy-laboratory-workspace/);
  assert.match(styles, /\.strategy-gate-details/);
  assert.match(styles, /\.top-actions \.snapshot-chip\s*\{\s*display:\s*none/);
});

test("renders PIT candidates from monthly evidence without fake daily diagnostics", async () => {
  const [factor, styles] = await Promise.all([
    readFile(factorWorkspaceUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  assert.match(factor, /diagnostic_mode: "daily_factor" \| "pit_candidate"/);
  assert.match(factor, /PIT候选当前仅完成20日月末横截面研究/);
  assert.match(factor, /有效月末观察/);
  assert.match(factor, /月末候选与成本回测/);
  assert.match(factor, /时点、血缘与成本核验/);
  assert.match(factor, /diagnosticsRequestSerial/);
  assert.match(factor, /evaluationRequestSerial/);
  assert.match(factor, /diagnosticsMatchesSelection/);
  assert.match(factor, /正在读取研究证据/);
  assert.match(factor, /生产排序/);
  assert.match(factor, /自动交易/);
  assert.match(styles, /\.factor-candidate-grid/);
  assert.match(styles, /\.factor-candidate-metrics/);
  assert.match(styles, /\.factor-horizon-switch button:disabled/);
});

test("applies one institutional typography contract to every primary workspace", async () => {
  const workspaces = await Promise.all(
    [
      dashboardUrl,
      marketWorkspaceUrl,
      governanceWorkspaceUrl,
      screenerWorkspaceUrl,
      factorWorkspaceUrl,
      executablePortfolioWorkspaceUrl,
      backtestCenterWorkspaceUrl,
      portfolioRiskWorkspaceUrl,
      jiuzhangAiWorkspaceUrl,
      settingsUrl,
    ].map((url) => readFile(url, "utf8")),
  );
  const styles = await readFile(stylesUrl, "utf8");

  for (const workspace of workspaces) {
    assert.match(workspace, /institutional-workspace/);
  }
  assert.match(styles, /\.institutional-workspace h2/);
  assert.match(styles, /\.institutional-workspace h3/);
  assert.match(styles, /\.institutional-workspace :is\(button, input, select, textarea\)/);
  assert.match(styles, /\.institutional-workspace :is\(table, \[role="table"\]\)/);
});

test("builds a governed multi-horizon backtest center without invented performance", async () => {
  const [workspace, shell, styles] = await Promise.all([
    readFile(backtestCenterWorkspaceUrl, "utf8"),
    readFile(appShellUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  assert.match(workspace, /\/api\/v1\/backtests\/readiness/);
  assert.match(workspace, /回测总览/);
  assert.match(workspace, /三周期策略/);
  assert.match(workspace, /可交易性门禁/);
  assert.match(workspace, /短期多因子|短期/);
  assert.match(workspace, /通用回测运行/);
  assert.match(workspace, /未运行不展示收益/);
  assert.match(workspace, /既有固定基线/);
  assert.match(workspace, /不可冒充三周期绩效/);
  assert.match(workspace, /自动交易关闭/);
  assert.match(workspace, /提案治理与执行边界/);
  assert.match(workspace, /proposalGovernance\.automaticExecutionEnabled/);
  assert.match(workspace, /研究可继续 · 自动交易永久关闭/);
  assert.doesNotMatch(workspace, /年化收益[^\n]*[0-9]+\.?[0-9]*%/);
  assert.doesNotMatch(shell, /回测中心[^\n]+建设中|回测中心[^\n]+专项/);
  assert.match(styles, /\.backtest-command-grid/);
  assert.match(styles, /\.backtest-profile-grid/);
  assert.match(styles, /\.backtest-proposal-grid > article\.is-governance-summary/);
});

test("builds portfolio risk as an interactive verified-analysis cockpit", async () => {
  const [workspace, shell, styles] = await Promise.all([
    readFile(portfolioRiskWorkspaceUrl, "utf8"),
    readFile(appShellUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  assert.match(workspace, /\/models\/risk-monitor/);
  assert.match(workspace, /\/daily\?limit=2000/);
  assert.match(workspace, /\/alerts\?limit=100/);
  assert.match(workspace, /\/alert-summary/);
  assert.match(workspace, /\/terminal-position-evidence/);
  assert.match(workspace, /组合与内部代理走势/);
  assert.match(workspace, /风险阈值占用/);
  assert.match(workspace, /研究口径控制/);
  assert.match(workspace, /真实历史回放/);
  assert.match(workspace, /回放不等于预测/);
  assert.match(workspace, /盘中估算 · 锁定/);
  assert.match(workspace, /行业归因锁定/);
  assert.match(workspace, /打开计算版本/);
  assert.match(workspace, /参数快照只用于复现和审计/);
  assert.match(workspace, /内部全市场等权代理不是官方指数/);
  assert.match(workspace, /三账户隔离/);
  assert.match(workspace, /自动仿真账户/);
  assert.match(workspace, /自动模拟成交/);
  assert.match(workspace, /券商订单发送/);
  assert.match(workspace, /永久关闭/);
  assert.match(workspace, /研究参考账户已绑定/);
  assert.match(workspace, /研究参考组合完整告警台账/);
  assert.match(workspace, /latestAlerts\.map/);
  assert.doesNotMatch(workspace, /latestAlerts\.slice\(0, 4\)/);
  assert.match(workspace, /实际值/);
  assert.match(workspace, /预注册阈值/);
  assert.match(workspace, /历史触发/);
  assert.match(workspace, /正式治理净值/);
  assert.match(workspace, /最后可观察标记/);
  assert.match(workspace, /零回收压力估值/);
  assert.match(workspace, /后续证券身份/);
  assert.match(workspace, /股份转换待核验|股份转换/);
  assert.match(workspace, /行情证据待接入|行情证据/);
  assert.match(workspace, /自动估值/);
  assert.doesNotMatch(workspace, /20万元人工实操账户/);
  assert.doesNotMatch(workspace, /一键再平衡|模拟风险值|示例组合/);
  assert.doesNotMatch(shell, /组合与风险[^\n]+建设中/);
  assert.match(styles, /\.portfolio-command-grid/);
  assert.match(styles, /\.portfolio-risk-radar/);
  assert.match(styles, /\.portfolio-lineage-flow/);
  assert.match(styles, /\.portfolio-account-stack/);
  assert.match(styles, /\.portfolio-policy-list/);
  assert.match(styles, /\.portfolio-alert-ledger-grid/);
  assert.match(styles, /\.portfolio-terminal-position-list/);
  assert.match(styles, /\.portfolio-successor-evidence/);
});

test("builds Jiuzhang AI as a controlled evidence-grounded research terminal", async () => {
  const [workspace, shell, styles] = await Promise.all([
    readFile(jiuzhangAiWorkspaceUrl, "utf8"),
    readFile(appShellUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  assert.match(workspace, /\/api\/v1\/system\/ai-model/);
  assert.match(workspace, /\/api\/v1\/research\/snapshot\/current/);
  assert.match(workspace, /\/api\/v1\/ai\/strategy-analysis\/latest/);
  assert.match(workspace, /受控研究会话/);
  assert.match(workspace, /顺序刷新 \{staleSessionCount\} 个过期会话/);
  assert.match(workspace, /任一失败即停止/);
  assert.match(workspace, /核对会话/);
  assert.match(workspace, /严谨模式/);
  assert.match(workspace, /启发模式/);
  assert.match(workspace, /风险与审计任务强制人工审核/);
  assert.match(workspace, /数据截止由工具自动绑定/);
  assert.match(workspace, /所选结论的证据路径/);
  assert.match(workspace, /系统不生成未经校准的“AI置信度百分比”/);
  assert.match(workspace, /Python代码沙箱/);
  assert.match(workspace, /沙箱未验收/);
  assert.match(workspace, /资金数据契约待接入/);
  assert.match(workspace, /财务时点工具待接入/);
  assert.doesNotMatch(workspace, /Authorization|Bearer\s|api_key\s*:/);
  assert.doesNotMatch(shell, /九章AI[^\n]+建设中/);
  assert.match(styles, /\.ai-command-grid/);
  assert.match(styles, /\.ai-session-list > button > i\s*\{[^}]*grid-column:\s*3;[^}]*grid-row:\s*auto;/s);
  assert.match(styles, /\.ai-lineage-grid/);
  assert.match(styles, /\.ai-stale-refresh/);
  assert.match(styles, /\.ai-workbench-grid/);
});

test("keeps menu, page heading and browser title names identical", async () => {
  const names = [
    ["市场驾驶舱", dashboardUrl, new URL("../app/page.tsx", import.meta.url)],
    ["行情中心", marketWorkspaceUrl, new URL("../app/market/page.tsx", import.meta.url)],
    ["数据治理", governanceWorkspaceUrl, new URL("../app/data-governance/page.tsx", import.meta.url)],
    ["智能选股", screenerWorkspaceUrl, new URL("../app/screener/page.tsx", import.meta.url)],
    ["因子研究", factorWorkspaceUrl, new URL("../app/factors/page.tsx", import.meta.url)],
    ["策略实验室", executablePortfolioWorkspaceUrl, new URL("../app/strategies/page.tsx", import.meta.url)],
    ["回测中心", backtestCenterWorkspaceUrl, new URL("../app/backtests/page.tsx", import.meta.url)],
    ["组合与风险", portfolioRiskWorkspaceUrl, new URL("../app/portfolio/page.tsx", import.meta.url)],
    ["九章AI", jiuzhangAiWorkspaceUrl, new URL("../app/ai/page.tsx", import.meta.url)],
  ];
  const shell = await readFile(appShellUrl, "utf8");

  for (const [name, workspaceUrl, pageUrl] of names) {
    const [workspace, page] = await Promise.all([
      readFile(workspaceUrl, "utf8"),
      readFile(pageUrl, "utf8"),
    ]);
    assert.match(shell, new RegExp(`label: "${name}"`));
    assert.match(workspace, new RegExp(`title="${name}"`));
    assert.match(page, new RegExp(`title: "${name}"`));
  }
});

test("applies the JZ Research UI V3 hierarchy across workspaces and login", async () => {
  const [
    styles,
    header,
    dashboard,
    market,
    governance,
    screener,
    factor,
    strategyNavigation,
    backtest,
    portfolio,
    ai,
    login,
  ] = await Promise.all([
    readFile(stylesUrl, "utf8"),
    readFile(researchPageHeaderUrl, "utf8"),
    readFile(dashboardUrl, "utf8"),
    readFile(marketWorkspaceUrl, "utf8"),
    readFile(governanceWorkspaceUrl, "utf8"),
    readFile(screenerWorkspaceUrl, "utf8"),
    readFile(factorWorkspaceUrl, "utf8"),
    readFile(strategyResearchHeaderUrl, "utf8"),
    readFile(backtestCenterWorkspaceUrl, "utf8"),
    readFile(portfolioRiskWorkspaceUrl, "utf8"),
    readFile(jiuzhangAiWorkspaceUrl, "utf8"),
    readFile(loginPageUrl, "utf8"),
  ]);

  assert.match(header, /data-ui-standard="jz-research-v3"/);
  for (const workspace of [dashboard, market, governance, screener, factor, strategyNavigation, backtest]) {
    assert.match(workspace, /workspace-local-nav/);
  }
  assert.match(portfolio, /portfolio-local-nav workspace-local-nav/);
  assert.match(portfolio, /总览与状态/);
  assert.match(portfolio, /证据血缘/);
  assert.match(ai, /ai-local-nav workspace-local-nav/);
  assert.match(ai, /研究会话/);
  assert.match(ai, /能力边界/);
  assert.match(login, /data-ui-standard="jz-research-v3"/);
  assert.match(login, /自动交易关闭/);
  assert.match(styles, /JZ Research UI Standard V3/);
  assert.match(styles, /container:\s*research-workspace\s*\/\s*inline-size/);
  assert.match(styles, /@container research-workspace \(max-width: 760px\)/);
  assert.match(styles, /@media \(prefers-reduced-motion: reduce\)/);
});

test("requires governed login and exposes administrator security controls", async () => {
  const [layout, gate, login, changePassword, settings, userAccess, styles] = await Promise.all([
    readFile(layoutUrl, "utf8"),
    readFile(authGateUrl, "utf8"),
    readFile(loginPageUrl, "utf8"),
    readFile(changePasswordPageUrl, "utf8"),
    readFile(settingsUrl, "utf8"),
    readFile(userAccessSettingsUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  assert.match(layout, /ApplicationAuthGate/);
  assert.match(gate, /\/api\/v1\/auth\/me/);
  assert.match(gate, /X-Jiuzhang-CSRF-Token/);
  assert.match(gate, /must_change_password/);
  assert.match(login, /\/api\/v1\/auth\/login/);
  assert.match(login, /type=\{showPassword \? "text" : "password"\}/);
  assert.match(login, /brand-mark-glyph/);
  assert.match(login, /login-hero-nine/);
  assert.match(styles, /\.login-hero-nine/);
  assert.match(changePassword, /\/api\/v1\/auth\/change-password/);
  assert.match(settings, /用户与权限/);
  assert.match(userAccess, /\/api\/v1\/auth\/admin\/users/);
  assert.match(userAccess, /\/api\/v1\/auth\/admin\/sessions/);
  assert.match(userAccess, /\/api\/v1\/auth\/admin\/audit/);
  assert.doesNotMatch(`${gate}${login}${changePassword}${userAccess}`, /temporary_password:\s*"[^\"]+"/);
});

test("builds a real append-only platform audit console", async () => {
  const [settings, audit, styles] = await Promise.all([
    readFile(settingsUrl, "utf8"),
    readFile(auditTrailSettingsUrl, "utf8"),
    readFile(stylesUrl, "utf8"),
  ]);

  assert.match(settings, /AuditTrailSettings/);
  assert.match(settings, /统一事件与哈希链/);
  assert.match(audit, /\/api\/v1\/audit\/overview/);
  assert.match(audit, /\/api\/v1\/audit\/events/);
  assert.match(audit, /\/api\/v1\/audit\/integrity/);
  assert.match(audit, /配置变更/);
  assert.match(audit, /数据任务/);
  assert.match(audit, /量化研究/);
  assert.match(audit, /门禁结论/);
  assert.match(audit, /导出CSV/);
  assert.match(audit, /导出JSON证据/);
  assert.doesNotMatch(audit, /password|api_key|access_key/i);
  assert.match(styles, /\.audit-metric-grid/);
  assert.match(styles, /\.audit-event-list/);
});
