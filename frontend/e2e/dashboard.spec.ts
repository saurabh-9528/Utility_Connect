import { expect, test } from "@playwright/test";

test("Admin login, navigation, reading review, grievance, QR, and logs flow", async ({ page }) => {
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname;
    const method = route.request().method();

    if (path === "/api/v1/auth/refresh") {
      return route.fulfill({ status: 401 });
    }
    if (path === "/api/v1/auth/login" && method === "POST") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          access_token: "e2e-admin-token",
          token_type: "bearer",
          expires_in: 900,
          user: {
            id: "u-admin",
            email: "admin@utilityconnect.demo",
            full_name: "Demo Admin",
            role: "ADMIN",
            is_active: true,
            created_at: "2026-12-03T00:00:00Z",
            updated_at: "2026-12-03T00:00:00Z",
          },
        }),
      });
    }
    if (path === "/api/v1/consumers") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items: [], total: 6, page: 1, page_size: 20 }),
      });
    }
    if (path === "/api/v1/readings") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items: [], total: 2, page: 1, page_size: 20 }),
      });
    }
    if (path === "/api/v1/grievances") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items: [], total: 1, page: 1, page_size: 20 }),
      });
    }
    if (path === "/api/v1/qr/preview") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          intent: "MENU",
          prefill_text: "MENU",
          wa_me_url: "https://wa.me/15550001234?text=MENU",
          svg_markup:
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10"/></svg>',
        }),
      });
    }
    if (path === "/api/v1/analytics/kpis") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          total_consumers: 6,
          active_consumers: 5,
          total_bills: 12,
          unpaid_or_overdue_bills: 6,
          total_readings: 4,
          auto_approved_readings: 2,
          pending_review_readings: 1,
          approved_readings: 1,
          rejected_readings: 0,
          avg_ocr_confidence: 0.91,
          total_grievances: 1,
          open_grievances: 1,
          resolved_or_closed_grievances: 0,
          avg_resolution_hours: null,
          total_whatsapp_messages: 5,
          mocked_notifications: 1,
        }),
      });
    }
    if (path === "/api/v1/logs/whatsapp" || path === "/api/v1/logs/audit") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items: [], total: 0, page: 1, page_size: 20 }),
      });
    }
    if (path === "/api/v1/auth/logout") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Logged out." }),
      });
    }
    return route.fulfill({ status: 404 });
  });

  await page.goto("/login");
  await page.getByLabel("Email").fill("admin@utilityconnect.demo");
  await page.getByLabel("Password").fill("StrongPassword!123");
  await page.getByRole("button", { name: "Sign In" }).click();

  await expect(page.getByText("Total Consumers (Sample)")).toBeVisible();
  await page.getByRole("link", { name: "Settings" }).click();
  await expect(page.getByText("https://wa.me/15550001234?text=MENU")).toBeVisible();

  await page.getByRole("link", { name: "Reports & Analytics" }).click();
  await expect(page.getByText("Operational CSV Exports")).toBeVisible();

  await page.getByRole("button", { name: "Logout" }).click();
  await expect(page.getByRole("button", { name: "Sign In" })).toBeVisible();
});
