import { NextRequest, NextResponse } from "next/server";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const UPSTREAM_BASE = (
  process.env.AI_SERVICE_URL || "http://127.0.0.1:8001"
).replace(/\/+$/, "");

const FORWARDED_REQUEST_HEADERS = [
  "authorization",
  "x-demo-token",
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

  const upstreamHeaders = new Headers();
  for (const headerName of FORWARDED_REQUEST_HEADERS) {
    const value = request.headers.get(headerName);
    if (value) {
      upstreamHeaders.set(headerName, value);
    }
  }
  upstreamHeaders.set("x-request-id", requestId);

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
