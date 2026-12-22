"use client";

import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { Badge, Button, Card, ErrorText, Input, Label, PageHeader, Select, Table } from "@/components/ui";

type Integration = { id: string; provider: string; name: string; enabled: boolean; mode: string; settings: Record<string, unknown>; has_credentials: boolean; inbound_webhook_url: string; last_sync_at: string | null };
type Endpoint = { id: string; url: string; events: string[]; enabled: boolean; created_at: string };
type Delivery = { id: string; event: string; status: string; attempts: number; last_status_code: number | null; last_error: string | null; created_at: string };

const PROVIDERS = [
  ["mock", "Mock source (synthetic NDRs)"],
  ["courier", "Courier / aggregator webhook"],
  ["shopify", "Shopify"],
  ["unicommerce", "Unicommerce"],
  ["generic_rest", "Generic REST"],
] as const;
const EVENTS = ["ndr.created", "ndr.action_updated", "call.completed", "ndr.status_changed"];

function Secret({ label, value }: { label: string; value: string }) {
  return (
    <div className="mt-3 rounded-md border border-amber-200 bg-amber-50 p-3 text-sm">
      <p className="font-medium text-amber-800">{label}</p>
      <code className="mt-1 block break-all font-mono text-xs text-amber-900">{value}</code>
    </div>
  );
}

function Integrations() {
  const { api, brandId, can } = useAuth();
  const [rows, setRows] = useState<Integration[]>([]);
  const [form, setForm] = useState({ provider: "mock", name: "", default_for_actions: true });
  const [secret, setSecret] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const base = `/brands/${brandId}/integrations`;
  const load = useCallback(() => api<Integration[]>(base).then(setRows).catch(setError), [api, base]);
  useEffect(() => {
    if (brandId) load();
  }, [brandId, load]);

  async function run(fn: () => Promise<void>) {
    setError(null);
    setMsg(null);
    try {
      await fn();
      await load();
    } catch (err) {
      setError(err);
    }
  }

  return (
    <Card title="Order & courier integrations">
      <p className="mb-4 text-sm text-zinc-500">All integrations run in <b>mock mode</b>. Live connections to real stores or couriers need owner approval and are blocked by the platform.</p>
      <form className="mb-4 flex flex-wrap items-end gap-3" onSubmit={(e) => {
        e.preventDefault();
        run(async () => {
          const r = await api<{ inbound_secret: string }>(base, { method: "POST", body: { provider: form.provider, name: form.name, settings: { default_for_actions: form.default_for_actions, ...(form.provider === "mock" ? { batch_size: 10 } : {}) } } });
          setSecret(r.inbound_secret);
          setForm({ ...form, name: "" });
        });
      }}>
        <div><Label>Type</Label><Select value={form.provider} onChange={(e) => setForm({ ...form, provider: e.target.value })}>{PROVIDERS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select></div>
        <div><Label>Name</Label><Input required minLength={2} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></div>
        <label className="flex items-center gap-2 pb-2 text-sm"><input type="checkbox" checked={form.default_for_actions} onChange={(e) => setForm({ ...form, default_for_actions: e.target.checked })} />Handles delivery actions</label>
        <Button type="submit">Add integration</Button>
      </form>
      {secret && <Secret label="Inbound webhook signing secret. Copy it now; it is not shown again." value={secret} />}
      {msg && <p className="mt-3 text-sm text-emerald-700">{msg}</p>}
      <ErrorText error={error} />
      <div className="mt-4">
        <Table head={["Name", "Type", "Mode", "Inbound webhook URL", "Last sync", ""]} empty={rows.length ? undefined : "No integrations yet."}>
          {rows.map((i) => (
            <tr key={i.id}>
              <td className="px-3 py-2 font-medium">{i.name} {!i.enabled && <Badge tone="zinc">disabled</Badge>} {Boolean(i.settings.default_for_actions) && <Badge tone="indigo">actions</Badge>}</td>
              <td className="px-3 py-2 text-zinc-600">{i.provider}</td>
              <td className="px-3 py-2"><Badge tone="green">{i.mode}</Badge></td>
              <td className="max-w-xs truncate px-3 py-2 font-mono text-xs text-zinc-500" title={i.inbound_webhook_url}>{i.inbound_webhook_url}</td>
              <td className="px-3 py-2 text-zinc-500">{i.last_sync_at ? new Date(i.last_sync_at).toLocaleString("en-IN") : "—"}</td>
              <td className="space-x-2 whitespace-nowrap px-3 py-2 text-right">
                {i.provider === "mock" && can("orders:manage") && (
                  <Button variant="secondary" onClick={() => run(async () => {
                    const r = await api<{ created: number; enrolled: number }>(`${base}/${i.id}/sync`, { method: "POST" });
                    setMsg(`Synced: ${r.created} synthetic NDRs created, ${r.enrolled} queued for calling.`);
                  })}>Generate 10 NDRs</Button>
                )}
                <Button variant="ghost" onClick={() => run(async () => { await api(`${base}/${i.id}`, { method: "PATCH", body: { enabled: !i.enabled } }); })}>{i.enabled ? "Disable" : "Enable"}</Button>
                <Button variant="danger" onClick={() => { if (confirm(`Delete integration "${i.name}"?`)) run(async () => { await api(`${base}/${i.id}`, { method: "DELETE" }); }); }}>Delete</Button>
              </td>
            </tr>
          ))}
        </Table>
      </div>
    </Card>
  );
}

function Outbound() {
  const { api, brandId } = useAuth();
  const [eps, setEps] = useState<Endpoint[]>([]);
  const [deliveries, setDeliveries] = useState<Delivery[]>([]);
  const [url, setUrl] = useState("");
  const [events, setEvents] = useState<string[]>([]);
  const [secret, setSecret] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const base = `/brands/${brandId}`;
  const load = useCallback(() => {
    api<Endpoint[]>(`${base}/webhook-endpoints`).then(setEps).catch(setError);
    api<Delivery[]>(`${base}/webhook-deliveries`).then(setDeliveries).catch(setError);
  }, [api, base]);
  useEffect(() => {
    if (brandId) load();
  }, [brandId, load]);

  return (
    <Card title="Outbound webhooks (notify your systems)">
      <p className="mb-4 text-sm text-zinc-500">Signed with HMAC-SHA256 (<code>X-NDR-Signature</code>), retried with backoff. In mock mode only <code>localhost</code> URLs are actually called; others are held.</p>
      <form className="mb-4 space-y-3" onSubmit={async (e) => {
        e.preventDefault();
        setError(null);
        try {
          const r = await api<{ secret: string }>(`${base}/webhook-endpoints`, { method: "POST", body: { url, events } });
          setSecret(r.secret);
          setUrl("");
          setEvents([]);
          load();
        } catch (err) {
          setError(err);
        }
      }}>
        <div className="flex max-w-xl gap-2"><Input type="url" required placeholder="https://your-system.example.com/ndr-webhook" value={url} onChange={(e) => setUrl(e.target.value)} /><Button type="submit">Add</Button></div>
        <div className="flex flex-wrap gap-3 text-sm">
          <span className="text-xs text-zinc-500">Events (none = all):</span>
          {EVENTS.map((ev) => (
            <label key={ev} className="flex items-center gap-1"><input type="checkbox" checked={events.includes(ev)} onChange={(e) => setEvents(e.target.checked ? [...events, ev] : events.filter((x) => x !== ev))} />{ev}</label>
          ))}
        </div>
      </form>
      {secret && <Secret label="Signing secret for this endpoint. Copy it now; it is not shown again." value={secret} />}
      <ErrorText error={error} />
      <div className="mt-4">
        <Table head={["URL", "Events", ""]} empty={eps.length ? undefined : "No endpoints."}>
          {eps.map((e) => (
            <tr key={e.id}>
              <td className="px-3 py-2 font-mono text-xs">{e.url}</td>
              <td className="px-3 py-2 text-zinc-600">{e.events.length ? e.events.join(", ") : "all"}</td>
              <td className="px-3 py-2 text-right"><Button variant="danger" onClick={async () => { await api(`${base}/webhook-endpoints/${e.id}`, { method: "DELETE" }).catch(setError); load(); }}>Delete</Button></td>
            </tr>
          ))}
        </Table>
      </div>
      <p className="mb-2 mt-6 text-xs font-semibold uppercase tracking-wide text-zinc-500">Recent deliveries</p>
      <Table head={["Time", "Event", "Status", "Attempts", "Result"]} empty={deliveries.length ? undefined : "No deliveries yet."}>
        {deliveries.slice(0, 50).map((d) => (
          <tr key={d.id}>
            <td className="whitespace-nowrap px-3 py-2 text-zinc-500">{new Date(d.created_at).toLocaleString("en-IN")}</td>
            <td className="px-3 py-2">{d.event}</td>
            <td className="px-3 py-2"><Badge tone={d.status === "delivered" ? "green" : d.status === "failed" ? "red" : d.status === "held" ? "zinc" : "amber"}>{d.status}</Badge></td>
            <td className="px-3 py-2 tabular-nums">{d.attempts}</td>
            <td className="px-3 py-2 text-xs text-zinc-500">{d.last_status_code ?? ""} {d.last_error}</td>
          </tr>
        ))}
      </Table>
    </Card>
  );
}

function OptOuts() {
  const { api, brandId, can } = useAuth();
  const [rows, setRows] = useState<{ id: string; phone: string; reason: string | null; source: string; created_at: string }[]>([]);
  const [phone, setPhone] = useState("");
  const [error, setError] = useState<unknown>(null);
  const base = `/brands/${brandId}/opt-outs`;
  const load = useCallback(() => api<typeof rows>(base).then(setRows).catch(setError), [api, base]);
  useEffect(() => {
    if (brandId) load();
  }, [brandId, load]);
  return (
    <Card title="Do-not-call list (opt-outs)">
      <p className="mb-3 text-sm text-zinc-500">Numbers here are never called. Pending calls stop immediately when a number is added.</p>
      {can("orders:manage") && (
        <form className="mb-3 flex max-w-md gap-2" onSubmit={async (e) => {
          e.preventDefault();
          setError(null);
          try {
            await api(base, { method: "POST", body: { phone, reason: "Added from dashboard" } });
            setPhone("");
            load();
          } catch (err) {
            setError(err);
          }
        }}>
          <Input required placeholder="+91 98765 43210" value={phone} onChange={(e) => setPhone(e.target.value)} />
          <Button type="submit">Add</Button>
        </form>
      )}
      <ErrorText error={error} />
      <Table head={["Phone", "Source", "Reason", "Added", ""]} empty={rows.length ? undefined : "Nobody has opted out."}>
        {rows.map((r) => (
          <tr key={r.id}>
            <td className="px-3 py-2 font-mono text-xs">{r.phone}</td>
            <td className="px-3 py-2">{r.source}</td>
            <td className="px-3 py-2 text-zinc-500">{r.reason}</td>
            <td className="px-3 py-2 text-zinc-500">{new Date(r.created_at).toLocaleDateString("en-IN")}</td>
            <td className="px-3 py-2 text-right">{can("settings:manage") && <Button variant="ghost" onClick={async () => { if (confirm("Allow calls to this number again?")) { await api(`${base}/${r.id}`, { method: "DELETE" }).catch(setError); load(); } }}>Remove</Button>}</td>
          </tr>
        ))}
      </Table>
    </Card>
  );
}

export default function WebhooksPage() {
  const { can } = useAuth();
  return (
    <div className="space-y-6">
      <PageHeader title="Webhook Settings" description="Connect order systems and couriers, notify your own systems, and manage the do-not-call list." />
      {can("settings:manage") && <Integrations />}
      {can("settings:manage") && <Outbound />}
      <OptOuts />
    </div>
  );
}
