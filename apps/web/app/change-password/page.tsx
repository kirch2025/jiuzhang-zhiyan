import type { Metadata } from "next";
import { ChangePasswordPage } from "../ChangePasswordPage";

export const metadata: Metadata = {
  title: "修改初始密码",
  description: "首次登录修改九章智研系统管理员密码",
};

export default function ChangePassword() {
  return <ChangePasswordPage />;
}
