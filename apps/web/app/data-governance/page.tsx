import type { Metadata } from "next";
import { DataGovernanceWorkspace } from "../components/DataGovernanceWorkspace";

export const metadata: Metadata = {
  title: "数据治理",
  description: "同步任务、数据批次、质量问题与历史回补治理工作台",
};

export default function DataGovernancePage() {
  return <DataGovernanceWorkspace />;
}
