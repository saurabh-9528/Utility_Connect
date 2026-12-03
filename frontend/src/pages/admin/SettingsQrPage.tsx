import { useCallback, useEffect, useState, type FormEvent } from "react";

import { ApiClientError, fetchProtectedBlob, qrApi } from "../../api/client";
import { CardSkeleton, EmptyState, ErrorBanner } from "../../components/StateViews";
import { useToast } from "../../components/Toast";
import type { QRIntent, QRLinkPreviewResponse } from "../../types/api";

const PRESET_INTENTS: { value: QRIntent; label: string }[] = [
  { value: "MENU", label: "MENU (Main Menu)" },
  { value: "SUBMIT_READING", label: "SUBMIT_READING (Meter Photo)" },
  { value: "CHECK_BILL", label: "CHECK_BILL (Sample Bill Lookup)" },
  { value: "FILE_GRIEVANCE", label: "FILE_GRIEVANCE (Register Complaint)" },
  { value: "TRACK_TICKET", label: "TRACK_TICKET (Ticket Status)" },
  { value: "CUSTOM", label: "CUSTOM (Custom Prefill Text)" },
];

export function SettingsQrPage() {
  const { pushToast } = useToast();
  const [intent, setIntent] = useState<QRIntent>("MENU");
  const [customText, setCustomText] = useState("");
  const [preview, setPreview] = useState<QRLinkPreviewResponse | null>(null);
  const [svgBlobUrl, setSvgBlobUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [downloading, setDownloading] = useState<"svg" | "png" | null>(null);

  const loadPreview = useCallback(async (targetIntent: QRIntent, custom?: string) => {
    setLoading(true);
    setError(null);
    try {
      const res = await qrApi.preview(targetIntent, custom);
      setPreview(res);
      const blob = new Blob([res.svg_markup], { type: "image/svg+xml" });
      const nextUrl = URL.createObjectURL(blob);
      setSvgBlobUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev);
        return nextUrl;
      });
    } catch (err) {
      setError(err instanceof ApiClientError ? err.detail : "Unable to generate QR preview.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadPreview("MENU");
  }, [loadPreview]);

  useEffect(() => {
    return () => {
      if (svgBlobUrl) URL.revokeObjectURL(svgBlobUrl);
    };
  }, [svgBlobUrl]);

  const handleGenerate = async (e: FormEvent) => {
    e.preventDefault();
    await loadPreview(intent, intent === "CUSTOM" ? customText.trim() : undefined);
  };

  const handleCopyLink = async () => {
    if (!preview) return;
    try {
      await navigator.clipboard.writeText(preview.wa_me_url);
      pushToast("success", "wa.me link copied to clipboard.");
    } catch {
      pushToast("error", "Unable to copy link to clipboard.");
    }
  };

  const handleDownload = async (format: "svg" | "png") => {
    setDownloading(format);
    try {
      const path = qrApi.downloadUrl(
        intent,
        format,
        intent === "CUSTOM" ? customText.trim() : undefined,
      );
      const blobUrl = await fetchProtectedBlob(path);
      const link = document.createElement("a");
      link.href = blobUrl;
      link.download = `utility-connect-${intent.toLowerCase()}.${format}`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(blobUrl);
      pushToast("success", `Downloaded ${format.toUpperCase()} QR code.`);
    } catch (err) {
      pushToast("error", err instanceof ApiClientError ? err.detail : "QR download failed.");
    } finally {
      setDownloading(null);
    }
  };

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
      <section className="rounded-[var(--radius-card)] border border-subtle bg-surface p-6">
        <h2 className="text-base font-semibold text-primary">WhatsApp QR Code Entry Generator</h2>
        <p className="mt-1 text-sm text-secondary">
          Generate scannable <span className="font-mono">wa.me</span> deep links that route
          consumers directly into verification and the selected workflow.
        </p>

        <form onSubmit={handleGenerate} className="mt-5 space-y-4 text-sm">
          <div>
            <label htmlFor="qr-intent" className="block text-xs font-medium text-primary">
              Entry Intent
            </label>
            <select
              id="qr-intent"
              value={intent}
              onChange={(e) => {
                const next = e.target.value as QRIntent;
                setIntent(next);
                if (next !== "CUSTOM") {
                  void loadPreview(next);
                }
              }}
              className="mt-1 w-full rounded-[var(--radius-control)] border border-subtle bg-surface px-3 py-2 text-sm text-primary"
            >
              {PRESET_INTENTS.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
          </div>

          {intent === "CUSTOM" && (
            <div>
              <label htmlFor="qr-custom-text" className="block text-xs font-medium text-primary">
                Custom Prefill Text (max 100 chars) *
              </label>
              <input
                id="qr-custom-text"
                required
                maxLength={100}
                value={customText}
                onChange={(e) => setCustomText(e.target.value)}
                placeholder="e.g. CHECK_BILL"
                className="mt-1 w-full rounded-[var(--radius-control)] border border-subtle px-3 py-2 font-mono text-sm text-primary"
              />
            </div>
          )}

          <button
            type="submit"
            disabled={loading}
            className="rounded-[var(--radius-control)] bg-brand px-4 py-2 text-xs font-medium text-white hover:bg-brand-hover disabled:opacity-50"
          >
            {loading ? "Generating..." : "Generate QR Preview"}
          </button>
        </form>
      </section>

      <section className="rounded-[var(--radius-card)] border border-subtle bg-surface p-6">
        <h2 className="text-base font-semibold text-primary">QR Preview & Download</h2>

        {error && (
          <div className="mt-4">
            <ErrorBanner
              message={error}
              onRetry={() =>
                loadPreview(intent, intent === "CUSTOM" ? customText.trim() : undefined)
              }
            />
          </div>
        )}

        {loading ? (
          <div className="mt-4">
            <CardSkeleton count={1} />
          </div>
        ) : preview && svgBlobUrl ? (
          <div className="mt-4 space-y-4">
            <div className="flex justify-center rounded-[var(--radius-control)] border border-subtle bg-canvas p-6">
              <img
                src={svgBlobUrl}
                alt={`WhatsApp QR code for ${preview.intent}`}
                className="h-56 w-56"
              />
            </div>

            <div className="rounded-[var(--radius-control)] border border-subtle bg-canvas p-3">
              <p className="text-xs font-medium text-secondary">Shareable wa.me Deep Link</p>
              <p className="mt-1 break-all font-mono text-xs text-primary">{preview.wa_me_url}</p>
            </div>

            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={handleCopyLink}
                className="rounded-[var(--radius-control)] border border-subtle bg-surface px-3 py-2 text-xs font-medium text-primary hover:bg-canvas"
              >
                Copy Link
              </button>
              <button
                type="button"
                disabled={downloading !== null}
                onClick={() => handleDownload("svg")}
                className="rounded-[var(--radius-control)] bg-brand px-3 py-2 text-xs font-medium text-white hover:bg-brand-hover disabled:opacity-50"
              >
                {downloading === "svg" ? "Downloading..." : "Download SVG"}
              </button>
              <button
                type="button"
                disabled={downloading !== null}
                onClick={() => handleDownload("png")}
                className="rounded-[var(--radius-control)] border border-subtle bg-surface px-3 py-2 text-xs font-medium text-primary hover:bg-canvas disabled:opacity-50"
              >
                {downloading === "png" ? "Downloading..." : "Download PNG"}
              </button>
            </div>
          </div>
        ) : (
          <div className="mt-4">
            <EmptyState
              title="No QR preview yet"
              description="Select an intent and click Generate QR Preview."
            />
          </div>
        )}
      </section>
    </div>
  );
}
