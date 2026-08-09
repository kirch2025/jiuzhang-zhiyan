import type { Metadata } from "next";
import { ExecutablePortfolioWorkspace } from "../components/ExecutablePortfolioWorkspace";

export const metadata: Metadata = {
  title: "策略实验室",
  description: "受控、可复现、可审计的量化策略研究空间",
};

export default function StrategiesPage() {
  return <ExecutablePortfolioWorkspace />;
}
