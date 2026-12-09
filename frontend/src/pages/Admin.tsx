import { useState, type FormEvent } from "react";
import { useLocation, Link } from "react-router-dom";
import { Gate } from "./Workspace";
import { useResource, useAction } from "../api/hooks";
import { post, request } from "../api/client";
import type {
  Page,
  AdminDetail,
  AdminRecord,
  AdminStatistics,
  FeedbackIntelligenceReport,
  Organization,
  QualityCentreReport,
  VenueLocation,
} from "../api/models";
import {
  PageTitle,
  Resource,
  Pager,
  Status,
  Empty,
  Dialog,
  Problem,
  dateText,
  pretty,
} from "../components/ui";
const sections: Record<string, string> = {
  reports: "Report management",
  matches: "Match review",
  claims: "Ownership claims",
  suspicious: "Suspicious claims",
  recoveries: "Recovery approvals",
  disputes: "Dispute management",
  executions: "Agent execution logs",
};
function Stats({ analytics }: { analytics: boolean }) {
  const state = useResource<AdminStatistics>("/admin/statistics");
  return (
    <>
      <PageTitle
        title={analytics ? "Analytics" : "Reports overview"}
        subtitle="Administrative review and recovery operations."
      />
      <Resource state={state}>
        {(d) => {
          const maxCell = Math.max(
            1,
            ...(d.locationHeatmap || []).map((h) => h.totalReports),
          );
          return (
            <>
              <h2 className="sr-only">Evaluation pillars</h2>
              <div className="stat-grid">
                {(
                  [
                    ["Total reports", d.reports],
                    ["Open claims", d.openClaims],
                    ["Awaiting recovery", d.awaitingRecovery],
                    ["Disputes", d.disputes],
                    ["Recovery rate", `${d.recoveryRatePercent ?? 0}%`],
                    [
                      "Match acceptance",
                      `${d.matchAcceptanceRatePercent ?? 0}%`,
                    ],
                    [
                      "Avg recovery time",
                      d.avgRecoveryHours != null
                        ? `${d.avgRecoveryHours} h`
                        : "N/A",
                    ],
                    [
                      "Mean agent speed",
                      d.avgAgentProcessingMs != null
                        ? `${d.avgAgentProcessingMs} ms`
                        : "N/A",
                    ],
                  ] as const
                ).map(([k, v]) => (
                  <section className="stat" key={k}>
                    <strong>{v}</strong>
                    <span>{k}</span>
                  </section>
                ))}
              </div>
              <section className="panel">
                <h2>Reports by category</h2>
                {d.byCategory.length ? (
                  <dl className="facts">
                    {d.byCategory.map((c) => (
                      <div key={c.label}>
                        <dt>{c.label}</dt>
                        <dd>{c.count}</dd>
                      </div>
                    ))}
                  </dl>
                ) : (
                  <Empty title="No category data" />
                )}
              </section>
              {d.locationHeatmap && d.locationHeatmap.length > 0 && (
                <section className="panel">
                  <h2>Campus location heatmap (aggregated, privacy-safe)</h2>
                  <div
                    className="table-scroll"
                    tabIndex={0}
                    role="region"
                    aria-label="Campus location heatmap"
                  >
                    <table>
                      <caption>Campus location report density</caption>
                      <thead>
                        <tr>
                          <th scope="col">Venue</th>
                          <th scope="col">Total</th>
                          <th scope="col">Lost / Found / Returned</th>
                          <th scope="col">Density</th>
                        </tr>
                      </thead>
                      <tbody>
                        {d.locationHeatmap.map((cell) => {
                          const pct = Math.round(
                            (cell.totalReports / maxCell) * 100,
                          );
                          return (
                            <tr key={`${cell.campus}-${cell.building}`}>
                              <th scope="row">
                                {cell.campus} · {cell.building}
                              </th>
                              <td>{cell.totalReports}</td>
                              <td>
                                {cell.lostCount} / {cell.foundCount} /{" "}
                                {cell.returnedCount}
                              </td>
                              <td>
                                <meter
                                  aria-label={`${cell.campus} ${cell.building}: ${cell.totalReports} reports (${pct}% of peak)`}
                                  min={0}
                                  max={maxCell}
                                  value={cell.totalReports}
                                >
                                  {pct}%
                                </meter>{" "}
                                <span>{pct}%</span>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </section>
              )}
              <Link className="btn" to="/admin/reports">
                Manage reports
              </Link>
            </>
          );
        }}
      </Resource>
    </>
  );
}
function ReviewDetails({
  section,
  row,
  onClose,
}: {
  section: string;
  row: AdminRecord;
  onClose: () => void;
}) {
  const state = useResource<AdminDetail>(
    "/admin/" + section + "/" + encodeURIComponent(row.id),
  );
  return (
    <Dialog title={row.title} onClose={onClose}>
      <Resource state={state}>
        {(r) => (
          <>
            <div className="tag-row">
              <Status>{pretty(r.status)}</Status>
              <small>{r.id}</small>
            </div>
            <p>{r.summary}</p>
            <dl className="facts">
              {r.details.map((f, i) => (
                <div key={i}>
                  <dt>{f.label}</dt>
                  <dd>{f.value}</dd>
                </div>
              ))}
            </dl>
            <h3>Record history</h3>
            {r.history.length ? (
              <ol className="timeline">
                {r.history.map((e, i) => (
                  <li key={i}>
                    {e.label}
                    <small>{dateText(e.at)}</small>
                  </li>
                ))}
              </ol>
            ) : (
              <p>No recorded events.</p>
            )}
          </>
        )}
      </Resource>
    </Dialog>
  );
}
function Records({ section }: { section: string }) {
  const [review, setReview] = useState<AdminRecord | null>(null);
  const [q, setQ] = useState(""),
    [search, setSearch] = useState(""),
    [status, setStatus] = useState(""),
    [kind, setKind] = useState(""),
    [page, setPage] = useState(1),
    [confirm, setConfirm] = useState<{
      r: AdminRecord;
      action: { id: string; label: string };
    } | null>(null),
    [handoverCode, setHandoverCode] = useState(""),
    [notice, setNotice] = useState("");
  const task = useAction();
  const state = useResource<Page<AdminRecord> & { statuses: string[] }>(
    "/admin/" +
      section +
      "?" +
      new URLSearchParams({ q: search, status, kind, page: String(page) }),
  );
  return (
    <>
      <PageTitle
        title={sections[section]}
        subtitle="Inspect records and review available actions."
      />
      <form
        className="filters"
        onSubmit={(e) => {
          e.preventDefault();
          setPage(1);
          setSearch(q.trim());
        }}
      >
        <label>
          Search records
          <input
            type="search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Name or identifier"
          />
        </label>
        <label>
          Status
          <select
            value={status}
            onChange={(e) => {
              setPage(1);
              setStatus(e.target.value);
            }}
          >
            <option value="">All statuses</option>
            {(state.data?.statuses || (status ? [status] : [])).map((s) => (
              <option key={s} value={s}>
                {pretty(s)}
              </option>
            ))}
          </select>
        </label>
        {section === "reports" && (
          <label>
            Report type
            <select
              value={kind}
              onChange={(e) => {
                setKind(e.target.value);
                setPage(1);
              }}
            >
              <option value="">All types</option>
              <option value="lost">Lost</option>
              <option value="found">Found</option>
            </select>
          </label>
        )}
        <button className="btn">Search</button>
      </form>
      <p role="status">{notice}</p>
      <Resource state={state}>
        {(d) =>
          d.items.length ? (
            <div className="panel">
              <div
                className="table-scroll"
                tabIndex={0}
                role="region"
                aria-label={sections[section] + " table"}
              >
                <table>
                  <caption>{sections[section]}</caption>
                  <thead>
                    <tr>
                      {[
                        "Record",
                        "Category",
                        "Status",
                        "Updated",
                        "Actions",
                      ].map((s) => (
                        <th scope="col" key={s}>
                          {s}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {d.items.map((r) => (
                      <tr key={r.id}>
                        <th scope="row">
                          <button
                            className="text-link"
                            aria-label={"Review " + r.title}
                            onClick={() => setReview(r)}
                          >
                            {r.title}
                          </button>
                          <small>{r.id}</small>
                        </th>
                        <td>{r.category}</td>
                        <td>
                          <Status>{pretty(r.status)}</Status>
                        </td>
                        <td>{dateText(r.updatedAt)}</td>
                        <td>
                          {r.actions.length
                            ? r.actions.map((a) => (
                                <button
                                  className="btn small"
                                  key={a.id}
                                  onClick={() => {
                                    setNotice("");
                                    setHandoverCode("");
                                    setConfirm({ r, action: a });
                                  }}
                                >
                                  {a.label}
                                </button>
                              ))
                            : "Read only"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <Pager
                page={page}
                total={d.total}
                size={d.pageSize}
                onChange={setPage}
              />
            </div>
          ) : (
            <Empty title="No records found" />
          )
        }
      </Resource>
      {review && (
        <ReviewDetails
          section={section}
          row={review}
          onClose={() => setReview(null)}
        />
      )}
      {confirm && (
        <Dialog
          title={"Confirm " + confirm.action.label.toLowerCase()}
          onClose={() => {
            if (!task.pending) setConfirm(null);
          }}
        >
          <p>
            Apply “{confirm.action.label}” to {confirm.r.title} ({confirm.r.id}
            )? This changes the administrative record.
          </p>
          {confirm.action.id === "redeem_handover" && (
            <label>
              Handover collection code *
              <input
                type="text"
                autoComplete="off"
                required
                placeholder="XXXX-XXXX-XXXX or RECLAIM1..."
                value={handoverCode}
                onChange={(e) => setHandoverCode(e.target.value)}
              />
            </label>
          )}
          {task.error && <Problem error={new Error(task.error)} />}
          <div className="action-row">
            <button
              className="btn"
              disabled={task.pending}
              onClick={() => setConfirm(null)}
            >
              Cancel
            </button>
            <button
              className="btn primary"
              disabled={
                task.pending ||
                (confirm.action.id === "redeem_handover" &&
                  !handoverCode.trim())
              }
              onClick={() =>
                task.run(
                  (s) =>
                    post(
                      "/admin/" +
                        section +
                        "/" +
                        encodeURIComponent(confirm.r.id) +
                        "/actions",
                      {
                        action: confirm.action.id,
                        expectedUpdatedAt: confirm.r.updatedAt,
                        ...(confirm.action.id === "redeem_handover"
                          ? { code: handoverCode.trim() }
                          : {}),
                      },
                      s,
                    ),
                  () => {
                    setConfirm(null);
                    setHandoverCode("");
                    setNotice("Action recorded.");
                    state.reload();
                  },
                )
              }
            >
              {task.pending ? "Applying…" : "Confirm action"}
            </button>
          </div>
        </Dialog>
      )}
    </>
  );
}
function LocationsAndPolicy() {
  const org = useResource<Organization>("/admin/organization");
  const locs = useResource<VenueLocation[]>("/admin/locations");
  const addAct = useAction();
  const retAct = useAction();
  const [campus, setCampus] = useState("");
  const [building, setBuilding] = useState("");
  const [desk, setDesk] = useState("");
  const [notice, setNotice] = useState("");

  function submitLocation(e: FormEvent) {
    e.preventDefault();
    void addAct.run(
      (s) =>
        post<VenueLocation>(
          "/admin/locations",
          {
            campus: campus.trim(),
            building: building.trim(),
            deskInstructions: desk.trim(),
          },
          s,
        ),
      () => {
        setCampus("");
        setBuilding("");
        setDesk("");
        setNotice("Location added.");
        locs.reload();
      },
    );
  }

  return (
    <>
      <PageTitle
        title="Locations & policy"
        subtitle="Manage organization handover venues and data retention controls."
      />
      <Resource state={org}>
        {(o) => (
          <section className="panel">
            <h2>{o.name}</h2>
            <dl className="facts">
              <div>
                <dt>Organization ID</dt>
                <dd>{o.id}</dd>
              </div>
              <div>
                <dt>Retention window</dt>
                <dd>{o.retentionDays} days</dd>
              </div>
              <div>
                <dt>Privacy policy version</dt>
                <dd>{o.privacyPolicyVersion}</dd>
              </div>
            </dl>
            <button
              type="button"
              className="btn"
              disabled={retAct.pending}
              onClick={() =>
                retAct.run(
                  (s) =>
                    request<{
                      archivedReports: number;
                      purgedSessions: number;
                    }>("/admin/retention/run", { method: "POST", signal: s }),
                  (res) =>
                    setNotice(
                      `Retention sweep complete · ${res.archivedReports} archived, ${res.purgedSessions} expired sessions purged.`,
                    ),
                )
              }
            >
              {retAct.pending ? "Running sweep…" : "Run retention sweep"}
            </button>
            {retAct.error && <Problem error={new Error(retAct.error)} />}
          </section>
        )}
      </Resource>
      <form className="panel" onSubmit={submitLocation}>
        <h2>Add venue location</h2>
        <div className="fields">
          <label>
            Campus or venue *
            <input
              required
              value={campus}
              onChange={(e) => setCampus(e.target.value)}
              placeholder="North campus"
            />
          </label>
          <label>
            Building
            <input
              value={building}
              onChange={(e) => setBuilding(e.target.value)}
              placeholder="Library"
            />
          </label>
          <label className="wide">
            Collection desk instructions
            <input
              value={desk}
              onChange={(e) => setDesk(e.target.value)}
              placeholder="Ground floor security desk"
            />
          </label>
        </div>
        {addAct.error && <Problem error={new Error(addAct.error)} />}
        <div className="action-row">
          <button className="btn primary" disabled={addAct.pending}>
            Add location
          </button>
        </div>
      </form>
      {notice && <p role="status">{notice}</p>}
      <Resource state={locs}>
        {(items) =>
          items.length ? (
            <section className="panel">
              <h2>Configured locations</h2>
              <dl className="facts">
                {items.map((l) => (
                  <div key={l.id}>
                    <dt>
                      {l.campus} {l.building ? `· ${l.building}` : ""}
                    </dt>
                    <dd>{l.deskInstructions || "Standard desk"}</dd>
                  </div>
                ))}
              </dl>
            </section>
          ) : (
            <Empty title="No locations configured" />
          )
        }
      </Resource>
    </>
  );
}

function FeedbackIntelligenceView() {
  const state = useResource<FeedbackIntelligenceReport>(
    "/admin/feedback-intelligence",
  );
  return (
    <>
      <PageTitle
        title="Feedback intelligence & matching evaluation"
        subtitle="Live ground-truth outcomes, labelled synthetic benchmark, and weight preset comparison."
      />
      <Resource state={state}>
        {(d) => (
          <>
            <section className="panel">
              <h2>Live organization match outcomes</h2>
              <dl className="facts">
                <div>
                  <dt>Total matches</dt>
                  <dd>{d.liveOutcomes.totalMatches}</dd>
                </div>
                <div>
                  <dt>Confirmed matches</dt>
                  <dd>{d.liveOutcomes.confirmedMatches}</dd>
                </div>
                <div>
                  <dt>Rejected matches</dt>
                  <dd>{d.liveOutcomes.rejectedMatches}</dd>
                </div>
                <div>
                  <dt>Measured precision</dt>
                  <dd>
                    {d.liveOutcomes.measuredPrecision !== null
                      ? `${Math.round(d.liveOutcomes.measuredPrecision * 100)}%`
                      : "Insufficient ground truth (<3 reviewed matches)"}
                  </dd>
                </div>
              </dl>
            </section>
            <section className="panel">
              <h2>Synthetic evaluation presets</h2>
              <p>{d.syntheticDatasetLimitations}</p>
              <div
                className="table-scroll"
                tabIndex={0}
                role="region"
                aria-label="Synthetic evaluation presets"
              >
                <table>
                  <caption>Synthetic matching preset comparisons</caption>
                  <thead>
                    <tr>
                      <th scope="col">Preset</th>
                      <th scope="col">Precision</th>
                      <th scope="col">Recall</th>
                      <th scope="col">F1-score</th>
                      <th scope="col">Confusion matrix (TP/FP/FN/TN)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.presetComparisons.map((p) => (
                      <tr key={p.preset}>
                        <th scope="row">{p.preset}</th>
                        <td>{p.precision}</td>
                        <td>{p.recall}</td>
                        <td>{p.f1}</td>
                        <td>
                          {p.confusionMatrix.tp} / {p.confusionMatrix.fp} /{" "}
                          {p.confusionMatrix.fn} / {p.confusionMatrix.tn}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
            <section className="panel">
              <h2>Evidence-based recommendations</h2>
              <ul>
                {d.recommendations.map((rec, i) => (
                  <li key={i}>{rec}</li>
                ))}
              </ul>
              <small>
                Automatic rule modification disabled:{" "}
                {d.autoModifyBlocked
                  ? "requires explicit administrator approval."
                  : "enabled"}
              </small>
            </section>
          </>
        )}
      </Resource>
    </>
  );
}

function QualityCentreView() {
  const state = useResource<QualityCentreReport>("/admin/quality-centre");
  return (
    <>
      <PageTitle
        title="Engineering quality centre"
        subtitle="Administrator-only evidence across quality, security, efficiency, testing, accessibility, and alignment."
      />
      <Resource state={state}>
        {(d) => (
          <>
            <section className="panel">
              <h2>Runtime configuration</h2>
              <dl className="facts">
                <div>
                  <dt>Report generated</dt>
                  <dd>{dateText(d.generatedAt)}</dd>
                </div>
                <div>
                  <dt>Environment</dt>
                  <dd>{d.environment}</dd>
                </div>
                <div>
                  <dt>Storage & media</dt>
                  <dd>
                    {d.configuration.storageBackend} /{" "}
                    {d.configuration.mediaBackend}
                  </dd>
                </div>
                <div>
                  <dt>Gemini mode</dt>
                  <dd>
                    {d.configuration.geminiConfigured
                      ? `Configured (${d.configuration.geminiModel})`
                      : "Deterministic fallback active"}
                  </dd>
                </div>
              </dl>
            </section>
            <h2 className="sr-only">Evaluation pillars</h2>
            <div className="stat-grid">
              {d.pillars.map((pil) => (
                <section className="panel" key={pil.id}>
                  <div className="tag-row">
                    <Status>{pretty(pil.status)}</Status>
                  </div>
                  <h3>{pil.title}</h3>
                  <dl className="facts">
                    {Object.entries(pil.metrics).map(([k, v]) => (
                      <div key={k}>
                        <dt>{k}</dt>
                        <dd>
                          {Array.isArray(v)
                            ? v.join(", ")
                            : typeof v === "object" && v !== null
                              ? JSON.stringify(v)
                              : String(v)}
                        </dd>
                      </div>
                    ))}
                  </dl>
                </section>
              ))}
            </div>
            {!!d.unverifiedPaths.length && (
              <section className="panel">
                <h2>Unverified live dependencies (disclosed honestly)</h2>
                <ul>
                  {d.unverifiedPaths.map((u, i) => (
                    <li key={i}>{u}</li>
                  ))}
                </ul>
              </section>
            )}
          </>
        )}
      </Resource>
    </>
  );
}

export default function Admin() {
  const section = useLocation().pathname.split("/")[2] || "";
  return (
    <Gate admin>
      {() =>
        !section || section === "analytics" ? (
          <Stats analytics={!!section} />
        ) : section === "locations" ? (
          <LocationsAndPolicy />
        ) : section === "feedback" ? (
          <FeedbackIntelligenceView />
        ) : section === "quality" ? (
          <QualityCentreView />
        ) : sections[section] ? (
          <Records key={section} section={section} />
        ) : (
          <>
            <h1>Page not found</h1>
            <Link to="/admin">Reports overview</Link>
          </>
        )
      }
    </Gate>
  );
}
