import {
  useEffect,
  useId,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import { Link } from "react-router-dom";
import {
  AlertCircle,
  Box,
  ChevronLeft,
  ChevronRight,
  LoaderCircle,
  Moon,
  Sun,
  UploadCloud,
  X,
  Inbox,
  RotateCcw,
} from "lucide-react";
import { message, safeImage } from "../api/client";
import type { PublicReport } from "../api/models";
export function Brand() {
  return (
    <Link className="brand" to="/" aria-label="ReclaimAI home">
      <span className="logo-mark" />
      <span>
        Reclaim<span className="brand-ai">AI</span>
      </span>
    </Link>
  );
}
function subscribeTheme(listener: () => void) {
  window.addEventListener("reclaim-theme-change", listener);
  return () => window.removeEventListener("reclaim-theme-change", listener);
}
export function ThemeToggle() {
  const theme = useSyncExternalStore(
    subscribeTheme,
    () => document.documentElement.dataset.theme || "dark",
  );
  return (
    <button
      className="icon-button"
      aria-label={
        "Switch to " + (theme === "dark" ? "light" : "dark") + " theme"
      }
      onClick={() => {
        const value = theme === "dark" ? "light" : "dark";
        document.documentElement.dataset.theme = value;
        try {
          localStorage.setItem("reclaim-theme", value);
        } catch {
          /* Storage may be disabled. */
        }
        window.dispatchEvent(new Event("reclaim-theme-change"));
      }}
    >
      {theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
    </button>
  );
}
export function PageTitle({
  title,
  subtitle,
  action,
}: {
  title: string;
  subtitle?: string;
  action?: ReactNode;
}) {
  return (
    <header className="page-title">
      <div>
        <h1>{title}</h1>
        {subtitle && <p>{subtitle}</p>}
      </div>
      {action}
    </header>
  );
}
export function Status({ children }: { children: ReactNode }) {
  return <span className="status-chip">{children}</span>;
}
export function Empty({
  title = "Nothing here yet",
  children,
}: {
  title?: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty">
      <Inbox />
      <h3>{title}</h3>
      {children && <p>{children}</p>}
    </div>
  );
}
export function Problem({
  error,
  retry,
}: {
  error: unknown;
  retry?: () => void;
}) {
  return (
    <div className="problem" role="alert">
      <AlertCircle size={20} />
      <span>{message(error)}</span>
      {retry && (
        <button className="btn small" onClick={retry}>
          <RotateCcw size={15} />
          Retry
        </button>
      )}
    </div>
  );
}
export function Loading() {
  return (
    <p className="loading" role="status">
      <LoaderCircle size={18} />
      Loading…
    </p>
  );
}
export function Resource<T>({
  state,
  children,
}: {
  state: { loading: boolean; data?: T; error?: unknown; reload: () => void };
  children: (data: T) => ReactNode;
}) {
  if (state.loading) return <Loading />;
  if (state.error) return <Problem error={state.error} retry={state.reload} />;
  return state.data !== undefined ? children(state.data) : null;
}
export function Dialog({
  title,
  children,
  onClose,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => {
    const el = ref.current;
    el?.showModal();
    return () => el?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-labelledby={id}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
    >
      <div className="dialog-head">
        <h2 id={id}>{title}</h2>
        <button
          className="icon-button"
          aria-label="Close dialog"
          onClick={onClose}
        >
          <X />
        </button>
      </div>
      {children}
    </dialog>
  );
}
export function ReportImage({ report }: { report: PublicReport }) {
  const src = safeImage(report.imageUrl);
  return src ? (
    <img className="report-img" src={src} alt={report.name} loading="lazy" />
  ) : (
    <div className="image-empty">
      <Box />
      <span>No image supplied</span>
    </div>
  );
}
export function dateText(value: string) {
  const d = new Date(value);
  return Number.isNaN(+d)
    ? value
    : d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
export function pretty(s: string) {
  return s.replaceAll("_", " ").replace(/^./, (v) => v.toUpperCase());
}
export function Pager({
  page,
  total,
  size,
  onChange,
}: {
  page: number;
  total: number;
  size: number;
  onChange: (n: number) => void;
}) {
  return (
    <div className="pager">
      <button
        className="icon-button"
        aria-label="Previous page"
        disabled={page <= 1}
        onClick={() => onChange(page - 1)}
      >
        <ChevronLeft />
      </button>
      <span>
        Page {page} of {Math.max(1, Math.ceil(total / size))}
      </span>
      <button
        className="icon-button"
        aria-label="Next page"
        disabled={page * size >= total}
        onClick={() => onChange(page + 1)}
      >
        <ChevronRight />
      </button>
    </div>
  );
}
export const fileLimit = 5 * 1024 * 1024;
export function validateFile(file: File) {
  return !["image/jpeg", "image/png", "image/webp"].includes(file.type)
    ? "Choose a JPEG, PNG or WebP image."
    : file.size > fileLimit
      ? "Choose an image smaller than or equal to 5 MB."
      : file.size === 0
        ? "Choose a non-empty image."
        : "";
}
export function Upload({
  label,
  file,
  onChange,
}: {
  label: string;
  file: File | null;
  onChange: (file: File | null) => void;
}) {
  const [error, setError] = useState(""),
    [url, setUrl] = useState("");
  const id = useId();
  useEffect(() => {
    if (!file) {
      setUrl("");
      return;
    }
    const value = URL.createObjectURL(file);
    setUrl(value);
    return () => URL.revokeObjectURL(value);
  }, [file]);
  function accept(f?: File) {
    if (!f) return;
    const err = validateFile(f);
    setError(err);
    if (!err) onChange(f);
  }
  return (
    <div
      className="upload"
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();
        accept(e.dataTransfer.files[0]);
      }}
    >
      <UploadCloud />
      <label htmlFor={id}>{label}</label>
      <p id={id + "-help"}>
        Drop an image here or choose a file. JPEG, PNG or WebP, up to 5 MB.
      </p>
      <input
        id={id}
        type="file"
        accept="image/jpeg,image/png,image/webp"
        aria-invalid={!!error}
        aria-describedby={id + "-help" + (error ? " " + id + "-error" : "")}
        onChange={(e) => {
          accept(e.target.files?.[0]);
          e.target.value = "";
        }}
      />
      {error && (
        <p id={id + "-error"} role="alert">
          {error}
        </p>
      )}
      {file && (
        <div className="upload-preview">
          {url && <img src={url} alt={"Preview of " + label} />}
          <span>{file.name}</span>
          <button
            className="btn small"
            type="button"
            onClick={() => {
              onChange(null);
              setError("");
            }}
          >
            Remove image
          </button>
        </div>
      )}
    </div>
  );
}
