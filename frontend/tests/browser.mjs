import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { createRequire } from "node:module";
import { chromium } from "playwright-core";
import { preview } from "vite";
const require = createRequire(import.meta.url);
const executablePath = [
  process.env.BROWSER_PATH,
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "/usr/bin/chromium",
  "/usr/bin/google-chrome",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
].find((p) => p && existsSync(p));
if (!executablePath)
  throw Error(
    "Set BROWSER_PATH to an installed Chrome, Edge or Chromium executable.",
  );
const base = process.env.TEST_BASE_URL || "http://127.0.0.1:5173";
const browser = await chromium.launch({ executablePath, headless: true });
const page = await browser.newPage({
  viewport: { width: 1440, height: 1000 },
  reducedMotion: "reduce",
});
const failures = [],
  errors = [];
let productionServer;
page.on("pageerror", (e) => errors.push(e.message));
let audits = 0;
async function audit(label) {
  await page.addScriptTag({ path: require.resolve("axe-core/axe.min.js") });
  const result = await page.evaluate(async () =>
    window.axe.run(document, {
      runOnly: {
        type: "tag",
        values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"],
      },
    }),
  );
  audits++;
  for (const v of result.violations)
    failures.push({
      label,
      rule: v.id,
      nodes: v.nodes.map((n) => ({
        element: n.target,
        issue: n.failureSummary,
      })),
    });
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
    label + " overflows viewport",
  );
}
async function contrast(theme) {
  const measured = await page.evaluate(() => {
    const css = getComputedStyle(document.documentElement);
    const luminance = (hex) => {
      const fullHex =
        hex.length === 4
          ? hex
              .slice(1)
              .split("")
              .map((c) => c + c)
              .join("")
          : hex;
      const channels = fullHex
        .match(/[0-9a-f]{2}/gi)
        .map((v) => parseInt(v, 16) / 255)
        .map((n) => (n <= 0.04045 ? n / 12.92 : ((n + 0.055) / 1.055) ** 2.4));
      return channels[0] * 0.2126 + channels[1] * 0.7152 + channels[2] * 0.0722;
    };
    const ratio = (fg, bg) => {
      const a = luminance(fg),
        b = luminance(bg);
      return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    };
    const token = (k) => css.getPropertyValue(k).trim();
    return {
      body: ratio(token("--text"), token("--bg")),
      secondary: ratio(token("--muted"), token("--card")),
      accent: ratio(token("--accent"), token("--raised")),
      primaryButton: ratio("#ffffff", "#6555de"),
    };
  });
  for (const ratio of Object.values(measured))
    assert.ok(ratio >= 4.5, theme + " text contrast");
  console.log(
    theme +
      " contrast " +
      Object.entries(measured)
        .map(([k, n]) => k + " " + n.toFixed(2) + ":1")
        .join(", "),
  );
}
async function go(path, heading) {
  await page.goto(base + path);
  await page
    .getByRole("heading", { name: heading, exact: true })
    .first()
    .waitFor();
}
try {
  await page.goto(base);
  await page.getByRole("heading", { level: 1 }).waitFor();
  await audit("Landing dark");
  await contrast("Dark");
  await page.screenshot({ path: join(tmpdir(), "reclaim-desktop.png") });
  await page.getByRole("button", { name: "Location", exact: true }).click();
  assert.equal(
    await page.getByRole("meter").getAttribute("aria-valuenow"),
    "92",
  );
  await page.getByRole("button", { name: "Switch to light theme" }).click();
  await audit("Landing light");
  await contrast("Light");
  await page.setViewportSize({ width: 320, height: 740 });
  await page.getByRole("button", { name: "Switch to dark theme" }).click();
  await audit("Landing mobile");
  await page.screenshot({ path: join(tmpdir(), "reclaim-mobile.png") });
  await page.getByRole("button", { name: "Toggle navigation" }).click();
  await page
    .getByRole("navigation")
    .getByRole("link", { name: "Browse Items" })
    .click();
  await page.getByRole("button", { name: "View report" }).first().click();
  await audit("Report dialog mobile");
  await page.keyboard.press("Escape");
  assert.equal(await page.locator("dialog").count(), 0);
  await go("/app/report/found", "Report found item");
  await page.getByLabel("Item name *").fill("Browser test wallet");
  await page.getByLabel("Category *").selectOption("Accessories");
  await page.getByLabel("Description *").fill("Stitched leather wallet");
  const next = () =>
    page.getByRole("button", { name: "Continue", exact: true }).click();
  await next();
  await page.getByLabel("Campus or venue *").fill("North campus");
  await page.getByLabel("Found Date *").fill("2026-10-12");
  await next();
  await page
    .getByLabel("Public item photo (optional)")
    .setInputFiles("public/media/wallet-found.webp");
  await page.getByRole("button", { name: "Analyse photo" }).click();
  await page
    .getByRole("button", { name: "Apply suggestions and edit details" })
    .click();
  assert.equal(await page.getByLabel("Colour").inputValue(), "Brown");
  await page.getByLabel("Item name *").fill("Reviewed wallet");
  await next();
  await next();
  await next();
  await page
    .getByLabel("Unique identifying features")
    .fill("Private test evidence");
  await next();
  await audit("Review report mobile");
  await page.getByRole("button", { name: "Submit report" }).click();
  await page.getByRole("link", { name: "View report" }).click();
  await page.getByRole("heading", { name: "Reviewed wallet" }).waitFor();
  assert.equal(await page.getByText("Private test evidence").count(), 0);
  await go("/app/matches", "AI matches");
  await page.getByRole("link", { name: "Compare reports" }).click();
  await page.getByRole("button", { name: "Verify ownership" }).waitFor();
  await audit("Match details mobile");
  await page.getByRole("button", { name: "Verify ownership" }).click();
  await page.getByRole("textbox").first().fill("Private identifying detail");
  await page.getByRole("textbox").last().fill("Private location detail");
  await audit("Private claim");
  await page.getByRole("button", { name: "Submit for review" }).click();
  await page.getByText("Your answers have been submitted.").waitFor();
  for (const [path, heading] of [
    ["/app", "Welcome back, Avery"],
    ["/app/reports", "My reports"],
    ["/app/agents", "Agent activity centre"],
    ["/app/recoveries", "Recovery tracking"],
    ["/app/settings", "Settings"],
    ["/app/notifications", "Notifications"],
  ]) {
    await go(path, heading);
    await page.locator(".loading").waitFor({ state: "hidden" });
    await audit(heading + " mobile");
  }
  await page.getByRole("button", { name: "Mark read", exact: true }).click();
  await page
    .getByRole("button", { name: "Mark unread", exact: true })
    .waitFor();
  await page.setViewportSize({ width: 1280, height: 800 });
  await go("/signin", "Sign in to ReclaimAI");
  await page.getByLabel("Development session").selectOption("admin");
  await page.getByRole("button", { name: "Open demo workspace" }).click();
  await page
    .getByRole("navigation")
    .getByRole("link", { name: "Report management" })
    .click();
  await page
    .getByRole("button", { name: "Review Leather bifold wallet", exact: true })
    .click();
  await page.getByRole("heading", { name: "Record history" }).waitFor();
  await audit("Admin review details");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Archive report" }).first().click();
  await audit("Admin confirmation");
  await page.getByRole("button", { name: "Confirm action" }).click();
  await page.getByText("Action recorded.").waitFor();
  for (const size of [375, 768, 1024, 1920]) {
    await page.setViewportSize({ width: size, height: 900 });
    await page.goto(base);
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      "Landing layout at " + size,
    );
  }
  if (!existsSync("dist/index.html"))
    throw Error("Run npm run build before production browser checks.");
  productionServer = await preview({
    preview: { host: "127.0.0.1", port: 0, open: false },
    logLevel: "error",
  });
  const address = productionServer.httpServer.address();
  const prod = "http://127.0.0.1:" + address.port;
  await page.route(prod + "/api/auth/me", (route) =>
    route.fulfill({
      status: 401,
      json: { error: { code: "unauthenticated", message: "Sign in required" } },
    }),
  );
  await page.goto(prod + "/app");
  await page
    .getByRole("heading", { name: "Sign in to your workspace" })
    .waitFor();
  await audit("Production session expired");
  await page.route(prod + "/api/reports?**", (route) =>
    route.fulfill({
      status: 503,
      json: {
        error: { code: "unavailable", message: "Report service unavailable" },
      },
    }),
  );
  await page.goto(prod + "/browse");
  await page
    .getByRole("alert")
    .getByText("Report service unavailable")
    .waitFor();
  assert.equal(
    await page.getByRole("button", { name: "View report" }).count(),
    0,
  );
  assert.equal(await page.getByText(/Development demo/).count(), 0);
  await page.unroute(prod + "/api/auth/me");
  await page.route(prod + "/api/auth/me", (route) =>
    route.fulfill({
      json: {
        id: "member",
        name: "Integration member",
        email: "member@example.test",
        role: "user",
      },
    }),
  );
  await page.goto(prod + "/admin");
  await page
    .getByRole("heading", { name: "Administrator access required" })
    .waitFor();
  assert.deepEqual(errors, [], "Browser runtime errors");
  assert.deepEqual(failures, [], "Accessibility violations");
  console.log(
    "Passed " +
      audits +
      " real-browser axe audits and report, matching, claim, notification and administration workflows.",
  );
} finally {
  await browser.close();
  if (productionServer)
    await new Promise((resolve) => productionServer.httpServer.close(resolve));
}
