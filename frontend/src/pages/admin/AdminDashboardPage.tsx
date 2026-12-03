import { useCallback, useEffect, useState } from "react";

import { ApiClientError, consumersApi, grievancesApi, readingsApi } from "../../api/client";
import { CardSkeleton, EmptyState, ErrorBanner, TableSkeleton } from "../../components/StateViews";
import { StatusBadge } from "../../components/StatusBadge";
import type { Grievance, MeterReading } from "../../types/api";

export function AdminDashboardPage({ onNavigate }: { onNavigate: (to: string) => void }) {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [totalConsumers, setTotalConsumers] = useState(0);
  const [pendingReadingsTotal, setPendingReadingsTotal] = useState(0);
  const [openGrievancesTotal, setOpenGrievancesTotal] = useState(0);
  const [avgConfidence, setAvgConfidence] = useState<string>("N/A");
  const [pendingReadings, setPendingReadings] = useState<MeterReading[]>([]);
  const [openGrievances, setOpenGrievances] = useState<Grievance[]>([]);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [consumersRes, pendingRes, allReadingsRes, grievancesRes] = await Promise.all([
        consumersApi.list({ page: 1, page_size: 1 }),
        readingsApi.list({
          page: 1,
          page_size: 5,
          status: "PENDING_REVIEW",
        }),
        readingsApi.list({ page: 1, page_size: 50 }),
        grievancesApi.list({ page: 1, page_size: 5, status: "OPEN" }),
      ]);

      setTotalConsumers(consumersRes.total);
      setPendingReadingsTotal(pendingRes.total);
      setPendingReadings(pendingRes.items);
      setOpenGrievancesTotal(grievancesRes.total);
      setOpenGrievances(grievancesRes.items);

      const confs = allReadingsRes.items
        .map((r) => (r.ocr_confidence ? Number(r.ocr_confidence) : null))
        .filter((v): v is number => v !== null && !Number.isNaN(v));
      if (confs.length > 0) {
        const mean = confs.reduce((a, b) => a + b, 0) / confs.length;
        setAvgConfidence(`${(mean * 100).toFixed(1)}%`);
      } else {
        setAvgConfidence("N/A");
      }
    } catch (err) {
      setError(err instanceof ApiClientError ? err.detail : "Unable to load dashboard metrics.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (loading) {
    return (
      <div className="space-y-6">
        <CardSkeleton count={4} />
        <TableSkeleton rows={5} />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {error && <ErrorBanner message={error} onRetry={load} />}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <button
          type="button"
          onClick={() => onNavigate("/admin/consumers")}
          className="rounded-[var(--radius-card)] border border-subtle bg-surface p-5 text-left hover:border-brand"
        >
          <p className="text-xs font-medium uppercase tracking-wide text-secondary">
            Total Consumers (Sample)
          </p>
          <p className="mt-2 font-mono text-2xl font-semibold text-primary">{totalConsumers}</p>
        </button>

        <button
          type="button"
          onClick={() => onNavigate("/admin/readings")}
          className="rounded-[var(--radius-card)] border border-subtle bg-surface p-5 text-left hover:border-brand"
        >
          <p className="text-xs font-medium uppercase tracking-wide text-secondary">
            Pending Reading Reviews
          </p>
          <p className="mt-2 font-mono text-2xl font-semibold text-status-warning">
            {pendingReadingsTotal}
          </p>
        </button>

        <button
          type="button"
          onClick={() => onNavigate("/admin/grievances")}
          className="rounded-[var(--radius-card)] border border-subtle bg-surface p-5 text-left hover:border-brand"
        >
          <p className="text-xs font-medium uppercase tracking-wide text-secondary">
            Open Grievances
          </p>
          <p className="mt-2 font-mono text-2xl font-semibold text-status-info">
            {openGrievancesTotal}
          </p>
        </button>

        <div className="rounded-[var(--radius-card)] border border-subtle bg-surface p-5">
          <p className="text-xs font-medium uppercase tracking-wide text-secondary">
            Avg OCR Confidence
          </p>
          <p className="mt-2 font-mono text-2xl font-semibold text-primary">{avgConfidence}</p>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
        <section className="rounded-[var(--radius-card)] border border-subtle bg-surface p-5">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-primary">Flagged Readings Queue</h2>
            <button
              type="button"
              onClick={() => onNavigate("/admin/readings")}
              className="text-xs font-medium text-brand hover:text-brand-hover"
            >
              View all
            </button>
          </div>
          <div className="mt-4">
            {pendingReadings.length === 0 ? (
              <EmptyState
                title="No readings pending verification"
                description="All submitted meter readings have been reviewed."
              />
            ) : (
              <div className="divide-y divide-subtle">
                {pendingReadings.map((r) => (
                  <div key={r.id} className="flex items-center justify-between gap-3 py-3 text-sm">
                    <div>
                      <p className="font-mono text-xs text-primary">
                        {r.consumer_confirmed_value ?? r.ocr_extracted_value ?? "N/A"}
                      </p>
                      <p className="text-xs text-secondary">
                        {r.flag_reason || "Flagged for manual review"}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => onNavigate(`/admin/readings/${r.id}/verify`)}
                      className="rounded-[var(--radius-control)] border border-subtle px-3 py-1 text-xs font-medium text-primary hover:bg-canvas"
                    >
                      Review
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>

        <section className="rounded-[var(--radius-card)] border border-subtle bg-surface p-5">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-primary">Open Grievances Queue</h2>
            <button
              type="button"
              onClick={() => onNavigate("/admin/grievances")}
              className="text-xs font-medium text-brand hover:text-brand-hover"
            >
              View all
            </button>
          </div>
          <div className="mt-4">
            {openGrievances.length === 0 ? (
              <EmptyState
                title="No open grievances"
                description="All active billing grievances are resolved or in progress."
              />
            ) : (
              <div className="divide-y divide-subtle">
                {openGrievances.map((g) => (
                  <div key={g.id} className="flex items-center justify-between gap-3 py-3 text-sm">
                    <div>
                      <p className="font-mono text-xs font-medium text-primary">{g.ticket_id}</p>
                      <p className="text-xs text-secondary">{g.category}</p>
                    </div>
                    <div className="flex items-center gap-2">
                      <StatusBadge value={g.priority} />
                      <button
                        type="button"
                        onClick={() => onNavigate(`/admin/grievances/${g.id}`)}
                        className="rounded-[var(--radius-control)] border border-subtle px-3 py-1 text-xs font-medium text-primary hover:bg-canvas"
                      >
                        Inspect
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
