import { useCallback, useEffect, useState } from "react";

import { ApiClientError, logsApi } from "../../api/client";
import { EmptyState, ErrorBanner, TableSkeleton } from "../../components/StateViews";
import { StatusBadge } from "../../components/StatusBadge";
import type { AuditLogItem } from "../../types/api";

export function AuditLogsPage() {
  const [items, setItems] = useState<AuditLogItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [actionFilter, setActionFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const pageSize = 20;

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await logsApi.audit({
        page,
        page_size: pageSize,
        action: actionFilter.trim() || undefined,
      });
      setItems(res.items);
      setTotal(res.total);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.detail : "Unable to load audit logs.");
    } finally {
      setLoading(false);
    }
  }, [actionFilter, page]);

  useEffect(() => {
    void load();
  }, [load]);

  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <input
          type="search"
          aria-label="Filter by audit action"
          placeholder="Filter by action (e.g. AUTH_LOGIN_SUCCESS)"
          value={actionFilter}
          onChange={(e) => {
            setPage(1);
            setActionFilter(e.target.value);
          }}
          className="w-80 rounded-[var(--radius-control)] border border-subtle bg-surface px-3 py-2 font-mono text-xs text-primary"
        />
      </div>

      {error && <ErrorBanner message={error} onRetry={load} />}

      {loading ? (
        <TableSkeleton rows={6} />
      ) : items.length === 0 ? (
        <EmptyState
          title="No audit log entries"
          description="Immutable security and operational events will appear here."
        />
      ) : (
        <div className="overflow-x-auto rounded-[var(--radius-card)] border border-subtle bg-surface">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead className="border-b border-subtle bg-canvas text-xs uppercase text-secondary">
              <tr>
                <th className="px-4 py-3">Timestamp</th>
                <th className="px-4 py-3">Role</th>
                <th className="px-4 py-3">Action</th>
                <th className="px-4 py-3">Entity</th>
                <th className="px-4 py-3">IP Address</th>
                <th className="px-4 py-3">Metadata</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-subtle">
              {items.map((row) => (
                <tr key={row.id} className="hover:bg-canvas">
                  <td className="px-4 py-3 text-secondary">
                    {new Date(row.created_at).toLocaleString()}
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge value={row.actor_role} />
                  </td>
                  <td className="px-4 py-3 font-mono text-xs font-medium text-primary">
                    {row.action}
                  </td>
                  <td className="px-4 py-3 font-mono text-xs text-secondary">
                    {row.entity_type}
                    {row.entity_id ? `:${row.entity_id.slice(0, 12)}` : ""}
                  </td>
                  <td className="px-4 py-3 font-mono text-xs text-secondary">
                    {row.ip_address ?? "N/A"}
                  </td>
                  <td className="max-w-xs truncate px-4 py-3 font-mono text-xs text-secondary">
                    {JSON.stringify(row.metadata_)}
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
