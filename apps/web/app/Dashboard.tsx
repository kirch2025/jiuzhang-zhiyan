import Link from "next/link";
import { AppShell } from "./components/AppShell";
import { FoundationOverview } from "./components/FoundationOverview";
import { ResearchPageHeader } from "./components/ResearchPageHeader";

const cockpitViews = [
  ["01 · DECISION", "人工决策", "账户 · 预算 · 行动", "#strategy-risk-status"],
  ["02 · PANORAMA", "市场全景", "温度 · 广度 · 热力", "#market-heatmap"],
  ["03 · INDEX", "指数联动", "趋势 · 强弱", "#market-overview"],
  ["04 · GOVERNANCE", "研究治理", "门禁 · 数据权威", "#research-gates"],
] as const;

export function Dashboard() {
  return (
    <AppShell active="市场驾驶舱" showMarketStrip>
      <main className="content terminal-dashboard cockpit-dashboard market-research-terminal institutional-workspace">
        <ResearchPageHeader
          code="MARKET CONTROL PLANE"
          title="市场驾驶舱"
          description="可信数据模式下，把市场状态、账户风险与人工行动压缩为一条可核验的研究决策链"
          status="人工决策模式 · 自动交易关闭"
          detail="盘中参考与收盘权威严格分层，所有结论保留来源、时点和研究边界"
          action={
            <>
              <Link className="header-inline-refresh" href="/market">行情中心</Link>
              <Link className="header-inline-refresh" href="/settings">系统设置</Link>
            </>
          }
        />
        <section className="cockpit-command-center cockpit-command-navigation" aria-label="市场驾驶舱控制平面">
          <nav className="cockpit-view-nav workspace-local-nav" aria-label="驾驶舱视图定位">
            {cockpitViews.map(([eyebrow, label, detail, href]) => (
              <a href={href} key={href}>
                <span>{eyebrow}</span>
                <strong>{label}</strong>
                <small>{detail}</small>
              </a>
            ))}
          </nav>
        </section>

        <FoundationOverview />
      </main>
    </AppShell>
  );
}
