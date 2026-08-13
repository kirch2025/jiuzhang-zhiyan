import type { Metadata } from "next";
import "./globals.css";
import "./login.css";
import { ApplicationAuthGate } from "./components/ApplicationAuthGate";

export const metadata: Metadata = {
  metadataBase: new URL(process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:3000"),
  title: {
    default: "九章智研",
    template: "%s｜九章智研",
  },
  description: "专业中国股市量化研究与组合决策平台",
  openGraph: {
    title: "九章智研",
    description: "专业中国股市量化研究平台",
    images: [{ url: "/og.png", width: 1536, height: 1024, alt: "九章智研" }],
  },
  twitter: {
    card: "summary_large_image",
    title: "九章智研",
    description: "专业中国股市量化研究平台",
    images: ["/og.png"],
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  const themeBoot = `
    (() => {
      try {
        const mode = localStorage.getItem("jiuzhang-display-mode") || "system";
        const dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
        document.documentElement.dataset.theme = mode === "system" ? (dark ? "dark" : "light") : mode;
        document.documentElement.dataset.displayMode = mode;
      } catch (_) {}
    })();
  `;

  return (
    <html lang="zh-CN" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeBoot }} />
      </head>
      <body><ApplicationAuthGate>{children}</ApplicationAuthGate></body>
    </html>
  );
}
