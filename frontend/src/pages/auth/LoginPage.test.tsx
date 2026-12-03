import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AuthProvider } from "../../auth/AuthContext";
import { LoginPage } from "./LoginPage";
import { setAccessToken } from "../../api/client";

describe("LoginPage", () => {
  afterEach(() => {
    setAccessToken(null);
    vi.restoreAllMocks();
  });

  it("submits credentials and navigates to /admin/dashboard on ADMIN login", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/auth/refresh")) {
          return new Response(null, { status: 401 });
        }
        return new Response(
          JSON.stringify({
            access_token: "admin-jwt",
            token_type: "bearer",
            expires_in: 900,
            user: {
              id: "admin-1",
              email: "admin@utilityconnect.demo",
              full_name: "Demo Admin",
              role: "ADMIN",
              is_active: true,
              created_at: "2026-12-03T00:00:00Z",
              updated_at: "2026-12-03T00:00:00Z",
            },
          }),
          { status: 200 },
        );
      }),
    );

    const onNavigate = vi.fn();
    render(
      <AuthProvider>
        <LoginPage onNavigate={onNavigate} />
      </AuthProvider>,
    );

    fireEvent.change(screen.getByLabelText("Email"), {
      target: { value: "admin@utilityconnect.demo" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "StrongPassword!123" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sign In" }));

    await waitFor(() => {
      expect(onNavigate).toHaveBeenCalledWith("/admin/dashboard", true);
    });
  });
});
