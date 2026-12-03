import { NextRequest, NextResponse } from "next/server";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const UPSTREAM_BASE = (
  process.env.AI_SERVICE_URL || "http://127.0.0.1:8001"
).replace(/\/+$/, "");

const FORWARDED_REQUEST_HEADERS = [
  "idempotency-key",
  "last-event-id",
  "content-type",
  "accept",
  "accept-language",
  "x-request-id",
  "x-thread-id",
] as const;

const FORWARDED_RESPONSE_HEADERS = [
  "content-type",
  "cache-control",
  "x-request-id",
  "etag",
  "retry-after",
] as const;

async function proxyRequest(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
): Promise<NextResponse | Response> {
  const { path } = await context.params;

  if (
    !path ||
    path.length === 0 ||
    path.some((seg) => seg === "." || seg === ".." || seg.includes("\\"))
  ) {
    return NextResponse.json(
      {
        code: "INVALID_PATH",
        message: "Đường dẫn API không hợp lệ.",
        request_id: request.headers.get("x-request-id") || crypto.randomUUID(),
      },
      { status: 400 },
    );
  }

  const requestId =
    request.headers.get("x-request-id") || `bff-${crypto.randomUUID().slice(0, 12)}`;
  const targetUrl = `${UPSTREAM_BASE}/api/v1/${path.join("/")}${request.nextUrl.search}`;
  const secure = request.nextUrl.protocol === "https:";
  const sessionToken = request.cookies.get(
    secure ? "__Host-trustpay_session" : "trustpay_session",
  )?.value;
  const demoToken = request.headers.get("x-demo-token");
  const authorization = request.headers.get("authorization");
  const mutating = !["GET", "HEAD", "OPTIONS"].includes(request.method.toUpperCase());
  const localDemo = ["development", "test"].includes(process.env.APP_ENV || "");
  const useCookieSession = Boolean(sessionToken && !demoToken);

  if (authorization || (sessionToken && demoToken && !localDemo)) {
    return NextResponse.json({ code: "UNAUTHORIZED", message: "Authentication must use a session cookie." }, { status: 401 });
  }
  if (demoToken && !localDemo) {
    return NextResponse.json({ code: "UNAUTHORIZED", message: "Demo sessions are disabled." }, { status: 401 });
  }
  if (useCookieSession && mutating) {
    const csrfCookie = request.cookies.get(
      secure ? "__Host-trustpay_csrf" : "trustpay_csrf",
    )?.value;
    if (
      request.headers.get("origin") !== request.nextUrl.origin ||
      !csrfCookie ||
      request.headers.get("x-csrf-token") !== csrfCookie
    ) {
      return NextResponse.json({ code: "CSRF_REJECTED", message: "Cross-origin request rejected." }, { status: 403 });
    }
  }

  let upstreamUrl: URL;
  try {
    upstreamUrl = new URL(targetUrl);
  } catch {
    return NextResponse.json({ code: "UPSTREAM_UNAVAILABLE", message: "AI service URL is invalid." }, { status: 503 });
  }
  if (
    !["development", "test"].includes(process.env.APP_ENV || "") &&
    upstreamUrl.protocol !== "https:"
  ) {
    return NextResponse.json({ code: "UPSTREAM_UNAVAILABLE", message: "Hosted AI service must use HTTPS." }, { status: 503 });
  }

  const upstreamHeaders = new Headers();
  for (const headerName of FORWARDED_REQUEST_HEADERS) {
    const value = request.headers.get(headerName);
    if (value) {
      upstreamHeaders.set(headerName, value);
    }
  }
  upstreamHeaders.set("x-request-id", requestId);
  if (useCookieSession) upstreamHeaders.set("authorization", `Bearer ${sessionToken}`);
  if (demoToken) upstreamHeaders.set("x-demo-token", demoToken);

  const method = request.method.toUpperCase();
  let body: ArrayBuffer | undefined;
  if (method !== "GET" && method !== "HEAD") {
    const buffer = await request.arrayBuffer();
    if (buffer.byteLength > 0) {
      body = buffer;
    }
  }

  let upstreamResponse: Response;
  try {
    upstreamResponse = await fetch(targetUrl, {
      method,
      headers: upstreamHeaders,
      body,
      cache: "no-store",
      signal: request.signal,
      redirect: "manual",
    });
  } catch {
    return NextResponse.json(
      {
        code: "UPSTREAM_UNAVAILABLE",
        message:
          "Không thể kết nối tới dịch vụ AI backend. Vui lòng kiểm tra tiến trình services/ai.",
        request_id: requestId,
      },
      { status: 503 },
    );
  }

  if (upstreamResponse.status >= 300 && upstreamResponse.status < 400) {
    return NextResponse.json(
      { code: "UPSTREAM_REDIRECT_REJECTED", message: "AI service redirect rejected." },
      { status: 502 },
    );
  }

  const responseHeaders = new Headers();
  for (const headerName of FORWARDED_RESPONSE_HEADERS) {
    const value = upstreamResponse.headers.get(headerName);
    if (value) {
      responseHeaders.set(headerName, value);
    }
  }
  if (!responseHeaders.has("x-request-id")) {
    responseHeaders.set("x-request-id", requestId);
  }

  const contentType = upstreamResponse.headers.get("content-type") || "";
  if (contentType.includes("text/event-stream")) {
    responseHeaders.set("Cache-Control", "no-cache, no-transform");
    responseHeaders.set("Connection", "keep-alive");
    responseHeaders.set("X-Accel-Buffering", "no");

    return new Response(upstreamResponse.body, {
      status: upstreamResponse.status,
      headers: responseHeaders,
    });
  }

  return new Response(upstreamResponse.body, {
    status: upstreamResponse.status,
    headers: responseHeaders,
  });
}

export async function GET(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
) {
  return proxyRequest(request, context);
}

export async function POST(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
) {
  return proxyRequest(request, context);
}

export async function PUT(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
) {
  return proxyRequest(request, context);
}

export async function DELETE(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
) {
  return proxyRequest(request, context);
}

export async function PATCH(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
) {
  return proxyRequest(request, context);
}
