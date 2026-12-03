const TONE_MAP: Record<string, string> = {
  AUTO_APPROVED: "bg-status-success-bg text-status-success",
  APPROVED: "bg-status-success-bg text-status-success",
  RESOLVED: "bg-status-success-bg text-status-success",
  CLOSED: "bg-slate-100 text-secondary",
  ACTIVE: "bg-status-success-bg text-status-success",
  PENDING_REVIEW: "bg-status-warning-bg text-status-warning",
  PENDING_CONSUMER: "bg-status-warning-bg text-status-warning",
  MEDIUM: "bg-status-warning-bg text-status-warning",
  REJECTED: "bg-status-danger-bg text-status-danger",
  HIGH: "bg-status-danger-bg text-status-danger",
  INACTIVE: "bg-status-danger-bg text-status-danger",
  OPEN: "bg-status-info-bg text-status-info",
  IN_PROGRESS: "bg-status-info-bg text-status-info",
  ADMIN: "bg-status-info-bg text-status-info",
  STAFF: "bg-slate-100 text-secondary",
  LOW: "bg-slate-100 text-secondary",
  SAMPLE: "bg-status-info-bg text-status-info",
};

export function StatusBadge({ value, label }: { value: string; label?: string }) {
  const tone = TONE_MAP[value] || "bg-slate-100 text-secondary";
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${tone}`}
    >
      {label ?? value.replace(/_/g, " ")}
    </span>
  );
}
