import { useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { ShieldCheck, GitCompareArrows, MapPin } from "lucide-react";
import { type Match, type Page, categories } from "../api/models";
import { useResource, useAction } from "../api/hooks";
import { post } from "../api/client";
import { type OwnershipClaim } from "../api/models";
import { useNavigate } from "react-router-dom";
import {
  PageTitle,
  Resource,
  Pager,
  ReportImage,
  Empty,
  Status,
  pretty,
  Problem,
} from "../components/ui";
import { ReportDetails } from "./Browse";
const metricLabels = {
  image: "Image similarity",
  description: "Description similarity",
  location: "Location compatibility",
  timestamp: "Timestamp compatibility",
};
function Comparison({ m, detail }: { m: Match; detail: boolean }) {
  const nav = useNavigate(),
    action = useAction();
  return (
    <article className="panel comparison">
      <header className="comparison-head">
        <div>
          <Status>{pretty(m.strength)} match</Status>
          <h2>{m.lost.name}</h2>
          <p>{pretty(m.status)}</p>
        </div>
        <div className="score">
          <strong>
            {m.score}
            <small>/100</small>
          </strong>
          <span>Heuristic similarity</span>
        </div>
      </header>
      <div className="compare-pair">
        {[m.lost, m.found].map((r) => (
          <section key={r.kind}>
            <h3>{pretty(r.kind)} report</h3>
            {detail ? (
              <ReportDetails report={r} />
            ) : (
              <>
                <ReportImage report={r} />
                <b>{r.name}</b>
                <small>
                  <MapPin size={13} />
                  {r.campus} · {r.building}
                </small>
              </>
            )}
          </section>
        ))}
      </div>
      <div className="metrics">
        {(Object.keys(metricLabels) as (keyof typeof metricLabels)[]).map(
          (k) => (
            <div className="metric" key={k}>
              <div>
                <span>{metricLabels[k]}</span>
                <b>{m.metrics[k]} / 100</b>
              </div>
              <div
                className="meter"
                role="meter"
                aria-label={metricLabels[k]}
                aria-valuenow={m.metrics[k]}
                aria-valuemax={100}
                aria-valuemin={0}
              >
                <i
                  style={{
                    width: Math.max(0, Math.min(100, m.metrics[k])) + "%",
                  }}
                />
              </div>
            </div>
          ),
        )}
      </div>
      <div className="two-grid findings">
        <section>
          <h3>Matching evidence</h3>
          <ul>
            {m.explanation.reasons.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </section>
        <section>
          <h3>Missing evidence</h3>
          {m.explanation.missingEvidence.length ? (
            <ul>
              {m.explanation.missingEvidence.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>
          ) : (
            <p>None identified.</p>
          )}
        </section>
      </div>
      <div className="action-row">
        {!detail && (
          <Link className="btn" to={"/app/matches/" + encodeURIComponent(m.id)}>
            <GitCompareArrows size={16} />
            Compare reports
          </Link>
        )}
        {m.status === "closed" ? (
          <Status>Match resolved</Status>
        ) : (
          <button
            className="btn primary"
            disabled={action.pending}
            onClick={() =>
              action.run(
                (s) => post<OwnershipClaim>("/claims", { matchId: m.id }, s),
                (c) => nav("/app/claims/" + encodeURIComponent(c.id)),
              )
            }
          >
            <ShieldCheck size={16} />
            Verify ownership
          </button>
        )}
      </div>
      {action.error && <Problem error={new Error(action.error)} />}
    </article>
  );
}
export default function Matches() {
  const loc = useLocation(),
    id = loc.pathname.split("/")[3];
  const [filters, setFilters] = useState({
      strength: "",
      category: "",
      date: "",
      status: "",
    }),
    [page, setPage] = useState(1);
  const change = (k: keyof typeof filters, v: string) => {
    setFilters((old) => ({ ...old, [k]: v }));
    setPage(1);
  };
  const list = useResource<Page<Match>>(
    id
      ? null
      : "/matches?" + new URLSearchParams({ ...filters, page: String(page) }),
  );
  const one = useResource<Match>(id ? "/matches/" + id : null);
  return (
    <>
      <PageTitle
        title={id ? "Detailed comparison" : "AI matches"}
        subtitle="Scores measure heuristic similarity across four signals. Ownership requires private verification."
      />
      {id ? (
        <>
          <Link className="text-link" to="/app/matches">
            All matches
          </Link>
          <Resource state={one}>{(m) => <Comparison m={m} detail />}</Resource>
        </>
      ) : (
        <>
          <div className="filters">
            {(["strength", "category", "status"] as const).map((k) => (
              <label key={k}>
                {pretty(k)}
                <select
                  value={filters[k]}
                  onChange={(e) => change(k, e.target.value)}
                >
                  <option value="">
                    All{" "}
                    {k === "category"
                      ? "categories"
                      : k === "strength"
                        ? "strengths"
                        : "statuses"}
                  </option>
                  {(k === "category"
                    ? categories
                    : k === "strength"
                      ? ["strong", "potential", "weak"]
                      : ["open", "under_review", "closed"]
                  ).map((v) => (
                    <option value={v} key={v}>
                      {pretty(v)}
                    </option>
                  ))}
                </select>
              </label>
            ))}
            <label>
              Match date
              <input
                type="date"
                value={filters.date}
                onChange={(e) => change("date", e.target.value)}
              />
            </label>
          </div>
          <Resource state={list}>
            {(d) =>
              d.items.length ? (
                <>
                  {d.items.map((m) => (
                    <Comparison m={m} key={m.id} detail={false} />
                  ))}
                  <Pager
                    page={page}
                    size={d.pageSize}
                    total={d.total}
                    onChange={setPage}
                  />
                </>
              ) : (
                <Empty title="No matches for these filters">
                  Matches appear when the service identifies similar reports.
                </Empty>
              )
            }
          </Resource>
        </>
      )}
    </>
  );
}
