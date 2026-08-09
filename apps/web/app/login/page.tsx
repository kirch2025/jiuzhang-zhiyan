import type { Metadata } from "next";
import { LoginPage } from "../LoginPage";

export const metadata: Metadata = {
  title: "用户登录",
  description: "登录九章智研受控量化研究平台",
};

export default function Login() {
  return <LoginPage />;
}
