/**
 * Record continuous, human-paced HD screencast (1280x720, <= 180s) of the LIVE running TrustPay AI app
 * with smooth mouse glides, visible cursor & click ripples, natural Vietnamese typing, and wheel scrolling.
 */

import { createRequire } from "node:module";
import { mkdirSync, readdirSync, rmSync } from "node:fs";
import { resolve } from "node:path";

const require = createRequire(import.meta.url);
const { chromium } = require("../../apps/web/node_modules/@playwright/test");

const BASE_URL = process.env.DEMO_BASE_URL || "http://127.0.0.1:3000";
const TMP_VIDEO_DIR = resolve("dist/video_tmp");

const MISMATCH_VIETQR_PAYLOAD =
  "00020101021238540010A00000072701240006970436011010123456780208QRIBFTTA52045732530370454069990005802VN5911FAKE SHOP X6011HO CHI MINH62190815ORD-MISMATCH-996304B345";

const pause = (ms) => new Promise((r) => setTimeout(r, ms));

const CURSOR_OVERLAY_INIT = () => {
  const mount = () => {
    if (document.getElementById("__demo_cursor")) return;
    const style = document.createElement("style");
    style.textContent = `
      #__demo_cursor {
        position: fixed;
        top: 0; left: 0;
        width: 18px; height: 18px;
        border-radius: 9999px;
        border: 2.5px solid #0f766e;
        background: rgba(20, 184, 166, 0.28);
        box-shadow: 0 2px 8px rgba(15, 118, 110, 0.35);
        pointer-events: none;
        z-index: 2147483647;
        transform: translate(-50%, -50%);
        transition: transform 80ms ease-out, width 90ms ease, height 90ms ease;
      }
      #__demo_cursor.clicking {
        width: 26px; height: 26px;
        background: rgba(15, 118, 110, 0.45);
      }
    `;
    document.head.appendChild(style);
    const cursor = document.createElement("div");
    cursor.id = "__demo_cursor";
    cursor.style.left = "-40px";
    cursor.style.top = "-40px";
    document.body.appendChild(cursor);
    window.addEventListener("mousemove", (e) => {
      cursor.style.left = `${e.clientX}px`;
      cursor.style.top = `${e.clientY}px`;
    }, { passive: true });
    window.addEventListener("mousedown", () => {
      cursor.classList.add("clicking");
      setTimeout(() => cursor.classList.remove("clicking"), 170);
    }, { passive: true });
  };
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mount);
  } else {
    mount();
  }
  const obs = new MutationObserver(() => mount());
  if (document.documentElement) {
    obs.observe(document.documentElement, { childList: true, subtree: true });
  }
};

async function humanMove(page, locator) {
  await locator.scrollIntoViewIfNeeded();
  await pause(120);
  const box = await locator.boundingBox();
  if (box) {
    const tx = box.x + box.width * 0.5;
    const ty = box.y + box.height * 0.5;
    await page.mouse.move(tx, ty, { steps: 18 });
    await pause(180);
  }
}

async function humanClick(page, locator) {
  await humanMove(page, locator);
  await locator.click();
  await pause(220);
}

async function humanType(page, locator, text, delayMs = 22) {
  await humanClick(page, locator);
  await locator.fill("");
  await locator.pressSequentially(text, { delay: delayMs });
  await pause(350);
}

async function humanScroll(page, totalDeltaY, steps = 12, intervalMs = 55) {
  const stepY = totalDeltaY / steps;
  for (let i = 0; i < steps; i++) {
    await page.mouse.wheel(0, stepY);
    await pause(intervalMs);
  }
  await pause(450);
}

async function main() {
  rmSync(TMP_VIDEO_DIR, { recursive: true, force: true });
  mkdirSync(TMP_VIDEO_DIR, { recursive: true });

  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({
    viewport: { width: 1280, height: 720 },
    recordVideo: {
      dir: TMP_VIDEO_DIR,
      size: { width: 1280, height: 720 },
    },
  });
  await context.addInitScript(CURSOR_OVERLAY_INIT);

  const page = await context.newPage();
  const startedAt = Date.now();

  try {
    // --- Scene 1: Login Screen with 3-male Team Logo & 1-click Login (~10s) ---
    await page.goto(`${BASE_URL}/login`, { waitUntil: "load" });
    await page.getByText("Đăng nhập TRUSTPAY AI").waitFor({ state: "visible" });
    await page.mouse.move(640, 140, { steps: 12 });
    await pause(2200);
    await humanScroll(page, 180, 6, 60);
    const minhAnhBtn = page
      .locator("div.rounded-xl, .rounded-xl")
      .filter({ hasText: "Minh Anh · Cá nhân (Tenant A)" })
      .getByRole("button", { name: "Vào Workspace" })
      .first();
    await humanClick(page, minhAnhBtn);
    await page.waitForURL("**/");
    const chatBox = page.locator('textarea[aria-label="Nhập tin nhắn tiếng Việt"]');
    await chatBox.waitFor({ state: "visible" });
    await pause(1800);

    // --- Scene 2: North-Star Multi-Agent + Clean Cards + Web/Google Links (~28s) ---
    const northStarPrompt =
      "Tìm bàn phím cơ dưới 1,5 triệu, xem ngân sách tháng này, mua giúp tôi nếu phù hợp và nhắc lịch ngày mai 09:00";
    await humanType(page, chatBox, northStarPrompt, 20);
    await humanClick(page, page.getByRole("button", { name: "Gửi" }));

    const expandTimelineBtn = page.getByRole("button", { name: "Mở rộng tiến trình" });
    if (await expandTimelineBtn.isVisible().catch(() => false)) {
      await humanClick(page, expandTimelineBtn);
    }
    await page.getByText(/Đề xuất thanh toán/i).first().waitFor({ timeout: 25000 });
    await pause(1600);

    await humanScroll(page, 420, 12, 60);
    await pause(2000);
    await humanScroll(page, 520, 14, 60);
    await pause(2400);

    // --- Scene 3: Trusted 2-Step Payment Review -> Reconciled PAID Receipt (~28s) ---
    await page.evaluate(() => window.scrollTo({ top: 0, behavior: "smooth" }));
    await pause(700);
    const reviewLink = page.getByRole("link", { name: /Mở Payment Review/i }).first();
    await humanClick(page, reviewLink);
    await page.waitForURL("**/review/**");
    await page.getByRole("button", { name: "Xác nhận điều khoản" }).waitFor({ timeout: 10000 });
    await pause(2000);

    const auditSummary = page.locator("summary", { hasText: "Chi tiết xác thực & kiểm toán" }).first();
    await humanClick(page, auditSummary);
    await pause(2000);
    await humanClick(page, auditSummary);

    const approveBtn = page.getByRole("button", { name: "Xác nhận điều khoản" });
    await humanClick(page, approveBtn);
    const checkoutBtn = page.getByRole("button", { name: /Mở checkout|Yêu cầu checkout/i }).first();
    await checkoutBtn.waitFor({ state: "visible" });
    await pause(1400);

    await humanClick(page, checkoutBtn);
    await page.getByText("CHECKOUT_PENDING", { exact: true }).first().waitFor({ timeout: 10000 });
    await pause(1500);
    await humanClick(page, page.getByRole("button", { name: "Sự kiện PAID" }));
    await page.getByText(/Đã đối soát · Thanh toán thành công/i).first().waitFor({ timeout: 10000 });
    await humanScroll(page, 220, 8, 55);
    await pause(2200);

    // --- Scene 4: Live Web / Google External Product Links (~22s) ---
    await humanClick(page, page.getByRole("link", { name: /^Workspace$/i }).first());
    await page.waitForURL("**/");
    await chatBox.waitFor({ state: "visible" });
    await pause(900);

    await humanType(
      page,
      chatBox,
      "Tìm tai nghe Sony WH-1000XM5 kèm link mua trên web",
      22,
    );
    await humanClick(page, page.getByRole("button", { name: "Gửi" }));
    await page.getByText(/Sản phẩm tìm thấy trên Web \/ Google/i).first().waitFor({ timeout: 25000 });
    await pause(1500);
    await humanScroll(page, 480, 12, 60);
    const firstWebCard = page.locator("a", { hasText: "Mở trang sản phẩm" }).first();
    if (await firstWebCard.isVisible().catch(() => false)) {
      await humanMove(page, firstWebCard);
    }
    await pause(2400);

    // --- Scene 5: Over-Cap Guardian DENY Protection (~18s) ---
    await page.evaluate(() => window.scrollTo({ top: 0, behavior: "smooth" }));
    await pause(600);
    await humanType(page, chatBox, "Tìm bàn phím cơ để so sánh", 22);
    await humanClick(page, page.getByRole("button", { name: "Gửi" }));
    const kbProCard = page
      .locator("div.rounded-xl")
      .filter({ hasText: "KB-PRO-02" })
      .filter({ hasNotText: "KB-COMPACT-03" })
      .first();
    await kbProCard.waitFor({ state: "visible", timeout: 25000 });
    await humanClick(
      page,
      kbProCard.getByRole("button", { name: "Lập đơn & Đề xuất thanh toán" }),
    );
    const denyReview = kbProCard.getByRole("link", { name: /Mở Payment Review/i });
    await denyReview.waitFor({ state: "visible", timeout: 15000 });
    await humanClick(page, denyReview);
    await page.waitForURL("**/review/**");
    await page.getByText("PER_TX_CAP_EXCEEDED", { exact: true }).first().waitFor({ timeout: 10000 });
    await pause(2400);

    // --- Scene 6: Fintech Transfer Bill + VietQR Mismatch Check (~24s) ---
    await humanClick(page, page.getByRole("link", { name: /^Workspace$/i }).first());
    await page.waitForURL("**/");
    await chatBox.waitFor({ state: "visible" });
    await pause(800);

    await humanType(page, chatBox, "Chuyển tiền cho An 200k và Bình 350k", 22);
    await humanClick(page, page.getByRole("button", { name: "Gửi" }));
    await page.getByText(/HÓA ĐƠN CHUYỂN TIỀN/i).first().waitFor({ timeout: 15000 });
    await humanScroll(page, 340, 10, 55);
    await pause(2000);

    await page.evaluate(() => window.scrollTo({ top: 0, behavior: "smooth" }));
    await pause(500);
    await humanClick(page, page.getByRole("button", { name: "Tải ảnh hóa đơn hoặc mã VietQR" }));
    await humanClick(
      page,
      page.getByRole("button", { name: /Dán chuỗi VietQR hoặc nhập thông tin đối chiếu/ }),
    );
    await page.fill("#ocr-expected-amount", "1230000");
    await page.fill("#ocr-expected-merchant", "TechVN Gear Shop");
    await page.fill("#qr-payload-test-input", MISMATCH_VIETQR_PAYLOAD);
    await humanClick(page, page.getByRole("button", { name: /Phân tích OCR & VietQR/i }));
    await page.getByText(/Cảnh báo lệch số tiền/i).first().waitFor({ timeout: 10000 });
    await pause(2000);
    await humanClick(page, page.getByRole("button", { name: "Đóng", exact: true }).last());

    // --- Scene 7: Guardian Audit & Privacy Settings (~12s) ---
    await humanClick(page, page.getByRole("link", { name: /Guardian Audit/i }).first());
    await page.waitForURL("**/audit");
    await page.getByText(/Nhật ký kiểm toán/i).first().waitFor({ state: "visible" });
    await pause(2200);
    await humanClick(page, page.getByRole("link", { name: /Cài đặt & Quyền riêng tư/i }).first());
    await page.waitForURL("**/settings");
    await page.getByText(/Bộ nhớ sở thích/i).first().waitFor({ state: "visible" });
    await humanScroll(page, 280, 8, 55);
    await pause(2000);
  } finally {
    const elapsedSec = ((Date.now() - startedAt) / 1000).toFixed(1);
    console.log(`DEMO_RECORDING_ELAPSED_SEC=${elapsedSec}`);
    await context.close();
    await browser.close();
  }

  const videos = readdirSync(TMP_VIDEO_DIR).filter((f) => f.endsWith(".webm"));
  console.log("RAW_WEBM_FILES=", videos);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
