import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useResource, useAction } from "../api/hooks";
import { post, request } from "../api/client";
import type { PrivacyStatus, Settings } from "../api/models";
import {
  PageTitle,
  Resource,
  Problem,
  ThemeToggle,
  Dialog,
  dateText,
} from "../components/ui";

function Form({ initial }: { initial: Settings }) {
  const [values, setValues] = useState(initial),
    [saved, setSaved] = useState(false);
  const action = useAction();
  return (
    <form
      className="panel"
      onSubmit={(e) => {
        e.preventDefault();
        void action.run(
          (s) =>
            request<Settings>("/settings", {
              method: "PATCH",
              body: JSON.stringify(values),
              signal: s,
            }),
          (data) => {
            setValues(data);
            setSaved(true);
          },
        );
      }}
    >
      <h2>Notification preferences</h2>
      {(["matchAlerts", "recoveryAlerts"] as const).map((k) => (
        <label className="check-field" key={k}>
          <input
            type="checkbox"
            checked={values[k]}
            onChange={(e) => {
              setSaved(false);
              setValues({ ...values, [k]: e.target.checked });
            }}
          />
          {k === "matchAlerts" ? "Match alerts" : "Recovery updates"}
        </label>
      ))}
      <button className="btn primary" disabled={action.pending}>
        Save preferences
      </button>
      {saved && <p role="status">Preferences saved.</p>}
      {action.error && <Problem error={new Error(action.error)} />}
    </form>
  );
}

function PrivacyPanel({
  status,
  onUpdated,
}: {
  status: PrivacyStatus;
  onUpdated: () => void;
}) {
  const navigate = useNavigate();
  const consentAct = useAction();
  const exportAct = useAction();
  const deleteAct = useAction();
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [confirmText, setConfirmText] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [notice, setNotice] = useState("");

  function downloadExport(data: unknown) {
    const blob = new Blob([JSON.stringify(data, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "reclaimai-personal-data.json";
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <section className="panel">
      <h2>Organization &amp; privacy</h2>
      <dl className="facts">
        <div>
          <dt>Organization</dt>
          <dd>{status.orgName}</dd>
        </div>
        <div>
          <dt>Data retention period</dt>
          <dd>{status.retentionDays} days</dd>
        </div>
        <div>
          <dt>Privacy notice version</dt>
          <dd>{status.policyVersion}</dd>
        </div>
        <div>
          <dt>Consent status</dt>
          <dd>
            {status.consentedAt
              ? `Accepted (${status.consentedVersion}) · ${dateText(status.consentedAt)}`
              : "Pending consent"}
          </dd>
        </div>
      </dl>
      <div className="action-row">
        {status.consentedVersion !== status.policyVersion && (
          <button
            type="button"
            className="btn primary"
            disabled={consentAct.pending}
            onClick={() =>
              consentAct.run(
                (s) =>
                  post<PrivacyStatus>(
                    "/privacy/consent",
                    { accepted: true, version: status.policyVersion },
                    s,
                  ),
                () => {
                  setNotice("Privacy consent recorded.");
                  onUpdated();
                },
              )
            }
          >
            Accept privacy policy
          </button>
        )}
        <button
          type="button"
          className="btn"
          disabled={exportAct.pending}
          onClick={() =>
            exportAct.run(
              (s) => request("/privacy/export", { signal: s }),
              (data) => {
                downloadExport(data);
                setNotice("Personal data export downloaded.");
              },
            )
          }
        >
          Export my data
        </button>
        <button
          type="button"
          className="btn"
          onClick={() => {
            setConfirmText("");
            setConfirmPassword("");
            setConfirmOpen(true);
          }}
        >
          Delete account &amp; data
        </button>
      </div>
      {notice && <p role="status">{notice}</p>}
      {consentAct.error && <Problem error={new Error(consentAct.error)} />}
      {exportAct.error && <Problem error={new Error(exportAct.error)} />}
      {confirmOpen && (
        <Dialog
          title="Delete account and personal data"
          onClose={() => {
            if (!deleteAct.pending) setConfirmOpen(false);
          }}
        >
          <p>
            This permanently deletes your account, sessions, notifications,
            reports, and uploaded evidence. Type <strong>DELETE</strong> to
            confirm.
          </p>
          <label>
            Confirmation *
            <input
              type="text"
              autoComplete="off"
              value={confirmText}
              onChange={(e) => setConfirmText(e.target.value)}
              placeholder="DELETE"
            />
          </label>
          <label>
            Current password (optional)
            <input
              type="password"
              autoComplete="current-password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              placeholder="Enter password to verify local account"
            />
          </label>
          {deleteAct.error && <Problem error={new Error(deleteAct.error)} />}
          <div className="action-row">
            <button
              type="button"
              className="btn"
              disabled={deleteAct.pending}
              onClick={() => setConfirmOpen(false)}
            >
              Cancel
            </button>
            <button
              type="button"
              className="btn primary"
              disabled={
                deleteAct.pending ||
                confirmText.trim().toUpperCase() !== "DELETE"
              }
              onClick={() =>
                deleteAct.run(
                  (s) =>
                    post(
                      "/privacy/delete-account",
                      confirmPassword
                        ? {
                            confirmation: confirmText.trim(),
                            password: confirmPassword,
                          }
                        : { confirmation: confirmText.trim() },
                      s,
                    ),
                  () => navigate("/signin", { replace: true }),
                )
              }
            >
              {deleteAct.pending ? "Deleting…" : "Confirm deletion"}
            </button>
          </div>
        </Dialog>
      )}
    </section>
  );
}

export default function Preferences() {
  const state = useResource<Settings>("/settings");
  const privacy = useResource<PrivacyStatus>("/privacy/status");
  return (
    <>
      <PageTitle title="Settings" />
      <section className="panel">
        <h2>Appearance</h2>
        <div className="tag-row">
          Switch light or dark theme <ThemeToggle />
        </div>
      </section>
      <Resource state={state}>{(d) => <Form initial={d} />}</Resource>
      {!privacy.error && privacy.data && (
        <PrivacyPanel status={privacy.data} onUpdated={privacy.reload} />
      )}
    </>
  );
}
