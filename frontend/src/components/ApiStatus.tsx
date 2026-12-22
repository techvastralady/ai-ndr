"use client";

import { useEffect, useState } from "react";

type Ready = {
  status: string;
  profile: string;
  telephony: { provider: string; live_calls: boolean };
  checks: Record<string, string>;
};

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export function ApiStatus() {
  const [data, setData] = useState<Ready | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch(`${API_URL}/health/ready`)
      .then((r) => r.json())
      .then(setData)
      .catch((e: unknown) => setError(e instanceof Error ? e.message : "unreachable"));
  }, []);

  if (error) return <p className="text-red-600">Backend unreachable at {API_URL} ({error})</p>;
  if (!data) return <p className="text-zinc-500">Checking backend…</p>;

  return (
    <dl className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm">
      <dt className="text-zinc-500">Status</dt>
      <dd className={data.status === "ok" ? "text-emerald-600" : "text-amber-600"}>{data.status}</dd>
      <dt className="text-zinc-500">Profile</dt>
      <dd>{data.profile}</dd>
      <dt className="text-zinc-500">Telephony</dt>
      <dd>
        {data.telephony.provider} · live calls {data.telephony.live_calls ? "ON" : "off"}
      </dd>
      {Object.entries(data.checks).map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-zinc-500 capitalize">{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}
