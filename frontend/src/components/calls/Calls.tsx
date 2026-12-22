"use client";

import { Fragment, useEffect, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { Badge, Card, ErrorText, Label, PageHeader, Select, Table } from "@/components/ui";

export const REASON_LABELS: Record<string, string> = {
  N00: "Reason unclear",
  N01: "Customer not available",
  N02: "Phone unreachable",
  N03: "Address incomplete",
  N04: "Address wrong / not found",
  N05: "Customer refused",
  N06: "COD cash not ready",
  N07: "Asked to reschedule",
  N08: "Out of delivery area",
  N09: "Office or shop closed",
  N10: "Wanted to open parcel",
  N11: "Delivery OTP not shared",
  N12: "Entry restricted",
  N13: "Wants self pickup",
  N14: "Out of station",
  N15: "Courier did not attempt",
  N16: "Parcel damaged or lost",
};

export const OUTCOMES = [
  "REATTEMPT_CONFIRMED",
  "RESCHEDULED",
  "REATTEMPT_ADDRESS_UPDATED",
  "REATTEMPT_PHONE_UPDATED",
  "PREPAID_LINK_SENT",
  "SELF_PICKUP",
  "CALLBACK",
  "NO_RESPONSE",
  "HUMAN_TRANSFER",
  "CANCEL_RTO",
  "ORDER_DENIED",
  "ALREADY_DELIVERED",
  "WRONG_NUMBER",
  "DO_NOT_CALL",
];

export const OUTCOME_TONE: Record<string, "green" | "amber" | "red" | "indigo" | "zinc"> = {
  REATTEMPT_CONFIRMED: "green",
  RESCHEDULED: "green",
  REATTEMPT_ADDRESS_UPDATED: "green",
  REATTEMPT_PHONE_UPDATED: "green",
  PREPAID_LINK_SENT: "green",
  SELF_PICKUP: "green",
  CALLBACK: "amber",
  NO_RESPONSE: "amber",
  HUMAN_TRANSFER: "indigo",
  CANCEL_RTO: "red",
  ORDER_DENIED: "red",
  DO_NOT_CALL: "red",
  WRONG_NUMBER: "zinc",
  ALREADY_DELIVERED: "zinc",
};

const label = (o: string) => o.replaceAll("_", " ").toLowerCase();

type Call = {
  id: string;
  order_number: string | null;
  attempt_number: number;
  provider: string;
  to_phone_masked: string;
  status: string;
  outcome: string | null;
  actual_reason_code: string | null;
  fake_attempt: boolean;
  emotion: string | null;
  reattempt_date: string | null;
  time_preference: string | null;
  summary: string | null;
  duration_seconds: number;
  transcript: { speaker: string; text: string; t_ms?: number; interrupted_at?: number }[];
  started_at: string;
};

export function CallHistory() {
  const { api, brandId } = useAuth();
  const [rows, setRows] = useState<Call[]>([]);
  const [outcome, setOutcome] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    if (!brandId) return;
    api<Call[]>(`/brands/${brandId}/calls?limit=100${outcome ? `&outcome=${outcome}` : ""}`).then(setRows).catch(setError);
  }, [api, brandId, outcome]);
  return (
    <div className="space-y-6">
      <PageHeader
        title="Call History"
        description="Every call attempt with what the agent understood and saved. Today all calls are mock or simulated: no real phone line is connected."
      />
      <Card
        title="Calls"
        actions={
          <div className="flex items-center gap-2">
            <Label htmlFor="outcome-filter">Outcome</Label>
            <Select id="outcome-filter" value={outcome} onChange={(e) => setOutcome(e.target.value)}>
              <option value="">All</option>
              {OUTCOMES.map((o) => (
                <option key={o} value={o}>{label(o)}</option>
              ))}
            </Select>
          </div>
        }
      >
        <ErrorText error={error} />
        <Table head={["When", "Order", "Phone", "Call", "Outcome", "Real reason", "Length", ""]} empty={rows.length ? undefined : "No calls yet. Activate a campaign and run the worker."}>
          {rows.map((c) => (
            <Fragment key={c.id}>
              <tr className="border-t border-zinc-100 align-top">
                <td className="py-2 pr-3 text-zinc-500">{new Date(c.started_at).toLocaleString()}</td>
                <td className="py-2 pr-3 font-mono text-xs">{c.order_number ?? "n/a"} · #{c.attempt_number}</td>
                <td className="py-2 pr-3 font-mono text-xs">{c.to_phone_masked}</td>
                <td className="py-2 pr-3">
                  <Badge tone={c.status === "answered" ? "green" : "zinc"}>{c.status.replaceAll("_", " ")}</Badge>
                  <div className="text-xs text-zinc-400">{c.provider}</div>
                </td>
                <td className="py-2 pr-3">
                  {c.outcome ? <Badge tone={OUTCOME_TONE[c.outcome] ?? "zinc"}>{label(c.outcome)}</Badge> : <span className="text-zinc-400">n/a</span>}
                  {c.fake_attempt && <div className="text-xs text-red-700">says courier never came</div>}
                </td>
                <td className="py-2 pr-3 text-xs">{c.actual_reason_code ? `${c.actual_reason_code} · ${REASON_LABELS[c.actual_reason_code] ?? ""}` : ""}</td>
                <td className="py-2 pr-3">{c.duration_seconds}s</td>
                <td className="py-2">
                  {c.transcript.length > 0 && (
                    <button className="text-sm text-indigo-700 hover:underline" onClick={() => setOpen(open === c.id ? null : c.id)}>
                      {open === c.id ? "Hide" : "Transcript"}
                    </button>
                  )}
                </td>
              </tr>
              {open === c.id && (
                <tr>
                  <td colSpan={8} className="bg-zinc-50 px-3 py-3">
                    {c.summary && <p className="mb-2 text-sm"><b>Summary:</b> {c.summary}</p>}
                    <ol className="space-y-1 text-sm">
                      {c.transcript.map((t, i) => (
                        <li key={i}>
                          <span className="inline-block w-14 text-xs text-zinc-400">{t.t_ms !== undefined ? `${(t.t_ms / 1000).toFixed(1)}s` : ""}</span>
                          <b className={t.speaker === "agent" ? "text-indigo-700" : "text-zinc-800"}>{t.speaker}:</b>{" "}
                          {t.text || <i className="text-zinc-400">(silence)</i>}
                          {t.interrupted_at !== undefined && <span className="text-xs text-amber-700"> (interrupted at {Math.round(t.interrupted_at * 100)}%)</span>}
                        </li>
                      ))}
                    </ol>
                  </td>
                </tr>
              )}
            </Fragment>
          ))}
        </Table>
      </Card>
    </div>
  );
}

type Summary = {
  calls: number;
  answered: number;
  outcomes: Record<string, number>;
  actual_reasons: Record<string, number>;
  courier_reasons: Record<string, number>;
  fake_attempts: number;
  reason_mismatch: number;
  avg_answered_duration_s: number | null;
};

export function CustomerResponses() {
  const { api, brandId } = useAuth();
  const [s, setS] = useState<Summary | null>(null);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    if (brandId) api<Summary>(`/brands/${brandId}/calls/summary`).then(setS).catch(setError);
  }, [api, brandId]);
  const withOutcome = s ? Object.values(s.outcomes).reduce((a, b) => a + b, 0) : 0;
  return (
    <div className="space-y-6">
      <PageHeader
        title="Customer Responses"
        description="What customers told the agent: the outcome of each answered call, and the real reason for the failed delivery compared with the courier's remark."
      />
      <ErrorText error={error} />
      {s && (
        <>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Tile label="Call attempts" value={String(s.calls)} />
            <Tile label="Answered" value={String(s.answered)} />
            <Tile label="Customer says courier never came" value={String(s.fake_attempts)} />
            <Tile label="Real reason differs from courier" value={String(s.reason_mismatch)} />
          </div>
          <div className="grid gap-6 lg:grid-cols-2">
            <Card title="Outcomes">
              {withOutcome === 0 && <p className="text-sm text-zinc-500">No agent outcomes yet.</p>}
              <Bars data={s.outcomes} total={withOutcome} format={label} />
            </Card>
            <Card title="Real reason (from the customer) vs courier remark">
              <Table head={["Reason", "Customer said", "Courier said"]} empty={Object.keys(s.actual_reasons).length + Object.keys(s.courier_reasons).length ? undefined : "No data yet."}>
                {Array.from(new Set([...Object.keys(s.actual_reasons), ...Object.keys(s.courier_reasons)]))
                  .sort()
                  .map((code) => (
                    <tr key={code} className="border-t border-zinc-100">
                      <td className="py-1.5 pr-3 text-sm">{code} · {REASON_LABELS[code] ?? ""}</td>
                      <td className="py-1.5 pr-3">{s.actual_reasons[code] ?? 0}</td>
                      <td className="py-1.5">{s.courier_reasons[code] ?? 0}</td>
                    </tr>
                  ))}
              </Table>
            </Card>
          </div>
          <p className="text-sm text-zinc-500">
            All numbers come from mock or simulated calls until a real phone line is approved. Average answered call: {s.avg_answered_duration_s ?? "n/a"}s.
          </p>
        </>
      )}
    </div>
  );
}

function Tile({ label: l, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-zinc-200 bg-white p-4">
      <div className="text-xs text-zinc-500">{l}</div>
      <div className="text-2xl font-semibold">{value}</div>
    </div>
  );
}

function Bars({ data, total, format }: { data: Record<string, number>; total: number; format: (k: string) => string }) {
  return (
    <ul className="space-y-2">
      {Object.entries(data).map(([k, v]) => (
        <li key={k} className="text-sm">
          <div className="flex justify-between">
            <span>{format(k)}</span>
            <span className="text-zinc-500">{v} ({Math.round((100 * v) / Math.max(total, 1))}%)</span>
          </div>
          <div className="mt-1 h-2 rounded bg-zinc-100">
            <div className="h-2 rounded bg-indigo-500" style={{ width: `${(100 * v) / Math.max(total, 1)}%` }} />
          </div>
        </li>
      ))}
    </ul>
  );
}
