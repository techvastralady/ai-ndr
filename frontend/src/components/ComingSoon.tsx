import { PageHeader } from "@/components/ui";
import { ALL_ITEMS } from "@/lib/nav";

const NOTES: Record<string, string> = {
  "/orders": "Common order schema with Shopify, Unicommerce, courier, CSV and REST adapters (mock first).",
  "/ndr-queue": "NDR events waiting for a call, with retry status and calling-hour rules.",
  "/campaigns": "Scheduled calling campaigns with concurrency caps, retries and opt-out handling.",
  "/calls": "Every call attempt with transcript, outcome and audit trail.",
  "/responses": "Structured customer intents (reschedule, refusal, address issue…) and confirmations.",
  "/ai-lab": "Entry point for datasets, training jobs (Colab/Kaggle notebooks) and evaluations.",
  "/datasets": "Upload, validate, deduplicate and version licensed audio + transcripts with consent records.",
  "/asr-models": "Speech-to-text candidates (IndicConformer, Whisper…) with WER/CER and latency benchmarks.",
  "/tts-models": "Text-to-speech candidates (Maya 2 Native, Indic Parler-TTS…) with quality and latency results.",
  "/conversation-models": "Intent/slot extraction models (rules + small open LLM) and accuracy per language.",
  "/model-registry": "Immutable model versions with licence, dataset version, scores and deployment status.",
  "/voice": "Per-brand voice selection and pre-rendered prompt audio.",
  "/languages": "Hindi, Gujarati, English and code-switching settings per brand.",
  "/telephony": "Provider-independent telephony. Mock provider only until a real provider is approved.",
  "/webhooks": "Signed inbound/outbound webhooks for order systems and couriers.",
  "/usage": "Calls, minutes and outcomes over time.",
  "/costs": "Cost per connected call and per resolved NDR, from measured usage only.",
};

export function ComingSoon({ href }: { href: string }) {
  const item = ALL_ITEMS.find((i) => i.href === href);
  return (
    <div>
      <PageHeader title={item?.label ?? href} />
      <div className="rounded-lg border border-dashed border-zinc-300 bg-white p-10 text-center">
        <p className="text-sm font-medium text-zinc-700">Coming in Phase {item?.phase ?? "?"}</p>
        <p className="mx-auto mt-2 max-w-md text-sm text-zinc-500">{NOTES[href]}</p>
      </div>
    </div>
  );
}
