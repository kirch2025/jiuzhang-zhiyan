import type { Metadata } from "next";
import { BacktestCenterWorkspace } from "../components/BacktestCenterWorkspace";

export const metadata: Metadata = {
  title: "回测中心",
  description: "历史时点、多周期策略、模拟订单与绩效证据工作台",
};

export default function BacktestsPage() {
  return <BacktestCenterWorkspace />;
}
