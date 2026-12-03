import { useCallback, useEffect, useState, type FormEvent } from "react";

import { ApiClientError, consumersApi } from "../../api/client";
import { Modal } from "../../components/Modal";
import { EmptyState, ErrorBanner, TableSkeleton } from "../../components/StateViews";
import { StatusBadge } from "../../components/StatusBadge";
import { useToast } from "../../components/Toast";
import type { Consumer } from "../../types/api";

export function ConsumersPage({ onNavigate }: { onNavigate: (to: string) => void }) {
  const { pushToast } = useToast();
  const [items, setItems] = useState<Consumer[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [activeFilter, setActiveFilter] = useState<"all" | "true" | "false">("all");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [modalOpen, setModalOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [consumerNumber, setConsumerNumber] = useState("");
  const [fullName, setFullName] = useState("");
  const [phoneNumber, setPhoneNumber] = useState("");
  const [address, setAddress] = useState("");
  const [meterSerial, setMeterSerial] = useState("");
  const [tariffCategory, setTariffCategory] = useState("DOMESTIC");
  const [expectedDigits, setExpectedDigits] = useState("6");
  const [demoPin, setDemoPin] = useState("");

  const pageSize = 20;

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await consumersApi.list({
        page,
        page_size: pageSize,
        search: search.trim() || undefined,
        is_active: activeFilter === "all" ? undefined : activeFilter === "true",
      });
      setItems(res.items);
      setTotal(res.total);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.detail : "Failed to load consumers.");
    } finally {
      setLoading(false);
    }
  }, [activeFilter, page, search]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    setFormError(null);
    setSaving(true);
    try {
      await consumersApi.create({
        consumer_number: consumerNumber,
        full_name: fullName,
        phone_number: phoneNumber,
        address,
        meter_serial: meterSerial,
        tariff_category: tariffCategory,
        expected_digit_count: expectedDigits ? Number(expectedDigits) : null,
        demo_pin: demoPin.trim() ? demoPin.trim() : null,
        is_sample_data: true,
      });
      pushToast("success", "Sample consumer created.");
      setModalOpen(false);
      setConsumerNumber("");
      setFullName("");
      setPhoneNumber("");
      setAddress("");
      setMeterSerial("");
      setDemoPin("");
      await load();
    } catch (err) {
      setFormError(err instanceof ApiClientError ? err.detail : "Unable to create consumer.");
    } finally {
      setSaving(false);
    }
  };

  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="search"
            aria-label="Search consumers"
            placeholder="Search number, name, phone, meter..."
            value={search}
            onChange={(e) => {
              setPage(1);
              setSearch(e.target.value);
            }}
            className="w-64 rounded-[var(--radius-control)] border border-subtle bg-surface px-3 py-2 text-sm text-primary focus:border-brand focus:outline-none"
          />
          <select
            aria-label="Filter by active status"
            value={activeFilter}
            onChange={(e) => {
              setPage(1);
              setActiveFilter(e.target.value as "all" | "true" | "false");
            }}
            className="rounded-[var(--radius-control)] border border-subtle bg-surface px-3 py-2 text-sm text-primary focus:border-brand focus:outline-none"
          >
            <option value="all">All Statuses</option>
            <option value="true">Active</option>
            <option value="false">Inactive</option>
          </select>
        </div>

        <button
          type="button"
          onClick={() => setModalOpen(true)}
          className="rounded-[var(--radius-control)] bg-brand px-4 py-2 text-sm font-medium text-white hover:bg-brand-hover"
        >
          Add Sample Consumer
        </button>
      </div>

      {error && <ErrorBanner message={error} onRetry={load} />}

      {loading ? (
        <TableSkeleton rows={6} />
      ) : items.length === 0 ? (
        <EmptyState
          title="No consumers found"
          description="Try clearing search filters or add a new sample consumer."
          actionLabel="Clear filters"
          onAction={() => {
            setSearch("");
            setActiveFilter("all");
            setPage(1);
          }}
        />
      ) : (
        <div className="overflow-x-auto rounded-[var(--radius-card)] border border-subtle bg-surface">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead className="border-b border-subtle bg-canvas text-xs uppercase text-secondary">
              <tr>
                <th className="px-4 py-3">Consumer No</th>
                <th className="px-4 py-3">Name</th>
                <th className="px-4 py-3">Phone (Masked)</th>
                <th className="px-4 py-3">Meter Serial</th>
                <th className="px-4 py-3">Tariff</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-subtle">
              {items.map((c) => (
                <tr key={c.id} className="hover:bg-canvas">
                  <td className="px-4 py-3 font-mono font-medium text-primary">
                    {c.consumer_number}
                  </td>
                  <td className="px-4 py-3 text-primary">
                    <span>{c.full_name}</span>
                    {c.is_sample_data && (
                      <span className="ml-2">
                        <StatusBadge value="SAMPLE" label="Sample" />
                      </span>
                    )}
                  </td>
                  <td className="px-4 py-3 font-mono text-secondary">{c.phone_number}</td>
                  <td className="px-4 py-3 font-mono text-secondary">{c.meter_serial}</td>
                  <td className="px-4 py-3 text-secondary">{c.tariff_category}</td>
                  <td className="px-4 py-3">
                    <StatusBadge value={c.is_active ? "ACTIVE" : "INACTIVE"} />
                  </td>
                  <td className="px-4 py-3 text-right">
                    <button
                      type="button"
                      onClick={() => onNavigate(`/admin/consumers/${c.id}`)}
                      className="rounded-[var(--radius-control)] border border-subtle px-3 py-1 text-xs font-medium text-primary hover:bg-canvas"
                    >
                      View Details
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
        open={modalOpen}
        title="Add Sample Consumer"
        onClose={() => setModalOpen(false)}
        disableDismiss={saving}
      >
        {formError && (
          <div className="mb-3 rounded-[var(--radius-control)] border border-status-danger bg-status-danger-bg px-3 py-2 text-xs text-primary">
            {formError}
          </div>
        )}
        <form onSubmit={handleCreate} className="space-y-3 text-sm">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-medium text-primary">Consumer Number *</label>
              <input
                required
                value={consumerNumber}
                onChange={(e) => setConsumerNumber(e.target.value)}
                placeholder="UC-100099"
                className="mt-1 w-full rounded-[var(--radius-control)] border border-subtle px-3 py-2 font-mono text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-primary">
                Phone Number (E.164) *
              </label>
              <input
                required
                value={phoneNumber}
                onChange={(e) => setPhoneNumber(e.target.value)}
                placeholder="+919000010099"
                className="mt-1 w-full rounded-[var(--radius-control)] border border-subtle px-3 py-2 font-mono text-sm"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-primary">Full Name *</label>
            <input
              required
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              className="mt-1 w-full rounded-[var(--radius-control)] border border-subtle px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-primary">Address *</label>
            <input
              required
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              className="mt-1 w-full rounded-[var(--radius-control)] border border-subtle px-3 py-2 text-sm"
            />
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div>
              <label className="block text-xs font-medium text-primary">Meter Serial *</label>
              <input
                required
                value={meterSerial}
                onChange={(e) => setMeterSerial(e.target.value)}
                placeholder="MTR-1099"
                className="mt-1 w-full rounded-[var(--radius-control)] border border-subtle px-3 py-2 font-mono text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-primary">Tariff *</label>
              <input
                required
                value={tariffCategory}
                onChange={(e) => setTariffCategory(e.target.value)}
                className="mt-1 w-full rounded-[var(--radius-control)] border border-subtle px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-primary">Expected Digits</label>
              <input
                type="number"
                min={1}
                max={12}
                value={expectedDigits}
                onChange={(e) => setExpectedDigits(e.target.value)}
                className="mt-1 w-full rounded-[var(--radius-control)] border border-subtle px-3 py-2 font-mono text-sm"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-primary">
              Demo PIN (optional, 4-12 digits)
            </label>
            <input
              type="password"
              value={demoPin}
              onChange={(e) => setDemoPin(e.target.value)}
              className="mt-1 w-full rounded-[var(--radius-control)] border border-subtle px-3 py-2 font-mono text-sm"
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              disabled={saving}
              onClick={() => setModalOpen(false)}
              className="rounded-[var(--radius-control)] border border-subtle px-4 py-2 text-xs font-medium text-primary"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-[var(--radius-control)] bg-brand px-4 py-2 text-xs font-medium text-white hover:bg-brand-hover disabled:opacity-50"
            >
              {saving ? "Saving..." : "Create Consumer"}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
