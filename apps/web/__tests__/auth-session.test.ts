import { afterEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";
import { DELETE, GET, POST } from "../src/app/api/auth/session/route";

const USER = {
  user_id: "user-fixture",
  tenant_id: "tenant-fixture",
  role: "personal",
  auth_source: "supabase_jwt",
};

describe("HttpOnly hosted session", () => {
  afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs(); });

  it("revokes the upstream session before clearing local cookies", async () => {
    vi.stubEnv("SUPABASE_URL", "https://auth.example");
    vi.stubEnv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_fixture");
    const upstream = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", upstream);
    const request = new NextRequest("https://trustpay.example/api/auth/session", {
      method: "DELETE",
      headers: { origin: "https://trustpay.example", cookie: "__Host-trustpay_session=synthetic.jwt" },
    });
    const response = await DELETE(request);
    expect(response.status).toBe(204);
    expect(upstream).toHaveBeenCalledTimes(1);
    expect(new Headers(upstream.mock.calls[0][1].headers).get("authorization")).toBe("Bearer synthetic.jwt");
    expect(response.cookies.get("__Host-trustpay_session")?.maxAge).toBe(0);
    expect(response.cookies.get("__Host-trustpay_refresh")?.maxAge).toBe(0);
  });

  it("accepts same-origin logout when the proxy host differs from Next's internal URL", async () => {
    const request = new NextRequest("http://trustpay-web:3000/api/auth/session", {
      method: "DELETE",
      headers: { origin: "http://localhost:3000", host: "localhost:3000" },
    });
    const response = await DELETE(request);
    expect(response.status).toBe(204);
    expect(response.cookies.get("trustpay_session")?.maxAge).toBe(0);
  });

  it("rejects logout from another origin even when it targets the same host", async () => {
    const request = new NextRequest("http://trustpay-web:3000/api/auth/session", {
      method: "DELETE",
      headers: { origin: "http://attacker.example", host: "localhost:3000" },
    });
    const response = await DELETE(request);
    expect(response.status).toBe(403);
    expect(await response.json()).toEqual({ code: "CSRF_REJECTED" });
  });

  it("signs in with email and password, verifies membership, and never returns tokens", async () => {
    vi.stubEnv("APP_ENV", "development");
    vi.stubEnv("SUPABASE_URL", "https://auth.example");
    vi.stubEnv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_fixture");
    const upstream = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ access_token: "synthetic.jwt.token", refresh_token: "synthetic.refresh.token" }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(USER), { status: 200 }));
    vi.stubGlobal("fetch", upstream);
    const request = new NextRequest("http://localhost/api/auth/session", {
      method: "POST", headers: { origin: "http://localhost", "content-type": "application/json" },
      body: JSON.stringify({ email: "user@example.test", password: "synthetic-password" }),
    });
    const response = await POST(request);
    const result = await response.json();
    expect(response.status).toBe(200);
    expect(result.user).toEqual(USER);
    expect(JSON.stringify(result)).not.toContain("synthetic.jwt.token");
    expect(response.cookies.get("trustpay_session")?.httpOnly).toBe(true);
    expect(response.cookies.get("trustpay_refresh")?.value).toBe("synthetic.refresh.token");
    expect(response.cookies.get("trustpay_refresh")?.httpOnly).toBe(true);
    expect(upstream).toHaveBeenCalledTimes(2);
  });

  it("rotates the refresh cookie server-side and returns only verified user data", async () => {
    vi.stubEnv("APP_ENV", "development");
    vi.stubEnv("SUPABASE_URL", "https://auth.example");
    vi.stubEnv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_fixture");
    const upstream = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ access_token: "rotated.jwt", refresh_token: "rotated.refresh" }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(USER), { status: 200 }));
    vi.stubGlobal("fetch", upstream);
    const request = new NextRequest("https://trustpay.example/api/auth/session", {
      method: "POST",
      headers: {
        origin: "https://trustpay.example",
        cookie: "__Host-trustpay_refresh=old.refresh",
        "content-type": "application/json",
      },
      body: JSON.stringify({ refresh_session: true }),
    });

    const response = await POST(request);
    const body = await response.json();
    expect(response.status).toBe(200);
    expect(body).toMatchObject({ user: USER });
    expect(JSON.stringify(body)).not.toContain("rotated");
    expect(response.cookies.get("__Host-trustpay_session")?.value).toBe("rotated.jwt");
    expect(response.cookies.get("__Host-trustpay_refresh")?.value).toBe("rotated.refresh");
    expect(response.cookies.get("__Host-trustpay_refresh")?.httpOnly).toBe(true);
    expect(JSON.parse(String(upstream.mock.calls[0][1].body))).toEqual({ refresh_token: "old.refresh" });
  });

  it("clears all session cookies when the provider rejects a revoked refresh token", async () => {
    vi.stubEnv("SUPABASE_URL", "https://auth.example");
    vi.stubEnv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_fixture");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 400 })));
    const request = new NextRequest("https://trustpay.example/api/auth/session", {
      method: "POST",
      headers: {
        origin: "https://trustpay.example",
        cookie: "__Host-trustpay_refresh=revoked.refresh",
        "content-type": "application/json",
      },
      body: JSON.stringify({ refresh_session: true }),
    });

    const response = await POST(request);
    expect(response.status).toBe(401);
    expect(response.cookies.get("__Host-trustpay_session")?.maxAge).toBe(0);
    expect(response.cookies.get("__Host-trustpay_refresh")?.maxAge).toBe(0);
    expect(response.cookies.get("__Host-trustpay_csrf")?.maxAge).toBe(0);
  });

  it("validates the token server-side and sets secure, same-site cookies without echoing it", async () => {
    vi.stubEnv("APP_ENV", "development");
    const upstream = vi.fn().mockImplementation(() =>
      Promise.resolve(new Response(JSON.stringify(USER), {
        status: 200,
        headers: { "content-type": "application/json" },
      })),
    );
    vi.stubGlobal("fetch", upstream);

    const request = new NextRequest("https://trustpay.example/api/auth/session", {
      method: "POST",
      headers: {
        origin: "https://trustpay.example",
        "content-type": "application/json",
      },
      body: JSON.stringify({ access_token: "synthetic.jwt.token" }),
    });
    const response = await POST(request);
    const body = await response.json();
    const sessionCookie = response.cookies.get("__Host-trustpay_session");
    const csrfCookie = response.cookies.get("__Host-trustpay_csrf");

    expect(response.status).toBe(200);
    expect(body.user).toEqual(USER);
    expect(body).not.toHaveProperty("access_token");
    expect(sessionCookie?.value).toBe("synthetic.jwt.token");
    expect(sessionCookie?.httpOnly).toBe(true);
    expect(sessionCookie?.secure).toBe(true);
    expect(sessionCookie?.sameSite).toBe("strict");
    expect(csrfCookie?.httpOnly).toBe(false);
    expect(csrfCookie?.secure).toBe(true);
    expect(body.csrf_token).toBe(csrfCookie?.value);
    expect(new Headers(upstream.mock.calls[0]?.[1]?.headers).get("authorization")).toBe(
      "Bearer synthetic.jwt.token",
    );

    const getRequest = new NextRequest("https://trustpay.example/api/auth/session", {
      headers: {
        cookie: `__Host-trustpay_session=${sessionCookie?.value}; __Host-trustpay_csrf=${csrfCookie?.value}`,
      },
    });
    expect(getRequest.cookies.get("__Host-trustpay_session")?.value).toBe(
      "synthetic.jwt.token",
    );
    const restored = await GET(getRequest);
    expect(restored.status).toBe(200);
    expect(await restored.json()).toMatchObject({ user: USER, csrf_token: csrfCookie?.value });

    const deleteRequest = new NextRequest("https://trustpay.example/api/auth/session", {
      method: "DELETE",
      headers: { origin: "https://trustpay.example" },
    });
    const cleared = await DELETE(deleteRequest);
    expect(cleared.status).toBe(204);
    expect(cleared.cookies.get("__Host-trustpay_session")?.maxAge).toBe(0);
    expect(cleared.cookies.get("__Host-trustpay_csrf")?.maxAge).toBe(0);
  });

  it("rejects cross-origin login before contacting the auth service", async () => {
    const upstream = vi.fn();
    vi.stubGlobal("fetch", upstream);
    const request = new NextRequest("https://trustpay.example/api/auth/session", {
      method: "POST",
      headers: {
        origin: "https://attacker.example",
        "content-type": "application/json",
      },
      body: JSON.stringify({ access_token: "synthetic.jwt.token" }),
    });

    const response = await POST(request);
    expect(response.status).toBe(403);
    expect(upstream).not.toHaveBeenCalled();
  });
});
