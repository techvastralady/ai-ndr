"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { Button, Card, ErrorText, Input, Label, PageHeader, Select, Table } from "@/components/ui";
import { useBrandSettings } from "./BrandSettings";
import type { BrandSettingsView } from "./BrandSettings";

type Usage = {
  days: number;
  timezone: string;
  simulated_only: boolean;
  totals: { attempts: number; answered: number; answer_rate: number | null; billable_minutes: number; avg_answered_seconds: number | null };
  by_provider: Record<string, number>;
  by_status: Record<string, number>;
  outcomes: Record<string, number>;
  daily: { day: string; attempts: number; answered: number; billable_minutes: number; talk_seconds: number }[];
};

type Costs = {
  days: number;
  actual_inr: number | null;
  actual_note: string;
  estimate_inr: number | null;
  estimate_lines: { item: string; quantity: number; rate: number; inr: number }[];
  estimate_note: string;
  rates_note: string;
  per_connected_call_inr: number | null;
  per_delivery_saved_inr: number | null;
  volume: { attempts: number; answered: number; billable_minutes: number; delivery_saves: number; ndrs_resolved: number };
};

const inr = (v: number | null) => (v === null ? "n/a" : `₹${v.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`);

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded-lg border border-zinc-200 bg-white p-4">
      <div className="text-xs text-zinc-500">{label}</div>
      <div className="text-2xl font-semibold">{value}</div>
      {sub && <div className="text-xs text-zinc-400">{sub}</div>}
    </div>
  );
}

function DaysPicker({ days, setDays }: { days: number; setDays: (d: number) => void }) {
  return (
    <div className="flex items-center gap-2">
      <Label htmlFor="days">Period</Label>
      <Select id="days" value={days} onChange={(e) => setDays(Number(e.target.value))}>
        <option value={7}>Last 7 days</option>
        <option value={30}>Last 30 days</option>
        <option value={90}>Last 90 days</option>
      </Select>
    </div>
  );
}

export function UsagePage() {
  const { api, brandId } = useAuth();
  const [days, setDays] = useState(30);
  const [u, setU] = useState<Usage | null>(null);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    if (brandId) api<Usage>(`/brands/${brandId}/usage?days=${days}`).then(setU).catch(setError);
  }, [api, brandId, days]);
  const max = Math.max(1, ...(u?.daily.map((d) => d.attempts) ?? [1]));
  return (
    <div className="space-y-6">
      <PageHeader title="Usage Analytics" description="How many calls were made and how long they lasted." actions={<DaysPicker days={days} setDays={setDays} />} />
      <ErrorText error={error} />
      {u && (
        <>
          {u.simulated_only && (
            <p className="rounded-md bg-indigo-50 px-3 py-2 text-sm text-indigo-800">
              All calls in this period were mock or simulated. No real phone line is connected yet.
            </p>
          )}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Tile label="Call attempts" value={String(u.totals.attempts)} />
            <Tile label="Answered" value={String(u.totals.answered)} sub={u.totals.answer_rate !== null ? `${Math.round(u.totals.answer_rate * 100)}% answer rate` : undefined} />
            <Tile label="Billed minutes (rounded up per call)" value={String(u.totals.billable_minutes)} />
            <Tile label="Average answered call" value={u.totals.avg_answered_seconds !== null ? `${u.totals.avg_answered_seconds}s` : "n/a"} />
          </div>
          <Card title={`Calls per day (${u.timezone})`}>
            <div className="flex h-40 items-end gap-1" role="img" aria-label="Calls per day bar chart">
              {u.daily.map((d) => (
                <div key={d.day} className="flex flex-1 flex-col justify-end" title={`${d.day}: ${d.attempts} attempts, ${d.answered} answered`}>
                  <div className="bg-indigo-200" style={{ height: `${(100 * (d.attempts - d.answered)) / max}%` }} />
                  <div className="bg-indigo-600" style={{ height: `${(100 * d.answered) / max}%` }} />
                </div>
              ))}
            </div>
            <div className="mt-1 flex justify-between text-xs text-zinc-400">
              <span>{u.daily[0]?.day}</span>
              <span>
                <span className="mr-1 inline-block h-2 w-2 bg-indigo-600" />answered <span className="ml-2 mr-1 inline-block h-2 w-2 bg-indigo-200" />not answered
              </span>
              <span>{u.daily[u.daily.length - 1]?.day}</span>
            </div>
          </Card>
          <div className="grid gap-6 lg:grid-cols-2">
            <Card title="By call result">
              <Table head={["Result", "Calls"]} empty={Object.keys(u.by_status).length ? undefined : "No calls in this period."}>
                {Object.entries(u.by_status).map(([k, v]) => (
                  <tr key={k}>
                    <td className="px-3 py-1.5">{k.replaceAll("_", " ")}</td>
                    <td className="px-3 py-1.5">{v}</td>
                  </tr>
                ))}
              </Table>
            </Card>
            <Card title="By provider">
              <Table head={["Provider", "Calls"]} empty={Object.keys(u.by_provider).length ? undefined : "No calls in this period."}>
                {Object.entries(u.by_provider).map(([k, v]) => (
                  <tr key={k}>
                    <td className="px-3 py-1.5">{k}</td>
                    <td className="px-3 py-1.5">{v}</td>
                  </tr>
                ))}
              </Table>
            </Card>
          </div>
        </>
      )}
    </div>
  );
}

export function CostsPage() {
  const { api, brandId, can } = useAuth();
  const [days, setDays] = useState(30);
  const [c, setC] = useState<Costs | null>(null);
  const [error, setError] = useState<unknown>(null);
  const settings = useBrandSettings();
  useEffect(() => {
    if (brandId) api<Costs>(`/brands/${brandId}/costs?days=${days}`).then(setC).catch(setError);
  }, [api, brandId, days, settings.data?.version]);
  return (
    <div className="space-y-6">
      <PageHeader title="Cost Analytics" description="What calling costs: actual spend, and an estimate using your own provider rates." actions={<DaysPicker days={days} setDays={setDays} />} />
      <ErrorText error={error} />
      {c && (
        <>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Tile label="Actual spend" value={inr(c.actual_inr)} sub={c.actual_inr === 0 ? "mock / simulated only" : undefined} />
            <Tile label="Estimate with a live line" value={inr(c.estimate_inr)} />
            <Tile label="Estimate per answered call" value={inr(c.per_connected_call_inr)} />
            <Tile label="Estimate per delivery saved" value={inr(c.per_delivery_saved_inr)} sub={`${c.volume.delivery_saves} agreed re-deliveries`} />
          </div>
          <p className="text-sm text-zinc-600">{c.actual_note}</p>
          <Card title="Estimate breakdown">
            <p className="mb-2 text-sm text-zinc-500">{c.estimate_note}</p>
            {c.estimate_lines.length > 0 && (
              <Table head={["Item", "Quantity", "Rate (₹)", "Cost"]}>
                {c.estimate_lines.map((l) => (
                  <tr key={l.item}>
                    <td className="px-3 py-1.5">{l.item}</td>
                    <td className="px-3 py-1.5">{l.quantity}</td>
                    <td className="px-3 py-1.5">{l.rate}</td>
                    <td className="px-3 py-1.5">{inr(l.inr)}</td>
                  </tr>
                ))}
              </Table>
            )}
            {c.rates_note && <p className="mt-2 text-xs text-zinc-500">Rates source: {c.rates_note}</p>}
          </Card>
        </>
      )}
      {settings.data && (
        <RatesForm key={settings.data.version} data={settings.data} save={settings.save} editable={can("settings:manage")} />
      )}
      <ErrorText error={settings.error} />
      {settings.msg && <p className="text-sm text-green-700">{settings.msg}</p>}
    </div>
  );
}

function RatesForm({
  data,
  save,
  editable,
}: {
  data: BrandSettingsView;
  save: (b: Record<string, unknown>, m?: string) => Promise<boolean>;
  editable: boolean;
}) {
  const labels = data.rates.labels;
  const [draft, setDraft] = useState<Record<string, string>>(() =>
    Object.fromEntries([...Object.keys(labels), "note"].map((k) => [k, data.rates[k] == null ? "" : String(data.rates[k])])),
  );
  return (
    <Card title="Your provider rates (used for estimates only)">
      <p className="mb-3 text-sm text-zinc-500">
        Enter the prices from your telephony provider&apos;s quote. The app never fills these in itself. Leave a field empty if it does not apply.
      </p>
      <form
        className="grid gap-4 md:grid-cols-2"
        onSubmit={async (e) => {
          e.preventDefault();
          await save({ rates: Object.fromEntries(Object.entries(draft).map(([k, v]) => [k, v.trim() === "" ? null : v])) }, "Rates saved");
        }}
      >
        {Object.entries(labels).map(([k, label]) => (
          <div key={k}>
            <Label htmlFor={`rate-${k}`}>{label}</Label>
            <Input id={`rate-${k}`} inputMode="decimal" disabled={!editable} value={draft[k]} onChange={(e) => setDraft({ ...draft, [k]: e.target.value })} />
          </div>
        ))}
        <div className="md:col-span-2">
          <Label htmlFor="rate-note">Where these rates come from (e.g. &quot;Provider X quote, Jan 2027&quot;)</Label>
          <Input id="rate-note" disabled={!editable} maxLength={300} value={draft.note} onChange={(e) => setDraft({ ...draft, note: e.target.value })} />
        </div>
        {editable && (
          <div>
            <Button type="submit">Save rates</Button>
          </div>
        )}
      </form>
    </Card>
  );
}
