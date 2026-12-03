import { expect, test } from "@playwright/test";
import { randomUUID } from "node:crypto";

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
      page.getByText("Đăng nhập TRUSTPAY AI", { exact: true }),
    ).toBeVisible();

    // Login as Tenant A (Personal)
    await page
      .locator("div.rounded-xl")
      .filter({ hasText: "Minh Anh · Cá nhân (Tenant A)" })
      .getByRole("button", { name: "Vào Workspace" })
      .click();

    await page.waitForURL("**/");
    await expect(page.getByAltText("Logo đội TD26-TEFAMP").first()).toBeVisible();
    await expect(page.getByText("Chế độ Sandbox (Mock)")).toBeVisible();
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
    await expect(page.getByText("TENANT_A_ONLY_PREF_777").first()).toBeVisible();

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
    await expect(
      page.getByRole("heading", { name: /Tiến trình .*\(SSE\).*Hoàn tất/i }),
    ).toBeVisible({ timeout: 25_000 });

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
      path: testInfo.outputPath("workspace_north_star.png"),
      fullPage: true,
    });

    // Navigate to /review/[proposalId]
    await reviewLink.click();
    await page.waitForURL("**/review/**");

    // Verify provider_call_count == 0 BEFORE approval, clean UI hides raw sha256 until expanded, and Checkout disabled
    await expect(page.getByText("0 lượt gọi", { exact: true })).toBeVisible();
    await expect(page.getByText("Điều khoản đã niêm phong bảo mật ✓")).toBeVisible();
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
    await expect(page.getByText("0 lượt gọi", { exact: true })).toBeVisible();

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
      path: testInfo.outputPath("payment_review_paid.png"),
      fullPage: true,
    });

    // PAID alone must not create a reminder without explicit consent and an ETA.
    await page
      .getByRole("link", { name: /^Workspace$/i })
      .first()
      .click();
    await page.waitForURL("**/");
    await expect(
      page.getByText("Nhắc lịch cá nhân (0)", { exact: true }),
    ).toBeVisible({ timeout: 10_000 });
    await expect(
      page.getByText(/Chỉ tạo lịch nhắc khi bạn đồng ý và chọn thời điểm/i),
    ).toBeVisible();
  });

  test("stale terms require fresh approval and never initiate checkout", async ({ page }, testInfo) => {
    test.skip(testInfo.project.name === "mobile", "Desktop stale approval suite");
    await page.goto("/login");
    await page
      .locator("div.rounded-xl")
      .filter({ hasText: "Minh Anh · Cá nhân (Tenant A)" })
      .getByRole("button", { name: "Vào Workspace" })
      .click();
    await page.waitForURL("**/");

    const orderResponse = await page.request.post("/api/v1/orders/drafts", {
      headers: { "X-Demo-Token": "demo-token-personal-a" },
      data: { quote_ref: "quote-kb-compact-03", sku: "KB-COMPACT-03", quantity: 1 },
    });
    expect(orderResponse.status()).toBe(201);
    const order = (await orderResponse.json()) as { order_id: string };
    const proposalResponse = await page.request.post("/api/v1/guardian/proposals", {
      headers: { "X-Demo-Token": "demo-token-personal-a" },
      data: { order_ref: order.order_id, quote_ref: "quote-kb-compact-03" },
    });
    expect(proposalResponse.status()).toBe(201);
    const proposal = (await proposalResponse.json()) as { proposal_id: string };

    let staleResponseStatus = 0;
    await page.route("**/api/v1/guardian/proposals/*/approve", async (route) => {
      const body = route.request().postDataJSON() as { expected_version: number };
      const response = await route.fetch({
        postData: JSON.stringify({ ...body, expected_version: body.expected_version + 1 }),
      });
      staleResponseStatus = response.status();
      await route.fulfill({ response });
    });

    await page.goto(`/review/${encodeURIComponent(proposal.proposal_id)}`);
    await page.getByRole("button", { name: "Xác nhận điều khoản" }).click();
    await expect(
      page.getByText(/^Báo giá hoặc điều khoản đã thay đổi \/ hết hạn/i),
    ).toBeVisible();
    await expect(page.getByRole("button", { name: "Mở checkout (Mock)" })).toBeDisabled();
    await expect(page.getByText("0 lượt gọi", { exact: true }).first()).toBeVisible();
    expect(staleResponseStatus).toBe(409);
    await page.screenshot({ path: testInfo.outputPath("stale_terms_blocked.png") });
  });

  test("redirect return query does not settle CHECKOUT_PENDING", async ({ page }, testInfo) => {
    test.skip(testInfo.project.name === "mobile", "Desktop payment redirect suite");
    await page.goto("/login");
    await page
      .locator("div.rounded-xl")
      .filter({ hasText: "Minh Anh · Cá nhân (Tenant A)" })
      .getByRole("button", { name: "Vào Workspace" })
      .click();
    await page.waitForURL("**/");

    const orderResponse = await page.request.post("/api/v1/orders/drafts", {
      headers: { "X-Demo-Token": "demo-token-personal-a" },
      data: { quote_ref: "quote-kb-compact-03", sku: "KB-COMPACT-03", quantity: 1 },
    });
    expect(orderResponse.status()).toBe(201);
    const order = (await orderResponse.json()) as { order_id: string };
    const proposalResponse = await page.request.post("/api/v1/guardian/proposals", {
      headers: { "X-Demo-Token": "demo-token-personal-a" },
      data: { order_ref: order.order_id, quote_ref: "quote-kb-compact-03" },
    });
    expect(proposalResponse.status()).toBe(201);
    const proposal = (await proposalResponse.json()) as {
      proposal_id: string;
      version: number;
      canonical_terms_hash: string;
    };
    const approvalResponse = await page.request.post(
      `/api/v1/guardian/proposals/${encodeURIComponent(proposal.proposal_id)}/approve`,
      {
        headers: { "X-Demo-Token": "demo-token-personal-a" },
        data: {
          expected_version: proposal.version,
          canonical_terms_hash: proposal.canonical_terms_hash,
          nonce: randomUUID(),
        },
      },
    );
    expect(approvalResponse.status()).toBe(200);

    await page.goto(`/review/${encodeURIComponent(proposal.proposal_id)}`);
    await page.getByRole("button", { name: "Mở checkout (Mock)" }).click();
    await expect(page.getByText("CHECKOUT_PENDING", { exact: true })).toBeVisible();
    await page.goto(`/review/${encodeURIComponent(proposal.proposal_id)}?payment=success`);

    await expect(page.getByText("CHECKOUT_PENDING", { exact: true })).toBeVisible();
    await expect(page.getByText(/Redirect \/ ảnh chụp màn hình KHÔNG xác nhận thanh toán/i)).toBeVisible();
    await expect(page.getByText("1 lượt gọi", { exact: true }).first()).toBeVisible();
    await expect(page.getByText(/Biên lai đối soát:/i)).toHaveCount(0);
    await expect(page.getByText(/Đã đối soát · Thanh toán thành công/i)).toHaveCount(0);
    await page.screenshot({ path: testInfo.outputPath("redirect_still_pending.png") });
  });

  test("BFF rejects cross-origin session-cookie approval", async ({ request }) => {
    const orderResponse = await request.post("/api/v1/orders/drafts", {
      headers: { "X-Demo-Token": "demo-token-personal-a" },
      data: { quote_ref: "quote-kb-compact-03", sku: "KB-COMPACT-03", quantity: 1 },
    });
    expect(orderResponse.status()).toBe(201);
    const order = (await orderResponse.json()) as { order_id: string };
    const proposalResponse = await request.post("/api/v1/guardian/proposals", {
      headers: { "X-Demo-Token": "demo-token-personal-a" },
      data: { order_ref: order.order_id, quote_ref: "quote-kb-compact-03" },
    });
    expect(proposalResponse.status()).toBe(201);
    const proposal = (await proposalResponse.json()) as { proposal_id: string };

    const attackResponse = await request.post(
      `/api/v1/guardian/proposals/${encodeURIComponent(proposal.proposal_id)}/approve`,
      {
        headers: {
          Origin: "https://attacker.example",
          Cookie: "trustpay_session=synthetic.jwt.fixture; trustpay_csrf=csrf-e2e-fixture",
          "X-CSRF-Token": "csrf-e2e-fixture",
        },
        data: {
          expected_version: 1,
          canonical_terms_hash: "sha256:terms-fixture",
          nonce: randomUUID(),
        },
      },
    );
    expect(attackResponse.status()).toBe(403);

    const detailResponse = await request.get(
      `/api/v1/guardian/proposals/${encodeURIComponent(proposal.proposal_id)}`,
      { headers: { "X-Demo-Token": "demo-token-personal-a" } },
    );
    const detail = (await detailResponse.json()) as {
      payment_status?: { provider_calls_count?: number } | null;
      decision?: { provider_calls_made?: number };
    };
    expect(
      detail.payment_status?.provider_calls_count ?? detail.decision?.provider_calls_made ?? 0,
    ).toBe(0);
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
    await expect(
      page.getByRole("heading", { name: /Tiến trình .*\(SSE\).*Hoàn tất/i }),
    ).toBeVisible({ timeout: 25_000 });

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

    // Also create & approve a budget-safe MOUSE-01 proposal, then revoke it in /audit
    const ordRes = await page.request.post("/api/v1/orders/drafts", {
      headers: { "X-Demo-Token": "demo-token-personal-a" },
      data: { quote_ref: "quote-mouse-01", sku: "MOUSE-01", quantity: 1 },
    });
    const ord = (await ordRes.json()) as { order_id: string };
    const propRes = await page.request.post("/api/v1/guardian/proposals", {
      headers: { "X-Demo-Token": "demo-token-personal-a" },
      data: { order_ref: ord.order_id, quote_ref: "quote-mouse-01" },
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
          nonce: randomUUID(),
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
      path: testInfo.outputPath("guardian_audit_denied.png"),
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

    await page
      .getByRole("button", {
        name: /Dán chuỗi VietQR hoặc nhập thông tin đối chiếu/,
      })
      .click();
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
      page.getByRole("heading", { name: /HÓA ĐƠN THANH TOÁN VIETQR/ }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Xác nhận nội dung (1.230.000 ₫)" }),
    ).toBeVisible();
    await page.getByRole("button", { name: "Xác nhận nội dung (1.230.000 ₫)" }).click();
    await expect(page.getByText(/Chưa có lệnh chuyển tiền hoặc xác nhận thanh toán/i)).toBeVisible();
    await expect(page.getByText(/Thanh toán thành công/i)).toHaveCount(0);
  });

  test("unavailable OCR is not presented as analyzed or added to chat", async ({ page }, testInfo) => {
    test.skip(testInfo.project.name === "mobile", "Desktop OCR modal suite");
    await page.route("**/api/v1/media/image", (route) => route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        media_id: "synthetic-ocr-unavailable",
        media_type: "image",
        image_category: "general_image",
        ai_description: "synthetic description must not be shown",
        ai_assessment: "synthetic assessment must not be shown",
        trust_class: "UNTRUSTED_USER_MEDIA",
        engine_mode: "unavailable",
        extracted_fields: [],
        mismatch_flags: ["OCR_UNAVAILABLE"],
        ocr: { engine_mode: "unavailable", image_category: "general_image", ai_description: "synthetic description must not be shown", ai_assessment: "synthetic assessment must not be shown", mismatch_warnings: ["OCR_UNAVAILABLE"] },
        expires_at: new Date(Date.now() + 60_000).toISOString(),
        requires_user_review: true,
      }),
    }));

    await page.goto("/login");
    await page.locator("main button").first().click();
    await page.waitForURL("**/");
    await page.locator("form button").nth(1).click();
    await page.locator('input[type="file"]').setInputFiles({
      name: "synthetic.png",
      mimeType: "image/png",
      buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p2cAAAAASUVORK5CYII=", "base64"),
    });

    await expect(page.getByTestId("ocr-unavailable")).toBeVisible();
    await expect(page.getByText("synthetic description must not be shown")).toHaveCount(0);
    await expect(page.getByText("synthetic assessment must not be shown")).toHaveCount(0);
    await expect(page.getByTestId("ocr-use-extracted")).toHaveCount(0);
  });

  test("QR link is preview only", async ({ page }, testInfo) => {
    test.skip(testInfo.project.name === "mobile", "Desktop QR preview suite");
    const url = "https://untrusted.example/pay?amount=1230000";
    const externalRequests: string[] = [];
    let popupCount = 0;
    page.on("request", (request) => {
      if (request.url().startsWith("https://untrusted.example/")) {
        externalRequests.push(request.url());
      }
    });
    page.on("popup", () => popupCount++);
    await page.addInitScript((detectedUrl) => {
      Object.defineProperty(navigator, "mediaDevices", {
        configurable: true,
        value: { getUserMedia: async () => new MediaStream() },
      });
      Object.defineProperty(window, "BarcodeDetector", {
        configurable: true,
        value: class {
          async detect() {
            return [{ rawValue: detectedUrl }];
          }
        },
      });
      HTMLMediaElement.prototype.play = async function () {
        Object.defineProperty(this, "readyState", { configurable: true, value: 2 });
      };
    }, url);

    await page.goto("/login");
    await page
      .locator("div.rounded-xl")
      .filter({ hasText: "Minh Anh · Cá nhân (Tenant A)" })
      .getByRole("button", { name: "Vào Workspace" })
      .click();
    await page.waitForURL("**/");
    await page.getByRole("button", { name: "Tải ảnh hóa đơn hoặc mã VietQR" }).click();

    await expect(page.getByText(url)).toBeVisible({ timeout: 10_000 });
    await expect(page.getByRole("button", { name: /mở liên kết/i })).toHaveCount(0);
    await expect(page.locator(`a[href="${url}"]`)).toHaveCount(0);
    await page.getByRole("button", { name: "Dùng dữ liệu đã rà soát vào chat" }).click();
    await expect(page.getByText(url)).toBeVisible();
    await expect(page.locator(`a[href="${url}"]`)).toHaveCount(0);
    expect(popupCount).toBe(0);
    expect(externalRequests).toEqual([]);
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

  test("Scenario 6: Live Web / Google Shopping Links on Product Search", async ({
    page,
  }, testInfo) => {
    test.skip(testInfo.project.name === "mobile", "Desktop live Web/Google shopping suite");
    await page.setViewportSize({ width: 1280, height: 800 });

    await page.goto("/login");
    await page
      .locator("div.rounded-xl")
      .filter({ hasText: "Minh Anh · Cá nhân (Tenant A)" })
      .getByRole("button", { name: "Vào Workspace" })
      .click();
    await page.waitForURL("**/");

    await page.fill(
      'textarea[aria-label="Nhập tin nhắn tiếng Việt"]',
      "Tìm tai nghe Sony WH-1000XM5 kèm link mua trên web",
    );
    await page.getByRole("button", { name: "Gửi" }).click();

    await expect(
      page.getByText(/Sản phẩm tìm thấy trên Web \/ Google/i).first(),
    ).toBeVisible({ timeout: 25_000 });
    const gShopLink = page.getByRole("link", { name: /Tìm thêm trên Google Shopping/i }).first();
    await expect(gShopLink).toHaveAttribute("href", /google\.com\/search\?tbm=shop/);
  });
});
