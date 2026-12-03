export function PhasePlaceholderPage({
  title,
  phaseLabel,
  description,
}: {
  title: string;
  phaseLabel: string;
  description: string;
}) {
  return (
    <div className="rounded-[var(--radius-card)] border border-subtle bg-surface p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold text-primary">{title}</h2>
        <span className="rounded-full bg-status-info-bg px-2.5 py-0.5 font-mono text-xs font-medium text-status-info">
          {phaseLabel}
        </span>
      </div>
      <p className="mt-2 text-sm text-secondary">{description}</p>
    </div>
  );
}
