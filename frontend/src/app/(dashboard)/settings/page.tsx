"use client";

import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { Badge, Button, Card, ErrorText, Input, Label, PageHeader, Table } from "@/components/ui";

type Key = { id: string; name: string; lookup: string; created_at: string; last_used_at: string | null; revoked_at: string | null };

function ChangePassword() {
  const { api } = useAuth();
  const [cur, setCur] = useState("");
  const [next, setNext] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  return (
    <Card title="Change password">
      <form
        className="grid max-w-xl grid-cols-1 gap-4 md:grid-cols-3"
        onSubmit={async (e) => {
          e.preventDefault();
          setError(null);
          setMsg(null);
          try {
            await api("/auth/change-password", { method: "POST", body: { current_password: cur, new_password: next } });
            setCur("");
            setNext("");
            setMsg("Password changed. Other sessions were signed out.");
          } catch (err) {
            setError(err);
          }
        }}
      >
        <div>
          <Label>Current password</Label>
          <Input type="password" autoComplete="current-password" required value={cur} onChange={(e) => setCur(e.target.value)} />
        </div>
        <div>
          <Label>New password (min 12)</Label>
          <Input type="password" autoComplete="new-password" required value={next} onChange={(e) => setNext(e.target.value)} />
        </div>
        <div className="flex items-end">
          <Button type="submit">Update</Button>
        </div>
      </form>
      <div className="mt-3 space-y-2">
        <ErrorText error={error} />
        {msg && <p className="text-sm text-emerald-700">{msg}</p>}
      </div>
    </Card>
  );
}

function ApiKeys() {
  const { api, brandId, currentBrand } = useAuth();
  const [keys, setKeys] = useState<Key[]>([]);
  const [name, setName] = useState("");
  const [created, setCreated] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const base = `/brands/${brandId}/api-keys`;
  const load = useCallback(() => api<Key[]>(base).then(setKeys).catch(setError), [api, base]);
  useEffect(() => {
    if (brandId) load();
  }, [brandId, load]);

  return (
    <Card title={`API keys · ${currentBrand?.brand_name ?? ""}`}>
      <p className="mb-4 text-sm text-zinc-500">For order systems and couriers to call this platform. The key is shown once; only a hash is stored.</p>
      <form
        className="mb-4 flex max-w-md gap-2"
        onSubmit={async (e) => {
          e.preventDefault();
          setError(null);
          try {
            const r = await api<{ key: string }>(base, { method: "POST", body: { name } });
            setCreated(r.key);
            setName("");
            await load();
          } catch (err) {
            setError(err);
          }
        }}
      >
        <Input placeholder="Key name, e.g. Shopify sync" required minLength={2} value={name} onChange={(e) => setName(e.target.value)} />
        <Button type="submit">Create</Button>
      </form>
      {created && (
        <div className="mb-4 rounded-md border border-amber-200 bg-amber-50 p-3 text-sm">
          <p className="font-medium text-amber-800">Copy this key now. It will not be shown again.</p>
          <code className="mt-1 block break-all font-mono text-xs text-amber-900">{created}</code>
        </div>
      )}
      <ErrorText error={error} />
      <Table head={["Name", "ID", "Created", "Last used", "Status", ""]}>
        {keys.map((k) => (
          <tr key={k.id}>
            <td className="px-3 py-2 font-medium">{k.name}</td>
            <td className="px-3 py-2 font-mono text-xs text-zinc-500">ndr_{k.lookup}_…</td>
            <td className="px-3 py-2 text-zinc-500">{new Date(k.created_at).toLocaleDateString("en-IN")}</td>
            <td className="px-3 py-2 text-zinc-500">{k.last_used_at ? new Date(k.last_used_at).toLocaleString("en-IN") : "never"}</td>
            <td className="px-3 py-2">{k.revoked_at ? <Badge tone="red">revoked</Badge> : <Badge tone="green">active</Badge>}</td>
            <td className="px-3 py-2 text-right">
              {!k.revoked_at && (
                <Button variant="danger" onClick={async () => {
                  if (confirm(`Revoke "${k.name}"? Systems using it will stop working.`)) {
                    await api(`${base}/${k.id}`, { method: "DELETE" }).catch(setError);
                    await load();
                  }
                }}>Revoke</Button>
              )}
            </td>
          </tr>
        ))}
      </Table>
    </Card>
  );
}

export default function SettingsPage() {
  const { can } = useAuth();
  return (
    <div className="space-y-6">
      <PageHeader title="Settings" />
      <ChangePassword />
      {can("api_keys:manage") && <ApiKeys />}
    </div>
  );
}
