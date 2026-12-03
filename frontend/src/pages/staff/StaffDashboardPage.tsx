import { useCallback, useEffect, useState } from "react";

import { ApiClientError, grievancesApi, readingsApi } from "../../api/client";
import { CardSkeleton, EmptyState, ErrorBanner } from "../../components/StateViews";
import { StatusBadge } from "../../components/StatusBadge";
import type { Grievance, MeterReading } from "../../types/api";

export function StaffDashboardPage({ onNavigate }: { onNavigate: (to: string) => void }) {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [assignedCount, setAssignedCount] = useState(0);
  const [pendingCount, setPendingCount] = useState(0);
  const [grievances, setGrievances] = useState<Grievance[]>([]);
  const [readings, setReadings] = useState<MeterReading[]>([]);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [gRes, rRes] = await Promise.all([
        grievancesApi.list({ page: 1, page_size: 5 }),
        readingsApi.list({ page: 1, page_size: 5, status: "PENDING_REVIEW" }),
      ]);
      setAssignedCount(gRes.total);
      setGrievances(gRes.items);
      setPendingCount(rRes.total);
      setReadings(rRes.items);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.detail : "Unable to load staff worklist.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (loading) return <CardSkeleton count={2} />;

  return (
    <div className="space-y-6">
      {error && <ErrorBanner message={error} onRetry={load} />}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <button
          type="button"
          onClick={() => onNavigate("/staff/grievances")}
          className="rounded-[var(--radius-card)] border border-subtle bg-surface p-5 text-left hover:border-brand"
        >
          <p className="text-xs font-medium uppercase text-secondary">My Assigned Grievances</p>
          <p className="mt-2 font-mono text-2xl font-semibold text-primary">{assignedCount}</p>
        </button>

        <button
          type="button"
          onClick={() => onNavigate("/staff/readings")}
          className="rounded-[var(--radius-card)] border border-subtle bg-surface p-5 text-left hover:border-brand"
        >
          <p className="text-xs font-medium uppercase text-secondary">Pending Reading Reviews</p>
          <p className="mt-2 font-mono text-2xl font-semibold text-status-warning">
            {pendingCount}
          </p>
        </button>
      </div>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
        <section className="rounded-[var(--radius-card)] border border-subtle bg-surface p-5">
          <h2 className="text-base font-semibold text-primary">Assigned Grievances</h2>
          <div className="mt-4">
            {grievances.length === 0 ? (
              <EmptyState
                title="No assigned grievances"
                description="Tickets assigned to you will appear here."
              />
            ) : (
              <div className="divide-y divide-subtle text-sm">
                {grievances.map((g) => (
                  <div key={g.id} className="flex items-center justify-between py-3">
                    <div>
                      <p className="font-mono text-xs font-medium text-primary">{g.ticket_id}</p>
                      <p className="text-xs text-secondary">{g.category}</p>
                    </div>
                    <div className="flex items-center gap-2">
                      <StatusBadge value={g.status} />
                      <button
                        type="button"
                        onClick={() => onNavigate(`/staff/grievances/${g.id}`)}
                        className="rounded-[var(--radius-control)] border border-subtle px-3 py-1 text-xs font-medium"
                      >
                        Open
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>

        <section className="rounded-[var(--radius-card)] border border-subtle bg-surface p-5">
          <h2 className="text-base font-semibold text-primary">Readings Awaiting Verification</h2>
          <div className="mt-4">
            {readings.length === 0 ? (
              <EmptyState
                title="No readings pending verification"
                description="You are caught up on meter reading reviews."
              />
            ) : (
              <div className="divide-y divide-subtle text-sm">
                {readings.map((r) => (
                  <div key={r.id} className="flex items-center justify-between py-3">
                    <div>
                      <p className="font-mono text-xs text-primary">
                        {r.consumer_confirmed_value ?? r.ocr_extracted_value ?? "N/A"}
                      </p>
                      <p className="text-xs text-secondary">{r.flag_reason || "Pending review"}</p>
                    </div>
                    <button
                      type="button"
                      onClick={() => onNavigate(`/staff/readings/${r.id}/verify`)}
                      className="rounded-[var(--radius-control)] border border-subtle px-3 py-1 text-xs font-medium"
                    >
                      Verify
                    </button>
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
