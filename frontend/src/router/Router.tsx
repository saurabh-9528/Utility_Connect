import {
  useCallback,
  useEffect,
  useState,
  type AnchorHTMLAttributes,
  type MouseEvent,
  type ReactNode,
} from "react";

import { useAuth } from "../auth/AuthContext";
import type { UserRole } from "../types/api";

export function getHomeRouteForRole(role: UserRole): string {
  return role === "ADMIN" ? "/admin/dashboard" : "/staff/dashboard";
}

export function useLocationPath(): [string, (to: string, replace?: boolean) => void] {
  const [path, setPath] = useState(() => window.location.pathname || "/");

  useEffect(() => {
    const onPop = () => setPath(window.location.pathname || "/");
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const navigate = useCallback((to: string, replace = false) => {
    if (window.location.pathname === to) return;
    if (replace) {
      window.history.replaceState(null, "", to);
    } else {
      window.history.pushState(null, "", to);
    }
    setPath(to);
  }, []);

  return [path, navigate];
}

interface LinkProps extends AnchorHTMLAttributes<HTMLAnchorElement> {
  to: string;
  onNavigate: (to: string) => void;
}

export function NavLink({ to, onNavigate, onClick, children, ...rest }: LinkProps) {
  const handleClick = (e: MouseEvent<HTMLAnchorElement>) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    onClick?.(e);
    onNavigate(to);
  };
  return (
    <a href={to} onClick={handleClick} {...rest}>
      {children}
    </a>
  );
}

export function ProtectedRoute({
  allowedRoles,
  onNavigate,
  children,
}: {
  allowedRoles?: UserRole[];
  onNavigate: (to: string, replace?: boolean) => void;
  children: ReactNode;
}) {
  const { user, isLoading } = useAuth();

  useEffect(() => {
    if (isLoading) return;
    if (!user) {
      onNavigate("/login", true);
      return;
    }
    if (allowedRoles && !allowedRoles.includes(user.role)) {
      onNavigate(getHomeRouteForRole(user.role), true);
    }
  }, [allowedRoles, isLoading, onNavigate, user]);

  if (isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-canvas text-sm text-secondary">
        Verifying session...
      </div>
    );
  }
  if (!user || (allowedRoles && !allowedRoles.includes(user.role))) {
    return null;
  }
  return <>{children}</>;
}
