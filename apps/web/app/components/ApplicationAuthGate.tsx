"use client";

import { createContext, type ReactNode, useContext, useEffect, useMemo, useState } from "react";
import { usePathname } from "next/navigation";

export type AuthUser = {
  id: string;
  username: string;
  display_name: string;
  role_code: "system_admin" | "quant_researcher" | "data_admin" | "auditor";
  role_name: string;
  permissions: string[];
  must_change_password: boolean;
};

type AuthSession = {
  user: AuthUser;
  csrf_token: string;
  expires_at: string;
};

type AuthContextValue = {
  user: AuthUser;
  expiresAt: string;
  logout: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);
let csrfToken = "";

export async function authFetch(input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);
  if (["POST", "PUT", "PATCH", "DELETE"].includes(method) && csrfToken) {
    headers.set("X-Jiuzhang-CSRF-Token", csrfToken);
  }
  return fetch(input, { ...init, headers, credentials: "same-origin" });
}

function safeReturnTo(value: string | null): string {
  return value?.startsWith("/") && !value.startsWith("//") ? value : "/";
}

export function ApplicationAuthGate({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const [session, setSession] = useState<AuthSession | null>(null);
  const [checking, setChecking] = useState(true);
  const publicLogin = pathname === "/login";

  useEffect(() => {
    if (publicLogin) return;
    const path = pathname;
    const controller = new AbortController();
    fetch("/api/v1/auth/me", {
      signal: controller.signal,
      credentials: "same-origin",
      cache: "no-store",
    })
      .then(async (response) => {
        if (!response.ok) throw new Error(String(response.status));
        return (await response.json()) as AuthSession;
      })
      .then((result) => {
        csrfToken = result.csrf_token;
        setSession(result);
        if (result.user.must_change_password && path !== "/change-password") {
          window.location.replace("/change-password");
          return;
        }
        setChecking(false);
      })
      .catch((error: unknown) => {
        if ((error as Error).name === "AbortError") return;
        const returnTo = encodeURIComponent(`${path}${window.location.search}`);
        window.location.replace(`/login?return_to=${returnTo}`);
      });
    return () => controller.abort();
  }, [pathname, publicLogin]);

  const value = useMemo<AuthContextValue | null>(() => {
    if (!session) return null;
    return {
      user: session.user,
      expiresAt: session.expires_at,
      logout: async () => {
        await authFetch("/api/v1/auth/logout", { method: "POST" });
        csrfToken = "";
        window.location.replace("/login");
      },
    };
  }, [session]);

  if (publicLogin) return children;
  if (checking || !value) {
    return (
      <main className="auth-loading-screen" aria-live="polite">
        <div className="auth-loading-mark" aria-hidden="true">九</div>
        <strong>正在核验九章智研登录会话</strong>
        <span>AUTHENTICATING CONTROL PLANE</span>
      </main>
    );
  }
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside ApplicationAuthGate");
  return value;
}

export { safeReturnTo };
