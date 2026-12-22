"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { Badge, Card, ErrorText, PageHeader, Table } from "@/components/ui";

type Entry = { id: string; action: string; actor_user_id: string | null; resource_type: string | null; ip: string | null; details: Record<string, unknown>; created_at: string };

export default function AuditLogsPage() {
  const { api, brandId } = useAuth();
  const [rows, setRows] = useState<Entry[]>([]);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    if (brandId) api<Entry[]>(`/brands/${brandId}/audit-logs?limit=200`).then(setRows).catch(setError);
  }, [api, brandId]);

  return (
    <div className="space-y-6">
      <PageHeader title="Audit Logs" description="Append-only record of changes in this brand." />
      <ErrorText error={error} />
      <Card>
        <Table head={["Time", "Action", "Resource", "Details", "IP"]} empty={rows.length ? undefined : "No events yet"}>
          {rows.map((r) => (
            <tr key={r.id}>
              <td className="whitespace-nowrap px-3 py-2 text-zinc-500">{new Date(r.created_at).toLocaleString("en-IN")}</td>
              <td className="px-3 py-2"><Badge tone="indigo">{r.action}</Badge></td>
              <td className="px-3 py-2 text-zinc-600">{r.resource_type ?? "—"}</td>
              <td className="px-3 py-2 font-mono text-xs text-zinc-500">{JSON.stringify(r.details)}</td>
              <td className="px-3 py-2 text-zinc-500">{r.ip ?? "—"}</td>
            </tr>
          ))}
        </Table>
      </Card>
    </div>
  );
}
