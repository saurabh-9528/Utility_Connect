import { useCallback, useEffect, useState, type FormEvent } from "react";

import { ApiClientError, fetchProtectedBlob, readingsApi } from "../../api/client";
import { Modal } from "../../components/Modal";
import { CardSkeleton, ErrorBanner } from "../../components/StateViews";
import { StatusBadge } from "../../components/StatusBadge";
import { useToast } from "../../components/Toast";
import type { MeterReading } from "../../types/api";

export function ReadingVerifyPage({
  readingId,
  backPath,
  onNavigate,
}: {
  readingId: string;
  backPath: string;
  onNavigate: (to: string) => void;
}) {
  const { pushToast } = useToast();
  const [reading, setReading] = useState<MeterReading | null>(null);
  const [imageUrl, setImageUrl] = useState<string | null>(null);
  const [imageUnavailable, setImageUnavailable] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [rotation, setRotation] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [correctedValue, setCorrectedValue] = useState("");
  const [note, setNote] = useState("");
  const [rejectOpen, setRejectOpen] = useState(false);
  const [rejectReason, setRejectReason] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    setImageUnavailable(false);
    try {
      const data = await readingsApi.get(readingId);
      setReading(data);
      setCorrectedValue(data.consumer_confirmed_value ?? data.ocr_extracted_value ?? "");
      try {
        const blobUrl = await fetchProtectedBlob(`/media/${data.image_path}`);
        setImageUrl(blobUrl);
      } catch {
        setImageUnavailable(true);
      }
    } catch (err) {
      setError(err instanceof ApiClientError ? err.detail : "Unable to load meter reading.");
    } finally {
      setLoading(false);
    }
  }, [readingId]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    return () => {
      if (imageUrl) URL.revokeObjectURL(imageUrl);
    };
  }, [imageUrl]);

  const handleApprove = async () => {
    if (!reading) return;
    setSubmitting(true);
    try {
      const updated = await readingsApi.approve(reading.id, note.trim() || undefined);
      setReading(updated);
      pushToast("success", "Reading approved.");
    } catch (err) {
      pushToast("error", err instanceof ApiClientError ? err.detail : "Approval failed.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleCorrect = async (e: FormEvent) => {
    e.preventDefault();
    if (!reading) return;
    setSubmitting(true);
    try {
      const updated = await readingsApi.correct(
        reading.id,
        correctedValue,
        note.trim() || undefined,
      );
      setReading(updated);
      pushToast("success", "Reading corrected and approved.");
    } catch (err) {
      pushToast("error", err instanceof ApiClientError ? err.detail : "Correction failed.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleReject = async (e: FormEvent) => {
    e.preventDefault();
    if (!reading || rejectReason.trim().length < 3) return;
    setSubmitting(true);
    try {
      const updated = await readingsApi.reject(reading.id, rejectReason.trim());
      setReading(updated);
      setRejectOpen(false);
      pushToast("info", "Reading rejected.");
    } catch (err) {
      pushToast("error", err instanceof ApiClientError ? err.detail : "Rejection failed.");
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) return <CardSkeleton count={2} />;
  if (error) return <ErrorBanner message={error} onRetry={load} />;
  if (!reading) return null;

  const isPending = reading.validation_status === "PENDING_REVIEW";

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <button
          type="button"
          onClick={() => onNavigate(backPath)}
          className="text-xs font-medium text-brand hover:text-brand-hover"
        >
          Back to Readings
        </button>
        <StatusBadge value={reading.validation_status} />
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* Left Pane: Protected Meter Photo */}
        <section className="rounded-[var(--radius-card)] border border-subtle bg-surface p-5">
          <div className="flex items-center justify-between border-b border-subtle pb-3">
            <h2 className="text-base font-semibold text-primary">Meter Photo</h2>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => setZoom((z) => Math.max(0.5, z - 0.25))}
                className="rounded-[var(--radius-control)] border border-subtle px-2 py-1 text-xs"
              >
                -
              </button>
              <button
                type="button"
                onClick={() => setZoom((z) => Math.min(2.5, z + 0.25))}
                className="rounded-[var(--radius-control)] border border-subtle px-2 py-1 text-xs"
              >
                +
              </button>
              <button
                type="button"
                onClick={() => setRotation((r) => (r + 90) % 360)}
                className="rounded-[var(--radius-control)] border border-subtle px-2 py-1 text-xs"
              >
                Rotate
              </button>
            </div>
          </div>

          <div className="mt-4 flex min-h-72 items-center justify-center overflow-auto rounded-[var(--radius-control)] border border-subtle bg-canvas p-4">
            {imageUrl ? (
              <img
                src={imageUrl}
                alt="Submitted utility meter"
                style={{
                  transform: `scale(${zoom}) rotate(${rotation}deg)`,
                }}
                className="max-h-96 object-contain transition-transform"
              />
            ) : (
              <p className="text-xs text-secondary">
                {imageUnavailable
                  ? `Protected media unavailable for ${reading.image_path}`
                  : "Loading meter photo..."}
              </p>
            )}
          </div>
        </section>

        {/* Right Pane: OCR & Verification Actions */}
        <section className="rounded-[var(--radius-card)] border border-subtle bg-surface p-5">
          <h2 className="text-base font-semibold text-primary">OCR & Validation Details</h2>
          <dl className="mt-4 grid grid-cols-2 gap-4 border-b border-subtle pb-4 text-sm">
            <div>
              <dt className="text-xs text-secondary">OCR Extracted</dt>
              <dd className="mt-1 font-mono text-lg font-semibold text-primary">
                {reading.ocr_extracted_value ?? "N/A"}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-secondary">OCR Confidence</dt>
              <dd className="mt-1 font-mono text-lg font-semibold text-primary">
                {reading.ocr_confidence
                  ? `${(Number(reading.ocr_confidence) * 100).toFixed(0)}%`
                  : "N/A"}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-secondary">Consumer Confirmed</dt>
              <dd className="mt-1 font-mono text-primary">
                {reading.consumer_confirmed_value ?? "N/A"}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-secondary">Final Verified</dt>
              <dd className="mt-1 font-mono text-primary">
                {reading.final_verified_value ?? "Pending"}
              </dd>
            </div>
          </dl>

          {reading.flag_reason && (
            <div className="mt-4 rounded-[var(--radius-control)] border border-status-warning bg-status-warning-bg px-3 py-2 text-xs text-primary">
              <strong>Flag / Note:</strong> {reading.flag_reason}
            </div>
          )}

          {isPending && (
            <form onSubmit={handleCorrect} className="mt-5 space-y-4 text-sm">
              <div>
                <label className="block text-xs font-medium text-primary">
                  Verified Reading Value
                </label>
                <input
                  type="number"
                  step="0.01"
                  min={0}
                  required
                  value={correctedValue}
                  onChange={(e) => setCorrectedValue(e.target.value)}
                  className="mt-1 w-full rounded-[var(--radius-control)] border border-subtle px-3 py-2 font-mono text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-primary">
                  Review Note (optional)
                </label>
                <input
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  className="mt-1 w-full rounded-[var(--radius-control)] border border-subtle px-3 py-2 text-sm"
                />
              </div>
              <div className="flex flex-wrap gap-2 pt-2">
                <button
                  type="button"
                  disabled={submitting}
                  onClick={handleApprove}
                  className="rounded-[var(--radius-control)] bg-status-success px-4 py-2 text-xs font-medium text-white disabled:opacity-50"
                >
                  Approve As-Is
                </button>
                <button
                  type="submit"
                  disabled={submitting}
                  className="rounded-[var(--radius-control)] bg-brand px-4 py-2 text-xs font-medium text-white hover:bg-brand-hover disabled:opacity-50"
                >
                  Correct & Approve
                </button>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => setRejectOpen(true)}
                  className="rounded-[var(--radius-control)] bg-status-danger px-4 py-2 text-xs font-medium text-white disabled:opacity-50"
                >
                  Reject
                </button>
              </div>
            </form>
          )}
        </section>
      </div>

      <Modal
        open={rejectOpen}
        title="Reject Meter Reading"
        onClose={() => setRejectOpen(false)}
        disableDismiss={submitting}
      >
        <form onSubmit={handleReject} className="space-y-4 text-sm">
          <div>
            <label className="block text-xs font-medium text-primary">
              Rejection Reason (mandatory, min 3 chars) *
            </label>
            <textarea
              required
              minLength={3}
              rows={3}
              value={rejectReason}
              onChange={(e) => setRejectReason(e.target.value)}
              className="mt-1 w-full rounded-[var(--radius-control)] border border-subtle px-3 py-2 text-sm"
            />
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              disabled={submitting}
              onClick={() => setRejectOpen(false)}
              className="rounded-[var(--radius-control)] border border-subtle px-4 py-2 text-xs font-medium"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="rounded-[var(--radius-control)] bg-status-danger px-4 py-2 text-xs font-medium text-white disabled:opacity-50"
            >
              Confirm Reject
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
