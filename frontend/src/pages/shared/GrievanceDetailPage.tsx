import { useCallback, useEffect, useState, type FormEvent } from "react";

import { ApiClientError, grievancesApi } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import { CardSkeleton, ErrorBanner } from "../../components/StateViews";
import { StatusBadge } from "../../components/StatusBadge";
import { useToast } from "../../components/Toast";
import type { GrievanceDetail, GrievanceStatus } from "../../types/api";

const TERMINAL_STATUSES: GrievanceStatus[] = ["CLOSED", "REJECTED"];

export function GrievanceDetailPage({
  grievanceId,
  backPath,
  onNavigate,
}: {
  grievanceId: string;
  backPath: string;
  onNavigate: (to: string) => void;
}) {
  const { user } = useAuth();
  const { pushToast } = useToast();
  const [grievance, setGrievance] = useState<GrievanceDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [nextStatus, setNextStatus] = useState<GrievanceStatus>("IN_PROGRESS");
  const [statusNote, setStatusNote] = useState("");
  const [commentText, setCommentText] = useState("");
  const [isInternal, setIsInternal] = useState(false);
  const [assigneeId, setAssigneeId] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await grievancesApi.get(grievanceId);
      setGrievance(data);
      setAssigneeId(data.assigned_to ?? "");
    } catch (err) {
      setError(err instanceof ApiClientError ? err.detail : "Unable to load grievance details.");
    } finally {
      setLoading(false);
    }
  }, [grievanceId]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleStatusUpdate = async (e: FormEvent) => {
    e.preventDefault();
    if (!grievance) return;
    setSubmitting(true);
    try {
      const updated = await grievancesApi.updateStatus(grievance.id, nextStatus, statusNote.trim());
      setGrievance(updated);
      setStatusNote("");
      pushToast("success", `Status updated to ${updated.status}.`);
    } catch (err) {
      pushToast("error", err instanceof ApiClientError ? err.detail : "Status update failed.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleComment = async (e: FormEvent) => {
    e.preventDefault();
    if (!grievance || !commentText.trim()) return;
    setSubmitting(true);
    try {
      const updated = await grievancesApi.addComment(grievance.id, commentText.trim(), isInternal);
      setGrievance(updated);
      setCommentText("");
      pushToast("success", "Timeline note added.");
    } catch (err) {
      pushToast("error", err instanceof ApiClientError ? err.detail : "Failed to add comment.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleAssign = async (e: FormEvent) => {
    e.preventDefault();
    if (!grievance || !assigneeId.trim()) return;
    setSubmitting(true);
    try {
      const updated = await grievancesApi.assign(
        grievance.id,
        assigneeId.trim(),
        "Updated assignment via dashboard.",
      );
      setGrievance(updated);
      pushToast("success", "Grievance assigned.");
    } catch (err) {
      pushToast("error", err instanceof ApiClientError ? err.detail : "Assignment failed.");
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) return <CardSkeleton count={2} />;
  if (error) return <ErrorBanner message={error} onRetry={load} />;
  if (!grievance) return null;

  const isTerminal = TERMINAL_STATUSES.includes(grievance.status);

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <button
          type="button"
          onClick={() => onNavigate(backPath)}
          className="text-xs font-medium text-brand hover:text-brand-hover"
        >
          Back to Grievances
        </button>
        <div className="flex items-center gap-2">
          <StatusBadge value={grievance.priority} />
          <StatusBadge value={grievance.status} />
        </div>
      </div>

      <section className="rounded-[var(--radius-card)] border border-subtle bg-surface p-6">
        <p className="font-mono text-sm font-semibold text-brand">{grievance.ticket_id}</p>
        <h2 className="mt-1 text-lg font-semibold text-primary">
          {grievance.category.replace(/_/g, " ")}
        </h2>
        <p className="mt-2 text-sm text-secondary">{grievance.description}</p>
        <div className="mt-4 flex flex-wrap gap-6 border-t border-subtle pt-3 text-xs text-secondary">
          <span>Created: {new Date(grievance.created_at).toLocaleString()}</span>
          <span>
            Assigned To: <span className="font-mono">{grievance.assigned_to ?? "Unassigned"}</span>
          </span>
          {grievance.resolved_at && (
            <span>Resolved: {new Date(grievance.resolved_at).toLocaleString()}</span>
          )}
        </div>
      </section>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {/* Event Timeline */}
        <section className="rounded-[var(--radius-card)] border border-subtle bg-surface p-6 lg:col-span-2">
          <h3 className="text-base font-semibold text-primary">Event Timeline</h3>
          <ol className="mt-4 space-y-4 border-l-2 border-subtle pl-4">
            {grievance.events.map((ev) => (
              <li key={ev.id} className="text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium text-primary">
                    {ev.event_type.replace(/_/g, " ")}
                  </span>
                  <StatusBadge value={ev.actor_type} />
                  {ev.is_internal && <StatusBadge value="MEDIUM" label="Internal Note" />}
                  <span className="text-xs text-secondary">
                    {new Date(ev.created_at).toLocaleString()}
                  </span>
                </div>
                {ev.old_value !== null || ev.new_value !== null ? (
                  <p className="mt-1 font-mono text-xs text-secondary">
                    {ev.old_value ?? "NONE"} -&gt; {ev.new_value ?? "NONE"}
                  </p>
                ) : null}
                <p className="mt-1 text-sm text-primary">{ev.note}</p>
              </li>
            ))}
          </ol>

          <form
            onSubmit={handleComment}
            className="mt-6 space-y-3 border-t border-subtle pt-4 text-sm"
          >
            <label className="block text-xs font-medium text-primary">Add Timeline Comment</label>
            <textarea
              required
              rows={2}
              value={commentText}
              onChange={(e) => setCommentText(e.target.value)}
              placeholder="Add an internal note or consumer update..."
              className="w-full rounded-[var(--radius-control)] border border-subtle px-3 py-2 text-sm"
            />
            <div className="flex items-center justify-between">
              <label className="flex items-center gap-2 text-xs text-secondary">
                <input
                  type="checkbox"
                  checked={isInternal}
                  onChange={(e) => setIsInternal(e.target.checked)}
                />
                Internal staff/admin note
              </label>
              <button
                type="submit"
                disabled={submitting}
                className="rounded-[var(--radius-control)] bg-brand px-4 py-1.5 text-xs font-medium text-white hover:bg-brand-hover disabled:opacity-50"
              >
                Post Comment
              </button>
            </div>
          </form>
        </section>

        {/* Status & Assignment Controls */}
        <aside className="space-y-4">
          <section className="rounded-[var(--radius-card)] border border-subtle bg-surface p-5">
            <h3 className="text-base font-semibold text-primary">Status Transition</h3>
            {isTerminal ? (
              <p className="mt-2 text-xs text-secondary">
                This grievance is in a terminal state ({grievance.status}) and cannot be reopened or
                modified per business rules.
              </p>
            ) : (
              <form onSubmit={handleStatusUpdate} className="mt-4 space-y-3 text-sm">
                <div>
                  <label className="block text-xs font-medium text-primary">Next Status</label>
                  <select
                    value={nextStatus}
                    onChange={(e) => setNextStatus(e.target.value as GrievanceStatus)}
                    className="mt-1 w-full rounded-[var(--radius-control)] border border-subtle px-3 py-2 text-sm"
                  >
                    <option value="IN_PROGRESS">IN_PROGRESS</option>
                    <option value="PENDING_CONSUMER">PENDING_CONSUMER</option>
                    <option value="RESOLVED">RESOLVED</option>
                    <option value="CLOSED">CLOSED</option>
                    <option value="REJECTED">REJECTED</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-primary">
                    Transition Note *
                  </label>
                  <textarea
                    required
                    minLength={3}
                    rows={2}
                    value={statusNote}
                    onChange={(e) => setStatusNote(e.target.value)}
                    className="mt-1 w-full rounded-[var(--radius-control)] border border-subtle px-3 py-2 text-sm"
                  />
                </div>
                <button
                  type="submit"
                  disabled={submitting}
                  className="w-full rounded-[var(--radius-control)] bg-brand px-4 py-2 text-xs font-medium text-white hover:bg-brand-hover disabled:opacity-50"
                >
                  Update Status
                </button>
              </form>
            )}
          </section>

          {user?.role === "ADMIN" && !isTerminal && (
            <section className="rounded-[var(--radius-card)] border border-subtle bg-surface p-5">
              <h3 className="text-base font-semibold text-primary">Assign Staff</h3>
              <form onSubmit={handleAssign} className="mt-3 space-y-3 text-sm">
                <input
                  required
                  value={assigneeId}
                  onChange={(e) => setAssigneeId(e.target.value)}
                  placeholder="Staff User UUID"
                  className="w-full rounded-[var(--radius-control)] border border-subtle px-3 py-2 font-mono text-xs"
                />
                <button
                  type="submit"
                  disabled={submitting}
                  className="w-full rounded-[var(--radius-control)] border border-subtle px-4 py-2 text-xs font-medium text-primary hover:bg-canvas disabled:opacity-50"
                >
                  Update Assignment
                </button>
              </form>
            </section>
          )}
        </aside>
      </div>
    </div>
  );
}
