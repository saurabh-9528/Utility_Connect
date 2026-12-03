import { useCallback, useEffect, useState } from "react";

import { ApiClientError, readingsApi } from "../../api/client";
import { EmptyState, ErrorBanner, TableSkeleton } from "../../components/StateViews";
import { StatusBadge } from "../../components/StatusBadge";
import type { MeterReading, ReadingValidationStatus } from "../../types/api";

export function ReadingsPage({
  basePath,
  defaultStatus = "",
  onNavigate,
}: {
  basePath: "/admin/readings" | "/staff/readings";
  defaultStatus?: ReadingValidationStatus | "";
  onNavigate: (to: string) => void;
}) {
  const [items, setItems] = useState<MeterReading[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [statusFilter, setStatusFilter] = useState<ReadingValidationStatus | "">(defaultStatus);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const pageSize = 20;

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await readingsApi.list({
        page,
        page_size: pageSize,
        status: statusFilter || undefined,
      });
      setItems(res.items);
      setTotal(res.total);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.detail : "Failed to load meter readings.");
    } finally {
      setLoading(false);
    }
  }, [page, statusFilter]);

  useEffect(() => {
    void load();
  }, [load]);

  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <select
          aria-label="Filter readings by status"
          value={statusFilter}
          onChange={(e) => {
            setPage(1);
            setStatusFilter(e.target.value as ReadingValidationStatus | "");
          }}
          className="rounded-[var(--radius-control)] border border-subtle bg-surface px-3 py-2 text-sm text-primary"
        >
          <option value="">All Statuses</option>
          <option value="PENDING_REVIEW">Pending Review</option>
          <option value="AUTO_APPROVED">Auto Approved</option>
          <option value="APPROVED">Approved</option>
          <option value="REJECTED">Rejected</option>
        </select>
      </div>

      {error && <ErrorBanner message={error} onRetry={load} />}

      {loading ? (
        <TableSkeleton rows={6} />
      ) : items.length === 0 ? (
        <EmptyState
          title="No meter readings found"
          description="No meter readings match the current filter."
          actionLabel="Clear filters"
          onAction={() => {
            setStatusFilter("");
            setPage(1);
          }}
        />
      ) : (
        <div className="overflow-x-auto rounded-[var(--radius-card)] border border-subtle bg-surface">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead className="border-b border-subtle bg-canvas text-xs uppercase text-secondary">
              <tr>
                <th className="px-4 py-3">Reading ID</th>
                <th className="px-4 py-3 text-right">OCR / Confirmed</th>
                <th className="px-4 py-3 text-right">Confidence</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Submitted</th>
                <th className="px-4 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-subtle">
              {items.map((r) => (
                <tr key={r.id} className="hover:bg-canvas">
                  <td className="px-4 py-3 font-mono text-xs text-primary">
                    {r.id.slice(0, 8)}...
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-primary">
                    {r.final_verified_value ??
                      r.consumer_confirmed_value ??
                      r.ocr_extracted_value ??
                      "N/A"}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-secondary">
                    {r.ocr_confidence ? `${(Number(r.ocr_confidence) * 100).toFixed(0)}%` : "N/A"}
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge value={r.validation_status} />
                  </td>
                  <td className="px-4 py-3 text-secondary">
                    {new Date(r.created_at).toLocaleString()}
                  </td>
                  <td className="px-4 py-3 text-right">
                    <button
                      type="button"
                      onClick={() => onNavigate(`${basePath}/${r.id}/verify`)}
                      className="rounded-[var(--radius-control)] border border-subtle px-3 py-1 text-xs font-medium text-primary hover:bg-canvas"
                    >
                      {r.validation_status === "PENDING_REVIEW" ? "Verify" : "Inspect"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="flex items-center justify-between border-t border-subtle px-4 py-3 text-xs text-secondary">
            <span>
              Page {page} of {totalPages} ({total} total)
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => setPage((p) => p - 1)}
                className="rounded-[var(--radius-control)] border border-subtle px-3 py-1 disabled:opacity-50"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={page >= totalPages}
                onClick={() => setPage((p) => p + 1)}
                className="rounded-[var(--radius-control)] border border-subtle px-3 py-1 disabled:opacity-50"
              >
                Next
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
