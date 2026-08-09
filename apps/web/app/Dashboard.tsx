import Link from "next/link";
import { AppShell } from "./components/AppShell";
import { FoundationOverview } from "./components/FoundationOverview";
import { ResearchPageHeader } from "./components/ResearchPageHeader";

const cockpitViews = [
  ["MARKET", "市场趋势", "#market-overview"],
  ["CROSS SECTION", "指数强弱", "#index-matrix"],
  ["TREEMAP", "市场热力", "#market-heatmap"],
  ["RESEARCH", "研究门禁", "#research-gates"],
  ["AUTHORITY", "数据资产", "#data-authority"],
] as const;

export function Dashboard() {
  return (
    <AppShell active="市场驾驶舱" showMarketStrip>
      <main className="content terminal-dashboard cockpit-dashboard market-research-terminal">
        <ResearchPageHeader
          code="MARKET CONTROL PLANE"
          title="市场驾驶舱"
          description="可信数据模式、真实指数、权威数据资产、量化研究门禁与全链路证据的统一入口"
          status="可信基础数据控制层"
          detail="市场状态由PostgreSQL权威数据与受控数据源共同形成"
          action={
            <>
              <Link className="header-inline-refresh" href="/market">行情中心</Link>
              <Link className="header-inline-refresh" href="/settings">系统设置</Link>
            </>
          }
        />
        <section className="cockpit-command-center cockpit-command-navigation" aria-label="市场驾驶舱控制平面">
          <nav className="cockpit-view-nav" aria-label="驾驶舱视图定位">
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
