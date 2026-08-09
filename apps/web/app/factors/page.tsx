import type { Metadata } from "next";
import { FactorWorkspace } from "../components/FactorWorkspace";

export const metadata: Metadata = {
  title: "因子研究",
  description: "因子定义、计算、诊断与版本治理工作台",
};

export default function FactorsPage() {
  return <FactorWorkspace />;
}
