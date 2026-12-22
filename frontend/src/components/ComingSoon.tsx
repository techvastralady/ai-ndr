import { PageHeader } from "@/components/ui";
import { ALL_ITEMS } from "@/lib/nav";

const NOTES: Record<string, string> = {
  "/calls": "Every call attempt with transcript, outcome and audit trail.",
  "/responses": "Structured customer intents (reschedule, refusal, address issue…) and confirmations.",
  "/voice": "Per-brand voice selection and pre-rendered prompt audio.",
  "/languages": "Hindi, Gujarati, English and code-switching settings per brand.",
  "/telephony": "Provider-independent telephony. Mock provider only until a real provider is approved.",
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
