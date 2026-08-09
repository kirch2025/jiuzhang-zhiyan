import type { Metadata } from "next";
import { ScreenerWorkspace } from "../components/ScreenerWorkspace";

export const metadata: Metadata = {
  title: "智能选股",
  description: "可解释、可追溯的智能选股工作台",
};

export default function ScreenerPage() {
  return <ScreenerWorkspace />;
}
