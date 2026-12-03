import { useCallback, useEffect, useState } from "react";

import { ApiClientError, logsApi } from "../../api/client";
import { EmptyState, ErrorBanner, TableSkeleton } from "../../components/StateViews";
import { StatusBadge } from "../../components/StatusBadge";
import type { WhatsAppLogItem } from "../../types/api";

export function WhatsAppLogsPage() {
  const [items, setItems] = useState<WhatsAppLogItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [direction, setDirection] = useState<"" | "INBOUND" | "OUTBOUND">("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const pageSize = 20;

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await logsApi.whatsapp({
        page,
        page_size: pageSize,
        direction: direction || undefined,
      });
      setItems(res.items);
      setTotal(res.total);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.detail : "Unable to load WhatsApp logs.");
    } finally {
      setLoading(false);
    }
  }, [direction, page]);

  useEffect(() => {
    void load();
  }, [load]);

  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <select
          aria-label="Filter by direction"
          value={direction}
          onChange={(e) => {
            setPage(1);
            setDirection(e.target.value as "" | "INBOUND" | "OUTBOUND");
          }}
          className="rounded-[var(--radius-control)] border border-subtle bg-surface px-3 py-2 text-sm text-primary"
        >
          <option value="">All Directions</option>
          <option value="INBOUND">INBOUND</option>
          <option value="OUTBOUND">OUTBOUND</option>
        </select>
      </div>

      {error && <ErrorBanner message={error} onRetry={load} />}

      {loading ? (
        <TableSkeleton rows={6} />
      ) : items.length === 0 ? (
        <EmptyState
          title="No WhatsApp activity logs"
          description="Inbound and outbound WhatsApp messages will appear here."
        />
      ) : (
        <div className="overflow-x-auto rounded-[var(--radius-card)] border border-subtle bg-surface">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead className="border-b border-subtle bg-canvas text-xs uppercase text-secondary">
              <tr>
                <th className="px-4 py-3">Timestamp</th>
                <th className="px-4 py-3">Direction</th>
                <th className="px-4 py-3">Phone (Masked)</th>
                <th className="px-4 py-3">Type</th>
                <th className="px-4 py-3">Summary</th>
                <th className="px-4 py-3">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-subtle">
              {items.map((row) => (
                <tr key={row.id} className="hover:bg-canvas">
                  <td className="px-4 py-3 text-secondary">
                    {new Date(row.created_at).toLocaleString()}
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge value={row.direction} />
                  </td>
                  <td className="px-4 py-3 font-mono text-primary">{row.phone_number}</td>
                  <td className="px-4 py-3 font-mono text-xs text-secondary">{row.message_type}</td>
                  <td className="max-w-md truncate px-4 py-3 text-primary">
                    {row.content_summary}
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge value={row.status} />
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
