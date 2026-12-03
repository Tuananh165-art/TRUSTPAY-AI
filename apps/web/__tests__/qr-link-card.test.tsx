import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { QrLinkCard } from "@/components/cards/QrLinkCard";
import { OcrQrUploadModal } from "@/components/media/OcrQrUploadModal";
import { uploadImage } from "@/lib/api-client";

vi.mock("@/lib/auth-context", () => ({ useAuth: () => ({ token: "demo-token-personal-a" }) }));
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  uploadImage: vi.fn(),
}));

const mockUploadImage = vi.mocked(uploadImage);

beforeEach(() => {
  mockUploadImage.mockReset();
  vi.stubGlobal("open", vi.fn());
});

describe("QrLinkCard", () => {
  it("shows an untrusted QR URL as text without navigation or copy actions", () => {
    const url = "https://untrusted.example/pay?amount=1230000";
    render(<QrLinkCard url={url} />);

    expect(screen.getByText(url)).toBeTruthy();
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.queryByRole("button", { name: /sao chép|mở liên kết/i })).toBeNull();
  });

  it("previews a detected QR URL without opening or looking it up", async () => {
    const url = "https://untrusted.example/pay?amount=1230000";
    mockUploadImage.mockResolvedValue({
      media_id: "synthetic-media-1",
      media_type: "image",
      trust_class: "UNTRUSTED_USER_MEDIA",
      raw_snippet: url,
      extracted_fields: [],
      expires_at: new Date(Date.now() + 60_000).toISOString(),
      requires_user_review: true,
    });
    render(<OcrQrUploadModal open onClose={vi.fn()} onUseExtracted={vi.fn()} />);

    fireEvent.change(screen.getByLabelText("Chọn ảnh hóa đơn hoặc mã VietQR"), {
      target: { files: [new File(["synthetic"], "qr.png", { type: "image/png" })] },
    });

    expect(await screen.findByText(url)).toBeTruthy();
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.queryByRole("button", { name: /mở liên kết/i })).toBeNull();
    expect(window.open).not.toHaveBeenCalled();
    await waitFor(() => expect(mockUploadImage).toHaveBeenCalledTimes(1));
  });
});
