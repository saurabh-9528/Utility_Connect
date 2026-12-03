import { useCallback, useEffect, useState, type FormEvent } from "react";

import { ApiClientError, consumersApi, grievancesApi } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import { Modal } from "../../components/Modal";
import { EmptyState, ErrorBanner, TableSkeleton } from "../../components/StateViews";
import { StatusBadge } from "../../components/StatusBadge";
import { useToast } from "../../components/Toast";
import type {
  Consumer,
  Grievance,
  GrievanceCategory,
  GrievancePriority,
  GrievanceStatus,
} from "../../types/api";

export function GrievancesPage({
  basePath,
  onNavigate,
}: {
  basePath: "/admin/grievances" | "/staff/grievances";
  onNavigate: (to: string) => void;
}) {
  const { user } = useAuth();
  const { pushToast } = useToast();
  const [items, setItems] = useState<Grievance[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [statusFilter, setStatusFilter] = useState<GrievanceStatus | "">("");
  const [categoryFilter, setCategoryFilter] = useState<GrievanceCategory | "">("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [createOpen, setCreateOpen] = useState(false);
  const [consumers, setConsumers] = useState<Consumer[]>([]);
  const [consumerId, setConsumerId] = useState("");
  const [category, setCategory] = useState<GrievanceCategory>("HIGH_BILL");
  const [priority, setPriority] = useState<GrievancePriority>("MEDIUM");
  const [description, setDescription] = useState("");
  const [saving, setSaving] = useState(false);

  const pageSize = 20;
  const isAdmin = user?.role === "ADMIN";

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await grievancesApi.list({
        page,
        page_size: pageSize,
        status: statusFilter || undefined,
        category: categoryFilter || undefined,
      });
      setItems(res.items);
      setTotal(res.total);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.detail : "Failed to load grievances.");
    } finally {
      setLoading(false);
    }
  }, [categoryFilter, page, statusFilter]);

  useEffect(() => {
    void load();
  }, [load]);

  const openCreateModal = async () => {
    setCreateOpen(true);
    if (isAdmin && consumers.length === 0) {
      try {
        const res = await consumersApi.list({ page: 1, page_size: 50 });
        setConsumers(res.items);
        if (res.items.length > 0) setConsumerId(res.items[0].id);
      } catch {
        // Ignore; user can paste UUID or retry
      }
    }
  };

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      const created = await grievancesApi.create({
        consumer_id: consumerId,
        category,
        priority,
        description,
        auto_assign: true,
      });
      pushToast("success", `Ticket ${created.ticket_id} created.`);
      setCreateOpen(false);
      setDescription("");
      await load();
    } catch (err) {
      pushToast(
        "error",
        err instanceof ApiClientError ? err.detail : "Unable to create grievance.",
      );
    } finally {
      setSaving(false);
    }
  };

  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-2">
          <select
            aria-label="Filter grievances by status"
            value={statusFilter}
            onChange={(e) => {
              setPage(1);
              setStatusFilter(e.target.value as GrievanceStatus | "");
            }}
            className="rounded-[var(--radius-control)] border border-subtle bg-surface px-3 py-2 text-sm text-primary"
          >
            <option value="">All Statuses</option>
            <option value="OPEN">Open</option>
            <option value="IN_PROGRESS">In Progress</option>
            <option value="PENDING_CONSUMER">Pending Consumer</option>
            <option value="RESOLVED">Resolved</option>
            <option value="CLOSED">Closed</option>
            <option value="REJECTED">Rejected</option>
          </select>

          <select
            aria-label="Filter grievances by category"
            value={categoryFilter}
            onChange={(e) => {
              setPage(1);
              setCategoryFilter(e.target.value as GrievanceCategory | "");
            }}
            className="rounded-[var(--radius-control)] border border-subtle bg-surface px-3 py-2 text-sm text-primary"
          >
            <option value="">All Categories</option>
            <option value="HIGH_BILL">High Bill</option>
            <option value="WRONG_READING">Wrong Reading</option>
            <option value="ESTIMATED_BILL">Estimated Bill</option>
            <option value="PAYMENT_NOT_REFLECTED">Payment Not Reflected</option>
            <option value="OTHER">Other</option>
          </select>
        </div>

        {isAdmin && (
          <button
            type="button"
            onClick={openCreateModal}
            className="rounded-[var(--radius-control)] bg-brand px-4 py-2 text-sm font-medium text-white hover:bg-brand-hover"
          >
            Register Grievance
          </button>
        )}
      </div>

      {error && <ErrorBanner message={error} onRetry={load} />}

      {loading ? (
        <TableSkeleton rows={6} />
      ) : items.length === 0 ? (
        <EmptyState
          title="No grievances found"
          description="No grievance tickets match your current filter."
          actionLabel="Clear filters"
          onAction={() => {
            setStatusFilter("");
            setCategoryFilter("");
            setPage(1);
          }}
        />
      ) : (
        <div className="overflow-x-auto rounded-[var(--radius-card)] border border-subtle bg-surface">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead className="border-b border-subtle bg-canvas text-xs uppercase text-secondary">
              <tr>
                <th className="px-4 py-3">Ticket ID</th>
                <th className="px-4 py-3">Category</th>
                <th className="px-4 py-3">Priority</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Updated</th>
                <th className="px-4 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-subtle">
              {items.map((g) => (
                <tr key={g.id} className="hover:bg-canvas">
                  <td className="px-4 py-3 font-mono font-medium text-primary">{g.ticket_id}</td>
                  <td className="px-4 py-3 text-secondary">{g.category}</td>
                  <td className="px-4 py-3">
                    <StatusBadge value={g.priority} />
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge value={g.status} />
                  </td>
                  <td className="px-4 py-3 text-secondary">
                    {new Date(g.updated_at).toLocaleString()}
                  </td>
                  <td className="px-4 py-3 text-right">
                    <button
                      type="button"
                      onClick={() => onNavigate(`${basePath}/${g.id}`)}
                      className="rounded-[var(--radius-control)] border border-subtle px-3 py-1 text-xs font-medium text-primary hover:bg-canvas"
                    >
                      Open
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

      <Modal
        open={createOpen}
        title="Register Billing Grievance"
        onClose={() => setCreateOpen(false)}
        disableDismiss={saving}
      >
        <form onSubmit={handleCreate} className="space-y-3 text-sm">
          <div>
            <label className="block text-xs font-medium text-primary">Consumer *</label>
            {consumers.length > 0 ? (
              <select
                required
                value={consumerId}
                onChange={(e) => setConsumerId(e.target.value)}
                className="mt-1 w-full rounded-[var(--radius-control)] border border-subtle px-3 py-2 text-sm"
              >
                {consumers.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.consumer_number} — {c.full_name}
                  </option>
                ))}
              </select>
            ) : (
              <input
                required
                value={consumerId}
                onChange={(e) => setConsumerId(e.target.value)}
                placeholder="Consumer UUID"
                className="mt-1 w-full rounded-[var(--radius-control)] border border-subtle px-3 py-2 font-mono text-sm"
              />
            )}
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-primary">Category</label>
              <select
                value={category}
                onChange={(e) => setCategory(e.target.value as GrievanceCategory)}
                className="mt-1 w-full rounded-[var(--radius-control)] border border-subtle px-3 py-2 text-sm"
              >
                <option value="HIGH_BILL">HIGH_BILL</option>
                <option value="WRONG_READING">WRONG_READING</option>
                <option value="ESTIMATED_BILL">ESTIMATED_BILL</option>
                <option value="PAYMENT_NOT_REFLECTED">PAYMENT_NOT_REFLECTED</option>
                <option value="OTHER">OTHER</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-primary">Priority</label>
              <select
                value={priority}
                onChange={(e) => setPriority(e.target.value as GrievancePriority)}
                className="mt-1 w-full rounded-[var(--radius-control)] border border-subtle px-3 py-2 text-sm"
              >
                <option value="LOW">LOW</option>
                <option value="MEDIUM">MEDIUM</option>
                <option value="HIGH">HIGH</option>
              </select>
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-primary">Description *</label>
            <textarea
              required
              minLength={5}
              rows={3}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="mt-1 w-full rounded-[var(--radius-control)] border border-subtle px-3 py-2 text-sm"
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              disabled={saving}
              onClick={() => setCreateOpen(false)}
              className="rounded-[var(--radius-control)] border border-subtle px-4 py-2 text-xs font-medium"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-[var(--radius-control)] bg-brand px-4 py-2 text-xs font-medium text-white hover:bg-brand-hover disabled:opacity-50"
            >
              {saving ? "Creating..." : "Create Ticket"}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
