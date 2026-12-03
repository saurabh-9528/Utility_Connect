import { useState, type FormEvent } from "react";

import { ApiClientError } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import { getHomeRouteForRole } from "../../router/Router";

export function LoginPage({ onNavigate }: { onNavigate: (to: string, replace?: boolean) => void }) {
  const { login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!email.trim() || !password) {
      setError("Email and password are required.");
      return;
    }
    setSubmitting(true);
    try {
      const user = await login(email.trim(), password);
      onNavigate(getHomeRouteForRole(user.role), true);
    } catch (err) {
      if (err instanceof ApiClientError) {
        setError(err.detail);
      } else {
        setError("Sign-in failed. Please try again.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-canvas px-4">
      <div className="w-full max-w-md rounded-[var(--radius-card)] border border-subtle bg-surface p-8">
        <div className="flex items-center justify-between">
          <h1 className="text-2xl font-semibold text-primary">Utility Connect</h1>
          <span className="rounded-full bg-status-info-bg px-2.5 py-0.5 font-mono text-xs font-medium text-status-info">
            DEMO
          </span>
        </div>
        <p className="mt-1 text-sm text-secondary">Operations & Management Dashboard Sign-In</p>

        {error && (
          <div
            role="alert"
            className="mt-4 rounded-[var(--radius-control)] border border-status-danger bg-status-danger-bg px-3 py-2 text-sm text-primary"
          >
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="mt-6 flex flex-col gap-4">
          <div>
            <label htmlFor="login-email" className="block text-sm font-medium text-primary">
              Email
            </label>
            <input
              id="login-email"
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="admin@utilityconnect.demo"
              className="mt-1 w-full rounded-[var(--radius-control)] border border-subtle bg-surface px-3 py-2 text-sm text-primary focus:border-brand focus:outline-none focus:ring-1 focus:ring-brand"
            />
          </div>

          <div>
            <label htmlFor="login-password" className="block text-sm font-medium text-primary">
              Password
            </label>
            <input
              id="login-password"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="mt-1 w-full rounded-[var(--radius-control)] border border-subtle bg-surface px-3 py-2 text-sm text-primary focus:border-brand focus:outline-none focus:ring-1 focus:ring-brand"
            />
          </div>

          <button
            type="submit"
            disabled={submitting}
            className="mt-2 rounded-[var(--radius-control)] bg-brand px-4 py-2.5 text-sm font-medium text-white hover:bg-brand-hover disabled:opacity-50"
          >
            {submitting ? "Signing in..." : "Sign In"}
          </button>
        </form>
      </div>
    </div>
  );
}
