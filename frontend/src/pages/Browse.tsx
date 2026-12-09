import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Search, MapPin, Clock3 } from "lucide-react";
import { useResource } from "../api/hooks";
import { type Page, type PublicReport, categories } from "../api/models";
import {
  PageTitle,
  Resource,
  Empty,
  Pager,
  ReportImage,
  Status,
  Dialog,
  pretty,
  dateText,
} from "../components/ui";
export function ReportDetails({ report: r }: { report: PublicReport }) {
  return (
    <div className="report-details">
      <ReportImage report={r} />
      <div className="tag-row">
        <Status>{pretty(r.kind)}</Status>
        <Status>{r.status}</Status>
      </div>
      <p>{r.description}</p>
      <dl className="facts">
        {Object.entries({
          Category: r.category,
          Brand: r.brand,
          Colour: r.colour,
          Campus: r.campus,
          Building: r.building,
          Location: r.location,
          Date: r.date,
          Time: r.time,
        }).map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v || "Unspecified"}</dd>
          </div>
        ))}
      </dl>
      {r.timeline.length > 0 && (
        <ol className="timeline">
          {r.timeline.map((e, i) => (
            <li key={i}>
              {e.label}
              <small>{dateText(e.at)}</small>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
export default function Browse({
  mine = false,
  detail = false,
}: {
  mine?: boolean;
  detail?: boolean;
}) {
  const { id = "" } = useParams();
  const [q, setQ] = useState(""),
    [applied, setApplied] = useState(""),
    [kind, setKind] = useState(""),
    [cat, setCat] = useState(""),
    [page, setPage] = useState(1),
    [selected, setSelected] = useState<PublicReport | null>(null);
  const query = new URLSearchParams({
    q: applied,
    kind,
    category: cat,
    page: String(page),
    scope: mine ? "mine" : "public",
  });
  const list = useResource<Page<PublicReport>>(
    detail ? null : "/reports?" + query,
  );
  const record = useResource<PublicReport>(
    detail ? "/reports/" + encodeURIComponent(id) : null,
  );
  if (detail)
    return (
      <Resource state={record}>
        {(r) => (
          <>
            <PageTitle title={r.name} subtitle="Report details" />
            <section className="panel">
              <ReportDetails report={r} />
            </section>
            <Link className="text-link" to="/app/reports">
              Back to my reports
            </Link>
          </>
        )}
      </Resource>
    );
  return (
    <>
      <PageTitle
        title={mine ? "My reports" : "Browse items"}
        subtitle={
          mine
            ? "Track the reports you have submitted."
            : "Search public lost and found reports by item, category or location."
        }
      />
      <form
        className="filters"
        onSubmit={(e) => {
          e.preventDefault();
          setApplied(q.trim());
          setPage(1);
        }}
      >
        <label>
          Search reports
          <input
            type="search"
            placeholder="Item or location"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </label>
        <label>
          Report type
          <select
            value={kind}
            onChange={(e) => {
              setKind(e.target.value);
              setPage(1);
            }}
          >
            <option value="">All reports</option>
            <option value="lost">Lost</option>
            <option value="found">Found</option>
          </select>
        </label>
        <label>
          Category
          <select
            value={cat}
            onChange={(e) => {
              setCat(e.target.value);
              setPage(1);
            }}
          >
            <option value="">All categories</option>
            {categories.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
        </label>
        <button className="btn" type="submit">
          <Search size={16} />
          Search
        </button>
      </form>
      <Resource state={list}>
        {(d) =>
          d.items.length ? (
            <>
              <div className="report-grid">
                {d.items.map((r) => (
                  <article className="panel item" key={r.id}>
                    <ReportImage report={r} />
                    <div>
                      <div className="tag-row">
                        <Status>{pretty(r.kind)}</Status>
                        <span>{r.category}</span>
                      </div>
                      <h2>{r.name}</h2>
                      <p>
                        <MapPin size={14} />
                        {r.campus} · {r.building}
                      </p>
                      <p>
                        <Clock3 size={14} />
                        {r.date}
                      </p>
                      <button
                        className="btn small"
                        onClick={() => setSelected(r)}
                      >
                        View report
                      </button>
                    </div>
                  </article>
                ))}
              </div>
              <Pager
                page={page}
                total={d.total}
                size={d.pageSize}
                onChange={setPage}
              />
            </>
          ) : (
            <Empty title="No reports found">
              {mine
                ? "Submit a report to start tracking it."
                : "Try a different search or category."}
            </Empty>
          )
        }
      </Resource>
      {selected && (
        <Dialog title={selected.name} onClose={() => setSelected(null)}>
          <ReportDetails report={selected} />
        </Dialog>
      )}
    </>
  );
}
