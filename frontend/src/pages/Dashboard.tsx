import { Link } from "react-router-dom";
import {
  FolderSearch,
  GitCompareArrows,
  Fingerprint,
  PackageCheck,
  Plus,
} from "lucide-react";
import { useResource } from "../api/hooks";
import type { Dashboard as DashboardData, User } from "../api/models";
import { dateText, Empty, PageTitle, Resource, Status } from "../components/ui";
export default function Dashboard({ user }: { user: User }) {
  const state = useResource<DashboardData>("/dashboard");
  return (
    <>
      <PageTitle
        title={"Welcome back, " + user.name.split(" ")[0]}
        subtitle="Your lost and found investigations at a glance."
      />
      <div className="action-row">
        <Link to="/app/report/lost" className="btn primary">
          <Plus size={16} />
          Report Lost Item
        </Link>
        <Link to="/app/report/found" className="btn">
          <Plus size={16} />
          Report Found Item
        </Link>
      </div>
      <Resource state={state}>
        {(d) => (
          <>
            <div className="stat-grid">
              {(
                [
                  [
                    "Active reports",
                    d.statistics.activeReports,
                    FolderSearch,
                    "reports",
                  ],
                  [
                    "Potential matches",
                    d.statistics.potentialMatches,
                    GitCompareArrows,
                    "matches",
                  ],
                  [
                    "Pending verification",
                    d.statistics.pendingVerification,
                    Fingerprint,
                    "claims",
                  ],
                  [
                    "Recovered items",
                    d.statistics.recoveredItems,
                    PackageCheck,
                    "recoveries",
                  ],
                ] as const
              ).map(([label, val, Icon, path]) => (
                <Link to={"/app/" + path} key={label} className="stat">
                  <Icon size={20} />
                  <strong>{val}</strong>
                  <span>{label}</span>
                </Link>
              ))}
            </div>
            <div className="two-grid">
              <section className="panel">
                <h2>Recent activity</h2>
                {d.activity.length ? (
                  <ol className="timeline">
                    {d.activity.map((e, i) => (
                      <li key={i}>
                        <b>{e.label}</b>
                        <small>{dateText(e.at)}</small>
                      </li>
                    ))}
                  </ol>
                ) : (
                  <Empty title="No recent activity" />
                )}
              </section>
              <section className="panel">
                <h2>Match notifications</h2>
                {d.notifications.length ? (
                  d.notifications.map((n) => (
                    <Link
                      className="list-link"
                      key={n.id}
                      to="/app/notifications"
                    >
                      <b>{n.title}</b>
                      <small>{dateText(n.at)}</small>
                    </Link>
                  ))
                ) : (
                  <Empty title="No match notifications" />
                )}
              </section>
            </div>
            <section className="panel">
              <h2>Report status timeline</h2>
              {d.reports.length ? (
                d.reports.map((r) => (
                  <article className="report-history" key={r.id}>
                    <Link
                      className="text-link"
                      to={"/app/reports/" + encodeURIComponent(r.id)}
                    >
                      {r.name}
                    </Link>{" "}
                    <Status>{r.status}</Status>
                    <ol className="timeline">
                      {r.timeline.map((e, i) => (
                        <li key={i}>
                          {e.label}
                          <small>{dateText(e.at)}</small>
                        </li>
                      ))}
                    </ol>
                  </article>
                ))
              ) : (
                <Empty title="Your first report will appear here" />
              )}
            </section>
          </>
        )}
      </Resource>
    </>
  );
}
