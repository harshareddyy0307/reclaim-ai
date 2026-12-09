import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { Check, CheckCircle2, LockKeyhole, ScanEye } from "lucide-react";
import {
  categories,
  type PublicReport,
  type ReportKind,
  type ImageAnalysis,
} from "../api/models";
import { request, post } from "../api/client";
import { useAction } from "../api/hooks";
import { PageTitle, Problem, Upload, pretty } from "../components/ui";
const steps = [
  "Item details",
  "Location and time",
  "Image upload",
  "Private evidence",
  "Review and submit",
];
const blank = {
  name: "",
  category: "",
  brand: "",
  colour: "",
  description: "",
  campus: "",
  building: "",
  location: "",
  date: "",
  time: "",
  features: "",
  marks: "",
};
type Key = keyof typeof blank;
const labels: Record<Key, string> = {
  name: "Item name",
  category: "Category",
  brand: "Brand",
  colour: "Colour",
  description: "Description",
  campus: "Campus or venue",
  building: "Building",
  location: "Specific location",
  date: "Date",
  time: "Approximate time",
  features: "Unique identifying features",
  marks: "Distinguishing marks",
};
const groups: Key[][] = [
  ["name", "category", "brand", "colour", "description"],
  ["campus", "building", "location", "date", "time"],
  [],
  ["features", "marks"],
];
const required = new Set<Key>([
  "name",
  "category",
  "description",
  "campus",
  "date",
]);
export default function ReportForm({ kind }: { kind: ReportKind }) {
  const [data, setData] = useState({ ...blank }),
    [step, setStep] = useState(0),
    [photo, setPhoto] = useState<File | null>(null),
    [proof, setProof] = useState<File | null>(null),
    [analysis, setAnalysis] = useState<ImageAnalysis | null>(null),
    [receipt, setReceipt] = useState<PublicReport | null>(null),
    [applied, setApplied] = useState(false);
  const action = useAction(),
    extract = useAction();
  const key = useRef<string | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const didMount = useRef(false);
  useEffect(() => {
    if (didMount.current) heading.current?.focus();
    didMount.current = true;
  }, [step]);
  function update(k: Key, v: string) {
    key.current = null;
    setData((old) => ({ ...old, [k]: v }));
  }
  function field(k: Key) {
    const label =
      (k === "date" || k === "time" ? pretty(kind) + " " : "") + labels[k];
    const props = {
      id: "report-" + k,
      name: k,
      value: data[k],
      required: required.has(k),
      onChange: (e: {
        currentTarget:
          HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement;
      }) => {
        const control = e.currentTarget;
        control.setCustomValidity(
          required.has(k) && control.value.length > 0 && !control.value.trim()
            ? "Enter a value containing more than spaces."
            : "",
        );
        update(k, control.value);
      },
    };
    return (
      <label
        key={k}
        className={
          ["description", "features", "marks"].includes(k) ? "wide" : ""
        }
      >
        {label}
        {required.has(k) ? " *" : ""}
        {k === "category" ? (
          <select {...props}>
            <option value="">Select category</option>
            {categories.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
        ) : ["description", "features", "marks"].includes(k) ? (
          <textarea rows={3} maxLength={2000} {...props} />
        ) : (
          <input
            {...props}
            maxLength={140}
            type={k === "date" ? "date" : k === "time" ? "time" : "text"}
          />
        )}
      </label>
    );
  }
  function submit(e: FormEvent) {
    e.preventDefault();
    if (step < 4) {
      setStep(step + 1);
      return;
    }
    const submissionKey = key.current ?? crypto.randomUUID();
    key.current = submissionKey;
    const form = new FormData();
    Object.entries(data).forEach(([k, v]) => form.set(k, v.trim()));
    if (photo) form.set("image", photo);
    if (proof) form.set("proof", proof);
    void action.run(
      (s) =>
        request<PublicReport>("/reports/" + kind, {
          method: "POST",
          body: form,
          signal: s,
          headers: { "Idempotency-Key": submissionKey },
        }),
      setReceipt,
    );
  }
  function analyze() {
    if (!photo) return;
    const form = new FormData();
    form.set("image", photo);
    setApplied(false);
    void extract.run(
      (s) => post<ImageAnalysis>("/images/analyze", form, s),
      setAnalysis,
    );
  }
  if (receipt)
    return (
      <div className="panel success-panel" role="status">
        <CheckCircle2 size={40} />
        <h1>Report submitted</h1>
        <p>
          {receipt.name} · {pretty(receipt.status)}
        </p>
        <Link
          className="btn primary"
          to={"/app/reports/" + encodeURIComponent(receipt.id)}
        >
          View report
        </Link>
      </div>
    );
  return (
    <>
      <PageTitle
        title={"Report " + kind + " item"}
        subtitle="Provide the details that can help connect this item to its owner."
      />
      <ol className="stepper" aria-label="Report progress">
        {steps.map((s, i) => (
          <li key={s} aria-current={i === step ? "step" : undefined}>
            <span>{i < step ? <Check size={14} /> : i + 1}</span>
            {s}
          </li>
        ))}
      </ol>
      <form className="panel form-panel" onSubmit={submit}>
        <div className="form-kicker">Step {step + 1} of 5</div>
        <h2 ref={heading} tabIndex={-1}>
          {steps[step]}
        </h2>
        {step < 2 && (
          <>
            <p>Fields marked * are required.</p>
            <div className="fields">{groups[step].map(field)}</div>
          </>
        )}
        {step === 2 && (
          <>
            <fieldset disabled={extract.pending}>
              <Upload
                label="Public item photo (optional)"
                file={photo}
                onChange={(f) => {
                  if (extract.pending) return;
                  setPhoto(f);
                  setAnalysis(null);
                  setApplied(false);
                  key.current = null;
                }}
              />
            </fieldset>
            {kind === "found" && photo && (
              <section className="nested-panel">
                <h3>Image attribute extraction</h3>
                <p>Request suggestions, then review them before submission.</p>
                <button
                  type="button"
                  className="btn"
                  disabled={extract.pending}
                  onClick={analyze}
                >
                  <ScanEye size={16} />
                  {extract.pending ? "Requesting analysis…" : "Analyse photo"}
                </button>
                {extract.error && <Problem error={new Error(extract.error)} />}
                {analysis && (
                  <div aria-live="polite">
                    <p>Processing status · {pretty(analysis.status)}</p>
                    {analysis.message && <p>{analysis.message}</p>}
                    {["queued", "processing"].includes(analysis.status) && (
                      <button
                        type="button"
                        className="btn small"
                        disabled={extract.pending}
                        onClick={() =>
                          extract.run(
                            (s) =>
                              request<ImageAnalysis>(
                                "/images/analyze/" +
                                  encodeURIComponent(analysis.id),
                                { signal: s },
                              ),
                            setAnalysis,
                          )
                        }
                      >
                        Check processing status
                      </button>
                    )}
                    {analysis.status === "completed" &&
                      analysis.suggestions && (
                        <>
                          <dl className="facts">
                            {Object.entries(analysis.suggestions).map(
                              ([k, v]) => (
                                <div key={k}>
                                  <dt>
                                    {k === "description"
                                      ? "Visual characteristics"
                                      : labels[k as Key]}
                                  </dt>
                                  <dd>{v}</dd>
                                </div>
                              ),
                            )}
                          </dl>
                          <button
                            type="button"
                            className="btn small"
                            onClick={() => {
                              setData((old) => ({
                                ...old,
                                ...analysis.suggestions,
                              }));
                              key.current = null;
                              setApplied(true);
                              setStep(0);
                            }}
                          >
                            Apply suggestions and edit details
                          </button>
                        </>
                      )}
                  </div>
                )}
              </section>
            )}
          </>
        )}
        {step === 0 && applied && (
          <p role="status">
            Suggestions applied. Review and correct each field.
          </p>
        )}
        {step === 3 && (
          <>
            <div className="privacy-note">
              <LockKeyhole size={18} />
              <p>
                Only authorized claim reviewers can access private evidence.
                These details stay off public reports.
              </p>
            </div>
            <div className="fields">{groups[3].map(field)}</div>
            <Upload
              label="Private ownership proof (optional)"
              file={proof}
              onChange={(f) => {
                setProof(f);
                key.current = null;
              }}
            />
          </>
        )}
        {step === 4 && (
          <>
            <p>
              Review the public details and private evidence before submitting.
            </p>
            {steps.slice(0, 4).map((s, i) => (
              <section className="review-block" key={s}>
                <header>
                  <h3>{s}</h3>
                  <button
                    type="button"
                    className="text-link"
                    aria-label={"Edit " + s}
                    onClick={() => setStep(i)}
                  >
                    Edit
                  </button>
                </header>
                {i === 2 ? (
                  <p>{photo?.name || "No photo attached"}</p>
                ) : (
                  <dl className="facts">
                    {groups[i].map((k) => (
                      <div key={k}>
                        <dt>{labels[k]}</dt>
                        <dd>{data[k] || "Unspecified"}</dd>
                      </div>
                    ))}
                    {i === 3 && (
                      <div>
                        <dt>Proof</dt>
                        <dd>{proof?.name || "No proof attached"}</dd>
                      </div>
                    )}
                  </dl>
                )}
              </section>
            ))}
          </>
        )}
        {action.error && <Problem error={new Error(action.error)} />}
        <div className="form-actions">
          {step > 0 && (
            <button
              className="btn"
              type="button"
              disabled={action.pending || extract.pending}
              onClick={() => setStep(step - 1)}
            >
              Back
            </button>
          )}
          <button
            className="btn primary"
            disabled={action.pending || extract.pending}
          >
            {step === 4
              ? action.pending
                ? "Submitting…"
                : "Submit report"
              : "Continue"}
          </button>
        </div>
      </form>
    </>
  );
}
