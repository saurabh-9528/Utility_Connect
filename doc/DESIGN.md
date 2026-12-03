# UI/UX Design Specification
## Utility Connect — Operations & Management Dashboard

**Document Status:** Draft — Cycle 0 (Documentation Foundation)  
**Version:** 1.0.0  
**Last Updated:** 2026-12-01  
**Authorization Scope:** Design Specification Only (No UI code authorized)

---

## 1. Design Philosophy & Visual Direction

**Utility Connect** is an operational utility service platform used daily by Support Staff and System Administrators. The interface must prioritize **clarity, speed of triage, trust, and zero visual clutter**.

- **Clarity Over Decoration:** Dense operational data (meter photos, OCR confidence, grievance timelines) is presented with clear visual hierarchy and generous breathing room.
- **Side-by-Side Verification:** Reading verification pairs the raw meter photo (with zoom/rotate controls) directly next to the OCR output and historical consumption chart to minimize cognitive load.
- **Trust & Auditability:** Every status badge, action button, and state transition provides clear feedback, confirmation dialogs for destructive/irreversible actions, and visible audit trails.
- **Visual Direction:** Clean, modern civic-tech / enterprise SaaS aesthetic — crisp slate surfaces, high-contrast typography, and restrained semantic accents.

---

## 2. Design Tokens

### 2.1 Color Palette
| Token | Hex | Usage |
|-------|-----|-------|
| `--bg-canvas` | `#F8FAFC` | Main application background |
| `--bg-surface` | `#FFFFFF` | Cards, tables, modals, top header |
| `--bg-sidebar` | `#0F172A` | Left navigation rail (dark slate) |
| `--text-primary` | `#0F172A` | Headings, primary table values |
| `--text-secondary` | `#475569` | Labels, metadata, timestamps |
| `--text-muted` | `#94A3B8` | Placeholders, disabled text |
| `--border-subtle` | `#E2E8F0` | Card borders, table dividers |
| `--brand-primary` | `#0284C7` | Primary buttons, active links, focus rings |
| `--brand-hover` | `#0369A1` | Primary button hover state |
| `--status-success` | `#16A34A` / `#DCFCE7` | Approved readings, Resolved tickets |
| `--status-warning` | `#D97706` / `#FEF3C7` | Pending review, Medium priority |
| `--status-danger` | `#DC2626` / `#FEE2E2` | Rejected, Overdue, High priority, Errors |
| `--status-info` | `#2563EB` / `#DBEAFE` | In Progress, WhatsApp active sessions |

### 2.2 Typography
- **Primary Font:** `Inter`, system-ui, -apple-system, sans-serif
- **Monospace Font:** `JetBrains Mono`, monospace (used for **Consumer Numbers**, **Ticket IDs**, **Meter Readings**, **OCR Confidence**, and **IP/Audit IDs**)
- **Scale:** Page Title `24px (600)`, Section Header `18px (600)`, Card Title `15px (600)`, Body `14px (400)`, Table Cell `13px (400)`, Caption/Badge `12px (500)`

### 2.3 Spacing & Radius
- **Base Unit:** `4px` (`4, 8, 12, 16, 24, 32, 48px`)
- **Border Radius:** Cards `8px`, Buttons/Inputs `6px`, Badges `9999px` (pill)
- **Elevation:** Flat borders (`1px solid #E2E8F0`) for cards; subtle shadow (`0 10px 25px rgba(15,23,42,0.12)`) reserved for Modals, Dropdowns, and Toasts.

---

## 3. Layout & Core Components

### 3.1 App Shell
- **Sidebar (`240px` fixed on desktop, collapsible to `64px` icon rail or slide-over drawer on mobile):** Brand logo + Prototype Demo badge, role-filtered navigation links, active route indicator.
- **Header (`64px` height):** Page breadcrumb, global quick search (Ticket ID / Consumer Number), Transport Mode indicator (`MOCK MODE` / `SANDBOX`), User profile menu (Name, Role badge, Logout).
- **Main Content Area:** Max width `1440px`, `24px` padding, responsive 12-column CSS grid.

### 3.2 Reusable UI Components
- **KPI Cards:** Label, large tabular metric, delta/trend pill, optional click-through filter.
- **Data Tables:** Sticky header, sortable columns, server-side pagination, filter bar (status, date range, search), row-click navigation, and explicit column alignment (right-align numbers).
- **Forms:** Top-aligned labels, inline validation messages below fields, required field indicators, disabled submit state during async requests.
- **Dialogs (Modals):** Used for confirmations (e.g., Reject Reading with mandatory reason, Reassign Grievance, Deactivate Staff). Escape-key and backdrop-click dismissible unless submitting.
- **Toasts:** Top-right stackable notifications (`Success`, `Error`, `Info`), auto-dismiss after 4s (errors persist until dismissed).

### 3.3 Standard UI States
- **Loading State:** Skeleton loaders matching card/table geometry (never a blank screen or jarring layout shift).
- **Empty State:** Centered icon, clear explanation (e.g., *"No readings pending verification"*), and optional primary CTA or "Clear filters" button.
- **Error State:** Non-destructive inline alert banner with retry action; never expose raw stack traces.

### 3.4 Responsive Behavior & Accessibility
- **Breakpoints:** Desktop (`>= 1280px`), Tablet (`768px–1279px`, collapsed sidebar), Mobile (`< 768px`, drawer nav + stacked cards).
- **WCAG 2.1 AA:** Minimum `4.5:1` text contrast, visible `:focus-visible` outlines, full keyboard navigation for tables/modals, `aria-label` on icon-only buttons, and `aria-live="polite"` on toast regions.

---

## 4. Navigation Structure

### Admin Navigation
1. Dashboard
2. Consumers
3. Meter Readings (with badge for Pending Verification)
4. Grievances (with badge for Open/Unassigned)
5. Staff Management
6. Reports & Analytics
7. WhatsApp Activity Logs
8. Audit Logs
9. Settings

### Staff Navigation
1. Staff Dashboard
2. Assigned Grievances
3. Reading Verification Tasks

---

## 5. Screen Specifications — Admin Role (12 Screens)

1. **Admin Dashboard (`/admin/dashboard`)**
   - 4 KPI cards: Total Consumers (Sample), Pending Reading Reviews, Open Grievances, Avg OCR Confidence.
   - Charts: Daily Meter Readings (Auto-Approved vs Flagged) & Grievance Volume by Category.
   - Quick-action queues: Top 5 Urgent Grievances & Top 5 Flagged Readings.
2. **Consumer Management (`/admin/consumers`)**
   - Searchable/paginated table of synthetic consumers (`Consumer No`, `Name`, `Phone (Masked by default, e.g. +91******1234)`, `Meter Serial`, `Tariff`, `Sample Data` tag).
   - Unmasked phone reveal is restricted to `ADMIN` via an explicit "Reveal" action that writes an `audit_logs` entry.
   - "Add Sample Consumer" modal & "View Details" action.
3. **Consumer Details (`/admin/consumers/:id`)**
   - Profile header card, Sample Billing History table, Meter Reading History table, and Linked Grievances table.
4. **Meter Reading Management (`/admin/readings`)**
   - Filterable table of all submitted readings (`Reading ID`, `Consumer`, `OCR Value`, `Confidence %`, `Status`, `Timestamp`).
   - Quick link to Verification view for `PENDING_REVIEW` items.
5. **Reading Verification (`/admin/readings/:id/verify`)**
   - **Split-pane layout:** Left pane displays zoomable/rotatable meter photo; Right pane displays OCR extracted digits, confidence score, previous verified reading, consumption delta, historical consumption mini-chart, and validation flags.
   - Actions: **Approve Reading**, **Correct & Approve** (numeric input + note), **Reject** (mandatory reason modal -> triggers consumer notification).
6. **Grievance Management (`/admin/grievances`)**
   - Filterable table (`Ticket ID`, `Consumer`, `Category`, `Priority`, `Status`, `Assigned Staff`, `Created At`).
   - Single-row staff assignment action.
7. **Grievance Details (`/admin/grievances/:id`)**
   - Ticket header (ID, Status pill, Priority, SLA age), Consumer summary card, Complaint description & attachment preview, Interactive **Event Timeline** (status changes, public replies, internal staff notes), and Status/Assignment control panel.
8. **Staff Management (`/admin/staff`)**
   - Table of Staff/Admin users (`Name`, `Email`, `Role`, `Active Assigned Grievances`, `Status`).
   - Create Staff modal, Toggle Active/Inactive status, Reset Password trigger.
9. **Reports (`/admin/reports`)**
   - Date range & entity selectors (Readings Summary, Grievance SLA Report, OCR Accuracy Report).
   - Summary preview table + **Export CSV** button.
10. **WhatsApp Activity Logs (`/admin/logs/whatsapp`)**
    - Read-only chronological log of inbound/outbound messages (`Timestamp`, `Direction`, `Phone (Masked)`, `Type`, `Summary`, `Transport Status: MOCKED | SENT | FAILED`).
11. **Audit Logs (`/admin/logs/audit`)**
    - Immutable security log (`Timestamp`, `Actor`, `Role`, `Action`, `Entity`, `IP Address`, `Metadata JSON` expandable drawer).
12. **Settings (`/admin/settings`)**
    - Configurable prototype parameters: OCR auto-approval confidence threshold, consumption spike multiplier, WhatsApp session TTL, and **QR Code Entry Generator** (select intent, preview & download PNG/SVG QR).

---

## 6. Screen Specifications — Staff Role (4 Routes + 1 Embedded Workflow Panel)

1. **Staff Dashboard (`/staff/dashboard`)**
   - Personal KPI cards: My Open Grievances, My Pending Reading Reviews, Resolved This Week.
   - Prioritized worklist combining assigned grievances and verification tasks.
2. **Assigned Grievances (`/staff/grievances`)**
   - Filtered table showing only grievances assigned to the logged-in Staff member (`Status`, `Priority`, `Ticket ID`, `Consumer`, `Last Updated`).
3. **Reading Verification Tasks (`/staff/readings`)**
   - Queue of `PENDING_REVIEW` meter readings awaiting staff verification, sorted oldest-first, opening the shared Split-Pane Verification workflow.
4. **Complaint Details (`/staff/grievances/:id`)**
   - Focused view of an assigned grievance: consumer info, meter/bill context, event timeline, and ability to add internal notes or consumer-facing responses.
5. **Status Updates (Embedded Workflow Panel within `/staff/grievances/:id` — not a separate route)**
   - Guided state-transition panel embedded inside Complaint Details allowing Staff to move tickets through valid transitions (`OPEN -> IN_PROGRESS -> PENDING_CONSUMER -> RESOLVED`) with mandatory resolution summary when marking `RESOLVED`.
