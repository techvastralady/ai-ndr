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

function CustomerDataRequests() {
  const { api, brandId } = useAuth();
  const [phone, setPhone] = useState("");
  const [confirm, setConfirm] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  async function run(fn: () => Promise<string>) {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      setMessage(await fn());
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Card title="Customer data requests (data protection)">
      <p className="mb-3 text-sm text-zinc-600">
        When a customer asks what you hold about them, export it. When they ask you to delete it, erase it: name, phone,
        address and call transcripts are wiped, calls stop, and the number stays only on the do-not-call list. Old data
        is also cleared automatically after the days set in Agent settings (&quot;Keep customer details for&quot;).
      </p>
      <div className="grid gap-3 md:grid-cols-[1fr_auto_auto]">
        <div>
          <Label htmlFor="dp-phone">Customer phone number</Label>
          <Input id="dp-phone" value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="e.g. 98765 43210" />
        </div>
        <Button
          type="button"
          disabled={busy || phone.length < 6}
          onClick={() =>
            run(async () => {
              const data = await api<Record<string, unknown>>(
                `/brands/${brandId}/privacy/customer?phone=${encodeURIComponent(phone)}`,
              );
              const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
              Object.assign(document.createElement("a"), { href: url, download: "customer-data.json" }).click();
              URL.revokeObjectURL(url);
              const n = Array.isArray(data.customers) ? data.customers.length : 0;
              return n ? "Exported: customer-data.json downloaded." : "Nothing is held for this number.";
            })
          }
        >
          Export data
        </Button>
        <div className="flex items-end gap-2">
          <Input
            aria-label="Type ERASE to confirm"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            placeholder="type ERASE"
            className="w-28"
          />
          <Button
            type="button"
            disabled={busy || phone.length < 6 || confirm !== "ERASE"}
            onClick={() =>
              run(async () => {
                const r = await api<Record<string, number | boolean>>(`/brands/${brandId}/privacy/customer/erase`, {
                  method: "POST",
                  body: { phone, confirm },
                });
                setConfirm("");
                return `Erased: ${r.customers} customer record(s), ${r.calls} call transcript(s); ${r.tasks_cancelled} pending call(s) stopped.`;
              })
            }
          >
            Erase
          </Button>
        </div>
      </div>
      <div className="mt-3 flex items-center gap-3">
        <Button
          type="button"
          disabled={busy}
          onClick={() =>
            run(async () => {
              const r = await api<Record<string, number>>(`/brands/${brandId}/privacy/purge`, { method: "POST" });
              return `Clean-up done (older than ${r.retention_days} days): ${r.transcripts_cleared} transcript(s) cleared, ${r.customers_anonymised} customer(s) anonymised.`;
            })
          }
        >
          Run clean-up now
        </Button>
        <span className="text-xs text-zinc-500">It also runs automatically once a day.</span>
      </div>
      {message && <p className="mt-3 text-sm text-emerald-700">{message}</p>}
      <ErrorText error={error} />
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
      {can("settings:manage") && <CustomerDataRequests />}
    </div>
  );
}
