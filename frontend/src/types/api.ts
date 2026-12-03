export type UserRole = "ADMIN" | "STAFF";

export interface AuthenticatedUser {
  id: string;
  email: string;
  full_name: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: AuthenticatedUser;
}

export interface RefreshResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
}

export interface Consumer {
  id: string;
  consumer_number: string;
  full_name: string;
  phone_number: string;
  expected_digit_count: number | null;
  address: string;
  meter_serial: string;
  tariff_category: string;
  is_active: boolean;
  is_sample_data: boolean;
  has_demo_pin: boolean;
  created_at: string;
  updated_at: string;
}

export interface ConsumerListResponse {
  items: Consumer[];
  total: number;
  page: number;
  page_size: number;
}

export interface ConsumerCreatePayload {
  consumer_number: string;
  full_name: string;
  phone_number: string;
  address: string;
  meter_serial: string;
  tariff_category: string;
  expected_digit_count: number | null;
  demo_pin?: string | null;
  is_sample_data: boolean;
}

export interface ConsumerPhoneRevealResponse {
  consumer_id: string;
  phone_number: string;
}

export type ReadingValidationStatus = "AUTO_APPROVED" | "PENDING_REVIEW" | "APPROVED" | "REJECTED";

export interface MeterReading {
  id: string;
  consumer_id: string;
  image_path: string;
  ocr_extracted_value: string | null;
  ocr_confidence: string | null;
  consumer_confirmed_value: string | null;
  final_verified_value: string | null;
  validation_status: ReadingValidationStatus;
  flag_reason: string | null;
  reviewed_by: string | null;
  reviewed_at: string | null;
  created_at: string;
}

export interface MeterReadingListResponse {
  items: MeterReading[];
  total: number;
  page: number;
  page_size: number;
}

export type GrievanceCategory =
  | "HIGH_BILL"
  | "WRONG_READING"
  | "ESTIMATED_BILL"
  | "PAYMENT_NOT_REFLECTED"
  | "OTHER";

export type GrievanceStatus =
  | "OPEN"
  | "IN_PROGRESS"
  | "PENDING_CONSUMER"
  | "RESOLVED"
  | "CLOSED"
  | "REJECTED";

export type GrievancePriority = "LOW" | "MEDIUM" | "HIGH";

export interface GrievanceEvent {
  id: string;
  grievance_id: string;
  actor_type: "CONSUMER" | "STAFF" | "ADMIN" | "SYSTEM";
  actor_id: string | null;
  event_type: "STATUS_CHANGE" | "COMMENT" | "ASSIGNMENT";
  old_value: string | null;
  new_value: string | null;
  note: string;
  is_internal: boolean;
  created_at: string;
}

export interface Grievance {
  id: string;
  ticket_id: string;
  consumer_id: string;
  related_reading_id: string | null;
  category: GrievanceCategory;
  description: string;
  attachment_path: string | null;
  status: GrievanceStatus;
  priority: GrievancePriority;
  assigned_to: string | null;
  resolved_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface GrievanceDetail extends Grievance {
  events: GrievanceEvent[];
}

export interface GrievanceListResponse {
  items: Grievance[];
  total: number;
  page: number;
  page_size: number;
}

export interface ApiErrorEnvelope {
  detail?: string;
  error_code?: string;
}

export type QRIntent =
  | "MENU"
  | "SUBMIT_READING"
  | "CHECK_BILL"
  | "FILE_GRIEVANCE"
  | "TRACK_TICKET"
  | "CUSTOM";

export interface QRLinkPreviewResponse {
  intent: QRIntent;
  prefill_text: string;
  wa_me_url: string;
  svg_markup: string;
}

export interface OperationalKPI {
  total_consumers: number;
  active_consumers: number;
  total_bills: number;
  unpaid_or_overdue_bills: number;
  total_readings: number;
  auto_approved_readings: number;
  pending_review_readings: number;
  approved_readings: number;
  rejected_readings: number;
  avg_ocr_confidence: number | null;
  total_grievances: number;
  open_grievances: number;
  resolved_or_closed_grievances: number;
  avg_resolution_hours: number | null;
  total_whatsapp_messages: number;
  mocked_notifications: number;
}

export interface WhatsAppLogItem {
  id: string;
  wamid: string | null;
  phone_number: string;
  direction: "INBOUND" | "OUTBOUND";
  message_type: "TEXT" | "IMAGE" | "INTERACTIVE";
  content_summary: string;
  status: "RECEIVED" | "QUEUED" | "SENT" | "FAILED" | "MOCKED";
  created_at: string;
}

export interface WhatsAppLogListResponse {
  items: WhatsAppLogItem[];
  total: number;
  page: number;
  page_size: number;
}

export interface AuditLogItem {
  id: string;
  actor_id: string | null;
  actor_role: string;
  action: string;
  entity_type: string;
  entity_id: string | null;
  metadata_: Record<string, unknown>;
  ip_address: string | null;
  created_at: string;
}

export interface AuditLogListResponse {
  items: AuditLogItem[];
  total: number;
  page: number;
  page_size: number;
}
