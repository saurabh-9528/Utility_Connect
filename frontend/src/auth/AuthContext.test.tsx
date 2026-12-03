import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AuthProvider } from "./AuthContext";
import { ProtectedRoute } from "../router/Router";
import { setAccessToken } from "../api/client";

describe("AuthContext and ProtectedRoute RBAC", () => {
  afterEach(() => {
    setAccessToken(null);
    vi.restoreAllMocks();
  });

  it("redirects unauthenticated users to /login", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(null, { status: 401 })),
    );
    const onNavigate = vi.fn();

    render(
      <AuthProvider>
        <ProtectedRoute allowedRoles={["ADMIN"]} onNavigate={onNavigate}>
          <div>Protected Content</div>
        </ProtectedRoute>
      </AuthProvider>,
    );

    await waitFor(() => {
      expect(onNavigate).toHaveBeenCalledWith("/login", true);
    });
    expect(screen.queryByText("Protected Content")).not.toBeInTheDocument();
  });

  it("redirects STAFF away from ADMIN-only routes to /staff/dashboard", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/auth/refresh")) {
          return new Response(
            JSON.stringify({
              access_token: "staff-token",
              token_type: "bearer",
              expires_in: 900,
            }),
            { status: 200 },
          );
        }
        return new Response(
          JSON.stringify({
            id: "u-1",
            email: "staff@example.com",
            full_name: "Staff User",
            role: "STAFF",
            is_active: true,
            created_at: "2026-12-03T00:00:00Z",
            updated_at: "2026-12-03T00:00:00Z",
          }),
          { status: 200 },
        );
      }),
    );
    const onNavigate = vi.fn();

    render(
      <AuthProvider>
        <ProtectedRoute allowedRoles={["ADMIN"]} onNavigate={onNavigate}>
          <div>Admin Secret</div>
        </ProtectedRoute>
      </AuthProvider>,
    );

    await waitFor(() => {
      expect(onNavigate).toHaveBeenCalledWith("/staff/dashboard", true);
    });
    expect(screen.queryByText("Admin Secret")).not.toBeInTheDocument();
  });
});
