# Product Requirements Document (PRD)
## Utility Connect — WhatsApp Meter-Reading & Billing Grievance Automation System

**Document Status:** Draft — Cycle 0 (Documentation Foundation)  
**Version:** 1.0.0  
**Last Updated:** 2026-12-01  
**Authorization Scope:** Documentation Only (No implementation authorized)

---

## 1. Project Overview

**Utility Connect** is a modular, secure, and maintainable utility customer service automation platform that pairs a conversational **WhatsApp** interface for consumers with a web-based **Operations & Management Dashboard** for utility staff and administrators.

> **Prototype & Demo Boundary:**  
> Utility Connect is initially a **demonstration and prototype platform** operating exclusively on **controlled sample data** (synthetic consumer profiles, simulated billing cycles, and mock/sandboxed messaging). It does **not** connect to any real electricity or water provider's billing database, ERP, or production customer records.

---

## 2. Problem Statement

Utility service providers face recurring operational bottlenecks in meter reading collection and billing grievance resolution:

1. **Manual Meter Reading Friction:** Door-to-door meter reading is slow, error-prone, and often fails when meters are inaccessible, leading to estimated bills and consumer disputes.
2. **High-Friction Grievance Channels:** Consumers rely on phone queues or physical service centers to report billing discrepancies, resulting in poor visibility, lost tickets, and delayed resolutions.
3. **Lack of Structured Triage:** Support staff lack a unified workspace to verify consumer-submitted meter photos against historical consumption and manage assigned billing complaints with clear SLAs and audit trails.
4. **Disconnected Communication:** Consumers rarely receive proactive status updates on submitted readings or open grievances.

---

## 3. Proposed Solution

Utility Connect automates the end-to-end consumer self-service and back-office review loop:

- **QR-to-WhatsApp Entry:** Consumers scan a QR code (on a sample bill, poster, or portal) that opens a pre-filled WhatsApp chat.
- **Automated Consumer Verification:** A guided WhatsApp conversational flow verifies the consumer against controlled sample records.
- **Photo Submission & OCR:** Consumers upload a photo of their utility meter; an OCR pipeline (OpenCV + Tesseract) extracts the numeric reading and calculates a confidence score.
- **Human-in-the-Loop Validation:** Automated rules flag anomalous readings or low-confidence OCR results for staff verification on the web dashboard.
- **Self-Service Billing Lookup:** Verified consumers can view their latest controlled sample bill summary and payment status via WhatsApp.
- **Grievance Registration & Tracking:** Consumers can file billing grievances via WhatsApp, receive a unique ticket ID, and track status updates conversationally.
- **Role-Based Web Dashboard:** Administrators and Staff manage consumers, verify meter readings, resolve grievances, monitor WhatsApp activity, view analytics, and inspect security audit logs.

---

## 4. Objectives

| ID | Objective | Success Indicator (Prototype) |
|----|-----------|-------------------------------|
| OBJ-1 | Automate meter reading intake via WhatsApp | Consumers can submit meter photos and receive extracted reading confirmation in < 15 seconds (simulated/local). |
| OBJ-2 | Reduce manual data entry via OCR | OpenCV + Tesseract pipeline extracts digits with confidence scoring and routes uncertain cases to staff review. |
| OBJ-3 | Streamline billing grievance lifecycle | Unique ticket generation, staff assignment, status transitions, and automated status notifications. |
| OBJ-4 | Provide full operational visibility | Role-based Admin and Staff dashboards with real-time queues, analytics, and immutable audit logs. |
| OBJ-5 | Enforce strict security & privacy | RBAC, webhook signature verification, input sanitization, PII protection, and zero real utility data exposure. |

---

## 5. Target Users & Roles

### 5.1 Consumer (WhatsApp End-User)
- **Access Channel:** WhatsApp only (no web dashboard login).
- **Capabilities:** Scan QR code, verify identity, view sample bill status, submit meter reading photo, confirm/correct OCR reading, register billing grievance, track ticket status.

### 5.2 Staff (Utility Operations Agent)
- **Access Channel:** Web Dashboard (Role: `STAFF`).
- **Capabilities:** View personal dashboard, review assigned grievances, update grievance statuses and internal/external notes, execute assigned meter reading verification tasks (approve, correct, or reject).
- **Restrictions:** Cannot manage staff accounts, alter system settings, delete consumers, or view global security audit logs.

### 5.3 Administrator (System & Operations Manager)
- **Access Channel:** Web Dashboard (Role: `ADMIN`).
- **Capabilities:** Full system oversight — manage consumers, manage staff accounts, view/reassign all grievances, oversee all meter readings, generate operational reports, inspect WhatsApp activity logs and security audit logs, configure system settings and QR entry campaigns.

---

## 6. Scope: Prototype vs. Future Enhancements

### 6.1 Prototype Scope (Authorized Planned Features)
- Controlled synthetic database of sample consumers and sample billing statements.
- WhatsApp Cloud API webhook receiver & outbound notification dispatcher (with a **Mock/Sandbox Transport** mode for local testing without real WhatsApp messages).
- Conversational state machine for Verification, Meter Reading, Bill Status, Grievance Registration, and Ticket Tracking.
- OpenCV image preprocessing + Tesseract OCR digit extraction with confidence scoring.
- Automated reading validation rules + Staff/Admin manual verification workflow.
- Unique grievance ticket generator (`UC-GRV-YYYYMMDD-XXXX`) and lifecycle management.
- React.js + Vite web dashboard with dedicated Admin and Staff views.
- QR code generation for WhatsApp entry (`wa.me` deep links).
- Operational analytics, CSV report export, WhatsApp activity logs, and immutable audit logs.

### 6.2 Out-of-Scope (Explicitly Excluded from Prototype)
- Integration with any real electricity/water utility ERP, CIS, or billing engine (e.g., SAP IS-U, Oracle CC&B).
- Real payment gateway processing (UPI, credit card, net banking).
- Real-time smart meter (AMI/IoT) telemetry ingestion.
- Native iOS/Android mobile applications.
- Multi-tenant utility company onboarding.
- Automated legal/regulatory dispute arbitration.
- Sending unsolicited marketing broadcasts on WhatsApp.

### 6.3 Future Enhancements (Post-Prototype)
- Pluggable adapter layer for real utility CIS/ERP APIs.
- Cloud Vision / VLM fallback OCR for severely damaged or analog dial meters.
- Multi-language WhatsApp NLP/LLM intent detection (regional languages).
- Payment link generation and webhook reconciliation.
- SLA escalation engine with automated supervisor alerts.

---

## 7. Functional Requirements

### 7.1 Consumer Verification (`FR-VER`)
- **FR-VER-01:** System shall prompt unverified WhatsApp users for their **Consumer Number** (e.g., `UC-100045`).
- **FR-VER-02:** System shall verify the consumer against the controlled sample database by requiring **exact inbound WhatsApp `phone_number` match** against the registered consumer record, OR (for authorized controlled demo testing from an alternate phone number) a dedicated `demo_pin` verified against a stored hash (`demo_pin_hash`). Standalone last-4-digits of a phone number shall **not** be accepted as an independent verification factor.
- **FR-VER-03:** Verified WhatsApp sessions shall expire after a configurable inactivity window (default: 30 minutes).
- **FR-VER-04:** Failed verification attempts shall be rate-limited (max 5 attempts per 15 minutes per phone number) and logged. General inbound WhatsApp webhook messages shall also be rate-limited per phone number (e.g., max 30 messages per minute) to prevent flooding.
- **FR-VER-05:** Verified consumers can send `LOGOUT` or `EXIT` at any time on WhatsApp to immediately terminate their active session.

### 7.2 QR-Code Entry Workflow (`FR-QR`)
- **FR-QR-01:** Admin shall be able to generate downloadable QR codes (PNG/SVG) encoding `https://wa.me/<configured_number>?text=<prefilled_command>`.
- **FR-QR-02:** Supported entry intents: `MENU`, `SUBMIT_READING`, `CHECK_BILL`, `FILE_GRIEVANCE`, `TRACK_TICKET`.
- **FR-QR-03:** When a consumer sends a pre-filled QR command, the bot shall bypass the generic greeting and route directly to verification (if unverified) and then the target workflow.

### 7.3 Meter-Reading & OCR Workflow (`FR-MTR`, `FR-OCR`)
- **FR-MTR-01:** Verified consumers can initiate "Submit Meter Reading" and upload a JPEG/PNG/WebP image via WhatsApp.
- **FR-MTR-02:** System shall validate file type (magic bytes), file size (<= 5 MB), and image dimensions before processing.
- **FR-OCR-01:** OpenCV pipeline shall preprocess the image (grayscale, contrast enhancement, noise reduction, thresholding, deskewing).
- **FR-OCR-02:** Tesseract OCR shall extract numeric meter digits and compute a normalized confidence score (`0.00` to `1.00`).
- **FR-MTR-03:** System shall reply to the consumer with the extracted reading and ask for confirmation (`Confirm` / `Re-upload` / `Enter Manually`).
- **FR-MTR-04:** Validation rules shall evaluate the extracted reading against format rules and the consumer's verified reading history:
  - **Auto-Approved:** Confidence `>= 0.85` (initial configurable threshold subject to Phase 5/12 calibration) AND valid expected meter digit count/format AND at least 2 prior verified readings exist to establish a historical average AND `new_reading > previous_reading` AND consumption within expected threshold (e.g., `<= 3x` historical average).
  - **Pending Review:** Confidence `< 0.85`, OR invalid/unexpected digit count, OR fewer than 2 prior verified readings (first-time/cold-start readings), OR `new_reading == previous_reading` (unchanged reading), OR `new_reading < previous_reading` (rollover/error), OR consumption spike `> 3x` historical average, OR consumer manually overrode OCR.
- **FR-MTR-05:** Staff/Admin can review `Pending Review` readings in the dashboard, inspect the original photo alongside OCR output, and **Approve**, **Correct & Approve**, or **Reject** (with reason).

### 7.4 Bill-Status Workflow (`FR-BIL`)
- **FR-BIL-01:** Verified consumers can request "Check Bill Status".
- **FR-BIL-02:** System shall query the controlled sample billing table and return: Billing Period, Previous/Current Reading, Units Consumed, Amount Due, Due Date, and Payment Status (`PAID`, `UNPAID`, `OVERDUE`).
- **FR-BIL-03:** Data shall be clearly labeled in demo mode as sample/prototype billing data where applicable.

### 7.5 Grievance Registration & Ticket Tracking (`FR-GRV`, `FR-TRK`)
- **FR-GRV-01:** Verified consumers can register a billing grievance by selecting a category (`HIGH_BILL`, `WRONG_READING`, `ESTIMATED_BILL`, `PAYMENT_NOT_REFLECTED`, `OTHER`), providing a description, and optionally attaching supporting media.
- **FR-GRV-02:** System shall generate a unique ticket ID in the format `UC-GRV-YYYYMMDD-XXXX` (e.g., `UC-GRV-20261201-0042`).
- **FR-GRV-03:** New grievances start in `OPEN` status and can be auto-assigned (round-robin/least-loaded) or manually assigned by Admin to a `STAFF` user.
- **FR-TRK-01:** Consumers can track any ticket by entering its Ticket ID or selecting from their recent open tickets via WhatsApp.
- **FR-TRK-02:** Allowed grievance statuses: `OPEN`, `IN_PROGRESS`, `PENDING_CONSUMER`, `RESOLVED`, `CLOSED`, `REJECTED`.

### 7.6 Staff & Admin Dashboard (`FR-DSH`)
- **FR-DSH-01:** Secure login for Admin and Staff with role-based route and API enforcement.
- **FR-DSH-02:** Admin screens: Dashboard, Consumer Management, Consumer Details, Meter Reading Management, Reading Verification, Grievance Management, Grievance Details, Staff Management, Reports, WhatsApp Activity Logs, Audit Logs, Settings.
- **FR-DSH-03:** Staff screens: Staff Dashboard, Assigned Grievances, Reading Verification Tasks, Complaint Details, Status Updates.

### 7.7 Notifications (`FR-NTF`)
- **FR-NTF-01:** System shall queue WhatsApp notifications on key events: Reading Approved/Rejected, Grievance Created, Grievance Assigned/In Progress, Grievance Resolved/Closed.
- **FR-NTF-02:** All outbound notifications must respect the active transport mode (`MOCK` vs `CLOUD_API`) and be logged in WhatsApp Activity Logs.

### 7.8 Analytics & Reporting (`FR-ANL`)
- **FR-ANL-01:** Dashboard KPIs: Total Consumers, Readings Submitted (Auto-Approved vs Flagged), OCR Average Confidence, Open/Resolved Grievances, Average Resolution Time.
- **FR-ANL-02:** Exportable operational reports (CSV) for Meter Readings and Grievances filtered by date range and status.

---

## 8. Non-Functional Requirements

| Category | Requirement |
|----------|-------------|
| **Performance** | API P95 response time < 300 ms (excluding OCR); OCR processing < 5 seconds per standard <= 2MP resized image on 2+ vCPU dev/staging environments. |
| **Security** | HTTPS/TLS in transit; Argon2/Bcrypt password hashing; JWT RBAC; HMAC-SHA256 webhook verification; parameterized SQL queries; EXIF stripping on uploaded images. |
| **Privacy** | PII masked in logs (e.g., phone `+91******1234`); no real consumer data permitted in prototype. |
| **Reliability** | Idempotent webhook processing (deduplication by `wamid`); graceful degradation when OCR confidence is low. |
| **Maintainability** | Modular monolith architecture; OpenAPI 3.1 spec auto-generated; >= 80% unit/integration test coverage on core business logic. |
| **Accessibility** | Web dashboard compliant with WCAG 2.1 Level AA (keyboard navigation, contrast >= 4.5:1, semantic ARIA). |

---

## 9. Business Rules

1. **BR-01 (Single Active Session):** A WhatsApp phone number can have at most one active verified consumer session at a time.
2. **BR-02 (Reading Monotonicity):** A meter reading lower than the previous verified reading cannot be auto-approved; it must be flagged for Staff verification.
3. **BR-03 (Ticket Immutability):** Once a grievance reaches `CLOSED` or `REJECTED`, its status cannot be reverted; a new ticket must be opened if the issue persists.
4. **BR-04 (Audit Completeness):** Every state-changing action by Admin or Staff (login, reading approval/rejection, grievance status change, consumer edit, staff creation) must write an immutable entry to `audit_logs`.
5. **BR-05 (Prototype Data Isolation):** All billing and consumer records must be flagged or seeded as controlled sample data.

---

## 10. Error Handling & Edge Cases

- **Unreadable/Blurry Image:** If OpenCV detects severe blur (Laplacian variance below threshold) or Tesseract returns empty/non-numeric output, prompt consumer to retake photo with better lighting or allow manual entry (flagged for Staff review).
- **Duplicate Webhook Delivery:** Meta WhatsApp Cloud API may deliver the same webhook event multiple times; deduplicate using `message_id` (`wamid`).
- **Invalid Ticket ID:** Return a polite WhatsApp message indicating no matching ticket was found for the verified consumer.
- **Unauthorized Dashboard Access:** Return HTTP `401` (unauthenticated) or `403` (insufficient role) without leaking internal stack traces.

---

## 11. Acceptance Criteria (Prototype Release)

1. Consumer can scan a generated QR code, verify identity against sample data, check sample bill, submit a meter image, receive OCR extraction, and file a grievance with a unique ticket ID (verified via automated tests and mock WhatsApp transport).
2. Staff can log in, see assigned grievances and flagged meter readings, approve/correct readings, and resolve grievances.
3. Admin can manage consumers and staff, inspect all readings/grievances, view analytics, export reports, and inspect WhatsApp & audit logs.
4. All security controls (RBAC, webhook HMAC verification, rate limiting, PII masking) pass automated security tests.
