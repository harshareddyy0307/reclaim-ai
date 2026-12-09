import { lazy, Suspense, useState, useEffect, type ReactNode } from "react";
import {
  Link,
  NavLink,
  Route,
  Routes,
  useLocation,
  useNavigate,
} from "react-router-dom";
import {
  LayoutDashboard,
  FolderSearch,
  PackagePlus,
  Search,
  GitCompareArrows,
  Files,
  Bell,
  Fingerprint,
  PackageCheck,
  Workflow,
  Settings,
  LogOut,
  Menu,
  X,
  ShieldCheck,
  ClipboardList,
  ChartColumn,
  Scale,
  TriangleAlert,
  Clock3,
} from "lucide-react";
import { useAction, useResource } from "../api/hooks";
import { ApiError, post } from "../api/client";
import type { User } from "../api/models";
import {
  languages,
  setAppLanguage,
  useLanguage,
  type AppLanguage,
} from "../i18n";
import { Brand, ThemeToggle, Problem, Loading } from "../components/ui";
const Dashboard = lazy(() => import("./Dashboard")),
  ReportForm = lazy(() => import("./ReportForm")),
  Browse = lazy(() => import("./Browse")),
  Matches = lazy(() => import("./Matches")),
  Claims = lazy(() => import("./Claims")),
  Notifications = lazy(() => import("./Notifications")),
  Recoveries = lazy(() => import("./Recoveries")),
  Agents = lazy(() => import("./Agents")),
  Preferences = lazy(() => import("./Settings"));
const memberNav = [
  ["Overview", "/app", LayoutDashboard],
  ["Report Lost Item", "/app/report/lost", FolderSearch],
  ["Report Found Item", "/app/report/found", PackagePlus],
  ["Browse Items", "/app/browse", Search],
  ["AI Matches", "/app/matches", GitCompareArrows],
  ["My Reports", "/app/reports", Files],
  ["Notifications", "/app/notifications", Bell],
  ["Ownership Verification", "/app/claims", Fingerprint],
  ["Recovery Tracking", "/app/recoveries", PackageCheck],
  ["Agent Activity", "/app/agents", Workflow],
  ["Settings", "/app/settings", Settings],
] as const;
const adminNav = [
  ["Reports overview", "/admin", LayoutDashboard],
  ["Report management", "/admin/reports", Files],
  ["Match review", "/admin/matches", GitCompareArrows],
  ["Ownership claims", "/admin/claims", Fingerprint],
  ["Suspicious claims", "/admin/suspicious", TriangleAlert],
  ["Recovery approvals", "/admin/recoveries", PackageCheck],
  ["Disputes", "/admin/disputes", Scale],
  ["Agent logs", "/admin/executions", ClipboardList],
  ["Analytics", "/admin/analytics", ChartColumn],
  ["Locations & policy", "/admin/locations", ShieldCheck],
  ["Feedback intelligence", "/admin/feedback", GitCompareArrows],
  ["Quality centre", "/admin/quality", Workflow],
] as const;
function Frame({
  user,
  admin,
  children,
}: {
  user: User;
  admin: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const navigate = useNavigate(),
    action = useAction();
  const loc = useLocation();
  const lang = useLanguage();
  const items = admin ? adminNav : memberNav;
  const unread = useResource<{ unread: number }>(
    admin ? null : "/notifications/unread-count",
  );
  const reloadUnread = unread.reload;
  useEffect(() => {
    reloadUnread();
    window.addEventListener("reclaim-notifications-change", reloadUnread);
    return () =>
      window.removeEventListener("reclaim-notifications-change", reloadUnread);
  }, [loc.pathname, reloadUnread]);
  return (
    <div className="shell">
      <header className="mobile-head">
        <Brand />
        <button
          aria-expanded={open}
          aria-controls="sidebar"
          className="icon-button"
          aria-label="Toggle workspace navigation"
          onClick={() => setOpen(!open)}
        >
          {open ? <X /> : <Menu />}
        </button>
      </header>
      <aside id="sidebar" className={"sidebar " + (open ? "shown" : "")}>
        <Brand />
        <div className="side-group">
          {admin ? "Administration" : "Your workspace"}
        </div>
        <nav
          aria-label={
            admin ? "Administrator navigation" : "Workspace navigation"
          }
          className="side-nav"
        >
          {items.map(([label, path, Icon]) => (
            <NavLink
              key={path}
              to={path}
              end={path === "/app" || path === "/admin"}
              onClick={() => setOpen(false)}
            >
              <Icon size={17} />
              {label}
              {label === "Notifications" && !!unread.data?.unread && (
                <span
                  className="unread"
                  aria-label={unread.data.unread + " unread"}
                >
                  {unread.data.unread}
                </span>
              )}
            </NavLink>
          ))}
        </nav>
        <div className="side-bottom">
          {user.role === "admin" && (
            <Link to={admin ? "/app" : "/admin"}>
              <ShieldCheck size={16} />
              {admin ? "Member workspace" : "Administration"}
            </Link>
          )}
          <button
            disabled={action.pending}
            onClick={() =>
              action.run(
                (s) => post("/auth/logout", undefined, s),
                () => navigate("/signin", { replace: true }),
              )
            }
          >
            <LogOut size={16} />
            Logout
          </button>
          {action.error && <Problem error={new Error(action.error)} />}
        </div>
      </aside>
      <div className="work-body">
        <header className="work-head">
          <span>
            <Clock3 size={15} />
            {admin ? "Administration" : "Investigation workspace"}
          </span>
          <div>
            <select
              aria-label="Interface language"
              value={lang}
              onChange={(e) => setAppLanguage(e.target.value as AppLanguage)}
              style={{
                minHeight: "34px",
                padding: "4px 8px",
                borderRadius: "6px",
              }}
            >
              {languages.map((l) => (
                <option key={l.id} value={l.id}>
                  {l.label}
                </option>
              ))}
            </select>
            <ThemeToggle />
            <span className="avatar" aria-hidden="true">
              {user.name.charAt(0)}
            </span>
            <span>{user.name}</span>
          </div>
        </header>
        <main className="work-main" id="main-content" tabIndex={-1}>
          <Suspense fallback={<Loading />}>{children}</Suspense>
        </main>
      </div>
    </div>
  );
}
export function Gate({
  admin = false,
  children,
}: {
  admin?: boolean;
  children: (u: User) => ReactNode;
}) {
  const session = useResource<User>("/auth/me");
  const loc = useLocation();
  if (!session.data) {
    const required =
      session.error instanceof ApiError && session.error.status === 401;
    return (
      <main id="main-content" tabIndex={-1} className="auth-area">
        <section className="panel auth-panel">
          <Brand />
          {session.loading ? (
            <Loading />
          ) : (
            <>
              <h1>
                {required
                  ? "Sign in to your workspace"
                  : "Workspace unavailable"}
              </h1>
              {required ? (
                <p>
                  Your reports and private recovery details require a signed-in
                  session.
                </p>
              ) : (
                <Problem error={session.error} retry={session.reload} />
              )}
              <Link
                className="btn primary"
                to={
                  "/signin?next=" +
                  encodeURIComponent(loc.pathname + loc.search)
                }
              >
                Sign In
              </Link>
              <Link to="/">Back to home</Link>
            </>
          )}
        </section>
      </main>
    );
  }
  if (admin && session.data.role !== "admin")
    return (
      <main id="main-content" className="auth-area">
        <div className="panel">
          <h1>Administrator access required</h1>
          <Link className="text-link" to="/app">
            Return to your workspace
          </Link>
        </div>
      </main>
    );
  return (
    <Frame admin={admin} user={session.data}>
      {children(session.data)}
    </Frame>
  );
}
export default function Workspace() {
  return (
    <Gate>
      {(user) => (
        <Routes>
          <Route index element={<Dashboard user={user} />} />
          <Route
            path="report/lost"
            element={<ReportForm key="lost" kind="lost" />}
          />
          <Route
            path="report/found"
            element={<ReportForm key="found" kind="found" />}
          />
          <Route path="browse" element={<Browse />} />
          <Route path="reports" element={<Browse mine />} />
          <Route path="reports/:id" element={<Browse detail />} />
          <Route path="matches/*" element={<Matches />} />
          <Route path="claims/*" element={<Claims />} />
          <Route path="notifications" element={<Notifications />} />
          <Route path="recoveries" element={<Recoveries />} />
          <Route path="agents" element={<Agents />} />
          <Route path="settings" element={<Preferences />} />
          <Route
            path="*"
            element={
              <>
                <h1>Page not found</h1>
                <Link to="/app">Back to overview</Link>
              </>
            }
          />
        </Routes>
      )}
    </Gate>
  );
}
