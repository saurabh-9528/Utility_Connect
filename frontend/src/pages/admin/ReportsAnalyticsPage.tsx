import { useCallback, useEffect, useState } from "react";

import { analyticsApi, ApiClientError, fetchProtectedBlob } from "../../api/client";
import { CardSkeleton, ErrorBanner } from "../../components/StateViews";
import { useToast } from "../../components/Toast";
import type { OperationalKPI } from "../../types/api";

export function ReportsAnalyticsPage() {
  const { pushToast } = useToast();
  const [kpis, setKpis] = useState<OperationalKPI | null>(null);
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exporting, setExporting] = useState<"readings" | "grievances" | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setKpis(await analyticsApi.kpis());
    } catch (err) {
      setError(
        err instanceof ApiClientError ? err.detail : "Unable to load operational analytics.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleExport = async (kind: "readings" | "grievances") => {
    setExporting(kind);
    try {
      const path =
        kind === "readings"
          ? analyticsApi.readingsCsvPath({
              date_from: dateFrom || undefined,
              date_to: dateTo || undefined,
            })
          : analyticsApi.grievancesCsvPath({
              date_from: dateFrom || undefined,
              date_to: dateTo || undefined,
            });
      const blobUrl = await fetchProtectedBlob(path);
      const link = document.createElement("a");
      link.href = blobUrl;
      link.download = kind === "readings" ? "meter-readings.csv" : "grievances.csv";
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(blobUrl);
      pushToast("success", `Exported ${kind}.csv`);
    } catch (err) {
      pushToast("error", err instanceof ApiClientError ? err.detail : "CSV export failed.");
    } finally {
      setExporting(null);
    }
  };

  if (loading) return <CardSkeleton count={4} />;
  if (error) return <ErrorBanner message={error} onRetry={load} />;
  if (!kpis) return null;

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <div className="rounded-[var(--radius-card)] border border-subtle bg-surface p-5">
          <p className="text-xs font-medium uppercase text-secondary">Consumers (Active / Total)</p>
          <p className="mt-2 font-mono text-2xl font-semibold text-primary">
            {kpis.active_consumers} / {kpis.total_consumers}
          </p>
        </div>
        <div className="rounded-[var(--radius-card)] border border-subtle bg-surface p-5">
          <p className="text-xs font-medium uppercase text-secondary">Readings (Auto / Pending)</p>
          <p className="mt-2 font-mono text-2xl font-semibold text-primary">
            {kpis.auto_approved_readings} / {kpis.pending_review_readings}
          </p>
        </div>
        <div className="rounded-[var(--radius-card)] border border-subtle bg-surface p-5">
          <p className="text-xs font-medium uppercase text-secondary">
            Grievances (Open / Resolved)
          </p>
          <p className="mt-2 font-mono text-2xl font-semibold text-primary">
            {kpis.open_grievances} / {kpis.resolved_or_closed_grievances}
          </p>
        </div>
        <div className="rounded-[var(--radius-card)] border border-subtle bg-surface p-5">
          <p className="text-xs font-medium uppercase text-secondary">Avg OCR / Resolution</p>
          <p className="mt-2 font-mono text-lg font-semibold text-primary">
            {kpis.avg_ocr_confidence !== null
              ? `${(kpis.avg_ocr_confidence * 100).toFixed(1)}%`
              : "N/A"}{" "}
            / {kpis.avg_resolution_hours !== null ? `${kpis.avg_resolution_hours}h` : "N/A"}
          </p>
        </div>
      </div>

      <section className="rounded-[var(--radius-card)] border border-subtle bg-surface p-6">
        <h2 className="text-base font-semibold text-primary">Operational CSV Exports</h2>
        <p className="mt-1 text-sm text-secondary">
          Export formula-escaped CSV reports for meter readings and billing grievances.
        </p>

        <div className="mt-4 flex flex-wrap items-end gap-4">
          <div>
            <label htmlFor="export-from" className="block text-xs font-medium text-primary">
              From Date
            </label>
            <input
              id="export-from"
              type="date"
              value={dateFrom}
              onChange={(e) => setDateFrom(e.target.value)}
              className="mt-1 rounded-[var(--radius-control)] border border-subtle px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label htmlFor="export-to" className="block text-xs font-medium text-primary">
              To Date
            </label>
            <input
              id="export-to"
              type="date"
              value={dateTo}
              onChange={(e) => setDateTo(e.target.value)}
              className="mt-1 rounded-[var(--radius-control)] border border-subtle px-3 py-2 text-sm"
            />
          </div>
          <button
            type="button"
            disabled={exporting !== null}
            onClick={() => handleExport("readings")}
            className="rounded-[var(--radius-control)] bg-brand px-4 py-2 text-xs font-medium text-white hover:bg-brand-hover disabled:opacity-50"
          >
            {exporting === "readings" ? "Exporting..." : "Export Meter Readings CSV"}
          </button>
          <button
            type="button"
            disabled={exporting !== null}
            onClick={() => handleExport("grievances")}
            className="rounded-[var(--radius-control)] border border-subtle bg-surface px-4 py-2 text-xs font-medium text-primary hover:bg-canvas disabled:opacity-50"
          >
            {exporting === "grievances" ? "Exporting..." : "Export Grievances CSV"}
          </button>
        </div>
      </section>
    </div>
  );
}
