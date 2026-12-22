"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { Badge, Card, ErrorText, PageHeader } from "@/components/ui";
import { request } from "@/lib/api";

type Ready = { status: string; profile: string; telephony: { provider: string; live_calls: boolean }; checks: Record<string, string> };

export default function SystemHealthPage() {
  const { me } = useAuth();
  const [data, setData] = useState<Ready | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    request<Ready>("/health/ready").then(setData).catch(setError);
  }, []);

  if (!me?.is_super_admin) return <PageHeader title="System Health" description="Super admin only." />;
  return (
    <div className="space-y-6">
      <PageHeader title="System Health" description="Live backend readiness checks." />
      <ErrorText error={error} />
      {data && (
        <Card>
          <dl className="grid max-w-md grid-cols-2 gap-y-3 text-sm">
            <dt className="text-zinc-500">Overall</dt>
            <dd><Badge tone={data.status === "ok" ? "green" : "amber"}>{data.status}</Badge></dd>
            <dt className="text-zinc-500">Deployment profile</dt>
            <dd>{data.profile}</dd>
            <dt className="text-zinc-500">Telephony</dt>
            <dd>{data.telephony.provider} · live calls {data.telephony.live_calls ? <Badge tone="red">ON</Badge> : <Badge>off</Badge>}</dd>
            {Object.entries(data.checks).map(([k, v]) => (
              <div key={k} className="contents">
                <dt className="capitalize text-zinc-500">{k}</dt>
                <dd>{v}</dd>
              </div>
            ))}
          </dl>
        </Card>
      )}
    </div>
  );
}
