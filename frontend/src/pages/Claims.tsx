import { useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { Fingerprint, LockKeyhole } from "lucide-react";
import { type OwnershipClaim, type Page } from "../api/models";
import { useAction, useResource } from "../api/hooks";
import { post } from "../api/client";
import {
  PageTitle,
  Status,
  Resource,
  Empty,
  Upload,
  Problem,
  dateText,
  pretty,
  Pager,
} from "../components/ui";
function ClaimForm({
  claim,
  onSent,
}: {
  claim: OwnershipClaim;
  onSent: () => void;
}) {
  const [answered, setAnswered] = useState<string[]>([]),
    [proof, setProof] = useState<File | null>(null);
  const action = useAction();
  return (
    <article className="panel form-panel">
      <div className="tag-row">
        <Fingerprint size={19} />
        <Status>{pretty(claim.status)}</Status>
      </div>
      <h2>{claim.itemName}</h2>
      <p>Last updated {dateText(claim.updatedAt)}</p>
      {claim.status === "pending" || claim.status === "needs_more_info" ? (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const form = new FormData(e.currentTarget);
            if (proof) form.set("proof", proof);
            void action.run(
              (s) =>
                post<OwnershipClaim>(
                  "/claims/" + encodeURIComponent(claim.id) + "/submit",
                  form,
                  s,
                ),
              onSent,
            );
          }}
        >
          {claim.adaptiveNotice && (
            <div className="nested-panel" role="status">
              <p>
                <b>Additional evidence requested</b> · {claim.adaptiveNotice}
              </p>
              <small>
                Attempt {(claim.attemptCount ?? 0) + 1} of{" "}
                {claim.maxAttempts ?? 3}
              </small>
            </div>
          )}
          <div className="privacy-note">
            <LockKeyhole size={18} />
            <p>
              Answer each review question privately. Submit your answers
              together with any supporting proof.
            </p>
          </div>
          {claim.questions.length ? (
            <>
              <label className="progress-label">
                Verification progress · {answered.length} of{" "}
                {claim.questions.length} answered
                <progress
                  value={answered.length}
                  max={claim.questions.length}
                />
              </label>
              {claim.questions.map((q, i) => (
                <label key={q.id} className="question">
                  {i + 1}. {q.prompt}
                  <textarea
                    autoComplete="off"
                    required
                    minLength={1}
                    maxLength={2000}
                    name={"answer." + q.id}
                    rows={3}
                    onChange={(e) => {
                      const filled = !!e.target.value.trim();
                      setAnswered((keys) =>
                        filled
                          ? [...new Set([...keys, q.id])]
                          : keys.filter((k) => k !== q.id),
                      );
                    }}
                  />
                </label>
              ))}
              <Upload
                label="Optional private proof"
                file={proof}
                onChange={setProof}
              />
              <button
                className="btn primary"
                disabled={
                  action.pending || answered.length !== claim.questions.length
                }
              >
                {action.pending ? "Submitting…" : "Submit for review"}
              </button>
            </>
          ) : (
            <Empty title="Questions are being prepared">
              Refresh the claim when its questions are available.
            </Empty>
          )}
          {action.error && <Problem error={new Error(action.error)} />}
        </form>
      ) : (
        <div className="nested-panel" role="status">
          <h3>Claim review status</h3>
          <p>
            {
              {
                submitted: "Your answers have been submitted.",
                under_review: "A reviewer is assessing your claim.",
                approved: "Your claim has been approved.",
                rejected: "Your claim was rejected.",
              }[claim.status]
            }
          </p>
          {claim.status === "approved" && (
            <Link className="text-link" to="/app/recoveries">
              View recovery tracking
            </Link>
          )}
        </div>
      )}
      <button className="btn small" onClick={onSent} disabled={action.pending}>
        Refresh claim
      </button>
    </article>
  );
}
export default function Claims() {
  const id = useLocation().pathname.split("/")[3];
  const [page, setPage] = useState(1);
  const list = useResource<Page<OwnershipClaim>>(
      id ? null : "/claims?page=" + page,
    ),
    one = useResource<OwnershipClaim>(id ? "/claims/" + id : null);
  return (
    <>
      <PageTitle
        title="Ownership verification"
        subtitle="Review your private claims and submit evidence for a possible match."
      />
      {id ? (
        <Resource state={one}>
          {(c) => (
            <ClaimForm
              key={`${c.id}-${c.updatedAt}`}
              claim={c}
              onSent={one.reload}
            />
          )}
        </Resource>
      ) : (
        <Resource state={list}>
          {(d) =>
            d.items.length ? (
              <>
                <section className="panel">
                  {d.items.map((c) => (
                    <Link
                      className="list-link"
                      key={c.id}
                      to={"/app/claims/" + encodeURIComponent(c.id)}
                    >
                      <b>{c.itemName}</b>
                      <Status>{pretty(c.status)}</Status>
                      <small>{dateText(c.updatedAt)}</small>
                    </Link>
                  ))}
                </section>
                <Pager
                  page={page}
                  total={d.total}
                  size={d.pageSize}
                  onChange={setPage}
                />
              </>
            ) : (
              <Empty title="No ownership claims yet">
                <Link className="text-link" to="/app/matches">
                  Open a match to start verification.
                </Link>
              </Empty>
            )
          }
        </Resource>
      )}
    </>
  );
}
