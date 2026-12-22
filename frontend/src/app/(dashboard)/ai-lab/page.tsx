"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { Card, ErrorText, PageHeader } from "@/components/ui";

type Summary = {
  datasets: number;
  items_by_status: Record<string, number>;
  audio_hours_by_language: Record<string, number>;
  text_items_by_language: Record<string, number>;
  versions: number;
  models_by_status: Record<string, number>;
  storage_used_mb: number;
  storage_quota_mb: number;
};

const STEPS = [
  ["Collect data you are allowed to use", "Upload licensed public audio, recordings made with written consent, or generate synthetic text. Customer call audio stays blocked until the owner approves.", "/datasets"],
  ["Check quality automatically", "Every file is checked for corruption, length, silence, clipping and duplicates (including re-encoded copies).", "/datasets"],
  ["Record consent per speaker", "Recording + training consent is required; TTS voices also need voice-cloning consent.", "/datasets"],
  ["Freeze a version", "A version is an immutable, hash-verified manifest, so every model can be traced to the exact data.", "/datasets"],
  ["Train or benchmark", "Run the provided Colab/Kaggle notebooks on free GPUs (Phase 5/6), then upload results.", "/asr-models"],
  ["Register and promote", "Register the version with measured metrics. Production requires commercial clearance.", "/model-registry"],
] as const;

export default function AiLabPage() {
  const { api, brandId } = useAuth();
  const [s, setS] = useState<Summary | null>(null);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    if (brandId) api<Summary>(`/brands/${brandId}/lab/summary`).then(setS).catch(setError);
  }, [api, brandId]);
  const hours = s ? Object.values(s.audio_hours_by_language).reduce((a, b) => a + b, 0) : 0;
  const texts = s ? Object.values(s.text_items_by_language).reduce((a, b) => a + b, 0) : 0;
  const tile = (label: string, value: string, sub?: string) => (
    <Card>
      <p className="text-xs text-zinc-500">{label}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums">{value}</p>
      {sub && <p className="mt-1 text-xs text-zinc-500">{sub}</p>}
    </Card>
  );

  return (
    <div className="space-y-6">
      <PageHeader title="AI Training Lab" description="Your own speech-to-text, voice and intent models, built only from data you are allowed to use." />
      <ErrorText error={error} />
      {s && (
        <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
          {tile("Datasets", String(s.datasets), `${s.versions} frozen versions`)}
          {tile("Usable audio", `${hours.toFixed(2)} h`, Object.entries(s.audio_hours_by_language).map(([k, v]) => `${k} ${v.toFixed(2)}h`).join(" · ") || "none yet")}
          {tile("Text examples", String(texts), Object.entries(s.text_items_by_language).map(([k, v]) => `${k} ${v}`).join(" · ") || "none yet")}
          {tile("Problem items", String((s.items_by_status.invalid ?? 0) + (s.items_by_status.duplicate ?? 0)), "invalid + duplicate")}
          {tile("Models", String(Object.values(s.models_by_status).reduce((a, b) => a + b, 0)), Object.entries(s.models_by_status).map(([k, v]) => `${k} ${v}`).join(" · ") || "none registered")}
          {tile("Storage", `${s.storage_used_mb.toFixed(1)} MB`, `of ${s.storage_quota_mb} MB`)}
        </div>
      )}
      <Card title="How it works">
        <ol className="space-y-3">
          {STEPS.map(([title, text, href], i) => (
            <li key={title} className="flex gap-3">
              <span className="grid size-6 shrink-0 place-items-center rounded-full bg-indigo-100 text-xs font-semibold text-indigo-700">{i + 1}</span>
              <div>
                <Link href={href} className="text-sm font-medium text-zinc-900 hover:text-indigo-700">{title}</Link>
                <p className="text-sm text-zinc-500">{text}</p>
              </div>
            </li>
          ))}
        </ol>
      </Card>
      <p className="text-xs text-zinc-500">
        Honest status: no model has been trained or benchmarked yet. Hours of usable audio matter more than anything
        else for ASR quality; a few hours per language is a minimum for useful fine-tuning, tens of hours are better.
      </p>
    </div>
  );
}
