"use client";

import * as React from "react";

import { ApiError } from "@/lib/api";

interface Resource<T> {
  data: T | null;
  error: string | null;
  /** Machine-readable API error code (e.g. "mfa_required"), when the failure came from the API. */
  errorCode: string | null;
  loading: boolean;
  reload: () => void;
}

interface Result<T> {
  requestId: string;
  data: T | null;
  error: string | null;
  errorCode: string | null;
}

/**
 * Loads data on mount and whenever `key` changes or `reload()` is called.
 * Stale data stays visible while a reload is in flight. `loading` is derived from
 * comparing the latest result to the current request, so no state is set synchronously
 * inside the effect.
 */
export function useResource<T>(fetcher: () => Promise<T>, key: string): Resource<T> {
  const [tick, setTick] = React.useState(0);
  const [result, setResult] = React.useState<Result<T>>({ requestId: "", data: null, error: null, errorCode: null });
  const fetcherRef = React.useRef(fetcher);
  const requestId = `${key}:${tick}`;

  React.useEffect(() => {
    fetcherRef.current = fetcher;
  });

  React.useEffect(() => {
    let cancelled = false;
    fetcherRef
      .current()
      .then((data) => {
        if (!cancelled) setResult({ requestId, data, error: null, errorCode: null });
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        const message = err instanceof ApiError ? err.message : "Failed to load data";
        const errorCode = err instanceof ApiError ? err.code : null;
        setResult((prev) => ({ requestId, data: prev.data, error: message, errorCode }));
      });
    return () => {
      cancelled = true;
    };
  }, [requestId]);

  const reload = React.useCallback(() => setTick((t) => t + 1), []);
  return { data: result.data, error: result.error, errorCode: result.errorCode, loading: result.requestId !== requestId, reload };
}
