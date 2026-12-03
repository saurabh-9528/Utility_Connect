import type {
  ApiErrorEnvelope,
  AuditLogListResponse,
  AuthenticatedUser,
  Consumer,
  ConsumerCreatePayload,
  ConsumerListResponse,
  ConsumerPhoneRevealResponse,
  GrievanceCategory,
  GrievanceDetail,
  GrievanceListResponse,
  GrievancePriority,
  GrievanceStatus,
  LoginResponse,
  MeterReading,
  MeterReadingListResponse,
  OperationalKPI,
  QRIntent,
  QRLinkPreviewResponse,
  ReadingValidationStatus,
  RefreshResponse,
  WhatsAppLogListResponse,
} from "../types/api";

const API_BASE = "/api/v1";

export class ApiClientError extends Error {
  status: number;
  detail: string;
  errorCode: string;

  constructor(status: number, detail: string, errorCode = "API_ERROR") {
    super(detail);
    this.name = "ApiClientError";
    this.status = status;
    this.detail = detail;
    this.errorCode = errorCode;
  }
}

let accessToken: string | null = null;
let inflightRefresh: Promise<string | null> | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function getAccessToken(): string | null {
  return accessToken;
}

async function parseError(response: Response): Promise<ApiClientError> {
  try {
    const body = (await response.json()) as ApiErrorEnvelope;
    return new ApiClientError(
      response.status,
      body.detail || `Request failed with status ${response.status}.`,
      body.error_code || "API_ERROR",
    );
  } catch {
    return new ApiClientError(
      response.status,
      `Request failed with status ${response.status}.`,
      "API_ERROR",
    );
  }
}

export async function refreshAccessToken(): Promise<string | null> {
  if (inflightRefresh) {
    return inflightRefresh;
  }
  inflightRefresh = (async () => {
    try {
      const response = await fetch(`${API_BASE}/auth/refresh`, {
        method: "POST",
        credentials: "include",
      });
      if (!response.ok) {
        accessToken = null;
        return null;
      }
      const data = (await response.json()) as RefreshResponse;
      accessToken = data.access_token;
      return data.access_token;
    } catch {
      accessToken = null;
      return null;
    } finally {
      inflightRefresh = null;
    }
  })();
  return inflightRefresh;
}

interface RequestOptions extends RequestInit {
  skipAuthRefresh?: boolean;
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { skipAuthRefresh = false, headers: customHeaders, ...rest } = options;

  const execute = async (tokenOverride?: string | null): Promise<Response> => {
    const headers = new Headers(customHeaders);
    if (
      rest.body !== undefined &&
      !(rest.body instanceof FormData) &&
      !headers.has("Content-Type")
    ) {
      headers.set("Content-Type", "application/json");
    }
    const token = tokenOverride !== undefined ? tokenOverride : accessToken;
    if (token) {
      headers.set("Authorization", `Bearer ${token}`);
    }
    return fetch(`${API_BASE}${path}`, {
      ...rest,
      headers,
      credentials: "include",
    });
  };

  let response: Response;
  try {
    response = await execute();
  } catch {
    throw new ApiClientError(
      0,
      "Unable to reach the server. Check your connection and try again.",
      "NETWORK_ERROR",
    );
  }

  if (
    response.status === 401 &&
    !skipAuthRefresh &&
    !path.startsWith("/auth/login") &&
    !path.startsWith("/auth/refresh") &&
    !path.startsWith("/auth/logout")
  ) {
    const renewed = await refreshAccessToken();
    if (renewed) {
      response = await execute(renewed);
    }
  }

  if (!response.ok) {
    throw await parseError(response);
  }

  return (await response.json()) as T;
}

export async function fetchProtectedBlob(path: string): Promise<string> {
  const execute = async (tokenOverride?: string | null): Promise<Response> => {
    const headers = new Headers();
    const token = tokenOverride !== undefined ? tokenOverride : accessToken;
    if (token) {
      headers.set("Authorization", `Bearer ${token}`);
    }
    return fetch(`${API_BASE}${path}`, { headers, credentials: "include" });
  };

  let response = await execute();
  if (response.status === 401) {
    const renewed = await refreshAccessToken();
    if (renewed) {
      response = await execute(renewed);
    }
  }
  if (!response.ok) {
    throw await parseError(response);
  }
  const blob = await response.blob();
  return URL.createObjectURL(blob);
}

export const authApi = {
  login: (email: string, password: string) =>
    apiRequest<LoginResponse>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
      skipAuthRefresh: true,
    }),
  logout: () =>
    apiRequest<{ detail: string }>("/auth/logout", {
      method: "POST",
      skipAuthRefresh: true,
    }),
  me: () => apiRequest<AuthenticatedUser>("/auth/me"),
};

export const consumersApi = {
  list: (params: { page?: number; page_size?: number; search?: string; is_active?: boolean }) => {
    const qs = new URLSearchParams();
    if (params.page) qs.set("page", String(params.page));
    if (params.page_size) qs.set("page_size", String(params.page_size));
    if (params.search) qs.set("search", params.search);
    if (params.is_active !== undefined) qs.set("is_active", String(params.is_active));
    return apiRequest<ConsumerListResponse>(`/consumers?${qs.toString()}`);
  },
  get: (id: string) => apiRequest<Consumer>(`/consumers/${id}`),
  create: (payload: ConsumerCreatePayload) =>
    apiRequest<Consumer>("/consumers", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  activate: (id: string) => apiRequest<Consumer>(`/consumers/${id}/activate`, { method: "POST" }),
  deactivate: (id: string) =>
    apiRequest<Consumer>(`/consumers/${id}/deactivate`, { method: "POST" }),
  revealPhone: (id: string) =>
    apiRequest<ConsumerPhoneRevealResponse>(`/consumers/${id}/phone-reveal`, {
      method: "POST",
    }),
};

export const readingsApi = {
  list: (params: {
    page?: number;
    page_size?: number;
    status?: ReadingValidationStatus;
    consumer_id?: string;
  }) => {
    const qs = new URLSearchParams();
    if (params.page) qs.set("page", String(params.page));
    if (params.page_size) qs.set("page_size", String(params.page_size));
    if (params.status) qs.set("status", params.status);
    if (params.consumer_id) qs.set("consumer_id", params.consumer_id);
    return apiRequest<MeterReadingListResponse>(`/readings?${qs.toString()}`);
  },
  get: (id: string) => apiRequest<MeterReading>(`/readings/${id}`),
  approve: (id: string, note?: string) =>
    apiRequest<MeterReading>(`/readings/${id}/approve`, {
      method: "POST",
      body: note ? JSON.stringify({ note }) : undefined,
    }),
  correct: (id: string, final_verified_value: string, note?: string) =>
    apiRequest<MeterReading>(`/readings/${id}/correct`, {
      method: "POST",
      body: JSON.stringify({ final_verified_value, note: note || null }),
    }),
  reject: (id: string, reason: string) =>
    apiRequest<MeterReading>(`/readings/${id}/reject`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
};

export const grievancesApi = {
  list: (params: {
    page?: number;
    page_size?: number;
    status?: GrievanceStatus;
    category?: GrievanceCategory;
  }) => {
    const qs = new URLSearchParams();
    if (params.page) qs.set("page", String(params.page));
    if (params.page_size) qs.set("page_size", String(params.page_size));
    if (params.status) qs.set("status", params.status);
    if (params.category) qs.set("category", params.category);
    return apiRequest<GrievanceListResponse>(`/grievances?${qs.toString()}`);
  },
  get: (id: string) => apiRequest<GrievanceDetail>(`/grievances/${id}`),
  create: (payload: {
    consumer_id: string;
    category: GrievanceCategory;
    description: string;
    priority: GrievancePriority;
    auto_assign: boolean;
  }) =>
    apiRequest<GrievanceDetail>("/grievances", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  assign: (id: string, assigned_to: string, note: string) =>
    apiRequest<GrievanceDetail>(`/grievances/${id}/assign`, {
      method: "POST",
      body: JSON.stringify({ assigned_to, note }),
    }),
  updateStatus: (id: string, status: GrievanceStatus, note: string) =>
    apiRequest<GrievanceDetail>(`/grievances/${id}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status, note }),
    }),
  addComment: (id: string, note: string, is_internal: boolean) =>
    apiRequest<GrievanceDetail>(`/grievances/${id}/comments`, {
      method: "POST",
      body: JSON.stringify({ note, is_internal }),
    }),
};

export const qrApi = {
  preview: (intent: QRIntent, customText?: string) => {
    const qs = new URLSearchParams({ intent });
    if (intent === "CUSTOM" && customText) {
      qs.set("custom_text", customText);
    }
    return apiRequest<QRLinkPreviewResponse>(`/qr/preview?${qs.toString()}`);
  },
  downloadUrl: (intent: QRIntent, format: "svg" | "png", customText?: string) => {
    const qs = new URLSearchParams({ intent, format });
    if (intent === "CUSTOM" && customText) {
      qs.set("custom_text", customText);
    }
    return `/qr/download?${qs.toString()}`;
  },
};

export const analyticsApi = {
  kpis: () => apiRequest<OperationalKPI>("/analytics/kpis"),
  readingsCsvPath: (params: {
    status?: ReadingValidationStatus;
    date_from?: string;
    date_to?: string;
  }) => {
    const qs = new URLSearchParams();
    if (params.status) qs.set("status", params.status);
    if (params.date_from) qs.set("date_from", params.date_from);
    if (params.date_to) qs.set("date_to", params.date_to);
    const query = qs.toString();
    return query ? `/analytics/exports/readings.csv?${query}` : "/analytics/exports/readings.csv";
  },
  grievancesCsvPath: (params: {
    status?: GrievanceStatus;
    date_from?: string;
    date_to?: string;
  }) => {
    const qs = new URLSearchParams();
    if (params.status) qs.set("status", params.status);
    if (params.date_from) qs.set("date_from", params.date_from);
    if (params.date_to) qs.set("date_to", params.date_to);
    const query = qs.toString();
    return query
      ? `/analytics/exports/grievances.csv?${query}`
      : "/analytics/exports/grievances.csv";
  },
};

export const logsApi = {
  whatsapp: (params: {
    page?: number;
    page_size?: number;
    direction?: "INBOUND" | "OUTBOUND";
    status?: string;
  }) => {
    const qs = new URLSearchParams();
    if (params.page) qs.set("page", String(params.page));
    if (params.page_size) qs.set("page_size", String(params.page_size));
    if (params.direction) qs.set("direction", params.direction);
    if (params.status) qs.set("status", params.status);
    return apiRequest<WhatsAppLogListResponse>(`/logs/whatsapp?${qs.toString()}`);
  },
  audit: (params: { page?: number; page_size?: number; action?: string; entity_type?: string }) => {
    const qs = new URLSearchParams();
    if (params.page) qs.set("page", String(params.page));
    if (params.page_size) qs.set("page_size", String(params.page_size));
    if (params.action) qs.set("action", params.action);
    if (params.entity_type) qs.set("entity_type", params.entity_type);
    return apiRequest<AuditLogListResponse>(`/logs/audit?${qs.toString()}`);
  },
};
