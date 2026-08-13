"use client";

import { type FormEvent, useEffect, useRef, useState } from "react";

type LoginResponse = {
  user?: { username: string; display_name: string; must_change_password: boolean };
  detail?: string;
};

export function LoginPage() {
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [message, setMessage] = useState("请输入账号和密码");
  const [services, setServices] = useState({ api: "checking", data: "checking" });
  const pageRef = useRef<HTMLElement>(null);

  useEffect(() => {
    if (pageRef.current) pageRef.current.dataset.hydrated = "true";
    const controller = new AbortController();
    void Promise.allSettled([
      fetch("/health", { signal: controller.signal }),
      fetch("/ready", { signal: controller.signal }),
    ]).then(([health, ready]) => {
      setServices({
        api: health.status === "fulfilled" && health.value.ok ? "ready" : "unavailable",
        data: ready.status === "fulfilled" && ready.value.ok ? "ready" : "unavailable",
      });
    });
    return () => controller.abort();
  }, []);

  const login = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSubmitting(true);
    setMessage("正在建立受控研究会话…");
    try {
      const response = await fetch("/api/v1/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ username: username.trim(), password }),
      });
      const result = (await response.json()) as LoginResponse;
      if (!response.ok || !result.user) throw new Error(result.detail ?? "登录失败");
      const requested = new URLSearchParams(window.location.search).get("return_to");
      const returnTo = requested?.startsWith("/") && !requested.startsWith("//") ? requested : "/";
      window.location.replace(result.user.must_change_password ? "/change-password" : returnTo);
    } catch (error) {
      setPassword("");
      setMessage(error instanceof Error ? error.message : "登录失败");
      setSubmitting(false);
    }
  };

  return (
    <main
      className="login-page"
      data-ui-standard="jz-research-v3"
      data-hydrated="false"
      ref={pageRef}
    >
      <section className="login-brand-panel">
        <div className="login-brand-lockup">
          <span className="brand-mark" aria-hidden="true"><span className="brand-mark-glyph">九</span></span>
          <span className="brand-copy">
            <span className="brand-name" aria-label="九章智研"><span aria-hidden="true">九</span><span aria-hidden="true">章</span><span aria-hidden="true">智</span><span aria-hidden="true">研</span></span>
            <span className="brand-subtitle" aria-label="Quant Intelligence"><span aria-hidden="true">QUANT INTELLIGENCE</span></span>
          </span>
        </div>
        <div className="login-hero-nine" aria-hidden="true"><span>九</span><small>JIUZHANG · QUANT RESEARCH</small></div>
        <div className="login-brand-copy">
          <span>TRUSTED QUANT RESEARCH</span>
          <h1>把每一个研究结论<br />放回可信证据链</h1>
          <p>行情、因子、策略、可交易性、组合风险与MiMo解读，在同一历史时点和权限边界内协同。</p>
        </div>
        <div className="login-boundary-grid">
          <article><span>01</span><strong>可信数据</strong><p>不使用未验收业务数值填充界面</p></article>
          <article><span>02</span><strong>受控研究</strong><p>门禁失败不改写为通过或成交</p></article>
          <article><span>03</span><strong>证据追溯</strong><p>结论绑定数据截止、版本和运行血缘</p></article>
        </div>
        <footer><span className={`service-dot ${services.api}`} />API服务 {services.api === "ready" ? "正常" : services.api === "checking" ? "核验中" : "不可用"}<i /><span className={`service-dot ${services.data}`} />数据基础 {services.data === "ready" ? "就绪" : services.data === "checking" ? "核验中" : "不可用"}</footer>
      </section>

      <section className="login-form-panel">
        <form className="login-card" onSubmit={login}>
          <header><span>SECURE ACCESS</span><h2>登录研究工作台</h2><p>系统管理员首次登录后必须修改初始密码。</p></header>
          <div className="field"><label htmlFor="login-username">用户名</label><input id="login-username" name="username" value={username} onChange={(event) => setUsername(event.target.value)} autoComplete="username" required autoFocus /></div>
          <div className="field"><label htmlFor="login-password">密码</label><div className="password-field"><input id="login-password" name="password" type={showPassword ? "text" : "password"} value={password} onChange={(event) => setPassword(event.target.value)} autoComplete="current-password" required /><button type="button" onClick={() => setShowPassword((value) => !value)} aria-label={showPassword ? "隐藏密码" : "显示密码"}>{showPassword ? "隐藏" : "显示"}</button></div></div>
          <button className="login-submit" type="submit" disabled={submitting}>{submitting ? "登录中…" : "进入九章智研"}</button>
          <div className={`login-message ${message.includes("错误") || message.includes("失败") || message.includes("不可用") ? "error" : ""}`} role="status" aria-live="polite">{message}</div>
          <div className="login-access-boundary" aria-label="登录后的系统边界">
            <span>研究环境</span><span>人工决策</span><span>自动交易关闭</span>
          </div>
          <aside><strong>登录安全</strong><p>会话有效期8小时；连续失败将临时锁定。系统不会在页面、日志或API中回传密码。</p></aside>
        </form>
      </section>
    </main>
  );
}
