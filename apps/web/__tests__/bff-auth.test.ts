import { afterEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";
import { POST } from "../src/app/api/v1/[...path]/route";

describe("BFF cookie session boundary", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("rejects a cross-origin mutation before forwarding a cookie session", async () => {
    const upstream = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", upstream);
    vi.stubEnv("APP_ENV", "production");

    const request = new NextRequest(
      "https://trustpay.example/api/v1/guardian/proposals/prop-1/approve",
      {
        method: "POST",
        headers: {
          origin: "https://attacker.example",
          cookie: "__Host-trustpay_session=synthetic.jwt; __Host-trustpay_csrf=csrf-fixture",
          "x-csrf-token": "csrf-fixture",
          "content-type": "application/json",
        },
        body: "{}",
      },
    );
    const response = await POST(request, {
      params: Promise.resolve({ path: ["guardian", "proposals", "prop-1", "approve"] }),
    });

    expect(response.status).toBe(403);
    expect(upstream).not.toHaveBeenCalled();
  });

  it("forwards a same-origin cookie session only after CSRF validation", async () => {
    const upstream = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", upstream);
    vi.stubEnv("APP_ENV", "development");

    const request = new NextRequest(
      "https://trustpay.example/api/v1/guardian/proposals/prop-1/approve",
      {
        method: "POST",
        headers: {
          origin: "https://trustpay.example",
          cookie: "__Host-trustpay_session=synthetic.jwt; __Host-trustpay_csrf=csrf-fixture",
          "x-csrf-token": "csrf-fixture",
          "content-type": "application/json",
        },
        body: "{}",
      },
    );
    const response = await POST(request, {
      params: Promise.resolve({ path: ["guardian", "proposals", "prop-1", "approve"] }),
    });

    expect(response.status).toBe(200);
    const headers = new Headers(upstream.mock.calls[0]?.[1]?.headers);
    expect(headers.get("authorization")).toBe("Bearer synthetic.jwt");
    expect(headers.has("x-csrf-token")).toBe(false);
  });
});
