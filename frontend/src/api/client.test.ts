import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiClientError, apiRequest, setAccessToken } from "./client";

describe("API client single-flight refresh and error handling", () => {
  afterEach(() => {
    setAccessToken(null);
    vi.restoreAllMocks();
  });

  it("deduplicates concurrent 401 refresh calls into a single /auth/refresh", async () => {
    setAccessToken("expired-token");
    let refreshCount = 0;

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/auth/refresh")) {
        refreshCount += 1;
        expect(init?.credentials).toBe("include");
        return new Response(
          JSON.stringify({
            access_token: "fresh-token",
            token_type: "bearer",
            expires_in: 900,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }

      const authHeader = new Headers(init?.headers).get("Authorization");
      if (authHeader === "Bearer expired-token") {
        return new Response(
          JSON.stringify({ detail: "Token expired", error_code: "AUTH_EXPIRED" }),
          { status: 401, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify({ ok: true, url }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    vi.stubGlobal("fetch", fetchMock);

    const [r1, r2] = await Promise.all([
      apiRequest<{ ok: boolean }>("/consumers"),
      apiRequest<{ ok: boolean }>("/readings"),
    ]);

    expect(r1.ok).toBe(true);
    expect(r2.ok).toBe(true);
    expect(refreshCount).toBe(1);
  });

  it("normalizes structured API errors into ApiClientError", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(
            JSON.stringify({
              detail: "Insufficient permissions.",
              error_code: "AUTH_INSUFFICIENT_ROLE",
            }),
            { status: 403, headers: { "Content-Type": "application/json" } },
          ),
      ),
    );

    await expect(apiRequest("/consumers")).rejects.toMatchObject({
      name: "ApiClientError",
      status: 403,
      detail: "Insufficient permissions.",
      errorCode: "AUTH_INSUFFICIENT_ROLE",
    } satisfies Partial<ApiClientError>);
  });
});
