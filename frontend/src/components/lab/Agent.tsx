"use client";

import { useEffect, useRef, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { useHandsFree } from "@/components/lab/useHandsFree";
import {
  Badge,
  Button,
  Card,
  ErrorText,
  Input,
  Label,
  Select,
} from "@/components/ui";

type ToolCall = {
  name: string;
  args: Record<string, unknown>;
  ok: boolean;
  error: string | null;
};
type Line = { speaker: "agent" | "customer"; text: string };
type SimState = {
  session_id: string;
  done: boolean;
  state: string;
  language: string;
  facts: Record<string, unknown>;
  tool_calls: ToolCall[];
  transcript: Line[];
  turn: { nlu?: { intent: string | null; confidence: number } | null };
};
type Part = {
  total: number;
  passed: number;
  rate: number | null;
  tool_errors: number;
  confusions: [string, number][];
};
type Evaluation = {
  computed_at: string;
  engine: string;
  note: string;
  test_cases: Part;
  conversations: Part;
  holdout: Part;
  holdout_v2: Part;
  skipped: { id: number; name: string; why: string }[];
  blind_first_runs: Record<
    string,
    { passed: number; total: number; date: string }
  >;
};

const REASONS: [string, string][] = [
  ["N01", "Customer not available"],
  ["N02", "Phone unreachable"],
  ["N03", "Address incomplete"],
  ["N04", "Address wrong / not found"],
  ["N05", "Customer refused"],
  ["N06", "COD cash not ready"],
  ["N07", "Asked to reschedule"],
  ["N09", "Office or shop closed"],
  ["N11", "Delivery OTP not shared"],
  ["N14", "Out of station"],
  ["N15", "Courier did not attempt"],
  ["N00", "Reason unclear"],
];

const OUTCOME_TONE: Record<
  string,
  "green" | "amber" | "red" | "indigo" | "zinc"
> = {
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

function pct(p: Part | undefined): string {
  return p && p.rate !== null
    ? `${p.passed}/${p.total} (${Math.round(p.rate * 100)}%)`
    : "n/a";
}

export function AgentEvaluation() {
  const { api, brandId } = useAuth();
  const [ev, setEv] = useState<Evaluation | null>(null);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    if (brandId)
      api<Evaluation>(`/brands/${brandId}/agent/evaluation`)
        .then(setEv)
        .catch(setError);
  }, [api, brandId]);
  return (
    <Card title="How well the conversation agent does (text only)">
      <ErrorText error={error} />
      {ev && (
        <div className="space-y-3 text-sm">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Stat label="Owner kit test cases" value={pct(ev.test_cases)} />
            <Stat
              label="Owner kit conversations"
              value={pct(ev.conversations)}
            />
            <Stat label="Held-out set 1" value={pct(ev.holdout)} />
            <Stat label="Held-out set 2" value={pct(ev.holdout_v2)} />
          </div>
          <p className="rounded-md bg-amber-50 px-3 py-2 text-amber-900">
            Read this honestly: the agent was tuned on these examples, so
            today&apos;s scores are high. The first, untuned runs of the
            held-out sets scored{" "}
            {Object.values(ev.blind_first_runs).map((b, i) => (
              <b key={i}>
                {i > 0 && " and "}
                {b.passed}/{b.total} ({Math.round((100 * b.passed) / b.total)}%)
              </b>
            ))}
            . Treat that as the realistic estimate. No speech recognition is
            involved here: real calls add mishearing on top.
          </p>
          <p className="text-zinc-500">
            {ev.engine}. {ev.note} Skipped:{" "}
            {ev.skipped
              .map((s) => `#${s.id} ${s.name} (${s.why})`)
              .join("; ") || "none"}
            .
          </p>
        </div>
      )}
    </Card>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-md border border-zinc-200 p-3">
      <div className="text-xs text-zinc-500">{label}</div>
      <div className="text-lg font-semibold">{value}</div>
    </div>
  );
}

export function CallSimulator() {
  const { api, blob, brandId } = useAuth();
  const [reason, setReason] = useState("N01");
  const [payment, setPayment] = useState("COD");
  const [language, setLanguage] = useState("Hinglish");
  const [name, setName] = useState("Rahul");
  const [sim, setSim] = useState<SimState | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [speak, setSpeak] = useState(false);
  const [recording, setRecording] = useState(false);
  const [heard, setHeard] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const recorder = useRef<MediaRecorder | null>(null);
  const spokenCount = useRef(0);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" });
  }, [sim]);

  // Voices installed on this computer only (localService): the text never leaves it.
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([]);
  useEffect(() => {
    if (typeof window === "undefined" || !window.speechSynthesis) return;
    const load = () =>
      setVoices(
        window.speechSynthesis.getVoices().filter((v) => v.localService),
      );
    window.speechSynthesis.addEventListener("voiceschanged", load);
    const t = window.setTimeout(load, 0);
    return () => {
      window.clearTimeout(t);
      window.speechSynthesis.removeEventListener("voiceschanged", load);
    };
  }, []);
  const simLanguage = sim?.language ?? language;
  const want =
    simLanguage === "English"
      ? ["en-in", "en"]
      : ["hi-in", "hi", "en-in", "en"];
  const voice =
    want
      .map((w) => voices.find((v) => v.lang.toLowerCase().startsWith(w)))
      .find(Boolean) ?? null;
  const voiceNote = !voice
    ? "No voice is installed on this computer, so replies are not read aloud."
    : simLanguage !== "English" && !voice.lang.toLowerCase().startsWith("hi")
      ? `No Hindi voice on this computer: reading Hinglish with ${voice.name}, so it will sound off.`
      : `Voice: ${voice.name}`;

  // Prefer the brand's server voice (e.g. Priyamvada, Hindi); fall back to a voice on this computer.
  const [serverVoice, setServerVoice] = useState<boolean | null>(null);
  const playing = useRef<Promise<void>>(Promise.resolve());
  const generation = useRef(0); // bumped on barge-in: queued replies of an older generation are dropped
  const current = useRef<HTMLAudioElement | null>(null);
  const [agentSpeaking, setAgentSpeaking] = useState(false);
  const [phoneSound, setPhoneSound] = useState(false);
  const phoneCtx = useRef<AudioContext | null>(null);
  function playThroughPhoneLine(a: HTMLAudioElement) {
    // 300-3400 Hz band, roughly what a mobile call sounds like
    const ctx = (phoneCtx.current ??= new AudioContext());
    const src = ctx.createMediaElementSource(a);
    const hp = ctx.createBiquadFilter();
    hp.type = "highpass";
    hp.frequency.value = 300;
    const lp = ctx.createBiquadFilter();
    lp.type = "lowpass";
    lp.frequency.value = 3400;
    src.connect(hp).connect(lp).connect(ctx.destination);
  }
  function bargeIn() {
    generation.current += 1;
    current.current?.pause();
    current.current = null;
    window.speechSynthesis?.cancel();
    playing.current = Promise.resolve();
    setAgentSpeaking(false);
  }
  useEffect(() => {
    if (!sim) return;
    const agentLines = sim.transcript.filter(
      (l) => l.speaker === "agent" && l.text,
    );
    const start = spokenCount.current;
    spokenCount.current = agentLines.length;
    if (!speak || start >= agentLines.length) return;
    const sid = sim.session_id;
    const gen = generation.current;
    for (let i = start; i < agentLines.length; i++) {
      const text = agentLines[i].text;
      playing.current = playing.current.then(async () => {
        if (gen !== generation.current) return; // interrupted
        setAgentSpeaking(true);
        try {
          const wav = await blob(
            `/brands/${brandId}/agent/sessions/${sid}/speech/${i}`,
          );
          setServerVoice(true);
          const url = URL.createObjectURL(wav);
          await new Promise<void>((done) => {
            const a = new Audio(url);
            current.current = a;
            if (phoneSound) playThroughPhoneLine(a);
            a.onended =
              a.onerror =
              a.onpause =
                () => {
                  URL.revokeObjectURL(url);
                  done();
                };
            void a.play().catch(() => done());
          });
        } catch {
          setServerVoice(false);
          if (!voice) return;
          await new Promise<void>((done) => {
            const u = new SpeechSynthesisUtterance(text);
            u.voice = voice;
            u.lang = voice.lang;
            u.onend = u.onerror = () => done();
            window.speechSynthesis.speak(u);
          });
        } finally {
          if (gen === generation.current) setAgentSpeaking(false);
        }
      });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sim, speak, voice, blob, brandId]);

  async function sendAudio(audio: Blob, mime: string) {
    if (!sim) return;
    const form = new FormData();
    form.append("file", audio, mime.includes("ogg") ? "rec.ogg" : "rec.webm");
    setBusy(true);
    try {
      const r = await api<SimState & { heard: string; asr_latency_s: number }>(
        `/brands/${brandId}/agent/sessions/${sim.session_id}/audio`,
        { method: "POST", body: form },
      );
      setHeard(`Heard: "${r.heard || "(nothing)"}" in ${r.asr_latency_s}s`);
      setSim(r);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  const handsFree = useHandsFree({
    onUtterance: (audio) => void sendAudio(audio, audio.type),
    onSilence: () => void send(""),
    onBargeIn: bargeIn,
    agentSpeaking,
    busy,
  });
  useEffect(() => {
    if (sim?.done && handsFree.status !== "off") handsFree.stop();
  }, [sim?.done, handsFree]);

  async function toggleRecording() {
    if (!sim) return;
    if (recording && recorder.current) {
      recorder.current.stop();
      return;
    }
    setError(null);
    setHeard(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const rec = new MediaRecorder(stream);
      const chunks: Blob[] = [];
      rec.ondataavailable = (e) => chunks.push(e.data);
      rec.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        setRecording(false);
        const blob = new Blob(chunks, { type: rec.mimeType || "audio/webm" });
        const form = new FormData();
        form.append(
          "file",
          blob,
          rec.mimeType.includes("ogg") ? "rec.ogg" : "rec.webm",
        );
        setBusy(true);
        try {
          const r = await api<
            SimState & { heard: string; asr_latency_s: number }
          >(`/brands/${brandId}/agent/sessions/${sim.session_id}/audio`, {
            method: "POST",
            body: form,
          });
          setHeard(`Heard: "${r.heard || "(nothing)"}" in ${r.asr_latency_s}s`);
          setSim(r);
        } catch (err) {
          setError(err);
        } finally {
          setBusy(false);
        }
      };
      recorder.current = rec;
      rec.start();
      setRecording(true);
      window.setTimeout(() => rec.state === "recording" && rec.stop(), 15000); // keep turns short
    } catch (err) {
      setError(err);
    }
  }

  async function start() {
    setError(null);
    setBusy(true);
    try {
      const s = await api<SimState>(`/brands/${brandId}/agent/sessions`, {
        method: "POST",
        body: {
          scenario: {
            reason_code: reason,
            payment_mode: payment,
            language,
            customer_name: name || "Rahul",
          },
        },
      });
      spokenCount.current = 0;
      window.speechSynthesis?.cancel();
      setSim(s);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  async function send(value: string) {
    if (!sim) return;
    setError(null);
    setBusy(true);
    try {
      setSim(
        await api<SimState>(
          `/brands/${brandId}/agent/sessions/${sim.session_id}/turns`,
          { method: "POST", body: { text: value } },
        ),
      );
      setText("");
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  const outcome = (sim?.facts.outcome as string | null) ?? null;
  return (
    <Card title="Call simulator (sandbox)">
      <p className="mb-3 text-sm text-zinc-500">
        Play the customer by typing, in Hinglish, Hindi or English. This is a
        sandbox: no call is placed, nothing is sent to the courier, no WhatsApp
        goes out. The agent&apos;s tool calls are shown on the right.
      </p>
      <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
        <div>
          <Label htmlFor="sim-reason">NDR reason</Label>
          <Select
            id="sim-reason"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          >
            {REASONS.map(([c, l]) => (
              <option key={c} value={c}>{`${c} · ${l}`}</option>
            ))}
          </Select>
        </div>
        <div>
          <Label htmlFor="sim-pay">Payment</Label>
          <Select
            id="sim-pay"
            value={payment}
            onChange={(e) => setPayment(e.target.value)}
          >
            <option value="COD">COD</option>
            <option value="Prepaid">Prepaid</option>
          </Select>
        </div>
        <div>
          <Label htmlFor="sim-lang">Starting language</Label>
          <Select
            id="sim-lang"
            value={language}
            onChange={(e) => setLanguage(e.target.value)}
          >
            <option value="Hinglish">Hinglish</option>
            <option value="English">English</option>
          </Select>
        </div>
        <div>
          <Label htmlFor="sim-name">Customer name</Label>
          <Input
            id="sim-name"
            value={name}
            maxLength={60}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        <div className="flex items-end">
          <Button
            onClick={start}
            disabled={busy || !brandId}
            className="w-full"
          >
            {sim ? "Restart call" : "Start call"}
          </Button>
        </div>
      </div>
      <ErrorText error={error} />
      {sim && (
        <div className="grid gap-4 lg:grid-cols-3">
          <div className="lg:col-span-2">
            <div className="h-96 space-y-2 overflow-y-auto rounded-md border border-zinc-200 bg-zinc-50 p-3">
              {sim.transcript.map((l, i) => (
                <div
                  key={i}
                  className={
                    l.speaker === "agent"
                      ? "flex justify-start"
                      : "flex justify-end"
                  }
                >
                  <div
                    className={
                      l.speaker === "agent"
                        ? "max-w-[80%] rounded-lg bg-white px-3 py-2 text-sm shadow-sm"
                        : "max-w-[80%] rounded-lg bg-indigo-600 px-3 py-2 text-sm text-white"
                    }
                  >
                    {l.text || <i className="opacity-70">(silence)</i>}
                  </div>
                </div>
              ))}
              <div ref={end} />
            </div>
            <form
              className="mt-2 flex gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                void send(text);
              }}
            >
              <Input
                value={text}
                maxLength={1000}
                disabled={sim.done || busy}
                placeholder={
                  sim.done
                    ? "Call ended. Restart to try again."
                    : "e.g. haan kal bhej do"
                }
                onChange={(e) => setText(e.target.value)}
                aria-label="Customer says"
              />
              <Button type="submit" disabled={sim.done || busy}>
                Say
              </Button>
              <Button
                type="button"
                disabled={sim.done || busy}
                onClick={() => void send("")}
              >
                Stay silent
              </Button>
              <Button
                type="button"
                disabled={sim.done || (busy && !recording)}
                onClick={() => void toggleRecording()}
              >
                {recording ? "Stop" : "Speak"}
              </Button>
              <Button
                type="button"
                disabled={sim.done || recording}
                onClick={() => {
                  if (handsFree.status !== "off") return handsFree.stop();
                  setSpeak(true);
                  setError(null);
                  handsFree.start().catch(setError);
                }}
              >
                {handsFree.status !== "off"
                  ? "End hands-free"
                  : "Hands-free call"}
              </Button>
            </form>
            <div className="mt-2 flex flex-wrap items-center gap-4 text-xs text-zinc-500">
              <label className="flex items-center gap-1">
                <input
                  type="checkbox"
                  checked={speak}
                  onChange={(e) => setSpeak(e.target.checked)}
                />{" "}
                Read agent replies aloud
              </label>
              {speak &&
                (serverVoice ? (
                  <span>
                    Voice: the brand&apos;s server voice (Voice Configuration)
                  </span>
                ) : (
                  voiceNote && <span>{voiceNote}</span>
                ))}
              <label className="flex items-center gap-1">
                <input
                  type="checkbox"
                  checked={phoneSound}
                  onChange={(e) => setPhoneSound(e.target.checked)}
                />{" "}
                Phone-line sound
              </label>
              {handsFree.status !== "off" && (
                <span className="font-medium text-indigo-700">
                  {
                    {
                      listening: "Listening… just talk",
                      hearing: "Hearing you…",
                      waiting: agentSpeaking
                        ? "Agent speaking (talk to interrupt)"
                        : "Agent thinking…",
                      off: "",
                    }[handsFree.status]
                  }{" "}
                  <span className="text-zinc-400">
                    mic {Math.round(handsFree.level)} dB
                  </span>
                </span>
              )}
              {heard && <span>{heard}</span>}
              <span>
                &quot;Speak&quot; records up to 15 s and transcribes it on the
                server with the local Whisper model (nothing is stored). Hindi
                recognition is poor with this model; English works.
              </span>
            </div>
          </div>
          <div className="space-y-3 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={sim.done ? "zinc" : "green"}>
                {sim.done ? "ended" : "live"}
              </Badge>
              <Badge>{sim.state}</Badge>
              <Badge>{sim.language}</Badge>
              {outcome && (
                <Badge tone={OUTCOME_TONE[outcome] ?? "zinc"}>{outcome}</Badge>
              )}
            </div>
            {sim.turn.nlu && (
              <p className="text-zinc-500">
                Last understood:{" "}
                <b>{sim.turn.nlu.intent ?? "nothing confident"}</b>
                {sim.turn.nlu.intent
                  ? ` (${Math.round(sim.turn.nlu.confidence * 100)}%)`
                  : ""}
              </p>
            )}
            <div>
              <div className="mb-1 font-medium">What the agent noted</div>
              <ul className="space-y-0.5 text-zinc-600">
                {Object.entries(sim.facts)
                  .filter(
                    ([, v]) =>
                      v !== null &&
                      v !== false &&
                      !(
                        typeof v === "object" &&
                        Object.keys(v as object).length === 0
                      ),
                  )
                  .map(([k, v]) => (
                    <li key={k}>
                      {k.replaceAll("_", " ")}:{" "}
                      <b>
                        {typeof v === "object" ? JSON.stringify(v) : String(v)}
                      </b>
                    </li>
                  ))}
              </ul>
            </div>
            <div>
              <div className="mb-1 font-medium">
                Tool calls (sandbox, not applied)
              </div>
              {sim.tool_calls.length === 0 && (
                <p className="text-zinc-400">
                  None yet. Saving happens only after the customer confirms.
                </p>
              )}
              <ul className="space-y-1">
                {sim.tool_calls.map((c, i) => (
                  <li key={i} className="rounded border border-zinc-200 p-2">
                    <span
                      className={
                        c.ok
                          ? "font-mono text-green-700"
                          : "font-mono text-red-700"
                      }
                    >
                      {c.name}
                    </span>
                    {c.error && (
                      <span className="text-red-700"> · {c.error}</span>
                    )}
                    <pre className="mt-1 overflow-x-auto whitespace-pre-wrap text-xs text-zinc-500">
                      {JSON.stringify(
                        Object.fromEntries(
                          Object.entries(c.args).filter(([k]) => k !== "awb"),
                        ),
                        null,
                        0,
                      )}
                    </pre>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </div>
      )}
    </Card>
  );
}
