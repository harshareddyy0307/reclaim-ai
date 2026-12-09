import { useState } from "react";
import { agentNames, type AgentExecution, type Page } from "../api/models";
import { useResource } from "../api/hooks";
import {
  PageTitle,
  Resource,
  Empty,
  Pager,
  Status,
  dateText,
  pretty,
} from "../components/ui";
import { agentIcons, agentDescriptions } from "../components/agents";
export default function Agents() {
  const [selected, setSelected] = useState(0),
    [page, setPage] = useState(1),
    [workflow, setWorkflow] = useState("");
  const state = useResource<Page<AgentExecution>>(
    "/agents/executions?" +
      new URLSearchParams({
        agent: agentNames[selected],
        workflowId: workflow,
        page: String(page),
      }),
  );
  const summary = useResource<{
    workflowIds: string[];
    agents: {
      name: string;
      status: string;
      task: string;
      successful: number;
      failed: number;
    }[];
    progress: number | null;
  }>("/agents/summary?workflowId=" + encodeURIComponent(workflow));
  const Icon = agentIcons[selected];
  return (
    <>
      <PageTitle
        title="Agent activity centre"
        subtitle="Inspect coordinated investigations and the execution events behind each step."
        action={
          <button
            className="btn small"
            onClick={() => {
              state.reload();
              summary.reload();
            }}
          >
            Refresh activity
          </button>
        }
      />
      <Resource state={summary}>
        {(d) => (
          <>
            <label className="compact-field">
              Workflow
              <select
                value={workflow}
                onChange={(e) => {
                  setWorkflow(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">All workflows</option>
                {d.workflowIds.map((w) => (
                  <option key={w}>{w}</option>
                ))}
              </select>
            </label>
            <section className="panel">
              <h2>Investigation workflow</h2>
              <p>Select an agent to inspect its execution history.</p>
              <ol className="workflow-graph">
                {agentNames.map((name, i) => {
                  const I = agentIcons[i];
                  const a = d.agents.find((x) => x.name === name);
                  return (
                    <li key={name}>
                      <button
                        aria-pressed={selected === i}
                        onClick={() => {
                          setSelected(i);
                          setPage(1);
                        }}
                      >
                        <div className="workflow-node-top">
                          <I size={21} />
                          <span>0{i + 1}</span>
                        </div>
                        <span>{name}</span>
                        <small>{pretty(a?.status || "No events")}</small>
                      </button>
                    </li>
                  );
                })}
              </ol>
              {d.progress !== null && (
                <label className="progress-label">
                  Workflow progress · {d.progress}%
                  <progress value={d.progress} max={100} />
                </label>
              )}
            </section>
            <section className="panel">
              <div className="tag-row">
                <Icon />
                <h2>{agentNames[selected]}</h2>
              </div>
              <p>{agentDescriptions[selected]}</p>
              {d.agents
                .filter((a) => a.name === agentNames[selected])
                .map((a) => (
                  <dl className="facts" key={a.name}>
                    <div>
                      <dt>Current task</dt>
                      <dd>{a.task || "Idle"}</dd>
                    </div>
                    <div>
                      <dt>Successful operations</dt>
                      <dd>{a.successful}</dd>
                    </div>
                    <div>
                      <dt>Failed operations</dt>
                      <dd>{a.failed}</dd>
                    </div>
                  </dl>
                ))}
            </section>
          </>
        )}
      </Resource>
      <section className="panel">
        <h2>Execution history</h2>
        <Resource state={state}>
          {(d) =>
            d.items.length ? (
              <>
                <ul className="execution-list">
                  {d.items.map((e) => (
                    <li key={e.id}>
                      <div className="tag-row">
                        <Status>{pretty(e.status)}</Status>
                        <small>
                          {e.workflowId} · {dateText(e.startedAt)}
                        </small>
                      </div>
                      <b>{e.task}</b>
                      <p>
                        Duration ·{" "}
                        {e.durationMs === null
                          ? "Awaiting duration"
                          : e.durationMs + " ms"}{" "}
                        &nbsp; Progress · {e.progress}% &nbsp; Retry ·{" "}
                        {e.retryStatus}
                      </p>
                    </li>
                  ))}
                </ul>
                <Pager
                  page={page}
                  total={d.total}
                  size={d.pageSize}
                  onChange={setPage}
                />
              </>
            ) : (
              <Empty title="No execution events for this agent" />
            )
          }
        </Resource>
      </section>
    </>
  );
}
