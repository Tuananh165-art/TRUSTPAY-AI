import { randomBytes } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const UPSTREAM_BASE = (
  process.env.AI_SERVICE_URL || "http://127.0.0.1:8001"
).replace(/\/+$/, "");

type SessionUser = {
  user_id: string;
  tenant_id: string;
  role: "personal" | "merchant" | "reviewer";
  auth_source: "supabase_jwt";
};

function cookieNames(secure: boolean) {
  return secure
    ? { session: "__Host-trustpay_session", refresh: "__Host-trustpay_refresh", csrf: "__Host-trustpay_csrf" }
    : { session: "trustpay_session", refresh: "trustpay_refresh", csrf: "trustpay_csrf" };
}

function sameOrigin(request: NextRequest): boolean {
  const origin = request.headers.get("origin");
  const host = request.headers.get("x-forwarded-host")?.split(",", 1)[0].trim()
    || request.headers.get("host") || request.nextUrl.host;
  const protocol = request.headers.get("x-forwarded-proto")?.split(",", 1)[0].trim()
    || request.nextUrl.protocol.slice(0, -1);
  if (!origin) return false;
  try {
    const parsed = new URL(origin);
    return parsed.origin === origin && parsed.host.toLowerCase() === host.toLowerCase()
      && parsed.protocol === `${protocol}:`;
  } catch {
    return false;
  }
}

function supabaseConfig(): { base: string; key: string } | null {
  const base = process.env.SUPABASE_URL?.replace(/\/+$/, "") || "";
  const key = process.env.SUPABASE_PUBLISHABLE_KEY || process.env.SUPABASE_ANON_KEY || "";
  try {
    const url = new URL(base);
    const local = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
    if (key && (url.protocol === "https:" || (local && url.protocol === "http:")) &&
        !url.username && !url.password && !url.search && !url.hash && url.pathname === "/") {
      return { base, key };
    }
  } catch { /* invalid provider URL */ }
  return null;
}

function maxAgeFor(token: string): number {
  try {
    const claims = JSON.parse(Buffer.from(token.split(".")[1], "base64url").toString("utf8")) as {
      exp?: unknown;
    };
    if (typeof claims.exp === "number" && Number.isFinite(claims.exp)) {
      return Math.max(1, Math.min(3600, Math.floor(claims.exp - Date.now() / 1000)));
    }
  } catch {
    // The backend has already verified the token; use a short cookie lifetime if it cannot be decoded here.
  }
  return 300;
}

async function verifySessionToken(token: string): Promise<SessionUser | null> {
  let upstream: URL;
  try {
    upstream = new URL(`${UPSTREAM_BASE}/api/v1/auth/session`);
  } catch {
    return null;
  }
  if (
    !["development", "test"].includes(process.env.APP_ENV || "") &&
    upstream.protocol !== "https:"
  ) return null;
  try {
    const response = await fetch(upstream, {
      headers: { Accept: "application/json", Authorization: `Bearer ${token}` },
      cache: "no-store",
      redirect: "manual",
    });
    if (!response.ok || response.status >= 300) return null;
    const value = (await response.json()) as Partial<SessionUser>;
    if (
      value.auth_source !== "supabase_jwt" ||
      typeof value.user_id !== "string" ||
      typeof value.tenant_id !== "string" ||
      !["personal", "merchant", "reviewer"].includes(value.role || "")
    ) {
      return null;
    }
    return value as SessionUser;
  } catch {
    return null;
  }
}

function setCookies(
  response: NextResponse,
  request: NextRequest,
  token: string,
  csrfToken: string,
  refreshToken?: string | null,
) {
  const secure = request.nextUrl.protocol === "https:";
  const names = cookieNames(secure);
  const shared = {
    path: "/",
    secure,
    sameSite: "strict" as const,
    maxAge: maxAgeFor(token),
  };
  response.cookies.set(names.session, token, { ...shared, httpOnly: true });
  response.cookies.set(names.csrf, csrfToken, { ...shared, httpOnly: false });
  if (refreshToken !== undefined) {
    response.cookies.set(names.refresh, refreshToken || "", {
      path: "/",
      secure,
      sameSite: "strict",
      httpOnly: true,
      maxAge: refreshToken ? 60 * 60 * 24 * 30 : 0,
    });
  }
}

function noStore(response: NextResponse): NextResponse {
  response.headers.set("Cache-Control", "no-store, private");
  return response;
}

export async function POST(request: NextRequest): Promise<NextResponse> {
  if (!sameOrigin(request)) {
    return noStore(NextResponse.json({ code: "CSRF_REJECTED" }, { status: 403 }));
  }
  const contentLength = Number(request.headers.get("content-length") || 0);
  if (contentLength > 12_000) {
    return noStore(NextResponse.json({ code: "INVALID_SESSION" }, { status: 413 }));
  }
  let token = "";
  let refreshToken: string | null = null;
  try {
    const bodyText = await request.text();
    if (bodyText.length > 12_000) throw new Error("oversized body");
    const body = JSON.parse(bodyText) as { refresh_session?: unknown; access_token?: unknown; email?: unknown; password?: unknown };
    if (body.refresh_session === true) {
      const secure = request.nextUrl.protocol === "https:";
      const currentRefreshToken = request.cookies.get(cookieNames(secure).refresh)?.value;
      const config = supabaseConfig();
      if (!currentRefreshToken || !config) {
        return noStore(NextResponse.json({ code: "UNAUTHORIZED" }, { status: 401 }));
      }
      const refreshed = await fetch(`${config.base}/auth/v1/token?grant_type=refresh_token`, {
        method: "POST", headers: { apikey: config.key, "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: currentRefreshToken }), cache: "no-store", redirect: "error",
        signal: AbortSignal.timeout(10000),
      }).catch(() => null);
      if (!refreshed) return noStore(NextResponse.json({ code: "AUTH_UNAVAILABLE" }, { status: 503 }));
      if (refreshed.status === 400 || refreshed.status === 401) {
        const response = noStore(NextResponse.json({ code: "UNAUTHORIZED" }, { status: 401 }));
        for (const name of Object.values(cookieNames(secure))) {
          response.cookies.set(name, "", { path: "/", secure, sameSite: "strict", httpOnly: name !== cookieNames(secure).csrf, maxAge: 0 });
        }
        return response;
      }
      if (!refreshed.ok) return noStore(NextResponse.json({ code: "AUTH_UNAVAILABLE" }, { status: 503 }));
      const result = await refreshed.json() as { access_token?: unknown; refresh_token?: unknown };
      if (typeof result.access_token !== "string" || typeof result.refresh_token !== "string") {
        return noStore(NextResponse.json({ code: "AUTH_UNAVAILABLE" }, { status: 503 }));
      }
      token = result.access_token;
      refreshToken = result.refresh_token;
    } else if (typeof body.access_token === "string") {
      token = body.access_token.trim();
    } else if (typeof body.email === "string" && typeof body.password === "string") {
      const email = body.email.trim();
      const password = body.password;
      const config = supabaseConfig();
      if (!email || email.length > 320 || !password || password.length > 1024) {
        return noStore(NextResponse.json({ code: "INVALID_SESSION" }, { status: 400 }));
      }
      if (!config) {
        return noStore(NextResponse.json({ code: "AUTH_NOT_CONFIGURED" }, { status: 503 }));
      }
      try {
        const auth = await fetch(`${config.base}/auth/v1/token?grant_type=password`, {
          method: "POST", headers: { apikey: config.key, "Content-Type": "application/json" },
          body: JSON.stringify({ email, password }), cache: "no-store", redirect: "error",
          signal: AbortSignal.timeout(10000),
        });
        if (!auth.ok) return noStore(NextResponse.json({ code: "UNAUTHORIZED" }, { status: 401 }));
        const result = await auth.json() as { access_token?: unknown; refresh_token?: unknown };
        if (typeof result.access_token !== "string" || typeof result.refresh_token !== "string") {
          return noStore(NextResponse.json({ code: "AUTH_UNAVAILABLE" }, { status: 503 }));
        }
        token = result.access_token;
        refreshToken = result.refresh_token;
      } catch {
        return noStore(NextResponse.json({ code: "AUTH_UNAVAILABLE" }, { status: 503 }));
      }
    }
  } catch {
    return noStore(NextResponse.json({ code: "INVALID_SESSION" }, { status: 400 }));
  }
  if (!token || token.length > 8192) {
    return noStore(NextResponse.json({ code: "INVALID_SESSION" }, { status: 400 }));
  }
  const user = await verifySessionToken(token);
  if (!user) return noStore(NextResponse.json({ code: "UNAUTHORIZED" }, { status: 401 }));

  const csrfToken = randomBytes(32).toString("base64url");
  const response = NextResponse.json({ user, csrf_token: csrfToken });
  setCookies(response, request, token, csrfToken, refreshToken);
  return noStore(response);
}

export async function GET(request: NextRequest): Promise<NextResponse> {
  const secure = request.nextUrl.protocol === "https:";
  const names = cookieNames(secure);
  const token = request.cookies.get(names.session)?.value;
  if (!token) return noStore(NextResponse.json({ code: "UNAUTHORIZED" }, { status: 401 }));
  const user = await verifySessionToken(token);
  if (!user) return noStore(NextResponse.json({ code: "UNAUTHORIZED" }, { status: 401 }));

  const csrfToken = request.cookies.get(names.csrf)?.value || randomBytes(32).toString("base64url");
  const response = NextResponse.json({ user, csrf_token: csrfToken });
  if (!request.cookies.get(names.csrf)?.value) setCookies(response, request, token, csrfToken);
  return noStore(response);
}

export async function DELETE(request: NextRequest): Promise<NextResponse> {
  if (!sameOrigin(request)) {
    return noStore(NextResponse.json({ code: "CSRF_REJECTED" }, { status: 403 }));
  }
  const secure = request.nextUrl.protocol === "https:";
  const names = cookieNames(secure);
  const token = request.cookies.get(names.session)?.value;
  let revokeFailed = false;
  if (token) {
    const config = supabaseConfig();
    if (!config) revokeFailed = true;
    else {
      try {
        const result = await fetch(`${config.base}/auth/v1/logout?scope=local`, {
          method: "POST", headers: { apikey: config.key, authorization: `Bearer ${token}` },
          cache: "no-store", redirect: "error", signal: AbortSignal.timeout(10000),
        });
        revokeFailed = !result.ok && result.status !== 401 && result.status !== 403;
      } catch { revokeFailed = true; }
    }
  }
  const response = revokeFailed
    ? NextResponse.json({ code: "REVOCATION_UNAVAILABLE" }, { status: 503 })
    : new NextResponse(null, { status: 204 });
  for (const name of [names.session, names.refresh, names.csrf]) {
    response.cookies.set(name, "", {
      path: "/",
      secure,
      sameSite: "strict",
      httpOnly: name === names.session,
      maxAge: 0,
    });
  }
  return noStore(response);
}
