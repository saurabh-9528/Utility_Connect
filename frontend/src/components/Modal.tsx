import { useEffect, type ReactNode } from "react";

export function Modal({
  open,
  title,
  onClose,
  disableDismiss = false,
  children,
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  disableDismiss?: boolean;
  children: ReactNode;
}) {
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !disableDismiss) {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [disableDismiss, onClose, open]);

  if (!open) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="modal-title"
      className="fixed inset-0 z-40 flex items-center justify-center bg-slate-900/50 p-4"
      onClick={() => {
        if (!disableDismiss) onClose();
      }}
    >
      <div
        className="w-full max-w-lg rounded-[var(--radius-card)] border border-subtle bg-surface p-6 shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-subtle pb-3">
          <h2 id="modal-title" className="text-lg font-semibold text-primary">
            {title}
          </h2>
          <button
            type="button"
            disabled={disableDismiss}
            aria-label="Close modal"
            onClick={onClose}
            className="rounded-[var(--radius-control)] px-2 py-1 text-xs font-medium text-secondary hover:bg-canvas hover:text-primary disabled:opacity-50"
          >
            Close
          </button>
        </div>
        <div className="mt-4">{children}</div>
      </div>
    </div>
  );
}
