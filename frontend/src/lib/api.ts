export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public requestId?: string,
  ) {
    super(message);
  }
}

type Options = Omit<RequestInit, "body"> & { body?: unknown; token?: string | null };

/** Low-level fetch against the backend. Throws ApiError with the backend's uniform error body. */
export async function request<T>(path: string, { body, token, headers, ...init }: Options = {}): Promise<T> {
  const isForm = typeof FormData !== "undefined" && body instanceof FormData;
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    credentials: "include", // refresh cookie (httpOnly, path=/auth)
    headers: {
      ...(body !== undefined && !isForm ? { "Content-Type": "application/json" } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...headers,
    },
    body: body === undefined ? undefined : isForm ? (body as FormData) : JSON.stringify(body),
  });
  if (res.status === 204) return undefined as T;
  const isJson = (res.headers.get("content-type") ?? "").includes("json");
  const data = isJson ? await res.json().catch(() => null) : await res.text();
  if (!res.ok) {
    const err = (isJson && data?.error) || {};
    throw new ApiError(res.status, err.code ?? "http_error", err.message ?? res.statusText, err.request_id);
  }
  return data as T;
}

export type Me = {
  id: string;
  email: string;
  full_name: string;
  is_super_admin: boolean;
  brands: { brand_id: string; brand_name: string; brand_slug: string; role: string | null; permissions: string[] }[];
};

export type Brand = {
  id: string;
  name: string;
  slug: string;
  status: string;
  timezone: string;
  default_language: string;
  created_at: string;
};

export type Ndr = {
  id: string;
  order_id: string;
  order_number: string;
  customer_name: string;
  customer_phone: string;
  city: string;
  payment_mode: string;
  amount: string;
  source: string;
  reason: string;
  reason_text: string | null;
  attempt_number: number;
  occurred_at: string;
  status: string;
  resolution_intent: string | null;
  resolution_note: string | null;
  preferred_date: string | null;
};

export type NdrDetail = Ndr & {
  actions: { id: string; action_type: string; status: string; adapter: string; external_ref: string | null; result_message: string | null; requested_via: string; created_at: string }[];
  calls: { id: string; attempt_number: number; provider: string; status: string; intent: string | null; confidence: number | null; duration_seconds: number; to_phone_masked: string; transcript: { speaker: string; text: string }[]; started_at: string }[];
};

/** Human labels for NDR statuses, reasons and call intents. */
export const STATUS_LABEL: Record<string, string> = {
  new: "New",
  queued: "Queued",
  in_progress: "Calling",
  action_pending: "Action pending",
  resolved: "Resolved",
  unreachable: "Unreachable",
  escalated: "Needs human",
  cancelled: "Cancelled",
};

export const REASON_LABEL: Record<string, string> = {
  customer_unavailable: "Customer unavailable",
  refused: "Refused",
  address_issue: "Address issue",
  cod_not_ready: "COD not ready",
  customer_rescheduled: "Customer rescheduled",
  premises_closed: "Premises closed",
  other: "Other",
};

export const STATUS_TONE: Record<string, "zinc" | "green" | "amber" | "red" | "indigo"> = {
  new: "zinc",
  queued: "indigo",
  in_progress: "indigo",
  action_pending: "amber",
  resolved: "green",
  unreachable: "red",
  escalated: "amber",
  cancelled: "zinc",
};
