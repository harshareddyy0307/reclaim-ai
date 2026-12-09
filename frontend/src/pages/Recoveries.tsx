import { useState } from "react";
import { Check, Clock3, LockKeyhole } from "lucide-react";
import { recoverySteps, type Recovery, type Page } from "../api/models";
import { useResource } from "../api/hooks";
import {
  PageTitle,
  Resource,
  Empty,
  Pager,
  Status,
  dateText,
} from "../components/ui";
export default function Recoveries() {
  const [page, setPage] = useState(1);
  const state = useResource<Page<Recovery>>("/recoveries?page=" + page);
  return (
    <>
      <PageTitle
        title="Recovery tracking"
        subtitle="Follow verified handovers from the initial report to collection."
        action={
          <button className="btn small" onClick={state.reload}>
            Refresh status
          </button>
        }
      />
      <Resource state={state}>
        {(d) =>
          d.items.length ? (
            <>
              {d.items.map((r) => (
                <article className="panel" key={r.id}>
                  <div className="tag-row">
                    <Status>{r.collectionStatus}</Status>
                  </div>
                  <h2>{r.itemName}</h2>
                  <ol className="recovery-timeline">
                    {recoverySteps.map((step) => {
                      const event = r.events.find((e) => e.label === step);
                      return (
                        <li key={step} className={event ? "done" : ""}>
                          {event ? <Check size={18} /> : <Clock3 size={18} />}
                          <div>
                            <b>{step}</b>
                            <small>
                              {event ? dateText(event.at) : "Awaiting event"}
                            </small>
                          </div>
                        </li>
                      );
                    })}
                  </ol>
                  {r.handover && (
                    <section className="nested-panel">
                      <h3>
                        <LockKeyhole size={17} /> Authorized handover
                      </h3>
                      <p>{r.handover.instructions}</p>
                      <dl className="facts">
                        <div>
                          <dt>Collection code</dt>
                          <dd>
                            <code>{r.handover.code}</code>
                          </dd>
                        </div>
                        <div>
                          <dt>Expires</dt>
                          <dd>{dateText(r.handover.expiresAt)}</dd>
                        </div>
                      </dl>
                    </section>
                  )}
                </article>
              ))}
              <Pager
                page={page}
                total={d.total}
                size={d.pageSize}
                onChange={setPage}
              />
            </>
          ) : (
            <Empty title="No recoveries to track">
              A recovery appears when the service opens a handover workflow.
            </Empty>
          )
        }
      </Resource>
    </>
  );
}
