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
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    credentials: "include", // refresh cookie (httpOnly, path=/auth)
    headers: {
      ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...headers,
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const err = data?.error ?? {};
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
