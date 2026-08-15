import vinext from "vinext";
import { defineConfig } from "vite";
import hostingConfig from "./.openai/hosting.json" with { type: "json" };
import { developmentWebSecurityHeaders } from "./build/security-headers.ts";
import { sites } from "./build/sites-vite-plugin.ts";

const SITE_CREATOR_PLACEHOLDER_DATABASE_ID =
  "00000000-0000-4000-8000-000000000000";

const { d1, r2 } = hostingConfig;

// Sandboxed macOS and Windows development can miss newly created files.
// Polling keeps the HMR module graph in sync after apply-patch operations.
const shouldUsePolling =
  process.env.CODEX_SANDBOX === "seatbelt" || process.platform === "win32";

const localBindingConfig = {
  main: "./worker/index.ts",
  compatibility_flags: ["nodejs_compat"],
  d1_databases: d1
    ? [
        {
          binding: d1,
          database_name: "site-creator-d1",
          database_id: SITE_CREATOR_PLACEHOLDER_DATABASE_ID,
        },
      ]
    : [],
  r2_buckets: r2
    ? [
        {
          binding: r2,
          bucket_name: "site-creator-r2",
        },
      ]
    : [],
};

export default defineConfig(async () => {
  // Keep Wrangler and Miniflare state project-local. These are non-secret tool
  // settings; application environment belongs in ignored `.env*` files.
  process.env.WRANGLER_WRITE_LOGS ??= "false";
  process.env.WRANGLER_LOG_PATH ??= ".wrangler/logs";
  process.env.MINIFLARE_REGISTRY_PATH ??= ".wrangler/registry";
  const operatorToken = process.env.JIUZHANG_OPERATOR_TOKEN?.trim();
  const apiProxy = {
    target: "http://127.0.0.1:8000",
    changeOrigin: true,
    ...(operatorToken
      ? { headers: { "X-Jiuzhang-Operator-Token": operatorToken } }
      : {}),
  };

  // Wrangler snapshots its log path while the Cloudflare plugin is imported.
  const { cloudflare } = await import("@cloudflare/vite-plugin");

  return {
    server: {
      host: "127.0.0.1",
      headers: developmentWebSecurityHeaders,
      ...(shouldUsePolling
        ? { watch: { useFsEvents: false, usePolling: true } }
        : {}),
      // The browser always talks to the web origin. Vite owns the local
      // development hop to FastAPI so clients on another machine never try
      // to resolve their own localhost:8000.
      proxy: {
        "/api": apiProxy,
        "/health": apiProxy,
        "/ready": apiProxy,
      },
    },
    preview: {
      headers: developmentWebSecurityHeaders,
    },
    plugins: [
      vinext(),
      sites(),
      cloudflare({
        viteEnvironment: { name: "rsc", childEnvironments: ["ssr"] },
        config: localBindingConfig,
      }),
    ],
  };
});
