import type { Metadata } from "next";
import { SettingsPage } from "../SettingsPage";

export const metadata: Metadata = {
  title: "系统设置",
  description: "九章智研系统配置中心",
};

export default function Settings() {
  return <SettingsPage />;
}
