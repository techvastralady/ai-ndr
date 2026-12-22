"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { API_URL, ApiError, type Me, request } from "@/lib/api";

type Status = "loading" | "authenticated" | "anonymous";

type AuthValue = {
  status: Status;
  me: Me | null;
  brandId: string | null;
  setBrandId: (id: string) => void;
  currentBrand: Me["brands"][number] | null;
  can: (permission: string) => boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  reloadMe: () => Promise<void>;
  api: <T>(path: string, init?: { method?: string; body?: unknown }) => Promise<T>;
  /** Authenticated binary download (e.g. audio), returned as a Blob. */
  blob: (path: string) => Promise<Blob>;
};

const AuthContext = createContext<AuthValue | null>(null);
const BRAND_KEY = "ndr.brandId";

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [status, setStatus] = useState<Status>("loading");
  const [me, setMe] = useState<Me | null>(null);
  const [brandId, setBrandIdState] = useState<string | null>(null);
  // Access token lives only in memory; the refresh token is an httpOnly cookie JS cannot read.
  const tokenRef = useRef<string | null>(null);
  const refreshing = useRef<Promise<boolean> | null>(null);

  const refresh = useCallback(async () => {
    refreshing.current ??= request<{ access_token: string }>("/auth/refresh", { method: "POST" })
      .then((r) => {
        tokenRef.current = r.access_token;
        return true;
      })
      .catch(() => {
        tokenRef.current = null;
        return false;
      })
      .finally(() => {
        refreshing.current = null;
      });
    return refreshing.current;
  }, []);

  const api = useCallback(
    async <T,>(path: string, init: { method?: string; body?: unknown } = {}): Promise<T> => {
      try {
        return await request<T>(path, { ...init, token: tokenRef.current });
      } catch (e) {
        if (e instanceof ApiError && e.status === 401 && (await refresh())) {
          return request<T>(path, { ...init, token: tokenRef.current });
        }
        if (e instanceof ApiError && e.status === 401) setStatus("anonymous");
        throw e;
      }
    },
    [refresh],
  );

  const blob = useCallback(
    async (path: string): Promise<Blob> => {
      const get = () =>
        fetch(`${API_URL}${path}`, {
          credentials: "include",
          headers: tokenRef.current ? { Authorization: `Bearer ${tokenRef.current}` } : {},
        });
      let res = await get();
      if (res.status === 401 && (await refresh())) res = await get();
      if (!res.ok) throw new ApiError(res.status, "http_error", `Download failed (${res.status})`);
      return res.blob();
    },
    [refresh],
  );

  const loadMe = useCallback(async () => {
    const data = await request<Me>("/auth/me", { token: tokenRef.current });
    setMe(data);
    const saved = typeof window !== "undefined" ? window.localStorage.getItem(BRAND_KEY) : null;
    const valid = data.brands.find((b) => b.brand_id === saved)?.brand_id ?? data.brands[0]?.brand_id ?? null;
    setBrandIdState(valid);
    setStatus("authenticated");
  }, []);

  useEffect(() => {
    refresh().then((ok) => (ok ? loadMe().catch(() => setStatus("anonymous")) : setStatus("anonymous")));
  }, [refresh, loadMe]);

  const login = useCallback(
    async (email: string, password: string) => {
      const r = await request<{ access_token: string }>("/auth/login", {
        method: "POST",
        body: { email, password },
      });
      tokenRef.current = r.access_token;
      await loadMe();
    },
    [loadMe],
  );

  const logout = useCallback(async () => {
    await request("/auth/logout", { method: "POST" }).catch(() => undefined);
    tokenRef.current = null;
    setMe(null);
    setStatus("anonymous");
  }, []);

  const setBrandId = useCallback((id: string) => {
    window.localStorage.setItem(BRAND_KEY, id);
    setBrandIdState(id);
  }, []);

  const value = useMemo<AuthValue>(() => {
    const currentBrand = me?.brands.find((b) => b.brand_id === brandId) ?? null;
    return {
      status,
      me,
      brandId,
      setBrandId,
      currentBrand,
      can: (p) => !!me?.is_super_admin || !!currentBrand?.permissions.includes(p),
      login,
      logout,
      reloadMe: loadMe,
      api,
      blob,
    };
  }, [status, me, brandId, setBrandId, login, logout, loadMe, api, blob]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
