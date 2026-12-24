"use client";

import { useCallback, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import {
  Badge,
  Button,
  Card,
  ErrorText,
  Input,
  Label,
  PageHeader,
  Select,
} from "@/components/ui";

type SettingRow = {
  key: string;
  label: string;
  kind: "text" | "yesno" | "choice" | "phone" | "hours" | "int";
  help: string;
  options: string[];
  kit_default: string;
  value: string | null;
  effective: string;
  missing: boolean;
};
type Engine = {
  id: string;
  label: string;
  available: boolean;
  languages: string[];
  note: string;
};
export type BrandSettingsView = {
  version: number;
  settings: SettingRow[];
  missing: string[];
  voice: {
    engine: string;
    voice_name: string;
    rate: number;
    engines: Engine[];
  };
  languages: {
    enabled: string[];
    default: string;
    available: Record<string, string>;
  };
  rates: Record<string, number | string | null> & {
    labels: Record<string, string>;
  };
};

export function useBrandSettings() {
  const { api, brandId } = useAuth();
  const [data, setData] = useState<BrandSettingsView | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const load = useCallback(() => {
    if (brandId)
      api<BrandSettingsView>(`/brands/${brandId}/agent-settings`)
        .then(setData)
        .catch(setError);
  }, [api, brandId]);
  useEffect(load, [load]);
  const save = async (body: Record<string, unknown>, okMsg = "Saved") => {
    setError(null);
    setMsg(null);
    try {
      const d = await api<BrandSettingsView>(
        `/brands/${brandId}/agent-settings`,
        {
          method: "PUT",
          body: { ...body, version: data?.version },
        },
      );
      setData(d);
      setMsg(okMsg);
      return true;
    } catch (err) {
      setError(err);
      return false;
    }
  };
  return { data, error, msg, save, reload: load };
}

const isPlaceholder = (v: string) => v.trim().toUpperCase().startsWith("ADD ");

type Save = (body: Record<string, unknown>, okMsg?: string) => Promise<boolean>;

export function CallScriptPage() {
  const { can } = useAuth();
  const { data, error, msg, save } = useBrandSettings();
  const editable = can("settings:manage");
  return (
    <div className="space-y-6">
      <PageHeader
        title="Call Script"
        description="Your brand's values for the call script in the owner's agent kit. Empty fields use the kit's default."
      />
      <ErrorText error={error} />
      {msg && <p className="text-sm text-green-700">{msg}</p>}
      {data && data.missing.length > 0 && (
        <p className="rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-900">
          Still missing:{" "}
          <b>
            {data.settings
              .filter((s) => s.missing)
              .map((s) => s.label)
              .join(", ")}
          </b>
          . The agent never reads out a placeholder: it skips any sentence that
          needs a missing value, so callers simply won&apos;t hear that
          information.
        </p>
      )}
      {data && (
        <ScriptForm
          key={data.version}
          data={data}
          save={save}
          editable={editable}
          status={<Status error={error} msg={msg} />}
        />
      )}
    </div>
  );
}

function ScriptForm({
  data,
  save,
  editable,
  status,
}: {
  data: BrandSettingsView;
  save: Save;
  editable: boolean;
  status: ReactNode;
}) {
  const [draft, setDraft] = useState<Record<string, string>>(() =>
    Object.fromEntries(data.settings.map((s) => [s.key, s.value ?? ""])),
  );
  return (
    <Card title="Script values">
      <form
        className="space-y-4"
        onSubmit={async (e) => {
          e.preventDefault();
          const agent = Object.fromEntries(
            data.settings.map((s) => [
              s.key,
              draft[s.key]?.trim() ? draft[s.key] : null,
            ]),
          );
          await save(
            { agent },
            "Call script saved. New calls use it straight away.",
          );
        }}
      >
        <div className="grid gap-4 md:grid-cols-2">
          {data.settings.map((s) => (
            <div key={s.key}>
              <Label htmlFor={`s-${s.key}`}>
                {s.label} {s.missing && <Badge tone="amber">missing</Badge>}
              </Label>
              {s.kind === "yesno" || s.kind === "choice" ? (
                <Select
                  id={`s-${s.key}`}
                  disabled={!editable}
                  value={draft[s.key] ?? ""}
                  onChange={(e) =>
                    setDraft({ ...draft, [s.key]: e.target.value })
                  }
                >
                  <option value="">
                    Kit default (
                    {isPlaceholder(s.kit_default) ? "not set" : s.kit_default})
                  </option>
                  {(s.kind === "yesno" ? ["Yes", "No"] : s.options).map((o) => (
                    <option key={o} value={o}>
                      {o}
                    </option>
                  ))}
                </Select>
              ) : (
                <Input
                  id={`s-${s.key}`}
                  disabled={!editable}
                  value={draft[s.key] ?? ""}
                  placeholder={
                    isPlaceholder(s.kit_default)
                      ? "not set"
                      : `kit default: ${s.kit_default}`
                  }
                  onChange={(e) =>
                    setDraft({ ...draft, [s.key]: e.target.value })
                  }
                />
              )}
              {s.help && <p className="mt-1 text-xs text-zinc-500">{s.help}</p>}
            </div>
          ))}
        </div>
        {editable ? (
          <div className="space-y-2">
            <Button type="submit">Save call script</Button>
            {status}
          </div>
        ) : (
          <p className="text-sm text-zinc-500">
            Only brand admins can change the call script.
          </p>
        )}
      </form>
    </Card>
  );
}

export function VoicePage() {
  const { can } = useAuth();
  const { data, error, msg, save } = useBrandSettings();
  return (
    <div className="space-y-6">
      <PageHeader
        title="Voice Configuration"
        description="Which voice the agent speaks with on calls."
      />
      <ErrorText error={error} />
      {msg && <p className="text-sm text-green-700">{msg}</p>}
      {data && (
        <VoiceForm
          key={data.version}
          data={data}
          save={save}
          editable={can("settings:manage")}
          status={<Status error={error} msg={msg} />}
        />
      )}
    </div>
  );
}

function VoiceForm({
  data,
  save,
  editable,
  status,
}: {
  data: BrandSettingsView;
  save: Save;
  editable: boolean;
  status: ReactNode;
}) {
  const [engine, setEngine] = useState(data.voice.engine);
  const [voiceName, setVoiceName] = useState(data.voice.voice_name);
  const [rate, setRate] = useState(data.voice.rate);
  const agentName =
    data.settings.find((s) => s.key === "agent_name")?.effective ?? "Riya";
  return (
    <>
      <p className="rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-900">
        English: the natural Kokoro voice (Heart, af_heart) is installed on this
        PC. Hindi: no production-quality voice yet (the Piper Hindi voices are for
        listening tests only); the open models below need the owner&apos;s approval.
      </p>
      <Card title="Voice engine">
        <div className="space-y-2">
          {data.voice.engines.map((e) => (
            <label
              key={e.id}
              className={`flex items-start gap-3 rounded-md border p-3 ${e.available ? "" : "opacity-60"}`}
            >
              <input
                type="radio"
                name="engine"
                disabled={!e.available || !editable}
                checked={engine === e.id}
                onChange={() => {
                  setEngine(e.id);
                  // owner's choice (2026-12-24): Heart is the English voice
                  if (e.id === "kokoro-english" && !/^(af|bf)_/.test(voiceName)) setVoiceName("af_heart");
                }}
                className="mt-1"
              />
              <span>
                <span className="font-medium">{e.label}</span>{" "}
                <Badge tone={e.available ? "green" : "zinc"}>
                  {e.available ? "available" : "not installed"}
                </Badge>
                <span className="ml-2 text-xs text-zinc-500">
                  languages: {e.languages.join(", ")}
                </span>
                <span className="block text-sm text-zinc-500">{e.note}</span>
              </span>
            </label>
          ))}
        </div>
        <div className="mt-4 grid gap-4 md:grid-cols-3">
          <div>
            <Label htmlFor="voice-name">Voice name (engine-specific)</Label>
            <Input
              id="voice-name"
              disabled={!editable}
              value={voiceName}
              maxLength={80}
              onChange={(e) => setVoiceName(e.target.value)}
            />
          </div>
          <div>
            <Label htmlFor="voice-rate">Speaking rate ({rate})</Label>
            <input
              id="voice-rate"
              type="range"
              min={-5}
              max={5}
              disabled={!editable}
              value={rate}
              onChange={(e) => setRate(Number(e.target.value))}
              className="w-full"
            />
          </div>
          <div className="flex items-end gap-2">
            {editable && (
              <Button
                onClick={() =>
                  void save(
                    { voice: { engine, voice_name: voiceName, rate } },
                    "Voice saved",
                  )
                }
              >
                Save voice
              </Button>
            )}
            {status}
            <Button
              type="button"
              onClick={() => {
                const v = window.speechSynthesis
                  ?.getVoices()
                  .find(
                    (x) =>
                      x.localService && x.lang.toLowerCase().startsWith("en"),
                  );
                if (!v) return;
                const u = new SpeechSynthesisUtterance(
                  `Hello, I'm ${agentName}. This is a preview with a voice from this computer.`,
                );
                u.voice = v;
                u.rate = 1 + rate / 10;
                window.speechSynthesis.speak(u);
              }}
            >
              Preview pace
            </Button>
          </div>
        </div>
        <p className="mt-2 text-xs text-zinc-500">
          The preview uses a voice installed on this computer, to judge speed
          only.
        </p>
      </Card>
    </>
  );
}

export function LanguagesPage() {
  const { can } = useAuth();
  const { data, error, msg, save } = useBrandSettings();
  return (
    <div className="space-y-6">
      <PageHeader
        title="Languages"
        description="Languages the agent may use for this brand's calls."
      />
      <ErrorText error={error} />
      {msg && <p className="text-sm text-green-700">{msg}</p>}
      {data && (
        <LanguagesForm
          key={data.version}
          data={data}
          save={save}
          editable={can("settings:manage")}
          status={<Status error={error} msg={msg} />}
        />
      )}
    </div>
  );
}

function LanguagesForm({
  data,
  save,
  editable,
  status,
}: {
  data: BrandSettingsView;
  save: Save;
  editable: boolean;
  status: ReactNode;
}) {
  const [enabled, setEnabled] = useState<string[]>(data.languages.enabled);
  return (
    <Card title="Call languages">
      <div className="space-y-2">
        {Object.entries(data.languages.available).map(([code, name]) => (
          <label key={code} className="flex items-center gap-2">
            <input
              type="checkbox"
              disabled={!editable || code === data.languages.default}
              checked={enabled.includes(code)}
              onChange={(e) =>
                setEnabled(
                  e.target.checked
                    ? [...enabled, code]
                    : enabled.filter((x) => x !== code),
                )
              }
            />
            <span>{name}</span>
            {code === data.languages.default && (
              <Badge tone="indigo">brand default</Badge>
            )}
          </label>
        ))}
      </div>
      <p className="mt-3 text-sm text-zinc-500">
        Customers whose preferred language is not enabled are called in the
        brand default. Hinglish is part of Hindi: the agent mixes Hindi and
        English the way customers do. Change the brand default on Brand
        Management. Gujarati is out of scope (owner decision).
      </p>
      {editable && (
        <Button
          className="mt-3"
          onClick={() =>
            void save({ languages: { enabled } }, "Languages saved")
          }
        >
          Save languages
        </Button>
      )}
      <div className="mt-2">{status}</div>
    </Card>
  );
}

function Status({ error, msg }: { error: unknown; msg: string | null }) {
  return (
    <>
      <ErrorText error={error} />
      {msg && <p className="text-sm text-green-700">{msg}</p>}
    </>
  );
}
