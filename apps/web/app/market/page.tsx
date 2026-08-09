import type { Metadata } from "next";
import { MarketWorkspace } from "../components/MarketWorkspace";

export const metadata: Metadata = {
  title: "行情中心",
  description: "可信证券主数据、日线行情与数据血缘查询工作台",
};

export default function MarketPage() {
  return <MarketWorkspace />;
}
