"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { Badge, Card, ErrorText, PageHeader, Table } from "@/components/ui";

export type CatalogModel = {
  id: string;
  name: string;
  task: string;
  hf_repo: string | null;
  license: string;
  commercial_use: string;
  languages: string[];
  supports_gujarati: boolean;
  parameters: string | null;
  hardware: Record<string, unknown>;
  streaming: boolean;
  fine_tuning: string | null;
  verdict: string;
  notes: string;
  source_url: string | null;
};

export type ModelVersion = {
  id: string;
  name: string;
  task: string;
  version: number;
  base_model_id: string | null;
  dataset_version_id: string | null;
  metrics: Record<string, unknown>;
  checkpoint_uri: string | null;
  status: string;
  commercial_use_allowed: boolean;
  license_notes: string;
  notes: string;
  created_at: string;
};

const COMMERCIAL_TONE = { yes: "green", no: "red", review: "amber" } as const;
const VERDICT_TONE = { selected: "indigo", candidate: "zinc", rejected: "red" } as const;

function hw(h: Record<string, unknown>): string {
  return Object.entries(h)
    .map(([k, v]) => `${k.replaceAll("_", " ")}: ${v}`)
    .join(" · ");
}

export function CatalogTable({ task }: { task?: string }) {
  const { api } = useAuth();
  const [rows, setRows] = useState<CatalogModel[]>([]);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    api<CatalogModel[]>(`/model-catalog${task ? `?task=${task}` : ""}`).then(setRows).catch(setError);
  }, [api, task]);
  return (
    <Card title={`Open-weight model catalogue${task ? ` (${task.toUpperCase()})` : ""}`}>
      <p className="mb-3 text-sm text-zinc-500">
        From the Phase 0 licence research. &quot;Commercial&quot; is about the licence only; quality and speed are
        measured in benchmarks (Phase 5), not assumed.
      </p>
      <ErrorText error={error} />
      <Table head={["Model", "Licence", "Commercial", "Gujarati", "Size / hardware", "Verdict", "Notes"]} empty={rows.length ? undefined : "Catalogue is empty. Run: python -m app.cli migrate"}>
        {rows.map((m) => (
          <tr key={m.id}>
            <td className="px-3 py-2">
              <div className="font-medium text-zinc-900">{m.name}</div>
              {m.source_url && (
                <a className="text-xs text-indigo-600 hover:underline" href={m.source_url} target="_blank" rel="noreferrer">
                  {m.hf_repo ?? "source"}
                </a>
              )}
            </td>
            <td className="px-3 py-2 text-xs text-zinc-600">{m.license}</td>
            <td className="px-3 py-2"><Badge tone={COMMERCIAL_TONE[m.commercial_use as keyof typeof COMMERCIAL_TONE] ?? "zinc"}>{m.commercial_use}</Badge></td>
            <td className="px-3 py-2">{m.supports_gujarati ? "yes" : "no"}</td>
            <td className="px-3 py-2 text-xs text-zinc-600">{m.parameters}<div>{hw(m.hardware)}</div></td>
            <td className="px-3 py-2"><Badge tone={VERDICT_TONE[m.verdict as keyof typeof VERDICT_TONE] ?? "zinc"}>{m.verdict}</Badge></td>
            <td className="max-w-xs px-3 py-2 text-xs text-zinc-500">{m.notes}</td>
          </tr>
        ))}
      </Table>
    </Card>
  );
}

export function BrandModels({ task }: { task: string }) {
  const { api, brandId } = useAuth();
  const [rows, setRows] = useState<ModelVersion[]>([]);
  useEffect(() => {
    if (brandId) api<ModelVersion[]>(`/brands/${brandId}/models?task=${task}`).then(setRows).catch(() => setRows([]));
  }, [api, brandId, task]);
  return (
    <Card title="This brand's registered versions">
      <Table head={["Model", "Status", "Commercial", "Metrics"]} empty={rows.length ? undefined : "None yet. Register versions in the Model Registry after benchmarking or fine-tuning."}>
        {rows.map((m) => (
          <tr key={m.id}>
            <td className="px-3 py-2 font-medium">{m.name} v{m.version}</td>
            <td className="px-3 py-2"><Badge>{m.status}</Badge></td>
            <td className="px-3 py-2">{m.commercial_use_allowed ? <Badge tone="green">yes</Badge> : <Badge tone="red">no</Badge>}</td>
            <td className="px-3 py-2 font-mono text-xs">{JSON.stringify(m.metrics)}</td>
          </tr>
        ))}
      </Table>
    </Card>
  );
}

export function TaskModelsPage({ task, title, phase, intro }: { task: string; title: string; phase: number; intro: string }) {
  return (
    <div className="space-y-6">
      <PageHeader title={title} description={intro} />
      <p className="rounded-md bg-indigo-50 px-3 py-2 text-sm text-indigo-800">
        Benchmarking (accuracy, latency and memory on Hindi, Gujarati, English and code-switched telephone audio) happens in Phase {phase}.
        Until then nothing here claims a model is good, only that its licence and size are known.
      </p>
      <CatalogTable task={task} />
      <BrandModels task={task} />
    </div>
  );
}
