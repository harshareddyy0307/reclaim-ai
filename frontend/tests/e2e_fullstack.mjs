import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium } from "playwright-core";

const require = createRequire(import.meta.url);
const executablePath = [
  process.env.BROWSER_PATH,
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "/usr/bin/chromium",
  "/usr/bin/google-chrome",
].find((p) => p && existsSync(p));

if (!executablePath) {
  throw Error("Set BROWSER_PATH to Chrome, Edge, or Chromium.");
}

const base = process.env.E2E_BASE_URL || "http://127.0.0.1:8000";

const browser = await chromium.launch({ executablePath, headless: true });
const errors = [];
const axeFailures = [];
let axeAudits = 0;

async function runAxe(page, label) {
  await page.addScriptTag({ path: require.resolve("axe-core/axe.min.js") });
  const res = await page.evaluate(async () =>
    window.axe.run(document, {
      runOnly: {
        type: "tag",
        values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"],
      },
    }),
  );
  axeAudits++;
  for (const v of res.violations) {
    axeFailures.push({ label, rule: v.id, nodes: v.nodes.length });
  }
}

async function signInViaServerForm(page, email, password, nextPath = "/app") {
  await page.goto(base + "/signin?next=" + encodeURIComponent(nextPath));
  await page.getByRole("link", { name: "Continue to secure sign-in" }).click();
  await page.getByRole("heading", { name: "Sign in to ReclaimAI" }).waitFor();
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign In" }).click();
}

try {
  // 1. Member 1 (Lost reporter: Avery)
  const ownerCtx = await browser.newContext({
    viewport: { width: 1440, height: 960 },
    reducedMotion: "reduce",
    bypassCSP: true,
  });
  const ownerPage = await ownerCtx.newPage();
  ownerPage.on("pageerror", (e) => errors.push("owner: " + e.message));

  await ownerPage.goto(base + "/");
  await ownerPage.getByRole("heading", { level: 1 }).waitFor();
  await runAxe(ownerPage, "Landing integrated");

  await signInViaServerForm(
    ownerPage,
    "avery@reclaim.local",
    "ReclaimMember#2026",
    "/app/report/lost",
  );
  await ownerPage
    .getByRole("heading", { name: "Report lost item", exact: true })
    .waitFor();

  await ownerPage.getByLabel("Item name *").fill("Leather bifold wallet");
  await ownerPage.getByLabel("Category *").selectOption("Accessories");
  await ownerPage.getByLabel("Brand").fill("Fossil");
  await ownerPage.getByLabel("Colour").fill("Brown");
  await ownerPage
    .getByLabel("Description *")
    .fill("Dark brown leather bifold wallet with stitched edges");
  await ownerPage
    .getByRole("button", { name: "Continue", exact: true })
    .click();

  await ownerPage.getByLabel("Campus or venue *").fill("North campus");
  await ownerPage.getByLabel("Building").fill("Library");
  await ownerPage.getByLabel("Specific location").fill("Reading room");
  await ownerPage.getByLabel("Lost Date *").fill("2026-10-12");
  await ownerPage.getByLabel("Lost Approximate time").fill("10:10");
  await ownerPage
    .getByRole("button", { name: "Continue", exact: true })
    .click();

  await ownerPage
    .getByLabel("Public item photo (optional)")
    .setInputFiles("public/media/wallet-lost.webp");
  await ownerPage
    .getByRole("button", { name: "Continue", exact: true })
    .click();

  await ownerPage
    .getByLabel("Unique identifying features")
    .fill("Transit card #9911 inside inner sleeve");
  await ownerPage
    .getByLabel("Distinguishing marks")
    .fill("Small diagonal scratch near corner");
  await ownerPage
    .getByRole("button", { name: "Continue", exact: true })
    .click();

  await runAxe(ownerPage, "Lost report review integrated");
  await ownerPage.getByRole("button", { name: "Submit report" }).click();
  await ownerPage
    .getByRole("heading", { name: "Report submitted", exact: true })
    .waitFor();

  // Verify member cannot access /admin
  await ownerPage.goto(base + "/admin");
  await ownerPage
    .getByRole("heading", { name: "Administrator access required" })
    .waitFor();

  // 2. Member 2 (Finder: Jordan) in an independent session
  const finderCtx = await browser.newContext({
    viewport: { width: 1280, height: 900 },
    reducedMotion: "reduce",
    bypassCSP: true,
  });
  const finderPage = await finderCtx.newPage();
  finderPage.on("pageerror", (e) => errors.push("finder: " + e.message));

  await signInViaServerForm(
    finderPage,
    "jordan@reclaim.local",
    "ReclaimFinder#2026",
    "/app/report/found",
  );
  await finderPage
    .getByRole("heading", { name: "Report found item", exact: true })
    .waitFor();

  await finderPage.getByLabel("Item name *").fill("Brown leather wallet");
  await finderPage.getByLabel("Category *").selectOption("Accessories");
  await finderPage.getByLabel("Brand").fill("Fossil");
  await finderPage.getByLabel("Colour").fill("Brown");
  await finderPage
    .getByLabel("Description *")
    .fill("Brown leather bifold wallet with stitched edges");
  await finderPage
    .getByRole("button", { name: "Continue", exact: true })
    .click();

  await finderPage.getByLabel("Campus or venue *").fill("North campus");
  await finderPage.getByLabel("Building").fill("Library");
  await finderPage.getByLabel("Specific location").fill("Library desk");
  await finderPage.getByLabel("Found Date *").fill("2026-10-12");
  await finderPage.getByLabel("Found Approximate time").fill("10:45");
  await finderPage
    .getByRole("button", { name: "Continue", exact: true })
    .click();

  await finderPage
    .getByLabel("Public item photo (optional)")
    .setInputFiles("public/media/wallet-found.webp");
  await finderPage
    .getByRole("button", { name: "Continue", exact: true })
    .click();

  await finderPage
    .getByLabel("Unique identifying features")
    .fill("Transit card #9911 inside");
  await finderPage
    .getByLabel("Distinguishing marks")
    .fill("Diagonal scratch near corner");
  await finderPage
    .getByRole("button", { name: "Continue", exact: true })
    .click();
  await finderPage.getByRole("button", { name: "Submit report" }).click();
  await finderPage
    .getByRole("heading", { name: "Report submitted", exact: true })
    .waitFor();

  // Verify public privacy: private features never visible in /browse
  await finderPage.goto(base + "/browse");
  await finderPage
    .getByRole("heading", { name: "Leather bifold wallet" })
    .first()
    .waitFor();
  assert.equal(await finderPage.getByText("Transit card #9911").count(), 0);

  // 3. Owner receives automatic match & notification, submits ownership verification
  await ownerPage.goto(base + "/app/notifications");
  await ownerPage
    .getByRole("heading", { name: "Notifications", exact: true })
    .waitFor();
  await ownerPage
    .getByRole("button", { name: "Mark read", exact: true })
    .first()
    .click();
  await ownerPage
    .getByRole("button", { name: "Mark unread", exact: true })
    .first()
    .waitFor();
  await runAxe(ownerPage, "Notifications integrated");

  await ownerPage.goto(base + "/app/matches");
  await ownerPage
    .getByRole("heading", { name: "AI matches", exact: true })
    .waitFor();
  await ownerPage
    .getByRole("link", { name: "Compare reports" })
    .first()
    .click();
  await ownerPage.getByRole("button", { name: "Verify ownership" }).waitFor();
  await runAxe(ownerPage, "Match comparison integrated");

  await ownerPage.getByRole("button", { name: "Verify ownership" }).click();
  await ownerPage.getByRole("textbox").first().waitFor();
  const boxes = ownerPage.getByRole("textbox");
  const count = await boxes.count();
  for (let i = 0; i < count; i++) {
    await boxes
      .nth(i)
      .fill(
        "Transit card #9911 inside sleeve and diagonal scratch near corner.",
      );
  }
  await runAxe(ownerPage, "Ownership verification form integrated");
  await ownerPage.getByRole("button", { name: "Submit for review" }).click();
  await ownerPage.getByText("Your answers have been submitted.").waitFor();

  // 4. Admin approves claim
  const adminCtx = await browser.newContext({
    viewport: { width: 1280, height: 900 },
    reducedMotion: "reduce",
    bypassCSP: true,
  });
  const adminPage = await adminCtx.newPage();
  adminPage.on("pageerror", (e) => errors.push("admin: " + e.message));

  await signInViaServerForm(
    adminPage,
    "admin@reclaim.local",
    "ReclaimAdmin#2026",
    "/admin/claims",
  );
  await adminPage
    .getByRole("heading", { name: "Ownership claims", exact: true })
    .waitFor();
  await runAxe(adminPage, "Admin claims table integrated");

  await adminPage
    .getByRole("button", { name: "Approve claim" })
    .first()
    .click();
  await adminPage.getByRole("button", { name: "Confirm action" }).click();
  await adminPage.getByText("Action recorded.").waitFor();

  // 5. Owner retrieves cryptographically secure single-use handover code
  await ownerPage.goto(base + "/app/recoveries");
  await ownerPage
    .getByRole("heading", { name: "Recovery tracking", exact: true })
    .waitFor();
  await ownerPage.getByText("Handover ready").first().waitFor();
  await ownerPage
    .getByRole("img", { name: /Single-use QR code/i })
    .first()
    .waitFor();
  const codeText = (await ownerPage.locator("code").first().innerText()).trim();
  assert.match(codeText, /^[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}$/);
  await runAxe(ownerPage, "Recovery tracking handover ready + QR");

  // 6. Admin validates handover code (invalid first, then real single-use code)
  await adminPage
    .getByRole("navigation")
    .getByRole("link", { name: "Recovery approvals" })
    .click();
  await adminPage
    .getByRole("heading", { name: "Recovery approvals", exact: true })
    .waitFor();

  await adminPage
    .getByRole("button", { name: "Verify handover code" })
    .first()
    .click();
  await adminPage
    .getByLabel("Handover collection code *")
    .fill("BAD0-CODE-1234");
  await adminPage.getByRole("button", { name: "Confirm action" }).click();
  await adminPage
    .getByRole("alert")
    .getByText(/Invalid handover/i)
    .waitFor();

  await adminPage.getByLabel("Handover collection code *").fill(codeText);
  await adminPage.getByRole("button", { name: "Confirm action" }).click();
  await adminPage.getByText("Action recorded.").waitFor();

  // 7. Owner confirms item returned and single-use code cleared; check Agent Activity
  await ownerPage.reload();
  await ownerPage.getByText("Item returned").first().waitFor();
  assert.equal(await ownerPage.locator("code").count(), 0);

  await ownerPage.goto(base + "/app/agents");
  await ownerPage
    .getByRole("heading", { name: "Agent activity centre", exact: true })
    .waitFor();
  await runAxe(ownerPage, "Agent activity integrated");

  // 7b. Settings privacy & organization panel check
  await ownerPage.goto(base + "/app/settings");
  await ownerPage
    .getByRole("heading", { name: "Organization & privacy", exact: true })
    .waitFor();
  await runAxe(ownerPage, "Settings privacy integrated");

  // 7c. Admin locations & retention policy check
  await adminPage
    .getByRole("navigation")
    .getByRole("link", { name: "Locations & policy" })
    .click();
  await adminPage
    .getByRole("heading", { name: "Locations & policy", exact: true })
    .waitFor();
  await runAxe(adminPage, "Admin locations & policy integrated");
  await adminPage.getByRole("button", { name: "Run retention sweep" }).click();
  await adminPage.getByText(/Retention sweep complete/).waitFor();

  // 7d. Admin Analytics Heatmap, Feedback Intelligence & Quality Centre
  await adminPage.goto(base + "/admin/analytics");
  await adminPage
    .getByRole("heading", { name: /Campus location heatmap/i })
    .waitFor();
  await runAxe(adminPage, "Admin analytics & heatmap integrated");

  await adminPage.goto(base + "/admin/feedback");
  await adminPage
    .getByRole("heading", { name: /Feedback intelligence/i })
    .waitFor();
  await runAxe(adminPage, "Admin feedback intelligence integrated");

  await adminPage.goto(base + "/admin/quality");
  await adminPage
    .getByRole("heading", { name: /Engineering quality centre/i })
    .waitFor();
  await runAxe(adminPage, "Admin quality centre integrated");

  // 7e. Multilingual switcher check (Telugu -> English)
  await ownerPage.getByLabel("Interface language").selectOption("te");
  await ownerPage.getByLabel("Interface language").selectOption("en");

  // 8. Mobile 320px viewport responsiveness check
  await ownerPage.setViewportSize({ width: 320, height: 740 });
  await ownerPage.goto(base + "/app");
  await ownerPage.locator(".loading").waitFor({ state: "hidden" });
  assert.ok(
    await ownerPage.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
    "Mobile 320px overflow check",
  );
  await runAxe(ownerPage, "Dashboard mobile 320px integrated");

  await adminPage.setViewportSize({ width: 320, height: 740 });
  for (const adminPath of [
    "/admin/analytics",
    "/admin/feedback",
    "/admin/quality",
  ]) {
    await adminPage.goto(base + adminPath);
    await adminPage.locator(".loading").waitFor({ state: "hidden" });
    assert.ok(
      await adminPage.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      `Admin ${adminPath} 320px overflow check`,
    );
  }
  await runAxe(adminPage, "Admin feedback mobile 320px integrated");

  assert.deepEqual(errors, [], "Browser runtime errors");
  assert.deepEqual(axeFailures, [], "Axe accessibility violations");
  console.log(
    `E2E fullstack workflow PASSED (${axeAudits} integrated axe-core WCAG audits, handover code ${codeText} verified & redeemed).`,
  );
} finally {
  await browser.close();
}
