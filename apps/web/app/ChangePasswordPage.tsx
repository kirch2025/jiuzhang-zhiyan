"use client";

import { type FormEvent, useState } from "react";
import { authFetch, useAuth } from "./components/ApplicationAuthGate";

export function ChangePasswordPage() {
  const { user } = useAuth();
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("首次登录必须设置新的管理员密码");

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (newPassword !== confirmation) {
      setMessage("两次输入的新密码不一致");
      return;
    }
    setSaving(true);
    setMessage("正在更新密码并撤销其他会话…");
    try {
      const response = await authFetch("/api/v1/auth/change-password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
      });
      const result = (await response.json()) as { message?: string; detail?: string };
      if (!response.ok) throw new Error(result.detail ?? "密码修改失败");
      setMessage(result.message ?? "密码已更新");
      window.location.replace("/");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "密码修改失败");
      setSaving(false);
    }
  };

  return (
    <main className="password-change-page">
      <form className="password-change-card" onSubmit={submit}>
        <div className="auth-page-mark" aria-hidden="true">九</div>
        <span>FIRST LOGIN SECURITY</span><h1>修改初始密码</h1><p>当前账号：<strong>{user.username}</strong> · {user.role_name}</p>
        <div className="password-policy"><strong>密码策略</strong><span>至少12位，同时包含大小写字母、数字和特殊字符，且不得包含用户名。</span></div>
        <div className="field"><label htmlFor="current-password">当前初始密码</label><input id="current-password" type="password" value={currentPassword} onChange={(event) => setCurrentPassword(event.target.value)} autoComplete="current-password" required /></div>
        <div className="field"><label htmlFor="new-password">新密码</label><input id="new-password" type="password" value={newPassword} onChange={(event) => setNewPassword(event.target.value)} autoComplete="new-password" minLength={12} required /></div>
        <div className="field"><label htmlFor="confirm-password">确认新密码</label><input id="confirm-password" type="password" value={confirmation} onChange={(event) => setConfirmation(event.target.value)} autoComplete="new-password" minLength={12} required /></div>
        <button className="login-submit" type="submit" disabled={saving}>{saving ? "保存中…" : "保存并进入系统"}</button>
        <div className="login-message" role="status">{message}</div>
      </form>
    </main>
  );
}
