import Link from "next/link";
import { AppShell } from "./components/AppShell";
import { FoundationOverview } from "./components/FoundationOverview";
import { ResearchPageHeader } from "./components/ResearchPageHeader";

const cockpitViews = [
  ["DECISION", "人工决策", "#strategy-risk-status"],
  ["PANORAMA", "市场全景", "#market-heatmap"],
  ["INDEX", "指数联动", "#market-overview"],
  ["RESEARCH", "研究门禁", "#research-gates"],
  ["AUTHORITY", "数据权威", "#data-authority"],
] as const;

export function Dashboard() {
  return (
    <AppShell active="市场驾驶舱" showMarketStrip>
      <main className="content terminal-dashboard cockpit-dashboard market-research-terminal institutional-workspace">
        <ResearchPageHeader
          code="MARKET CONTROL PLANE"
          title="市场驾驶舱"
          description="可信数据模式下的人工决策、市场全景、指数联动、研究门禁与数据权威统一入口"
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
            {cockpitViews.map(([eyebrow, label, href]) => (
              <a href={href} key={href}>
                <span>{eyebrow}</span>
                <strong>{label}</strong>
              </a>
            ))}
          </nav>
        </section>

        <FoundationOverview />
      </main>
    </AppShell>
  );
}
