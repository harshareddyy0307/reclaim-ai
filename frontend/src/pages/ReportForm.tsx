import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import {
  Check,
  CheckCircle2,
  LockKeyhole,
  Mic,
  MicOff,
  ScanEye,
  Sparkles,
} from "lucide-react";
import {
  categories,
  type DetectiveResponse,
  type PublicReport,
  type ReportKind,
  type ImageAnalysis,
} from "../api/models";
import { request, post } from "../api/client";
import { useAction } from "../api/hooks";
import { languages, t, useLanguage } from "../i18n";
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
    [applied, setApplied] = useState(false),
    [narrative, setNarrative] = useState(""),
    [tz, setTz] = useState(() => {
      try {
        return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
      } catch {
        return "UTC";
      }
    }),
    [tzConfirmed, setTzConfirmed] = useState(true),
    [detective, setDetective] = useState<DetectiveResponse | null>(null),
    [listening, setListening] = useState(false),
    [speechNote, setSpeechNote] = useState("");
  const lang = useLanguage();
  const action = useAction(),
    extract = useAction(),
    assist = useAction();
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
  function runDetective() {
    if (!narrative.trim()) return;
    void assist.run(
      (s) =>
        post<DetectiveResponse>(
          "/reports/detective",
          {
            kind,
            message: narrative.trim(),
            language: lang,
            timezone: tz.trim() || "UTC",
            timezoneConfirmed: tzConfirmed,
            currentDraft: data,
          },
          s,
        ),
      setDetective,
    );
  }
  function startVoiceDictation() {
    const win = window as unknown as {
      SpeechRecognition?: new () => {
        lang: string;
        interimResults: boolean;
        onresult: (e: {
          results: ArrayLike<ArrayLike<{ transcript: string }>>;
        }) => void;
        onerror: () => void;
        onend: () => void;
        start: () => void;
      };
      webkitSpeechRecognition?: new () => {
        lang: string;
        interimResults: boolean;
        onresult: (e: {
          results: ArrayLike<ArrayLike<{ transcript: string }>>;
        }) => void;
        onerror: () => void;
        onend: () => void;
        start: () => void;
      };
    };
    const Rec = win.SpeechRecognition || win.webkitSpeechRecognition;
    if (!Rec) {
      setSpeechNote(
        "Speech input is not supported in this browser. Enter text directly.",
      );
      return;
    }
    try {
      const rec = new Rec();
      rec.lang = languages.find((l) => l.id === lang)?.speechLocale || "en-US";
      rec.interimResults = false;
      setListening(true);
      setSpeechNote("Microphone consent requested via browser speech input.");
      rec.onresult = (e) => {
        const text = e.results?.[0]?.[0]?.transcript || "";
        if (text) setNarrative((prev) => (prev ? `${prev} ${text}` : text));
      };
      rec.onerror = () => {
        setSpeechNote(
          "Speech recognition unavailable or declined; use text input.",
        );
        setListening(false);
      };
      rec.onend = () => setListening(false);
      rec.start();
    } catch {
      setListening(false);
      setSpeechNote("Speech input unavailable; type details below.");
    }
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
        title={
          kind === "lost"
            ? t(lang, "reportLostTitle")
            : t(lang, "reportFoundTitle")
        }
        subtitle={
          kind === "lost" ? t(lang, "reportLostSub") : t(lang, "reportFoundSub")
        }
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
            {step === 0 && (
              <details className="nested-panel">
                <summary
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: "8px",
                    cursor: "pointer",
                  }}
                >
                  <Sparkles size={16} /> <b>{t(lang, "detectiveTitle")}</b>
                </summary>
                <p>{t(lang, "detectiveHelp")}</p>
                <div className="fields">
                  <label className="wide">
                    {t(lang, "detectiveInputLabel")}
                    <textarea
                      rows={2}
                      maxLength={2000}
                      value={narrative}
                      onChange={(e) => setNarrative(e.target.value)}
                      placeholder="e.g. Lost my brown Fossil wallet at North campus Library yesterday morning around 10:00"
                    />
                  </label>
                  <label>
                    Timezone
                    <input
                      value={tz}
                      maxLength={64}
                      onChange={(e) => setTz(e.target.value)}
                    />
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      checked={tzConfirmed}
                      onChange={(e) => setTzConfirmed(e.target.checked)}
                    />{" "}
                    {t(lang, "detectiveTimezone")}
                  </label>
                </div>
                <div className="action-row">
                  <button
                    type="button"
                    className="btn small"
                    disabled={assist.pending || !narrative.trim()}
                    onClick={runDetective}
                  >
                    {assist.pending
                      ? t(lang, "detectiveExtracting")
                      : t(lang, "detectiveExtract")}
                  </button>
                  <button
                    type="button"
                    className="btn small"
                    aria-pressed={listening}
                    onClick={startVoiceDictation}
                  >
                    {listening ? <MicOff size={15} /> : <Mic size={15} />}
                    {listening
                      ? t(lang, "detectiveListening")
                      : t(lang, "detectiveSpeak")}
                  </button>
                </div>
                {speechNote && <p role="status">{speechNote}</p>}
                {assist.error && <Problem error={new Error(assist.error)} />}
                {detective && (
                  <div className="nested-panel" aria-live="polite">
                    <p>
                      <b>
                        {detective.degraded
                          ? "Fallback parser active (Gemini unavailable)"
                          : "Gemini detective draft ready"}
                      </b>{" "}
                      · {detective.resolvedDateNote}
                    </p>
                    {detective.degradedReason && (
                      <small>{detective.degradedReason}</small>
                    )}
                    {!!detective.followUpQuestions.length && (
                      <ul>
                        {detective.followUpQuestions.map((fq, idx) => (
                          <li key={idx}>{fq}</li>
                        ))}
                      </ul>
                    )}
                    <button
                      type="button"
                      className="btn small primary"
                      onClick={() => {
                        setData((old) => ({
                          ...old,
                          ...Object.fromEntries(
                            Object.entries(detective.draft).filter(
                              ([, v]) => !!v,
                            ),
                          ),
                        }));
                        key.current = null;
                        setApplied(true);
                      }}
                    >
                      {t(lang, "detectiveApply")}
                    </button>
                  </div>
                )}
              </details>
            )}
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
