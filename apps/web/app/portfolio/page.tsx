import type { Metadata } from "next";
import { PortfolioRiskWorkspace } from "../components/PortfolioRiskWorkspace";

export const metadata: Metadata = {
  title: "组合与风险",
  description: "组合估值、风险暴露与调仓治理工作台",
};

export default function PortfolioPage() {
  return <PortfolioRiskWorkspace />;
}
