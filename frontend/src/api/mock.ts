/** Imported only by the development adapter. All names and events here are fictional. */
import { ApiError } from "./client";
import {
  agentNames,
  recoverySteps,
  type AdminRecord,
  type AgentExecution,
  type Category,
  type FoundReport,
  type LostReport,
  type Match,
  type Notification,
  type OwnershipClaim,
  type Page,
  type PublicReport,
  type Recovery,
  type Settings,
  type User,
} from "./models";
const stamp = "2026-10-12T10:10:00Z",
  later = "2026-10-12T10:45:00Z";
const lost: LostReport = {
  id: "demo-lost-wallet",
  kind: "lost",
  name: "Leather bifold wallet",
  category: "Accessories",
  brand: "Unspecified",
  colour: "Brown",
  description: "A brown leather bifold wallet with stitched edges.",
  campus: "North campus",
  building: "Library",
  location: "Reading room",
  date: "2026-10-12",
  time: "10:10",
  imageUrl: "/media/wallet-lost.webp",
  status: "open",
  createdAt: stamp,
  timeline: [{ label: "Report submitted", at: stamp }],
};
const found: FoundReport = {
  ...lost,
  id: "demo-found-wallet",
  kind: "found",
  name: "Brown leather wallet",
  location: "Library desk",
  time: "10:45",
  imageUrl: "/media/wallet-found.webp",
  createdAt: later,
  timeline: [{ label: "Report submitted", at: later }],
};
const reports: PublicReport[] = [lost, found];
const mine = new Set([lost.id]);
const matches: Match[] = [
  {
    id: "demo-wallet-match",
    lost,
    found,
    score: 94,
    strength: "strong",
    status: "open",
    createdAt: later,
    metrics: { image: 96, description: 93, location: 92, timestamp: 94 },
    explanation: {
      reasons: [
        "Both reports describe a brown leather bifold with stitched edges.",
        "The library locations and report times are compatible.",
      ],
      missingEvidence: ["Private ownership verification is pending."],
    },
  },
];
const claims: OwnershipClaim[] = [];
const notes: Notification[] = [
  {
    id: "demo-note",
    kind: "match",
    title: "A possible match for your wallet",
    body: "A found report at the library shares several details with your lost report.",
    reportId: lost.id,
    at: later,
    read: false,
  },
];
const recoveries: Recovery[] = [
  {
    id: "demo-recovery",
    itemName: lost.name,
    collectionStatus: "Awaiting verification",
    events: [
      { label: recoverySteps[0], at: stamp },
      { label: recoverySteps[1], at: later },
    ],
  },
];
const events: AgentExecution[] = agentNames.slice(0, 3).map((agent, i) => ({
  id: "demo-event-" + i,
  agent,
  workflowId: "demo-wallet-case",
  status: "succeeded",
  task: [
    "Structured the library report",
    "Extracted visible wallet attributes",
    "Compared similar wallet reports",
  ][i],
  startedAt: later,
  durationMs: [210, 840, 360][i],
  retryStatus: "No retry",
  progress: 100,
}));
let settings: Settings = { matchAlerts: true, recoveryAlerts: true };
let member: User | null = {
  id: "demo-member",
  name: "Avery Lane",
  email: "avery@example.test",
  role: "user",
};
const adminData: Record<string, AdminRecord[]> = {};
const submissions = new Map<string, PublicReport>();
function fail(status: number, text: string): never {
  throw new ApiError(status, text);
}
function paginate<T>(items: T[], query: URLSearchParams): Page<T> {
  const pageSize = 12;
  const page = Math.max(1, Number(query.get("page")) || 1);
  return {
    items: items.slice((page - 1) * pageSize, page * pageSize),
    total: items.length,
    page,
    pageSize,
  };
}
function records(section: string) {
  if (section === "reports")
    return reports.map((r) => ({
      id: r.id,
      title: r.name,
      category: r.kind,
      status: r.status,
      updatedAt: r.createdAt,
      actions:
        r.status === "open" ? [{ id: "archive", label: "Archive report" }] : [],
    }));
  if (!adminData[section]) {
    const entry = (
      id: string,
      title: string,
      category: string,
      status: string,
    ): AdminRecord => ({
      id,
      title,
      category,
      status,
      updatedAt: later,
      actions: [],
    });
    adminData[section] =
      section === "matches"
        ? matches.map((m) => entry(m.id, m.lost.name, "Match", m.status))
        : section === "recoveries"
          ? recoveries.map((r) =>
              entry(r.id, r.itemName, "Recovery", r.collectionStatus),
            )
          : section === "executions"
            ? events.map((e) => entry(e.id, e.task, e.agent, e.status))
            : [];
  }
  if (section === "claims")
    return claims.map((c) => ({
      id: c.id,
      title: c.itemName,
      category: "Claim",
      status: c.status,
      updatedAt: c.updatedAt,
      actions: [],
    }));
  return adminData[section];
}
async function dispatch(path: string, options: RequestInit) {
  options.signal?.throwIfAborted();
  const url = new URL(path, "http://fixture.test"),
    p = url.pathname,
    q = url.searchParams,
    method = options.method || "GET";
  const body = typeof options.body === "string" ? JSON.parse(options.body) : {};
  const form = options.body instanceof FormData ? options.body : new FormData();
  const get = (k: string) => String(form.get(k) || "");
  const param = (k: string) => q.get(k) || "";
  const selected = (value: string, k: string) =>
    !param(k) || value === param(k);
  if (p === "/auth/demo" && method === "POST") {
    member = {
      id: "demo-member",
      name: "Avery Lane",
      email: "avery@example.test",
      role: body.role === "admin" ? "admin" : "user",
    };
    return member;
  }
  if (p === "/auth/logout" && method === "POST") {
    member = null;
    return;
  }
  if (p === "/reports" && method === "GET") {
    if (param("scope") === "mine" && !member) fail(401, "Sign in required.");
    return paginate(
      reports.filter(
        (r) =>
          (param("scope") !== "mine" || mine.has(r.id)) &&
          selected(r.kind, "kind") &&
          selected(r.category, "category") &&
          [r.name, r.campus, r.building, r.location]
            .join(" ")
            .toLowerCase()
            .includes(param("q").toLowerCase()),
      ),
      q,
    );
  }
  if (!member) fail(401, "Sign in required.");
  if (p === "/auth/me") return member;
  if (p === "/dashboard")
    return {
      statistics: {
        activeReports: reports.filter(
          (r) => mine.has(r.id) && r.status === "open",
        ).length,
        potentialMatches: matches.length,
        pendingVerification: claims.filter((c) =>
          ["pending", "submitted", "under_review"].includes(c.status),
        ).length,
        recoveredItems: 0,
      },
      notifications: notes.filter((n) => n.kind === "match"),
      activity: reports
        .filter((r) => mine.has(r.id))
        .flatMap((r) => r.timeline),
      reports: reports.filter((r) => mine.has(r.id)),
    };
  if (/^\/reports\/(lost|found)$/.test(p) && method === "POST") {
    const key = new Headers(options.headers).get("Idempotency-Key") || "";
    if (submissions.has(key)) return submissions.get(key);
    const now = new Date().toISOString();
    const report: PublicReport = {
      id: crypto.randomUUID(),
      kind: p.endsWith("lost") ? "lost" : "found",
      name: get("name"),
      category: get("category") as Category,
      brand: get("brand"),
      colour: get("colour"),
      description: get("description"),
      campus: get("campus"),
      building: get("building"),
      location: get("location"),
      date: get("date"),
      time: get("time"),
      imageUrl: null,
      status: "open",
      createdAt: now,
      timeline: [{ label: "Report submitted", at: now }],
    };
    reports.unshift(report);
    mine.add(report.id);
    submissions.set(key, report);
    return report;
  }
  if (p.startsWith("/reports/"))
    return (
      reports.find((r) => r.id === decodeURIComponent(p.slice(9))) ||
      fail(404, "Report not found.")
    );
  if (p === "/images/analyze" && method === "POST")
    return {
      id: "demo-analysis",
      status: "completed",
      message:
        "Fixture suggestions for a brown wallet. Review them against your photo.",
      suggestions: {
        name: "Leather bifold wallet",
        category: "Accessories",
        colour: "Brown",
        brand: "Unspecified",
        description:
          "Brown leather, folded construction and visible stitching.",
      },
    };
  if (p === "/matches")
    return paginate(
      matches.filter(
        (m) =>
          selected(m.strength, "strength") &&
          selected(m.status, "status") &&
          selected(m.lost.category, "category") &&
          selected(m.createdAt.slice(0, 10), "date"),
      ),
      q,
    );
  if (p.startsWith("/matches/"))
    return (
      matches.find((m) => m.id === decodeURIComponent(p.slice(9))) ||
      fail(404, "Match not found.")
    );
  if (p === "/claims" && method === "POST") {
    const match =
      matches.find((m) => m.id === body.matchId) ||
      fail(404, "Match not found.");
    const existing = claims.find((c) => c.matchId === match.id);
    if (existing) return existing;
    const claim: OwnershipClaim = {
      id: crypto.randomUUID(),
      matchId: match.id,
      status: "pending",
      itemName: match.lost.name,
      updatedAt: new Date().toISOString(),
      questions: [
        {
          id: "feature",
          prompt: "Describe a private identifying detail about your item.",
        },
        { id: "context", prompt: "Where and when did you last have the item?" },
      ],
    };
    claims.push(claim);
    return claim;
  }
  if (p === "/claims") return paginate(claims, q);
  if (p.startsWith("/claims/")) {
    const c =
      claims.find((c) => c.id === decodeURIComponent(p.split("/")[2])) ||
      fail(404, "Claim not found.");
    if (method === "POST" && p.endsWith("/submit")) {
      if (c.status !== "pending")
        fail(409, "This claim has already been submitted.");
      if (!c.questions.every((v) => get("answer." + v.id).trim()))
        fail(422, "Answer every question.");
      c.status = "submitted";
      c.questions = [];
      c.updatedAt = new Date().toISOString();
      notes.unshift({
        id: crypto.randomUUID(),
        kind: "verification",
        title: "Claim submitted",
        body: "Your claim is awaiting review.",
        reportId: lost.id,
        at: c.updatedAt,
        read: false,
      });
    }
    return c;
  }
  if (p === "/notifications/unread-count")
    return { unread: notes.filter((n) => !n.read).length };
  if (p === "/notifications")
    return paginate(
      notes.filter((n) => selected(String(n.read), "read")),
      q,
    );
  if (p.startsWith("/notifications/") && method === "POST") {
    const n =
      notes.find((n) => n.id === decodeURIComponent(p.split("/")[2])) ||
      fail(404, "Notification not found.");
    n.read = body.read === true;
    return n;
  }
  if (p === "/recoveries") return paginate(recoveries, q);
  if (p === "/agents/executions")
    return paginate(
      events.filter(
        (e) =>
          selected(e.agent, "agent") && selected(e.workflowId, "workflowId"),
      ),
      q,
    );
  if (p === "/agents/summary")
    return {
      workflowIds: ["demo-wallet-case"],
      progress: param("workflowId") ? 50 : null,
      agents: agentNames.map((name) => {
        const rows = events.filter((e) => e.agent === name);
        return {
          name,
          status: rows.length ? "succeeded" : "waiting",
          task: rows[0]?.task || "",
          successful: rows.length,
          failed: 0,
        };
      }),
    };
  if (p === "/settings") {
    if (method === "PATCH")
      settings = {
        matchAlerts: body.matchAlerts === true,
        recoveryAlerts: body.recoveryAlerts === true,
      };
    return settings;
  }
  if (p.startsWith("/admin/")) {
    if (member.role !== "admin") fail(403, "Administrator access required.");
    const [, , section, id, op] = p.split("/");
    if (section === "statistics")
      return {
        reports: reports.length,
        openClaims: claims.length,
        awaitingRecovery: recoveries.length,
        disputes: 0,
        byCategory: [...new Set(reports.map((r) => r.category))].map(
          (label) => ({
            label,
            count: reports.filter((r) => r.category === label).length,
          }),
        ),
      };
    const rows = records(section);
    if (id && method === "GET") {
      const row =
        rows.find((r) => r.id === decodeURIComponent(id)) ||
        fail(404, "Record not found.");
      const report =
        section === "reports"
          ? reports.find((r) => r.id === row.id)
          : undefined;
      const exec =
        section === "executions"
          ? events.find((e) => e.id === row.id)
          : undefined;
      const match =
        section === "matches"
          ? matches.find((m) => m.id === row.id)
          : undefined;
      return {
        ...row,
        summary: report?.description || exec?.task || row.title,
        details: report
          ? [
              {
                label: "Location",
                value: report.campus + " · " + report.building,
              },
              { label: "Reported date", value: report.date },
            ]
          : exec
            ? [
                { label: "Workflow", value: exec.workflowId },
                { label: "Duration", value: exec.durationMs + " ms" },
                { label: "Retry", value: exec.retryStatus },
              ]
            : match
              ? match.explanation.reasons.map((value) => ({
                  label: "Matching evidence",
                  value,
                }))
              : [{ label: "Category", value: row.category }],
        history: report?.timeline || [{ label: row.status, at: row.updatedAt }],
      };
    }
    if (op === "actions" && method === "POST") {
      const r = reports.find((r) => r.id === id);
      if (
        section !== "reports" ||
        !r ||
        body.action !== "archive" ||
        r.status !== "open" ||
        body.expectedUpdatedAt !== r.createdAt
      )
        fail(409, "Record changed. Refresh and retry.");
      r!.status = "archived";
      return { status: "archived" };
    }
    return {
      ...paginate(
        rows.filter(
          (r) =>
            selected(r.status, "status") &&
            selected(r.category, "kind") &&
            (r.title + " " + r.id)
              .toLowerCase()
              .includes(param("q").toLowerCase()),
        ),
        q,
      ),
      statuses: [...new Set(rows.map((r) => r.status))],
    };
  }
  return fail(404, "No development fixture for this request.");
}
export async function mockRequest<T>(
  path: string,
  options: RequestInit,
): Promise<T> {
  if (!import.meta.env.DEV) fail(403, "Development only.");
  return (await dispatch(path, options)) as T;
}
