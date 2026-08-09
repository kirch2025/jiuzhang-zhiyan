import type { Metadata } from "next";
import { Dashboard } from "./Dashboard";

export const metadata: Metadata = {
  title: "市场驾驶舱",
  description: "九章智研中国股市量化研究工作台",
};

export default function Home() {
  return <Dashboard />;
}
