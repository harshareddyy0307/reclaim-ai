import { useState, useEffect, useCallback, useRef } from "react";
import { request, message } from "./client";
export function useResource<T>(path: string | null) {
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<{
    key: string;
    data?: T;
    error?: unknown;
  }>();
  const key = path + "@" + revision;
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    request<T>(path, { signal: controller.signal }).then(
      (data) => {
        if (!controller.signal.aborted) setResult({ key, data });
      },
      (error) => {
        if (!controller.signal.aborted) setResult({ key, error });
      },
    );
    return () => controller.abort();
  }, [key, path]);
  return {
    data: result?.key === key ? result.data : undefined,
    error: result?.key === key ? result.error : undefined,
    loading: !!path && result?.key !== key,
    reload: useCallback(() => setRevision((n) => n + 1), []),
  };
}
export function useAction() {
  const [pending, setPending] = useState(false),
    [error, setError] = useState("");
  const active = useRef<AbortController | null>(null);
  useEffect(
    () => () => {
      active.current?.abort();
      active.current = null;
    },
    [],
  );
  const run = async <T>(
    fn: (signal: AbortSignal) => Promise<T>,
    success: (data: T) => void,
  ) => {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setError("");
    setPending(true);
    try {
      const result = await fn(controller.signal);
      if (!controller.signal.aborted) success(result);
    } catch (err) {
      if (!controller.signal.aborted) setError(message(err));
    } finally {
      if (!controller.signal.aborted) {
        active.current = null;
        setPending(false);
      }
    }
  };
  return { pending, error, run };
}
