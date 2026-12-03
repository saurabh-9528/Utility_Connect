import { useCallback, useEffect, useState } from "react";

import { ApiClientError, consumersApi, readingsApi } from "../../api/client";
import { CardSkeleton, EmptyState, ErrorBanner } from "../../components/StateViews";
import { StatusBadge } from "../../components/StatusBadge";
import { useToast } from "../../components/Toast";
import type { Consumer, MeterReading } from "../../types/api";

export function ConsumerDetailPage({
  consumerId,
  onNavigate,
}: {
  consumerId: string;
  onNavigate: (to: string) => void;
}) {
  const { pushToast } = useToast();
  const [consumer, setConsumer] = useState<Consumer | null>(null);
  const [readings, setReadings] = useState<MeterReading[]>([]);
  const [revealedPhone, setRevealedPhone] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [toggling, setToggling] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [c, r] = await Promise.all([
        consumersApi.get(consumerId),
        readingsApi.list({ consumer_id: consumerId, page: 1, page_size: 10 }),
      ]);
      setConsumer(c);
      setReadings(r.items);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.detail : "Unable to load consumer details.");
    } finally {
      setLoading(false);
    }
  }, [consumerId]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleRevealPhone = async () => {
    try {
      const res = await consumersApi.revealPhone(consumerId);
      setRevealedPhone(res.phone_number);
      pushToast("info", "Phone reveal logged to audit trail.");
    } catch (err) {
      pushToast("error", err instanceof ApiClientError ? err.detail : "Unable to reveal phone.");
    }
  };

  const handleToggleActive = async () => {
    if (!consumer) return;
    setToggling(true);
    try {
      const updated = consumer.is_active
        ? await consumersApi.deactivate(consumer.id)
        : await consumersApi.activate(consumer.id);
      setConsumer(updated);
      pushToast("success", updated.is_active ? "Consumer activated." : "Consumer deactivated.");
    } catch (err) {
      pushToast("error", err instanceof ApiClientError ? err.detail : "Status update failed.");
    } finally {
      setToggling(false);
    }
  };

  if (loading) return <CardSkeleton count={2} />;
  if (error) return <ErrorBanner message={error} onRetry={load} />;
  if (!consumer) return null;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <button
          type="button"
          onClick={() => onNavigate("/admin/consumers")}
          className="text-xs font-medium text-brand hover:text-brand-hover"
        >
          Back to Consumers
        </button>
        <button
          type="button"
          disabled={toggling}
          onClick={handleToggleActive}
          className="rounded-[var(--radius-control)] border border-subtle bg-surface px-3 py-1.5 text-xs font-medium text-primary hover:bg-canvas disabled:opacity-50"
        >
          {consumer.is_active ? "Deactivate Consumer" : "Activate Consumer"}
        </button>
      </div>

      <section className="rounded-[var(--radius-card)] border border-subtle bg-surface p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <p className="font-mono text-sm font-semibold text-brand">{consumer.consumer_number}</p>
            <h2 className="mt-1 text-xl font-semibold text-primary">{consumer.full_name}</h2>
            <p className="mt-1 text-sm text-secondary">{consumer.address}</p>
          </div>
          <div className="flex items-center gap-2">
            <StatusBadge value={consumer.is_active ? "ACTIVE" : "INACTIVE"} />
            {consumer.is_sample_data && <StatusBadge value="SAMPLE" label="Sample Data" />}
          </div>
        </div>

        <dl className="mt-6 grid grid-cols-1 gap-4 border-t border-subtle pt-4 text-sm sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <dt className="text-xs text-secondary">Phone Number</dt>
            <dd className="mt-1 flex items-center gap-2 font-mono text-primary">
              <span>{revealedPhone ?? consumer.phone_number}</span>
              {!revealedPhone && (
                <button
                  type="button"
                  onClick={handleRevealPhone}
                  className="rounded-[var(--radius-control)] border border-subtle px-2 py-0.5 font-sans text-xs font-medium text-brand hover:bg-canvas"
                >
                  Reveal
                </button>
              )}
            </dd>
          </div>
          <div>
            <dt className="text-xs text-secondary">Meter Serial</dt>
            <dd className="mt-1 font-mono text-primary">{consumer.meter_serial}</dd>
          </div>
          <div>
            <dt className="text-xs text-secondary">Tariff Category</dt>
            <dd className="mt-1 text-primary">{consumer.tariff_category}</dd>
          </div>
          <div>
            <dt className="text-xs text-secondary">Expected Meter Digits</dt>
            <dd className="mt-1 font-mono text-primary">
              {consumer.expected_digit_count ?? "Unset"}
            </dd>
          </div>
        </dl>
      </section>

      <section className="rounded-[var(--radius-card)] border border-subtle bg-surface p-6">
        <h3 className="text-base font-semibold text-primary">Meter Reading History</h3>
        <div className="mt-4">
          {readings.length === 0 ? (
            <EmptyState
              title="No meter readings yet"
              description="Submitted meter readings for this consumer will appear here."
            />
          ) : (
            <div className="divide-y divide-subtle text-sm">
              {readings.map((r) => (
                <div key={r.id} className="flex items-center justify-between gap-4 py-3">
                  <div>
                    <p className="font-mono text-primary">
                      {r.final_verified_value ??
                        r.consumer_confirmed_value ??
                        r.ocr_extracted_value ??
                        "N/A"}
                    </p>
                    <p className="text-xs text-secondary">
                      {new Date(r.created_at).toLocaleString()}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <StatusBadge value={r.validation_status} />
                    <button
                      type="button"
                      onClick={() => onNavigate(`/admin/readings/${r.id}/verify`)}
                      className="rounded-[var(--radius-control)] border border-subtle px-3 py-1 text-xs font-medium"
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
  );
}
