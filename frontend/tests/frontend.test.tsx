import { afterEach, describe, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import axe from "axe-core";
import Landing from "../src/pages/Landing";
import ReportForm from "../src/pages/ReportForm";
import { QrCode, encodeQrMatrix } from "../src/components/QrCode";
import { setAppLanguage, t } from "../src/i18n";
import { validateFile } from "../src/components/ui";
import { ApiError, authUrl, request, safeImage } from "../src/api/client";
import { mockRequest } from "../src/api/mock";
import type { OwnershipClaim, PublicReport, Page } from "../src/api/models";
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
describe("landing page", () => {
  it("switches between all three illustrative signals", () => {
    render(
      <MemoryRouter>
        <Landing />
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Location" }));
    expect(screen.getByRole("meter").getAttribute("aria-valuenow")).toBe("92");
    fireEvent.click(screen.getByRole("button", { name: "Timeline" }));
    expect(screen.getByText(/35 minutes/)).toBeTruthy();
  });
  it("passes axe WCAG A/AA structure checks", async () => {
    const { container } = render(
      <MemoryRouter>
        <Landing />
      </MemoryRouter>,
    );
    const result = await axe.run(container, {
      runOnly: {
        type: "tag",
        values: ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"],
      },
      rules: { "color-contrast": { enabled: false } },
    });
    expect(result.violations.map((v) => v.id)).toEqual([]);
  }, 15000);
});
describe("reports and privacy", () => {
  it("rejects unsupported formats, oversized and empty images", () => {
    expect(
      validateFile(new File(["x"], "a.svg", { type: "image/svg+xml" })),
    ).toContain("JPEG");
    expect(
      validateFile(
        new File([new Uint8Array(5 * 1024 * 1024 + 1)], "a.png", {
          type: "image/png",
        }),
      ),
    ).toContain("5 MB");
    expect(
      validateFile(new File([], "a.webp", { type: "image/webp" })),
    ).toContain("non-empty");
    expect(validateFile(new File(["x"], "a.jpg", { type: "image/jpeg" }))).toBe(
      "",
    );
  });
  it("shows a failed submission and allows retry with the same idempotency key", async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(
        Response.json({ error: { message: "Please retry" } }, { status: 503 }),
      )
      .mockResolvedValueOnce(
        Response.json({ id: "saved", name: "Test keys", status: "open" }),
      );
    vi.stubGlobal("fetch", fetcher);
    render(
      <MemoryRouter>
        <ReportForm kind="lost" />
      </MemoryRouter>,
    );
    const next = () =>
      fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    fireEvent.change(screen.getByLabelText("Item name *"), {
      target: { value: "Test keys" },
    });
    fireEvent.change(screen.getByLabelText("Category *"), {
      target: { value: "Keys" },
    });
    fireEvent.change(screen.getByLabelText("Description *"), {
      target: { value: "A brass key" },
    });
    next();
    fireEvent.change(screen.getByLabelText("Campus or venue *"), {
      target: { value: "Library" },
    });
    fireEvent.change(screen.getByLabelText(/Lost Date/), {
      target: { value: "2026-10-12" },
    });
    next();
    next();
    next();
    fireEvent.click(screen.getByRole("button", { name: "Submit report" }));
    await screen.findByRole("alert");
    expect(screen.queryByText("Report submitted")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Submit report" }));
    await screen.findByText("Report submitted");
    const keys = fetcher.mock.calls.map(([, opts]) =>
      (opts.headers as Headers).get("Idempotency-Key"),
    );
    expect(keys[0]).toBeTruthy();
    expect(keys[0]).toEqual(keys[1]);
  });
  it("keeps private evidence out of public records and deduplicates retries", async () => {
    const form = new FormData();
    form.set("name", "Blue satchel");
    form.set("features", "private-test-mark");
    const options = {
      method: "POST",
      body: form,
      headers: { "Idempotency-Key": "test-key" },
    };
    const r = await mockRequest<PublicReport>("/reports/lost", options);
    const retry = await mockRequest<PublicReport>("/reports/lost", options);
    expect(retry.id).toBe(r.id);
    const list = await mockRequest<Page<PublicReport>>(
      "/reports?q=satchel",
      {},
    );
    expect(list.total).toBe(1);
    expect(JSON.stringify(list)).not.toContain("private-test-mark");
  });
  it("leaves submitted claims awaiting a server decision", async () => {
    const c = await mockRequest<OwnershipClaim>("/claims", {
      method: "POST",
      body: JSON.stringify({ matchId: "demo-wallet-match" }),
    });
    const form = new FormData();
    for (const q of c.questions) {
      expect(Object.keys(q).sort()).toEqual(["id", "prompt"]);
      form.set("answer." + q.id, "private reply");
    }
    const result = await mockRequest<OwnershipClaim>(
      "/claims/" + c.id + "/submit",
      { method: "POST", body: form },
    );
    expect(result.status).toBe("submitted");
    expect(JSON.stringify(result)).not.toContain("private reply");
  });
});
describe("transport boundaries", () => {
  it("retains real API errors and never substitutes fixtures", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          Response.json(
            { error: { code: "denied", message: "Access denied" } },
            { status: 403 },
          ),
        ),
    );
    await expect(request("/reports")).rejects.toMatchObject({
      status: 403,
      code: "denied",
    });
    expect(fetch).toHaveBeenCalledTimes(1);
  });
  it("rejects HTML returned by an unconnected SPA proxy", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          new Response("<html/>", { headers: { "Content-Type": "text/html" } }),
        ),
    );
    await expect(request("/auth/me")).rejects.toBeInstanceOf(ApiError);
  });
  it("passes cancellation and cookie credentials to fetch", async () => {
    const spy = vi.fn().mockResolvedValue(Response.json([]));
    vi.stubGlobal("fetch", spy);
    const controller = new AbortController();
    await request("/reports", { signal: controller.signal });
    await waitFor(() =>
      expect(spy.mock.calls[0][1]).toMatchObject({
        signal: controller.signal,
        credentials: "include",
        cache: "no-store",
      }),
    );
  });
  it("rejects executable image URLs and external sign-in return targets", () => {
    expect(safeImage("javascript:alert(1)")).toBeUndefined();
    expect(authUrl("//elsewhere.example")).toContain("%2Fapp");
  });
});
describe("qr code and multilingual i18n", () => {
  it("encodes valid square QR matrices and renders accessible SVG", () => {
    const mat = encodeQrMatrix(
      "RECLAIM1.rec-1234.ABCD-EFGH-JKLM.0123456789abcdef",
    );
    expect(mat.length).toBeGreaterThanOrEqual(21);
    expect(mat.length).toBe(mat[0].length);
    const { getByRole } = render(
      <QrCode value="RECLAIM1.rec-1234.ABCD-EFGH-JKLM.0123456789abcdef" />,
    );
    expect(getByRole("img", { name: /QR code/i })).toBeTruthy();
  });
  it("switches localized UI strings and syncs document lang", () => {
    setAppLanguage("te");
    expect(document.documentElement.lang).toBe("te");
    expect(t("te", "recoveryTitle")).not.toBe(t("en", "recoveryTitle"));
    setAppLanguage("hi");
    expect(document.documentElement.lang).toBe("hi");
    expect(t("hi", "detectiveTitle")).not.toBe(t("en", "detectiveTitle"));
    setAppLanguage("en");
  });
});
