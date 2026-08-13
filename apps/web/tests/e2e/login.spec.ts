import { expect, test } from "@playwright/test";

test("unauthenticated users reach the real login surface", async ({ page }) => {
  await page.goto("/");

  await expect(page).toHaveURL(/\/login\?return_to=%2F/);
  await expect(page.locator("main.login-page")).toHaveAttribute("data-hydrated", "true");
  await expect(page.getByRole("heading", { name: "登录研究工作台" })).toBeVisible();
  await expect(page.getByLabel("用户名")).toHaveValue("admin");
  await expect(page.locator("#login-password")).toHaveAttribute("type", "password");
  await expect(page.getByText("自动交易关闭")).toBeVisible();
  await expect(page.getByText("API服务 正常")).toBeVisible();
  await expect(page.getByText("数据基础 就绪")).toBeVisible();
});

test("login interactions keep passwords controlled and render API errors", async ({ page }) => {
  await page.route("**/api/v1/auth/login", async (route) => {
    await route.fulfill({
      status: 401,
      contentType: "application/json",
      body: JSON.stringify({ detail: "测试环境拒绝登录" }),
    });
  });
  await page.goto("/login");
  await expect(page.locator("main.login-page")).toHaveAttribute("data-hydrated", "true");

  const password = page.locator("#login-password");
  await password.fill("browser-only-not-submitted-to-server");
  await page.getByRole("button", { name: "显示密码" }).click();
  await expect(password).toHaveAttribute("type", "text");
  await page.getByRole("button", { name: "隐藏密码" }).click();
  await expect(password).toHaveAttribute("type", "password");
  await page.getByRole("button", { name: "进入九章智研" }).click();

  await expect(page.getByRole("status")).toHaveText("测试环境拒绝登录");
  await expect(password).toHaveValue("");
});
