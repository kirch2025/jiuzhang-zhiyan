import type { Metadata } from "next";
import { JiuzhangAiWorkspace } from "../components/JiuzhangAiWorkspace";

export const metadata: Metadata = {
  title: "九章AI",
  description: "由小米MiMo驱动并受可信数据工具约束的研究助手",
};

export default function AiPage() {
  return <JiuzhangAiWorkspace />;
}
