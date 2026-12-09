import { useState } from "react";
import { useResource, useAction } from "../api/hooks";
import { request } from "../api/client";
import type { Settings } from "../api/models";
import { PageTitle, Resource, Problem, ThemeToggle } from "../components/ui";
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
export default function Preferences() {
  const state = useResource<Settings>("/settings");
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
    </>
  );
}
