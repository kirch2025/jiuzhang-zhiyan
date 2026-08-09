"use client";

import { type FormEvent, useCallback, useEffect, useState } from "react";
import { authFetch, useAuth } from "./ApplicationAuthGate";

type RoleCode = "system_admin" | "quant_researcher" | "data_admin" | "auditor";
type UserStatus = "active" | "disabled";
type View = "users" | "sessions" | "audit";

type UserItem = {
  id: string;
  username: string;
  display_name: string;
  role_code: RoleCode;
  role_name: string;
  status: UserStatus;
  must_change_password: boolean;
  failed_login_attempts: number;
  locked_until: string | null;
  last_login_at: string | null;
  created_at: string;
};

type SessionItem = {
  id: string;
  username: string;
  display_name: string;
  client_host: string | null;
  user_agent: string | null;
  created_at: string;
  last_seen_at: string;
  expires_at: string;
  current: boolean;
};

type AuditItem = {
  id: number;
  occurred_at: string;
  username: string | null;
  action: string;
  outcome: "succeeded" | "failed" | "denied";
  client_host: string | null;
  detail: Record<string, unknown>;
};

const roles: Array<{ code: RoleCode; label: string; note: string }> = [
  { code: "system_admin", label: "系统管理员", note: "用户、配置、数据、研究与审计" },
  { code: "quant_researcher", label: "量化研究员", note: "可信数据、研究计算与MiMo" },
  { code: "data_admin", label: "数据管理员", note: "数据同步、调度与质量治理" },
  { code: "auditor", label: "审计只读", note: "研究结果和审计证据只读" },
];

function dateTime(value: string | null): string {
  return value ? new Date(value).toLocaleString("zh-CN", { hour12: false }) : "—";
}

export function UserAccessSettings() {
  const { user: currentUser } = useAuth();
  const [view, setView] = useState<View>("users");
  const [users, setUsers] = useState<UserItem[]>([]);
  const [sessions, setSessions] = useState<SessionItem[]>([]);
  const [audit, setAudit] = useState<AuditItem[]>([]);
  const [state, setState] = useState<"loading" | "idle" | "saving" | "error">("loading");
  const [message, setMessage] = useState("正在读取用户、会话与登录审计…");
  const [createForm, setCreateForm] = useState({ username: "", display_name: "", role_code: "quant_researcher" as RoleCode, temporary_password: "" });
  const [resetTarget, setResetTarget] = useState<UserItem | null>(null);
  const [resetPassword, setResetPassword] = useState("");

  const load = useCallback(async () => {
    setState("loading");
    try {
      const [usersResponse, sessionsResponse, auditResponse] = await Promise.all([
        fetch("/api/v1/auth/admin/users", { cache: "no-store" }),
        fetch("/api/v1/auth/admin/sessions", { cache: "no-store" }),
        fetch("/api/v1/auth/admin/audit?limit=100", { cache: "no-store" }),
      ]);
      if ([usersResponse, sessionsResponse, auditResponse].some((response) => response.status === 403)) {
        throw new Error("当前账号没有用户与权限管理权限");
      }
      if (![usersResponse, sessionsResponse, auditResponse].every((response) => response.ok)) {
        throw new Error("用户权限服务暂不可用");
      }
      setUsers(((await usersResponse.json()) as { items: UserItem[] }).items);
      setSessions(((await sessionsResponse.json()) as { items: SessionItem[] }).items);
      setAudit(((await auditResponse.json()) as { items: AuditItem[] }).items);
      setState("idle");
      setMessage("用户、会话与审计状态已加载");
    } catch (error) {
      setState("error");
      setMessage(error instanceof Error ? error.message : "读取失败");
    }
  }, []);

  useEffect(() => {
    const timeout = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(timeout);
  }, [load]);

  const createUser = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setState("saving");
    try {
      const response = await authFetch("/api/v1/auth/admin/users", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(createForm),
      });
      const result = (await response.json()) as { detail?: string };
      if (!response.ok) throw new Error(result.detail ?? "用户创建失败");
      setCreateForm({ username: "", display_name: "", role_code: "quant_researcher", temporary_password: "" });
      setMessage("用户已创建，首次登录必须修改临时密码");
      await load();
    } catch (error) {
      setState("error");
      setMessage(error instanceof Error ? error.message : "用户创建失败");
    }
  };

  const updateUser = async (item: UserItem, patch: Partial<Pick<UserItem, "role_code" | "status">>) => {
    setState("saving");
    try {
      const response = await authFetch(`/api/v1/auth/admin/users/${item.id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ display_name: item.display_name, role_code: patch.role_code ?? item.role_code, status: patch.status ?? item.status }),
      });
      const result = (await response.json()) as { detail?: string };
      if (!response.ok) throw new Error(result.detail ?? "用户更新失败");
      setMessage("用户角色与状态已更新");
      await load();
    } catch (error) {
      setState("error");
      setMessage(error instanceof Error ? error.message : "用户更新失败");
    }
  };

  const submitReset = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!resetTarget) return;
    setState("saving");
    try {
      const response = await authFetch(`/api/v1/auth/admin/users/${resetTarget.id}/reset-password`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ temporary_password: resetPassword }),
      });
      const result = (await response.json()) as { detail?: string; message?: string };
      if (!response.ok) throw new Error(result.detail ?? "密码重置失败");
      setResetTarget(null);
      setResetPassword("");
      setMessage(result.message ?? "临时密码已重置");
      await load();
    } catch (error) {
      setState("error");
      setMessage(error instanceof Error ? error.message : "密码重置失败");
    }
  };

  const revokeSession = async (item: SessionItem) => {
    const response = await authFetch(`/api/v1/auth/admin/sessions/${item.id}/revoke`, { method: "POST" });
    if (response.ok) {
      setMessage("会话已强制退出");
      await load();
    } else {
      const result = (await response.json()) as { detail?: string };
      setMessage(result.detail ?? "会话撤销失败");
    }
  };

  return (
    <>
      <div className="settings-content-header"><div><span className="settings-kicker">IDENTITY & ACCESS</span><h2>用户与权限</h2><p>管理账号、角色、在线会话和认证审计；密码只接受覆盖写入，不在页面回显。</p></div><span className={`config-badge ${state !== "error" ? "ready" : ""}`}>{state === "loading" ? "核验中" : state === "error" ? "状态不可用" : `${users.length}个用户`}</span></div>
      <nav className="access-local-nav" aria-label="用户权限工作区">{(["users", "sessions", "audit"] as View[]).map((item) => <button type="button" className={view === item ? "active" : ""} key={item} onClick={() => setView(item)}>{item === "users" ? "用户与角色" : item === "sessions" ? "在线会话" : "登录审计"}</button>)}</nav>
      <div className={`access-message ${state}`}>{message}</div>

      {view === "users" && <div className="access-users-layout">
        <section className="access-user-list"><div className="settings-section-label"><span>USER REGISTRY</span><strong>受控用户</strong></div>{users.map((item) => <article className="access-user-card" key={item.id}><div className="access-user-avatar">{item.display_name.slice(0, 1)}</div><div><strong>{item.display_name}</strong><span>{item.username} · {item.role_name}</span><small>最近登录 {dateTime(item.last_login_at)}{item.must_change_password ? " · 必须改密" : ""}{item.locked_until ? ` · 锁定至${dateTime(item.locked_until)}` : ""}</small></div><select value={item.role_code} disabled={state === "saving" || item.id === currentUser.id} onChange={(event) => void updateUser(item, { role_code: event.target.value as RoleCode })}>{roles.map((role) => <option value={role.code} key={role.code}>{role.label}</option>)}</select><button type="button" className={item.status === "active" ? "is-active" : ""} disabled={state === "saving" || item.id === currentUser.id} onClick={() => void updateUser(item, { status: item.status === "active" ? "disabled" : "active" })}>{item.status === "active" ? "已启用" : "已停用"}</button><button type="button" disabled={state === "saving"} onClick={() => setResetTarget(item)}>重置密码</button></article>)}</section>
        <aside className="access-create-panel"><div className="settings-section-label"><span>CREATE USER</span><strong>新增用户</strong></div><form onSubmit={createUser}><div className="field"><label htmlFor="new-username">用户名</label><input id="new-username" value={createForm.username} onChange={(event) => setCreateForm((current) => ({ ...current, username: event.target.value }))} pattern="[A-Za-z0-9_.-]+" required /></div><div className="field"><label htmlFor="new-display-name">显示名称</label><input id="new-display-name" value={createForm.display_name} onChange={(event) => setCreateForm((current) => ({ ...current, display_name: event.target.value }))} required /></div><div className="field"><label htmlFor="new-role">角色</label><select id="new-role" value={createForm.role_code} onChange={(event) => setCreateForm((current) => ({ ...current, role_code: event.target.value as RoleCode }))}>{roles.map((role) => <option value={role.code} key={role.code}>{role.label} · {role.note}</option>)}</select></div><div className="field"><label htmlFor="temporary-password">临时密码</label><input id="temporary-password" type="password" value={createForm.temporary_password} onChange={(event) => setCreateForm((current) => ({ ...current, temporary_password: event.target.value }))} minLength={12} autoComplete="new-password" required /></div><button className="primary-button" type="submit" disabled={state === "saving"}>创建并要求首次改密</button></form></aside>
      </div>}

      {view === "sessions" && <section className="access-session-list"><div className="settings-section-label"><span>ACTIVE SESSIONS</span><strong>在线会话</strong></div>{sessions.map((item) => <article key={item.id}><i className={item.current ? "current" : ""} /><div><strong>{item.display_name} · {item.username}</strong><span>{item.client_host ?? "未知来源"} · 最后活动 {dateTime(item.last_seen_at)}</span><small>{item.user_agent ?? "未记录客户端"}</small></div><em>{item.current ? "当前会话" : `到期 ${dateTime(item.expires_at)}`}</em><button type="button" disabled={item.current} onClick={() => void revokeSession(item)}>{item.current ? "当前" : "强制退出"}</button></article>)}</section>}

      {view === "audit" && <section className="access-audit-list"><div className="settings-section-label"><span>AUTH AUDIT</span><strong>最近100条认证与权限事件</strong></div>{audit.map((item) => <article key={item.id}><i className={item.outcome} /><time>{dateTime(item.occurred_at)}</time><strong>{item.username ?? "未知账号"}</strong><span>{item.action}</span><em>{item.outcome}</em><small>{item.client_host ?? "—"}</small></article>)}</section>}

      {resetTarget && <div className="access-reset-backdrop" role="presentation"><form className="access-reset-dialog" onSubmit={submitReset}><span>PASSWORD RESET</span><h3>重置 {resetTarget.username} 的临时密码</h3><p>保存后该用户全部会话立即失效，下次登录必须修改密码。</p><div className="field"><label htmlFor="reset-password">新临时密码</label><input id="reset-password" type="password" value={resetPassword} onChange={(event) => setResetPassword(event.target.value)} minLength={12} autoComplete="new-password" required /></div><div><button className="secondary-button" type="button" onClick={() => { setResetTarget(null); setResetPassword(""); }}>取消</button><button className="primary-button" type="submit">确认重置</button></div></form></div>}
    </>
  );
}
