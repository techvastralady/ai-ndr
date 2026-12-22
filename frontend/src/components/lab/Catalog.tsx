"use client";

import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { Badge, Button, Card, ErrorText, PageHeader, Table } from "@/components/ui";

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
      <Table head={["Model", "Licence", "Commercial", "Languages", "Size / hardware", "Verdict", "Notes"]} empty={rows.length ? undefined : "Catalogue is empty. Run: python -m app.cli migrate"}>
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
            <td className="max-w-[10rem] px-3 py-2 text-xs text-zinc-600">{m.languages.join(", ")}</td>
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

type BenchRun = {
  id: string; run_id: string; task: string; engine: string; model_id: string; catalog_model_id: string | null;
  is_mock: boolean; dataset_name: string | null; dataset_license: string | null; items: number;
  headline: Record<string, number | string>; hardware: Record<string, unknown>; notes: string; created_at: string;
};

const fmt = (v: unknown, pct = false) =>
  typeof v === "number" ? (pct ? `${(v * 100).toFixed(1)}%` : v.toFixed(2)) : "—";

export function BenchmarkRuns({ task }: { task: "asr" | "tts" }) {
  const { api, brandId } = useAuth();
  const [rows, setRows] = useState<BenchRun[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const base = `/brands/${brandId}/benchmarks`;
  const load = useCallback(() => {
    if (brandId) api<BenchRun[]>(`${base}?task=${task}`).then(setRows).catch(setError);
  }, [api, base, brandId, task]);
  useEffect(() => { load(); }, [load]);

  async function importFiles(files: FileList | null) {
    setError(null);
    setMsg(null);
    for (const f of Array.from(files ?? [])) {
      try {
        const report = JSON.parse(await f.text());
        await api(base, { method: "POST", body: { report } });
        setMsg(`Imported ${f.name}`);
      } catch (err) {
        setError(err instanceof SyntaxError ? new Error(`${f.name} is not JSON (upload the .json report, not .details.jsonl)`) : err);
      }
    }
    load();
  }

  const asrCols = ["wer_clean", "wer_telephone", "wer_telephone_snr10", "wer_hi_telephone", "wer_gu_telephone", "wer_en_telephone"];
  return (
    <Card title="Benchmark results" actions={
      <label className="cursor-pointer rounded-md bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-500">
        Import benchmark report
        <input type="file" accept=".json,application/json" multiple className="hidden" onChange={(e) => importFiles(e.target.files)} />
      </label>
    }>
      <p className="mb-3 text-sm text-zinc-500">
        {task === "asr"
          ? "Word error rate (WER): share of words the model gets wrong. Lower is better. Telephone = 8 kHz phone line; snr10 = background noise."
          : "RTF below 1 means faster than real time. Intelligibility CER: how much a speech-to-text model mishears the voice (lower = clearer). Naturalness needs a human listening panel."}
        {" "}Runs come from <code>python -m app.lab.bench</code> or the Colab/Kaggle notebooks in <code>ai_lab/notebooks</code>.
      </p>
      {msg && <p className="mb-2 text-sm text-emerald-700">{msg}</p>}
      <ErrorText error={error} />
      <Table head={task === "asr"
        ? ["Model", "Data", ...asrCols.map((c) => c.replace("wer_", "WER ").replaceAll("_", " ")), "RTF", "RAM", ""]
        : ["Model", "Data", "Lang", "RTF", "1st audio", "Intelligibility", "Phone", "RAM", ""]}
        empty={rows.length ? undefined : "No benchmark runs imported yet."}>
        {rows.map((r) => {
          const h = r.headline;
          const name = (
            <td className="px-3 py-2">
              <div className="font-medium">{r.model_id}</div>
              <div className="text-xs text-zinc-500">{r.engine} · {String(h.device ?? "")} {r.is_mock && <Badge tone="amber">TEST RUN (mock), not a model</Badge>}</div>
            </td>
          );
          const data = <td className="px-3 py-2 text-xs">{r.dataset_name ?? "—"}<div className="text-zinc-500">{r.items} items · {r.dataset_license}</div></td>;
          const reg = (
            <td className="px-3 py-2 text-right">
              {!r.is_mock && r.catalog_model_id && (
                <Button variant="secondary" onClick={async () => {
                  setError(null);
                  try {
                    const m = await api<{ name: string; version: number }>(`${base}/${r.id}/register`, { method: "POST", body: { name: `${task}-${r.model_id.split("/").pop()}` } });
                    setMsg(`Registered ${m.name} v${m.version} as a candidate in the Model Registry`);
                  } catch (err) { setError(err); }
                }}>Register</Button>
              )}
            </td>
          );
          if (task === "asr") {
            return (
              <tr key={r.id}>
                {name}{data}
                {asrCols.map((c) => <td key={c} className="px-3 py-2 tabular-nums">{fmt(h[c], true)}</td>)}
                <td className="px-3 py-2 tabular-nums">{fmt(h.rtf_clean)}</td>
                <td className="px-3 py-2 tabular-nums">{fmt(h.peak_ram_mb ? Number(h.peak_ram_mb) / 1024 : undefined)} GB</td>
                {reg}
              </tr>
            );
          }
          const langs = Object.keys(h).filter((k) => k.startsWith("rtf_")).map((k) => k.slice(4));
          return langs.map((l, i) => (
            <tr key={`${r.id}-${l}`}>
              {i === 0 ? name : <td />}{i === 0 ? data : <td />}
              <td className="px-3 py-2">{l}</td>
              <td className="px-3 py-2 tabular-nums">{fmt(h[`rtf_${l}`])}</td>
              <td className="px-3 py-2 tabular-nums">{h[`ttfa_p50_s_${l}`] !== undefined ? `${fmt(h[`ttfa_p50_s_${l}`])} s` : "—"}</td>
              <td className="px-3 py-2 tabular-nums">{fmt(h[`intelligibility_cer_${l}`], true)}</td>
              <td className="px-3 py-2 tabular-nums">{fmt(h[`intelligibility_cer_phone_${l}`], true)}</td>
              <td className="px-3 py-2 tabular-nums">{i === 0 ? `${fmt(h.peak_ram_mb ? Number(h.peak_ram_mb) / 1024 : undefined)} GB` : ""}</td>
              {i === 0 ? reg : <td />}
            </tr>
          ));
        })}
      </Table>
    </Card>
  );
}

export function TaskModelsPage({ task, title, phase, intro }: { task: string; title: string; phase: number; intro: string }) {
  return (
    <div className="space-y-6">
      <PageHeader title={title} description={intro} />
      {task === "nlu" ? (
        <p className="rounded-md bg-indigo-50 px-3 py-2 text-sm text-indigo-800">
          Intent-model evaluation arrives in Phase {phase}. Nothing here claims a model is good yet, only that its licence and size are known.
        </p>
      ) : (
        <BenchmarkRuns task={task as "asr" | "tts"} />
      )}
      <CatalogTable task={task} />
      <BrandModels task={task} />
    </div>
  );
}
