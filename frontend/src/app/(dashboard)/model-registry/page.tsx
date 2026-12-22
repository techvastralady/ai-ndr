"use client";

import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { CatalogTable, type CatalogModel, type ModelVersion } from "@/components/lab/Catalog";
import { Badge, Button, Card, ErrorText, Input, Label, PageHeader, Select, Table } from "@/components/ui";

type DatasetVersionOpt = { id: string; label: string };
const STATUS_TONE: Record<string, "zinc" | "amber" | "green" | "red"> = { candidate: "zinc", staging: "amber", production: "green", retired: "red" };
const NEXT: Record<string, string[]> = { candidate: ["staging", "retired"], staging: ["production", "candidate", "retired"], production: ["retired"], retired: [] };

function Register({ catalog, onDone }: { catalog: CatalogModel[]; onDone: () => void }) {
  const { api, brandId } = useAuth();
  const [versions, setVersions] = useState<DatasetVersionOpt[]>([]);
  const [f, setF] = useState({ name: "", task: "nlu", base_model_id: "", dataset_version_id: "", checkpoint_uri: "", checkpoint_sha256: "", metrics: "", notes: "" });
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    if (!brandId) return;
    (async () => {
      const sets = await api<{ id: string; name: string }[]>(`/brands/${brandId}/datasets`);
      const all = await Promise.all(sets.map(async (d) => (await api<{ id: string; version: number }[]>(`/brands/${brandId}/datasets/${d.id}/versions`)).map((v) => ({ id: v.id, label: `${d.name} v${v.version}` }))));
      setVersions(all.flat());
    })().catch(() => setVersions([]));
  }, [api, brandId]);

  return (
    <Card title="Register a model version">
      <form className="grid grid-cols-1 gap-3 md:grid-cols-4" onSubmit={async (e) => {
        e.preventDefault();
        setError(null);
        let metrics = {};
        try {
          metrics = f.metrics.trim() ? JSON.parse(f.metrics) : {};
        } catch {
          setError(new Error('Metrics must be JSON, e.g. {"wer_hi": 0.18}'));
          return;
        }
        try {
          await api(`/brands/${brandId}/models`, { method: "POST", body: {
            name: f.name, task: f.task, base_model_id: f.base_model_id || null, dataset_version_id: f.dataset_version_id || null,
            checkpoint_uri: f.checkpoint_uri || null, checkpoint_sha256: f.checkpoint_sha256 || null, metrics, notes: f.notes,
          } });
          setF({ ...f, checkpoint_uri: "", checkpoint_sha256: "", metrics: "", notes: "" });
          onDone();
        } catch (err) { setError(err); }
      }}>
        <div><Label>Model name</Label><Input required minLength={2} placeholder="ndr-intent" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></div>
        <div><Label>Task</Label><Select className="w-full" value={f.task} onChange={(e) => setF({ ...f, task: e.target.value, base_model_id: "" })}><option value="asr">ASR</option><option value="tts">TTS</option><option value="nlu">Intent (NLU)</option></Select></div>
        <div><Label>Base model</Label><Select className="w-full" value={f.base_model_id} onChange={(e) => setF({ ...f, base_model_id: e.target.value })}><option value="">(none: licence unknown)</option>{catalog.filter((m) => m.task === f.task).map((m) => <option key={m.id} value={m.id}>{m.name} [{m.commercial_use}]</option>)}</Select></div>
        <div><Label>Training data</Label><Select className="w-full" value={f.dataset_version_id} onChange={(e) => setF({ ...f, dataset_version_id: e.target.value })}><option value="">(none / not fine-tuned)</option>{versions.map((v) => <option key={v.id} value={v.id}>{v.label}</option>)}</Select></div>
        <div className="md:col-span-2"><Label>Checkpoint location (optional)</Label><Input placeholder="e.g. hf://my-org/ndr-intent or s3://..." value={f.checkpoint_uri} onChange={(e) => setF({ ...f, checkpoint_uri: e.target.value })} /></div>
        <div className="md:col-span-2"><Label>Checkpoint SHA-256 (required with a location)</Label><Input pattern="[a-f0-9]{64}" value={f.checkpoint_sha256} onChange={(e) => setF({ ...f, checkpoint_sha256: e.target.value })} /></div>
        <div className="md:col-span-2"><Label>Evaluation metrics (JSON, measured, never estimated)</Label><Input placeholder='{"intent_accuracy": 0.91, "eval_set": "synthetic v1 test"}' value={f.metrics} onChange={(e) => setF({ ...f, metrics: e.target.value })} /></div>
        <div><Label>Notes</Label><Input value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} /></div>
        <div className="flex items-end"><Button type="submit">Register</Button></div>
      </form>
      <div className="mt-3"><ErrorText error={error} /></div>
    </Card>
  );
}

export default function ModelRegistryPage() {
  const { api, brandId } = useAuth();
  const [models, setModels] = useState<ModelVersion[]>([]);
  const [catalog, setCatalog] = useState<CatalogModel[]>([]);
  const [error, setError] = useState<unknown>(null);
  const load = useCallback(() => {
    if (brandId) api<ModelVersion[]>(`/brands/${brandId}/models`).then(setModels).catch(setError);
  }, [api, brandId]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { api<CatalogModel[]>("/model-catalog").then(setCatalog).catch(setError); }, [api]);
  const baseName = (id: string | null) => catalog.find((c) => c.id === id)?.name ?? "—";

  return (
    <div className="space-y-6">
      <PageHeader title="Model Registry" description="Every model version with its base model, training data, licence status, metrics and deployment state. Versions are never overwritten." />
      <ErrorText error={error} />
      <Register catalog={catalog} onDone={load} />
      <Card title={`${models.length} registered versions`}>
        <Table head={["Model", "Task", "Base", "Status", "Commercial", "Metrics", "Change status"]} empty={models.length ? undefined : "Nothing registered yet."}>
          {models.map((m) => (
            <tr key={m.id}>
              <td className="px-3 py-2 font-medium">{m.name} <span className="text-zinc-500">v{m.version}</span>{m.checkpoint_uri && <div className="font-mono text-xs text-zinc-500">{m.checkpoint_uri}</div>}</td>
              <td className="px-3 py-2">{m.task.toUpperCase()}</td>
              <td className="px-3 py-2 text-xs">{baseName(m.base_model_id)}</td>
              <td className="px-3 py-2"><Badge tone={STATUS_TONE[m.status]}>{m.status}</Badge></td>
              <td className="px-3 py-2">{m.commercial_use_allowed ? <Badge tone="green">yes</Badge> : <span title={m.license_notes}><Badge tone="red">no</Badge></span>}{!m.commercial_use_allowed && <div className="max-w-[14rem] text-xs text-zinc-500">{m.license_notes}</div>}</td>
              <td className="px-3 py-2 font-mono text-xs">{Object.keys(m.metrics).length ? JSON.stringify(m.metrics) : "—"}</td>
              <td className="space-x-1 whitespace-nowrap px-3 py-2">
                {NEXT[m.status].map((s) => (
                  <Button key={s} variant={s === "production" ? "primary" : "secondary"} onClick={async () => {
                    setError(null);
                    try {
                      await api(`/brands/${brandId}/models/${m.id}/status`, { method: "POST", body: { status: s } });
                      load();
                    } catch (err) { setError(err); }
                  }}>{s}</Button>
                ))}
              </td>
            </tr>
          ))}
        </Table>
        <p className="mt-3 text-xs text-zinc-500">Production needs recorded metrics and commercial clearance (base model licence + training data). Promoting retires the previous production model of the same task.</p>
      </Card>
      <CatalogTable />
    </div>
  );
}
