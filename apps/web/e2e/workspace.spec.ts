import path from "node:path";
import { expect, test } from "@playwright/test";

const ARTIFACT_DIR =
  "C:\\Users\\anhdu\\.gemini\\antigravity\\brain\\8a6c0809-0284-4ce7-841f-44b0d777d962";

const NORTH_STAR_PROMPT =
  "Tìm bàn phím dưới 1,5 triệu, xem tháng này tôi còn đủ ngân sách không, mua giúp tôi nếu phù hợp và nhắc tôi ngày giao";

const MISMATCH_VIETQR_PAYLOAD =
  "00020101021238540010A00000072701240006970436011010123456780208QRIBFTTA52045732530370454069990005802VN5911FAKE SHOP X6011HO CHI MINH62190815ORD-MISMATCH-996304B345";

test.describe("TRUSTPAY AI E2E Verification", () => {
  test("Scenario 1: Persona & Tenant A/B Isolation (T05)", async ({
    page,
  }, testInfo) => {
    test.skip(testInfo.project.name === "mobile", "Desktop persona switch suite");

    await page.goto("/login");
    await expect(
      page.getByText("Đăng nhập TRUSTPAY AI (Chế độ Trình diễn)"),
    ).toBeVisible();

    // Login as Tenant A (Personal)
    await page
      .locator("div.rounded-xl")
      .filter({ hasText: "Minh Anh · Cá nhân (Tenant A)" })
      .getByRole("button", { name: "Vào Workspace" })
      .click();

    await page.waitForURL("**/");
    await expect(page.getByText("DEMO · MOCK MODE")).toBeVisible();
    await expect(page.getByText("2.300.000 ₫").first()).toBeVisible();

    // Create an opt-in memory and draft a proposal under Tenant A to verify isolation
    await page.getByRole("link", { name: /Cài đặt & Quyền riêng tư/i }).click();
    await page.waitForURL("**/settings");
    await page.fill("#memory-key-input", "tenant_a_e2e_secret");
    await page.fill("#memory-value-input", "TENANT_A_ONLY_PREF_777");
    await page
      .locator("label", {
        hasText: "Tôi đồng ý lưu sở thích này vào bộ nhớ dài hạn",
      })
      .locator('input[type="checkbox"]')
      .check();
    await page.getByRole("button", { name: "Lưu bộ nhớ" }).click();
    await expect(page.getByText("TENANT_A_ONLY_PREF_777")).toBeVisible();

    // Create a Tenant A order + proposal via authenticated BFF API for cross-tenant probe
    const orderResp = await page.request.post("/api/v1/orders/drafts", {
      headers: { "X-Demo-Token": "demo-token-personal-a" },
      data: { quote_ref: "quote-kb-compact-03", sku: "KB-COMPACT-03", quantity: 1 },
    });
    expect(orderResp.status()).toBe(201);
    const orderA = (await orderResp.json()) as { order_id: string };

    const propResp = await page.request.post("/api/v1/guardian/proposals", {
      headers: { "X-Demo-Token": "demo-token-personal-a" },
      data: { order_ref: orderA.order_id, quote_ref: "quote-kb-compact-03" },
    });
    expect(propResp.status()).toBe(201);
    const propA = (await propResp.json()) as { proposal_id: string };

    // Switch persona to Tenant B
    await page
      .locator('select[aria-label="Chuyển đổi tài khoản demo"]:visible')
      .selectOption("demo-token-personal-b");

    await expect(page.getByText("tenant-b").first()).toBeVisible();
    await expect(page.getByText("TENANT_A_ONLY_PREF_777")).toHaveCount(0);

    // Tenant B must NOT see Tenant A's catalog, orders, memory, or proposals
    const catalogB = await page.request.get("/api/v1/catalog/products", {
      headers: { "X-Demo-Token": "demo-token-personal-b" },
    });
    expect(catalogB.status()).toBe(200);
    const catData = (await catalogB.json()) as {
      items: Array<{ sku: string }>;
    };
    expect(catData.items.map((i) => i.sku)).toEqual(["SECRET-B-ITEM"]);

    const ordersB = await page.request.get("/api/v1/orders", {
      headers: { "X-Demo-Token": "demo-token-personal-b" },
    });
    const ordersBJson = (await ordersB.json()) as {
      items: Array<{ order_id: string }>;
    };
    expect(ordersBJson.items.some((o) => o.order_id === orderA.order_id)).toBe(
      false,
    );

    const crossPropB = await page.request.get(
      `/api/v1/guardian/proposals/${encodeURIComponent(propA.proposal_id)}`,
      { headers: { "X-Demo-Token": "demo-token-personal-b" } },
    );
    expect(crossPropB.status()).toBe(403);

    // Return to Workspace and verify Tenant B sees Tenant B budget (5.000.000 ₫), not 2.300.000 ₫
    await page.getByRole("link", { name: /^Workspace$/i }).click();
    await page.waitForURL("**/");
    await expect(page.getByText("5.000.000 ₫").first()).toBeVisible();
    await expect(page.getByText("2.300.000 ₫")).toHaveCount(0);
  });

  test("Scenario 2: Full North-Star Flow (SSE -> Review -> Approve -> Checkout -> PAID -> Reminder)", async ({
    page,
  }, testInfo) => {
    test.skip(testInfo.project.name === "mobile", "Desktop North-Star E2E");
    await page.setViewportSize({ width: 1280, height: 800 });

    await page.goto("/login");
    await page
      .locator("div.rounded-xl")
      .filter({ hasText: "Minh Anh · Cá nhân (Tenant A)" })
      .getByRole("button", { name: "Vào Workspace" })
      .click();
    await page.waitForURL("**/");

    // Send North-Star prompt
    await page.fill(
      'textarea[aria-label="Nhập tin nhắn tiếng Việt"]',
      NORTH_STAR_PROMPT,
    );
    await page.getByRole("button", { name: "Gửi" }).click();

    // Wait for SSE timeline completion
    await expect(page.getByText("Hoàn tất lượt chạy")).toBeVisible({
      timeout: 25_000,
    });

    // Verify <=3 shopping options including KB-COMPACT-03 (915k), KB-MECH-01 (1.23M), KB-PRO-02 (1.51M over cap)
    await expect(page.getByText("Báo giá sản phẩm (3/3)")).toBeVisible();
    await expect(page.getByText("KB-COMPACT-03").first()).toBeVisible();
    await expect(page.getByText("KB-MECH-01").first()).toBeVisible();
    await expect(page.getByText("KB-PRO-02").first()).toBeVisible();
    await expect(page.getByText("Vượt hạn mức GD").first()).toBeVisible();

    // Finance budget (2.300.000 ₫ available)
    await expect(page.getByText("2.300.000 ₫").first()).toBeVisible();

    // Proposal card + Review link
    const reviewLink = page
      .getByRole("link", { name: /Mở Payment Review \(Trusted UI\)/i })
      .first();
    await expect(reviewLink).toBeVisible();

    await page.screenshot({
      path: path.join(ARTIFACT_DIR, "workspace_north_star.png"),
      fullPage: true,
    });

    // Navigate to /review/[proposalId]
    await reviewLink.click();
    await page.waitForURL("**/review/**");

    // Verify provider_call_count == 0 BEFORE approval and Checkout disabled
    await expect(page.getByText("0 lượt gọi")).toBeVisible();
    const approveBtn = page.getByRole("button", {
      name: "Xác nhận điều khoản",
    });
    const checkoutBtn = page.getByRole("button", {
      name: "Mở checkout (Mock)",
    });
    await expect(approveBtn).toBeEnabled();
    await expect(checkoutBtn).toBeDisabled();

    // Step 1: Approve terms (still 0 provider calls)
    await approveBtn.click();
    await expect(checkoutBtn).toBeEnabled({ timeout: 10_000 });
    await expect(page.getByText("0 lượt gọi")).toBeVisible();

    // Step 2: Open mock checkout -> CHECKOUT_PENDING, provider_call_count == 1
    await checkoutBtn.click();
    await expect(page.getByText("CHECKOUT_PENDING", { exact: true })).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.getByText("1 lượt gọi")).toBeVisible();
    await expect(
      page.getByText(
        /Redirect \/ ảnh chụp màn hình KHÔNG xác nhận thanh toán — chỉ sự kiện đối soát từ Guardian mới chuyển PAID/i,
      ),
    ).toBeVisible();

    // Trigger authenticated mock PAID event -> canonical PAID receipt
    await page.getByRole("button", { name: "Sự kiện PAID" }).click();
    await expect(page.getByText(/Biên lai đối soát:/i)).toBeVisible({
      timeout: 10_000,
    });
    await expect(
      page.getByText(/Đã đối soát · Thanh toán thành công/i).first(),
    ).toBeVisible();

    await page.screenshot({
      path: path.join(ARTIFACT_DIR, "payment_review_paid.png"),
      fullPage: true,
    });

    // Return to Workspace -> verify Personal reminder created for PAID order
    await page
      .getByRole("link", { name: /^Workspace$/i })
      .first()
      .click();
    await page.waitForURL("**/");
    await expect(
      page.getByText(/Nhắc lịch tự động sau thanh toán \([1-9]\d*\)/i),
    ).toBeVisible({ timeout: 10_000 });
  });

  test("Scenario 3: Over-Cap Deny & Authorization Revoke (provider_call_count == 0)", async ({
    page,
  }, testInfo) => {
    test.skip(testInfo.project.name === "mobile", "Desktop Deny/Revoke suite");
    await page.setViewportSize({ width: 1280, height: 800 });

    await page.goto("/login");
    await page
      .locator("div.rounded-xl")
      .filter({ hasText: "Minh Anh · Cá nhân (Tenant A)" })
      .getByRole("button", { name: "Vào Workspace" })
      .click();
    await page.waitForURL("**/");

    // Trigger shopping search so KB-PRO-02 (1.510.000 ₫ > 1.500.000 ₫ cap) appears
    await page.fill(
      'textarea[aria-label="Nhập tin nhắn tiếng Việt"]',
      "Tìm bàn phím cơ để so sánh",
    );
    await page.getByRole("button", { name: "Gửi" }).click();
    await expect(page.getByText("Hoàn tất lượt chạy")).toBeVisible({
      timeout: 25_000,
    });

    // Draft order & proposal on over-cap KB-PRO-02
    const kbProCard = page
      .locator("div.rounded-xl")
      .filter({ hasText: "KB-PRO-02" })
      .filter({ hasNotText: "KB-COMPACT-03" })
      .first();
    await kbProCard
      .getByRole("button", { name: "Lập đơn & Đề xuất thanh toán" })
      .click();
    await kbProCard.getByRole("link", { name: /Mở Payment Review/i }).click();
    await page.waitForURL("**/review/**");

    // Verify Guardian DENY + PER_TX_CAP_EXCEEDED + disabled checkout + 0 provider calls
    await expect(
      page.getByText("PER_TX_CAP_EXCEEDED", { exact: true }),
    ).toBeVisible();
    await expect(
      page.getByText("Từ chối (Chặn thanh toán)", { exact: true }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Mở checkout (Mock)" }),
    ).toBeDisabled();
    await expect(page.getByText("0 lượt gọi", { exact: true })).toBeVisible();

    // Also create & approve a valid KB-COMPACT-03 proposal, then revoke it in /audit
    const ordRes = await page.request.post("/api/v1/orders/drafts", {
      headers: { "X-Demo-Token": "demo-token-personal-a" },
      data: { quote_ref: "quote-kb-compact-03", sku: "KB-COMPACT-03", quantity: 1 },
    });
    const ord = (await ordRes.json()) as { order_id: string };
    const propRes = await page.request.post("/api/v1/guardian/proposals", {
      headers: { "X-Demo-Token": "demo-token-personal-a" },
      data: { order_ref: ord.order_id, quote_ref: "quote-kb-compact-03" },
    });
    const prop = (await propRes.json()) as {
      proposal_id: string;
      version: number;
      canonical_terms_hash: string;
    };
    const approveRes = await page.request.post(
      `/api/v1/guardian/proposals/${encodeURIComponent(prop.proposal_id)}/approve`,
      {
        headers: { "X-Demo-Token": "demo-token-personal-a" },
        data: {
          expected_version: prop.version,
          canonical_terms_hash: prop.canonical_terms_hash,
          nonce: "e2e-revoke-nonce-1",
        },
      },
    );
    expect(approveRes.status()).toBe(200);
    const approvedBundle = (await approveRes.json()) as {
      authorization_id: string;
    };

    await page.goto("/audit");
    await expect(
      page.getByText("Nhật ký kiểm toán & Ủy quyền Guardian (Audit Trail)"),
    ).toBeVisible();

    const authCard = page
      .locator("div.rounded-xl.flex")
      .filter({ hasText: approvedBundle.authorization_id })
      .first();
    await authCard
      .getByRole("button", { name: /Thu hồi quyền \(Revoke\)/i })
      .click();
    await expect(page.getByText(/Đã thu hồi quyền/i)).toBeVisible({
      timeout: 10_000,
    });

    // Verify checkout after revoke is blocked and provider_call_count remains 0
    const blockedCheckout = await page.request.post(
      `/api/v1/guardian/payments/${encodeURIComponent(prop.proposal_id)}/checkout`,
      { headers: { "X-Demo-Token": "demo-token-personal-a" } },
    );
    expect(blockedCheckout.status()).toBeGreaterThanOrEqual(400);

    const detailAfterRevoke = await page.request.get(
      `/api/v1/guardian/proposals/${encodeURIComponent(prop.proposal_id)}`,
      { headers: { "X-Demo-Token": "demo-token-personal-a" } },
    );
    const detailJson = (await detailAfterRevoke.json()) as {
      payment_status?: { provider_calls_count?: number } | null;
      decision?: { provider_calls_made?: number };
    };
    expect(
      detailJson.payment_status?.provider_calls_count ??
        detailJson.decision?.provider_calls_made ??
        0,
    ).toBe(0);

    await page.screenshot({
      path: path.join(ARTIFACT_DIR, "guardian_audit_denied.png"),
      fullPage: true,
    });
  });

  test("Scenario 4: OCR / VietQR Mismatch Warning & Manual Edit (T06)", async ({
    page,
  }, testInfo) => {
    test.skip(testInfo.project.name === "mobile", "Desktop OCR/QR modal suite");

    await page.goto("/login");
    await page
      .locator("div.rounded-xl")
      .filter({ hasText: "Minh Anh · Cá nhân (Tenant A)" })
      .getByRole("button", { name: "Vào Workspace" })
      .click();
    await page.waitForURL("**/");

    await page
      .getByRole("button", { name: "Tải ảnh hóa đơn hoặc mã VietQR" })
      .click();
    await expect(
      page.getByText("Tải ảnh Hóa đơn (OCR) & Giải mã VietQR (EMVCo)"),
    ).toBeVisible();

    await page.fill("#ocr-expected-amount", "1230000");
    await page.fill("#ocr-expected-merchant", "TechVN Gear Shop");
    await page.fill("#qr-payload-test-input", MISMATCH_VIETQR_PAYLOAD);
    await page
      .getByRole("button", { name: /Phân tích OCR & VietQR/i })
      .click();

    await expect(
      page.getByText(/Cảnh báo lệch số tiền \/ merchant hoặc lỗi mã VietQR/i),
    ).toBeVisible({ timeout: 10_000 });
    await expect(page.getByText(/CRC-16:\s*Hợp lệ/i)).toBeVisible();

    // Editable fields are present and user-modifiable (no auto-payment)
    const merchantInput = page.locator("#ocr-edit-merchant");
    const amountInput = page.locator("#ocr-edit-amount");
    await expect(merchantInput).toBeEditable();
    await expect(amountInput).toBeEditable();
    await amountInput.fill("1230000");
    await expect(amountInput).toHaveValue("1230000");

    await page
      .getByRole("button", { name: "Dùng dữ liệu đã rà soát vào chat" })
      .click();
    await expect(
      page.locator('textarea[aria-label="Nhập tin nhắn tiếng Việt"]'),
    ).toHaveValue(/Thông tin hóa đơn\/VietQR đã rà soát/);
  });

  test("Scenario 5: Responsive Layout (Desktop 1280x800 & Mobile 390x844) + Keyboard Focus", async ({
    page,
  }) => {
    await page.goto("/login");
    await page
      .locator("div.rounded-xl")
      .filter({ hasText: "Minh Anh · Cá nhân (Tenant A)" })
      .getByRole("button", { name: "Vào Workspace" })
      .click();
    await page.waitForURL("**/");

    // Check desktop 1280x800 when running in desktop project, mobile 390x844 in mobile project (and explicitly check 390x844 too)
    await page.setViewportSize({ width: 1280, height: 800 });
    const desktopOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth + 1,
    );
    expect(desktopOverflow).toBe(true);

    // Keyboard Tab navigation moves focus visibly to an interactive element
    await page.keyboard.press("Tab");
    await page.keyboard.press("Tab");
    const focusedTag = await page.evaluate(
      () => document.activeElement?.tagName || "",
    );
    expect(["A", "BUTTON", "INPUT", "SELECT", "TEXTAREA"]).toContain(
      focusedTag,
    );

    // Mobile 390x844 responsive check without horizontal overflow
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(
      page.getByRole("navigation", { name: "Điều hướng di động" }),
    ).toBeVisible();
    const mobileOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth + 1,
    );
    expect(mobileOverflow).toBe(true);
  });
});
