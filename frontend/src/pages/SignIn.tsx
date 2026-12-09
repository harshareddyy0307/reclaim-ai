import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Fingerprint, LockKeyhole } from "lucide-react";
import { authUrl, demo, post } from "../api/client";
import { useAction } from "../api/hooks";
import PublicHeader from "../components/PublicHeader";
import { Problem } from "../components/ui";
export default function SignIn() {
  const [params] = useSearchParams();
  const next = params.get("next") || "/app";
  const target = /^\/(app|admin)(\/|$)/.test(next) ? next : "/app";
  const navigate = useNavigate();
  const action = useAction();
  const [role, setRole] = useState("user");
  return (
    <>
      <PublicHeader />
      <main id="main-content" tabIndex={-1} className="auth-area">
        <section className="panel auth-panel">
          <div className="orb">
            <Fingerprint size={40} />
          </div>
          <h1>Sign in to ReclaimAI</h1>
          <p>
            Access your reports, review possible matches and coordinate your
            recovery.
          </p>
          {demo ? (
            <>
              <label>
                Development session
                <select value={role} onChange={(e) => setRole(e.target.value)}>
                  <option value="user">Demo member</option>
                  <option value="admin">Demo administrator</option>
                </select>
              </label>
              <button
                className="btn primary"
                disabled={action.pending}
                onClick={() =>
                  action.run(
                    (signal) => post("/auth/demo", { role }, signal),
                    () =>
                      navigate(role === "admin" ? "/admin" : target, {
                        replace: true,
                      }),
                  )
                }
              >
                Open demo workspace
              </button>
            </>
          ) : (
            <a className="btn primary" href={authUrl(target)}>
              <LockKeyhole size={16} />
              Continue to secure sign-in
            </a>
          )}
          {action.error && <Problem error={new Error(action.error)} />}
          <Link className="text-link" to="/browse">
            Browse public reports
          </Link>
        </section>
      </main>
    </>
  );
}
