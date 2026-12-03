import { expect, test } from "@playwright/test";

test("same-origin demo login clears the stale cookie and enters the workspace", async ({ page }) => {
  const sessionBaseUrl = process.env.AUTH_E2E_BASE_URL;
  let deleteOrigin: string | undefined;
  page.on("request", async (request) => {
    if (request.url().endsWith("/api/auth/session") && request.method() === "DELETE") {
      deleteOrigin = (await request.allHeaders()).origin;
    }
  });
  await page.goto(sessionBaseUrl || "/login");
  const cleanupStatus = await page.evaluate(async () => {
    const response = await fetch("/api/auth/session", {
      method: "DELETE",
      credentials: "same-origin",
    });
    return response.status;
  });
  expect(cleanupStatus).toBe(204);
  expect(deleteOrigin).toBe(new URL(page.url()).origin);

  await page.getByRole("button", { name: "Vào Workspace" }).first().click();
  await expect.poll(() => page.evaluate(() => window.sessionStorage.getItem("trustpay.auth.token")))
    .toBe("demo-token-personal-a");
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByText("tenant-a").first()).toBeVisible();
});

test("a pending session refresh finishes before logout clears its rotated cookies", async ({ page }) => {
  let releaseRefresh!: () => void;
  let refreshStarted!: () => void;
  const refreshGate = new Promise<void>((resolve) => { releaseRefresh = resolve; });
  const refreshObserved = new Promise<void>((resolve) => { refreshStarted = resolve; });
  let deleteCount = 0;

  await page.route("**/api/auth/session", async (route) => {
    const request = route.request();
    if (request.method() === "GET") {
      const hasSession = request.headers().cookie?.includes("trustpay_session=rotated") ?? false;
      await route.fulfill({
        status: hasSession ? 200 : 401,
        contentType: "application/json",
        body: hasSession ? JSON.stringify({ user: {
          user_id: "user-e2e", tenant_id: "tenant-e2e", role: "personal", auth_source: "supabase_jwt",
        } }) : JSON.stringify({ code: "UNAUTHORIZED" }),
      });
      return;
    }
    if (request.method() === "POST") {
      refreshStarted();
      await refreshGate;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        headers: { "set-cookie": "trustpay_session=rotated; Path=/; SameSite=Strict; HttpOnly" },
        body: JSON.stringify({ user: {
          user_id: "user-e2e", tenant_id: "tenant-e2e", role: "personal", auth_source: "supabase_jwt",
        } }),
      });
      return;
    }
    if (request.method() === "DELETE") {
      deleteCount += 1;
      await route.fulfill({
        status: 204,
        headers: { "set-cookie": "trustpay_session=; Path=/; Max-Age=0; SameSite=Strict; HttpOnly" },
      });
      return;
    }
    await route.continue();
  });

  await page.goto("/login");
  await refreshObserved;
  const demoLogin = page.getByRole("button", { name: "Vào Workspace" }).first();
  const demoLoginDone = demoLogin.click();
  await page.waitForTimeout(100);
  expect(deleteCount).toBe(0);

  releaseRefresh();
  await demoLoginDone;
  await page.waitForURL("**/");
  await expect(page.getByText("tenant-a").first()).toBeVisible();
  expect(deleteCount).toBe(1);
  expect((await page.context().cookies()).some((cookie) => cookie.name === "trustpay_session")).toBe(false);
});

test("logout in one tab cancels another tab's in-flight refresh", async ({ browser }) => {
  const context = await browser.newContext();
  let releaseRefresh!: () => void;
  let refreshStarted!: () => void;
  const refreshGate = new Promise<void>((resolve) => { releaseRefresh = resolve; });
  const refreshObserved = new Promise<void>((resolve) => { refreshStarted = resolve; });
  let deleteCount = 0;
  let holdRefresh = false;

  await context.route("**/api/auth/session", async (route) => {
    const request = route.request();
    if (request.method() === "GET") {
      const hasSession = request.headers().cookie?.includes("trustpay_session=rotated") ?? false;
      await route.fulfill({
        status: hasSession ? 200 : 401,
        contentType: "application/json",
        body: hasSession ? JSON.stringify({ user: {
          user_id: "user-e2e", tenant_id: "tenant-e2e", role: "personal", auth_source: "supabase_jwt",
        } }) : JSON.stringify({ code: "UNAUTHORIZED" }),
      });
      return;
    }
    if (request.method() === "POST") {
      if (!holdRefresh) {
        await route.fulfill({ status: 401, contentType: "application/json", body: JSON.stringify({ code: "UNAUTHORIZED" }) });
        return;
      }
      refreshStarted();
      await refreshGate;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        headers: { "set-cookie": "trustpay_session=rotated; Path=/; SameSite=Strict; HttpOnly" },
        body: JSON.stringify({ user: {
          user_id: "user-e2e", tenant_id: "tenant-e2e", role: "personal", auth_source: "supabase_jwt",
        } }),
      });
      return;
    }
    if (request.method() === "DELETE") {
      deleteCount += 1;
      await route.fulfill({
        status: 204,
        headers: { "set-cookie": "trustpay_session=; Path=/; Max-Age=0; SameSite=Strict; HttpOnly" },
      });
      return;
    }
    await route.continue();
  });

  const logoutTab = await context.newPage();
  await logoutTab.addInitScript(() => window.sessionStorage.setItem("trustpay.auth.token", "demo-token-personal-a"));
  await logoutTab.goto("/");
  expect(await logoutTab.evaluate(() => Boolean(navigator.locks))).toBe(true);
  await expect(logoutTab.getByText("tenant-a").first()).toBeVisible();
  await expect.poll(() => deleteCount).toBe(1);

  holdRefresh = true;
  const refreshTab = await context.newPage();
  await refreshTab.addInitScript(() => window.sessionStorage.clear());
  await refreshTab.goto("/");
  await refreshObserved;
  const refreshHoldsLock = await logoutTab.evaluate(() => navigator.locks.request(
    "trustpay-supabase-session", { ifAvailable: true }, (lock) => Boolean(lock),
  ));
  expect(refreshHoldsLock).toBe(false);
  await logoutTab.getByRole("button", { name: "Đăng xuất", exact: true }).click();

  releaseRefresh();
  await expect.poll(() => deleteCount).toBe(2);
  await expect(refreshTab).toHaveURL(/\/login$/);
  expect((await context.cookies()).some((cookie) => cookie.name.startsWith("trustpay_"))).toBe(false);
  await context.close();
});
