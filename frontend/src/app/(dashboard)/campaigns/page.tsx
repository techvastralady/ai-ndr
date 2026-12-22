"use client";

import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { Badge, Button, Card, ErrorText, Input, Label, PageHeader, Select, Table } from "@/components/ui";
import { REASON_LABEL } from "@/lib/api";

type Stats = { pending: number; in_progress: number; completed: number; exhausted: number; cancelled: number; skipped: number; calls_today: number };
type Campaign = {
  id: string; name: string; status: string; auto_enroll: boolean; reasons: string[]; language: string;
  window_start: string; window_end: string; days_of_week: number[]; max_attempts: number;
  retry_interval_minutes: number; max_concurrent_calls: number; daily_call_cap: number; stats: Stats;
};
type Task = { id: string; order_number: string; customer_name: string; status: string; attempt_count: number; next_attempt_at: string | null; last_call_status: string | null; note: string | null };
type Tick = { reason: string; claimed: number; answered: number; retry_scheduled: number; exhausted: number; skipped: number };

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const EMPTY = { name: "", language: "hi", window_start: "10:00", window_end: "19:00", max_attempts: 3, retry_interval_minutes: 120, max_concurrent_calls: 2, daily_call_cap: 200, days_of_week: [0, 1, 2, 3, 4, 5], reasons: [] as string[] };

function CreateCampaign({ onCreated }: { onCreated: () => void }) {
  const { api, brandId } = useAuth();
  const [f, setF] = useState(EMPTY);
  const [error, setError] = useState<unknown>(null);
  const num = (k: keyof typeof EMPTY) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: Number(e.target.value) });
  return (
    <Card title="New campaign">
      <form className="space-y-4" onSubmit={async (e) => {
        e.preventDefault();
        setError(null);
        try {
          await api(`/brands/${brandId}/campaigns`, { method: "POST", body: f });
          setF(EMPTY);
          onCreated();
        } catch (err) {
          setError(err);
        }
      }}>
        <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
          <div className="col-span-2"><Label>Name</Label><Input required value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></div>
          <div><Label>Language</Label><Select className="w-full" value={f.language} onChange={(e) => setF({ ...f, language: e.target.value })}><option value="hi">Hindi</option><option value="gu">Gujarati</option><option value="en">English</option></Select></div>
          <div><Label>Only these reasons (none = all)</Label>
            <Select className="w-full" multiple value={f.reasons} onChange={(e) => setF({ ...f, reasons: Array.from(e.target.selectedOptions).map((o) => o.value) })}>
              {Object.entries(REASON_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </Select>
          </div>
          <div><Label>Calling from (09:00 earliest)</Label><Input type="time" min="09:00" max="21:00" value={f.window_start} onChange={(e) => setF({ ...f, window_start: e.target.value })} /></div>
          <div><Label>Calling until (21:00 latest)</Label><Input type="time" min="09:00" max="21:00" value={f.window_end} onChange={(e) => setF({ ...f, window_end: e.target.value })} /></div>
          <div><Label>Max attempts</Label><Input type="number" min={1} max={6} value={f.max_attempts} onChange={num("max_attempts")} /></div>
          <div><Label>Retry after (minutes)</Label><Input type="number" min={15} max={1440} value={f.retry_interval_minutes} onChange={num("retry_interval_minutes")} /></div>
          <div><Label>Max simultaneous calls</Label><Input type="number" min={1} max={50} value={f.max_concurrent_calls} onChange={num("max_concurrent_calls")} /></div>
          <div><Label>Daily call cap</Label><Input type="number" min={1} max={5000} value={f.daily_call_cap} onChange={num("daily_call_cap")} /></div>
        </div>
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <span className="text-xs font-medium text-zinc-600">Calling days</span>
          {DAYS.map((d, i) => (
            <label key={d} className="flex items-center gap-1">
              <input type="checkbox" checked={f.days_of_week.includes(i)} onChange={(e) => setF({ ...f, days_of_week: e.target.checked ? [...f.days_of_week, i].sort() : f.days_of_week.filter((x) => x !== i) })} />
              {d}
            </label>
          ))}
        </div>
        <ErrorText error={error} />
        <Button type="submit">Create (as draft)</Button>
      </form>
    </Card>
  );
}

function Tasks({ campaignId }: { campaignId: string }) {
  const { api, brandId } = useAuth();
  const [rows, setRows] = useState<Task[]>([]);
  useEffect(() => {
    api<Task[]>(`/brands/${brandId}/campaigns/${campaignId}/tasks?limit=200`).then(setRows).catch(() => setRows([]));
  }, [api, brandId, campaignId]);
  return (
    <Table head={["Order", "Customer", "Status", "Attempts", "Last call", "Next attempt", "Note"]} empty={rows.length ? undefined : "No calls queued in this campaign."}>
      {rows.map((t) => (
        <tr key={t.id}>
          <td className="px-3 py-2 font-medium">{t.order_number}</td>
          <td className="px-3 py-2">{t.customer_name}</td>
          <td className="px-3 py-2"><Badge tone={t.status === "completed" ? "green" : t.status === "exhausted" ? "red" : t.status === "pending" ? "indigo" : "zinc"}>{t.status}</Badge></td>
          <td className="px-3 py-2 tabular-nums">{t.attempt_count}</td>
          <td className="px-3 py-2 text-zinc-600">{t.last_call_status ?? "—"}</td>
          <td className="whitespace-nowrap px-3 py-2 text-zinc-500">{t.next_attempt_at && t.status === "pending" ? new Date(t.next_attempt_at).toLocaleString("en-IN") : "—"}</td>
          <td className="px-3 py-2 text-xs text-zinc-500">{t.note}</td>
        </tr>
      ))}
    </Table>
  );
}

export default function CampaignsPage() {
  const { api, brandId, can } = useAuth();
  const [rows, setRows] = useState<Campaign[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  const [tick, setTick] = useState<Record<string, Tick>>({});
  const [error, setError] = useState<unknown>(null);
  const [rev, setRev] = useState(0);
  const manage = can("campaigns:manage");
  const load = useCallback(() => {
    if (brandId) api<Campaign[]>(`/brands/${brandId}/campaigns`).then(setRows).catch(setError);
  }, [api, brandId]);
  useEffect(() => {
    load();
  }, [load]);

  async function act(id: string, what: "activate" | "pause" | "archive") {
    setError(null);
    try {
      await api(`/brands/${brandId}/campaigns/${id}/${what}`, { method: "POST" });
      load();
    } catch (err) {
      setError(err);
    }
  }

  async function runNow(id: string, ignoreWindow: boolean) {
    setError(null);
    try {
      const r = await api<Tick>(`/brands/${brandId}/campaigns/${id}/run-now${ignoreWindow ? "?ignore_window=true" : ""}`, { method: "POST" });
      setTick({ ...tick, [id]: r });
      setRev((x) => x + 1);
      load();
    } catch (err) {
      setError(err);
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader title="Call Campaigns" description="Who to call, when, how often. Calls are simulated by the mock telephony provider; no real phone calls are made." />
      <ErrorText error={error} />
      {manage && <CreateCampaign onCreated={load} />}
      {rows.length === 0 && <p className="text-sm text-zinc-400">No campaigns yet.</p>}
      {rows.map((c) => (
        <Card key={c.id} title={<span className="flex items-center gap-2">{c.name} <Badge tone={c.status === "active" ? "green" : c.status === "paused" ? "amber" : "zinc"}>{c.status}</Badge></span>}
          actions={manage && (
            <>
              {c.status !== "active" && <Button onClick={() => act(c.id, "activate")}>Activate</Button>}
              {c.status === "active" && <Button variant="secondary" onClick={() => act(c.id, "pause")}>Pause</Button>}
              {c.status === "active" && <Button variant="secondary" onClick={() => runNow(c.id, false)}>Run now</Button>}
              {c.status === "active" && <Button variant="secondary" onClick={() => runNow(c.id, true)} title="Mock provider only: ignores the calling window for demos">Run now (demo, ignore hours)</Button>}
              <Button variant="ghost" onClick={() => act(c.id, "archive")}>Archive</Button>
            </>
          )}>
          <div className="flex flex-wrap gap-x-6 gap-y-1 text-sm text-zinc-600">
            <span>{c.window_start}–{c.window_end} · {c.days_of_week.map((d) => DAYS[d]).join(", ")}</span>
            <span>{c.max_attempts} attempts, retry after {c.retry_interval_minutes} min</span>
            <span>max {c.max_concurrent_calls} at once · cap {c.daily_call_cap}/day</span>
            <span>{c.reasons.length ? c.reasons.map((r) => REASON_LABEL[r]).join(", ") : "all reasons"}</span>
          </div>
          <div className="mt-3 flex flex-wrap gap-2 text-xs">
            {(["pending", "in_progress", "completed", "exhausted", "skipped", "cancelled"] as const).map((k) => (
              <Badge key={k}>{k.replace("_", " ")}: {c.stats[k]}</Badge>
            ))}
            <Badge tone="indigo">calls today: {c.stats.calls_today}</Badge>
          </div>
          {tick[c.id] && (
            <p className="mt-3 rounded-md bg-zinc-50 px-3 py-2 text-sm">
              Last run: {tick[c.id].reason} · claimed {tick[c.id].claimed} · answered {tick[c.id].answered} · retries {tick[c.id].retry_scheduled} · exhausted {tick[c.id].exhausted} · skipped {tick[c.id].skipped}
            </p>
          )}
          <button className="mt-3 text-sm text-indigo-600 hover:underline" onClick={() => setOpen(open === c.id ? null : c.id)}>
            {open === c.id ? "Hide queue" : "Show queue"}
          </button>
          {open === c.id && <div className="mt-3"><Tasks key={`${c.id}-${rev}`} campaignId={c.id} /></div>}
        </Card>
      ))}
    </div>
  );
}
