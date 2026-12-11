"use client";

import * as React from "react";
import { createPortal } from "react-dom";

import { Button } from "@/components/ui/button";

export interface ConfirmOptions {
  title: string;
  message: string;
  confirmLabel?: string;
  /** Destructive actions get a red confirm button. */
  danger?: boolean;
}

function ConfirmDialog({
  options,
  onResult,
}: {
  options: ConfirmOptions;
  onResult: (confirmed: boolean) => void;
}) {
  const cancelRef = React.useRef<HTMLButtonElement>(null);
  const confirmRef = React.useRef<HTMLButtonElement>(null);
  const titleId = React.useId();
  const messageId = React.useId();

  React.useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    cancelRef.current?.focus();
    return () => previous?.focus?.();
  }, []);

  function onKeyDown(e: React.KeyboardEvent) {
    if (e.key === "Escape") {
      e.stopPropagation();
      onResult(false);
    } else if (e.key === "Tab") {
      // Keep keyboard focus inside the dialog.
      const first = cancelRef.current;
      const last = confirmRef.current;
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last?.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first?.focus();
      }
    }
  }

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4" onKeyDown={onKeyDown}>
      <div className="absolute inset-0 bg-foreground/40" aria-hidden onClick={() => onResult(false)} />
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={messageId}
        className="relative w-full max-w-md space-y-4 rounded-xl border border-border bg-card p-6 shadow-xl"
      >
        <h2 id={titleId} className="font-serif text-xl font-medium">
          {options.title}
        </h2>
        <p id={messageId} className="text-sm text-muted-foreground">
          {options.message}
        </p>
        <div className="flex justify-end gap-2 pt-2">
          <Button ref={cancelRef} variant="outline" onClick={() => onResult(false)}>
            Cancel
          </Button>
          <Button ref={confirmRef} variant={options.danger ? "danger" : "primary"} onClick={() => onResult(true)}>
            {options.confirmLabel ?? "Confirm"}
          </Button>
        </div>
      </div>
    </div>,
    document.body,
  );
}

/**
 * Replaces window.confirm with an in-page dialog.
 * `const { confirm, dialog } = useConfirm();` then `if (await confirm({...})) ...` and render `{dialog}` once.
 */
export function useConfirm() {
  const [request, setRequest] = React.useState<{ options: ConfirmOptions; resolve: (v: boolean) => void } | null>(null);

  const confirm = React.useCallback(
    (options: ConfirmOptions) => new Promise<boolean>((resolve) => setRequest({ options, resolve })),
    [],
  );

  const dialog = request ? (
    <ConfirmDialog
      options={request.options}
      onResult={(value) => {
        request.resolve(value);
        setRequest(null);
      }}
    />
  ) : null;

  return { confirm, dialog };
}
