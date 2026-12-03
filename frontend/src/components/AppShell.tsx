import { useState, type ReactNode } from "react";

import { useAuth } from "../auth/AuthContext";
import { NavLink } from "../router/Router";
import { StatusBadge } from "./StatusBadge";

interface NavItem {
  label: string;
  to: string;
}

const ADMIN_NAV: NavItem[] = [
  { label: "Dashboard", to: "/admin/dashboard" },
  { label: "Consumers", to: "/admin/consumers" },
  { label: "Meter Readings", to: "/admin/readings" },
  { label: "Grievances", to: "/admin/grievances" },
  { label: "Staff Management", to: "/admin/staff" },
  { label: "Reports & Analytics", to: "/admin/reports" },
  { label: "WhatsApp Logs", to: "/admin/logs/whatsapp" },
  { label: "Audit Logs", to: "/admin/logs/audit" },
  { label: "Settings", to: "/admin/settings" },
];

const STAFF_NAV: NavItem[] = [
  { label: "Staff Dashboard", to: "/staff/dashboard" },
  { label: "Assigned Grievances", to: "/staff/grievances" },
  { label: "Reading Verification", to: "/staff/readings" },
];

export function AppShell({
  currentPath,
  title,
  onNavigate,
  children,
}: {
  currentPath: string;
  title: string;
  onNavigate: (to: string) => void;
  children: ReactNode;
}) {
  const { user, logout } = useAuth();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);

  if (!user) return null;

  const navItems = user.role === "ADMIN" ? ADMIN_NAV : STAFF_NAV;

  const handleLogout = async () => {
    setLoggingOut(true);
    try {
      await logout();
      onNavigate("/login");
    } finally {
      setLoggingOut(false);
    }
  };

  const renderLinks = () => (
    <nav aria-label="Primary navigation" className="mt-4 flex flex-col gap-1">
      {navItems.map((item) => {
        const active = currentPath === item.to || currentPath.startsWith(`${item.to}/`);
        return (
          <NavLink
            key={item.to}
            to={item.to}
            onNavigate={onNavigate}
            onClick={() => setMobileOpen(false)}
            className={`rounded-[var(--radius-control)] px-3 py-2 text-sm font-medium transition-colors ${
              active ? "bg-brand text-white" : "text-slate-300 hover:bg-slate-800 hover:text-white"
            }`}
          >
            {item.label}
          </NavLink>
        );
      })}
    </nav>
  );

  return (
    <div className="flex min-h-screen bg-canvas font-sans text-primary">
      {/* Desktop Sidebar */}
      <aside
        aria-label="Sidebar navigation"
        className="hidden w-60 shrink-0 flex-col bg-sidebar p-4 text-white lg:flex"
      >
        <div className="flex items-center justify-between border-b border-slate-800 pb-4">
          <span className="text-base font-semibold tracking-tight">Utility Connect</span>
          <span className="rounded-full bg-slate-800 px-2 py-0.5 text-xs font-medium text-slate-300">
            DEMO
          </span>
        </div>
        {renderLinks()}
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div
          className="fixed inset-0 z-40 flex bg-slate-900/50 lg:hidden"
          onClick={() => setMobileOpen(false)}
        >
          <aside
            aria-label="Mobile navigation"
            className="flex w-64 flex-col bg-sidebar p-4 text-white"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-slate-800 pb-4">
              <span className="text-base font-semibold">Utility Connect</span>
              <button
                type="button"
                aria-label="Close navigation menu"
                onClick={() => setMobileOpen(false)}
                className="text-xs text-slate-300 hover:text-white"
              >
                Close
              </button>
            </div>
            {renderLinks()}
          </aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-16 items-center justify-between gap-4 border-b border-subtle bg-surface px-4 sm:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              aria-label="Open navigation menu"
              onClick={() => setMobileOpen(true)}
              className="rounded-[var(--radius-control)] border border-subtle px-2.5 py-1.5 text-xs font-medium text-primary hover:bg-canvas lg:hidden"
            >
              Menu
            </button>
            <h1 className="truncate text-base font-semibold text-primary">{title}</h1>
          </div>

          <div className="flex items-center gap-3">
            <span className="hidden rounded-full bg-status-info-bg px-2.5 py-0.5 font-mono text-xs font-medium text-status-info sm:inline-flex">
              MOCK MODE
            </span>
            <span className="hidden text-sm text-secondary sm:inline">{user.full_name}</span>
            <StatusBadge value={user.role} />
            <button
              type="button"
              disabled={loggingOut}
              onClick={handleLogout}
              className="rounded-[var(--radius-control)] border border-subtle px-3 py-1.5 text-xs font-medium text-primary hover:bg-canvas disabled:opacity-50"
            >
              {loggingOut ? "Signing out..." : "Logout"}
            </button>
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1440px] flex-1 p-4 sm:p-6">{children}</main>
      </div>
    </div>
  );
}
