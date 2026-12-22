"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { Card, ErrorText, PageHeader } from "@/components/ui";

type Metrics = Record<string, number | boolean | null>;

const TILES: [key: string, label: string, kind?: "pct" | "inr" | "sec"][] = [
  ["total_ndr_orders", "Total NDR orders"],
  ["calls_attempted", "Calls attempted"],
  ["calls_connected", "Calls connected"],
  ["calls_not_answered", "Not answered"],
  ["successful_confirmations", "Confirmations"],
  ["reschedule_requests", "Reschedule requests"],
  ["refusal_cases", "Refusals"],
  ["human_escalations", "Human escalations"],
  ["average_call_duration_seconds", "Avg call duration", "sec"],
  ["intent_accuracy", "Intent accuracy", "pct"],
  ["cost_per_connected_call_inr", "Cost / connected call", "inr"],
  ["cost_per_resolved_ndr_inr", "Cost / resolved NDR", "inr"],
  ["recovery_rate", "Recovery rate", "pct"],
];

function fmt(v: unknown, kind?: string) {
  if (v === null || v === undefined) return "—";
  const n = Number(v);
  if (kind === "pct") return `${(n * 100).toFixed(1)}%`;
  if (kind === "inr") return `₹${n.toFixed(2)}`;
  if (kind === "sec") return `${Math.round(n)} s`;
  return n.toLocaleString("en-IN");
}

export default function OverviewPage() {
  const { api, brandId, currentBrand } = useAuth();
  // Results are keyed by brand so switching brands never shows the previous brand's numbers.
  const [result, setResult] = useState<{ brandId: string; data: Metrics } | null>(null);
  const [error, setError] = useState<unknown>(null);
  const data = result?.brandId === brandId ? result.data : null;

  useEffect(() => {
    if (!brandId) return;
    api<Metrics>(`/brands/${brandId}/overview`)
      .then((d) => setResult({ brandId, data: d }))
      .catch(setError);
  }, [api, brandId]);

  if (!brandId) return <PageHeader title="Overview" description="You are not a member of any brand yet." />;

  return (
    <div>
      <PageHeader title="Overview" description={currentBrand ? `Headline metrics for ${currentBrand.brand_name}` : ""} />
      <ErrorText error={error} />
      {data && !data.data_available && (
        <p className="mb-4 rounded-md bg-indigo-50 px-3 py-2 text-sm text-indigo-800">
          No call data yet. Metrics appear once NDR orders and calls exist (Phase 3 onwards). Nothing here is estimated.
        </p>
      )}
      <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-4">
        {TILES.map(([key, label, kind]) => (
          <Card key={key}>
            <p className="text-xs text-zinc-500">{label}</p>
            <p className="mt-1 text-2xl font-semibold tabular-nums text-zinc-900">{data ? fmt(data[key], kind) : "…"}</p>
          </Card>
        ))}
      </div>
    </div>
  );
}
