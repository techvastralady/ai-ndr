"use client";

import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { Badge, Button, Card, ErrorText, Input, Label, PageHeader, Select, Table } from "@/components/ui";

type Dataset = {
  id: string; name: string; task: string; source_type: string; license: string; license_url: string | null;
  commercial_use_allowed: boolean; status: string; languages: string[]; item_counts: Record<string, number>;
  total_duration_s: number; versions: number; created_at: string;
};
type Item = {
  id: string; kind: string; original_filename: string | null; format: string | null; sample_rate: number | null;
  duration_s: number | null; transcript: string | null; language: string | null; code_switched: boolean;
  speaker_label: string | null; label: string | null; split: string; status: string;
  issues: { issues?: string[]; warnings?: string[]; notes?: string[] };
};
type Consent = { id: string; speaker_label: string; scopes: string[]; granted_by_name: string; evidence: string; granted_at: string; expires_at: string | null; revoked_at: string | null };
type Version = { id: string; version: number; item_count: number; total_duration_s: number; manifest_sha256: string; commercial_use_allowed: boolean; stats: Record<string, unknown>; notes: string; created_at: string };
type Gate = { ready: boolean; usable_items: number; problems: string[]; commercial_use_allowed: boolean };

const LICENSES = ["brand-owned", "consented-recordings", "cc0-1.0", "cc-by-4.0", "cc-by-sa-4.0", "apache-2.0", "mit", "cc-by-nc-4.0", "cc-by-nc-sa-4.0", "research-only"];
const SOURCES = [
  ["synthetic", "Synthetic (generated)"],
  ["licensed_public", "Licensed public dataset"],
  ["recorded_with_consent", "Recorded with speaker consent"],
  ["customer_calls", "Customer calls (needs owner approval)"],
] as const;
const STATUS_TONE: Record<string, "green" | "amber" | "red" | "zinc"> = { valid: "green", warning: "amber", invalid: "red", duplicate: "zinc", excluded: "zinc" };

function CreateDataset({ onDone }: { onDone: () => void }) {
  const { api, brandId } = useAuth();
  const [f, setF] = useState({ name: "", task: "asr", source_type: "recorded_with_consent", license: "consented-recordings", license_url: "", languages: ["hi"] as string[] });
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  return (
    <Card title="New dataset" actions={
      <Button variant="secondary" disabled={busy} onClick={async () => {
        setBusy(true);
        setError(null);
        try {
          await api(`/brands/${brandId}/datasets/synthetic-nlu`, { method: "POST" });
          onDone();
        } catch (err) {
          setError(err);
        } finally {
          setBusy(false);
        }
      }}>{busy ? "Generating…" : "Generate synthetic intent dataset (234 replies)"}</Button>
    }>
      <form className="grid grid-cols-1 gap-4 md:grid-cols-3" onSubmit={async (e) => {
        e.preventDefault();
        setError(null);
        try {
          await api(`/brands/${brandId}/datasets`, { method: "POST", body: { ...f, license_url: f.license_url || null } });
          setF({ ...f, name: "" });
          onDone();
        } catch (err) {
          setError(err);
        }
      }}>
        <div><Label>Name</Label><Input required minLength={2} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></div>
        <div><Label>Purpose</Label><Select className="w-full" value={f.task} onChange={(e) => setF({ ...f, task: e.target.value })}><option value="asr">Speech-to-text (ASR)</option><option value="tts">Text-to-speech voice (TTS)</option><option value="nlu">Intent detection (text)</option></Select></div>
        <div><Label>Where the data comes from</Label><Select className="w-full" value={f.source_type} onChange={(e) => setF({ ...f, source_type: e.target.value })}>{SOURCES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select></div>
        <div><Label>Licence</Label><Select className="w-full" value={f.license} onChange={(e) => setF({ ...f, license: e.target.value })}>{LICENSES.map((l) => <option key={l}>{l}</option>)}</Select></div>
        <div><Label>Licence URL (required for public datasets)</Label><Input type="url" value={f.license_url} onChange={(e) => setF({ ...f, license_url: e.target.value })} /></div>
        <div className="flex items-end gap-3 text-sm">
          {["hi", "gu", "en"].map((l) => (
            <label key={l} className="flex items-center gap-1 pb-2"><input type="checkbox" checked={f.languages.includes(l)} onChange={(e) => setF({ ...f, languages: e.target.checked ? [...f.languages, l] : f.languages.filter((x) => x !== l) })} />{l}</label>
          ))}
          <Button type="submit">Create</Button>
        </div>
      </form>
      <p className="mt-3 text-xs text-zinc-500">Only licensed or consented recordings may be used. Non-commercial licences are accepted for experiments, but models trained on them can never go to production.</p>
      <div className="mt-2"><ErrorText error={error} /></div>
    </Card>
  );
}

function AudioButton({ path }: { path: string }) {
  const { blob } = useAuth();
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => () => { if (url) URL.revokeObjectURL(url); }, [url]);
  if (url) return <audio controls autoPlay src={url} className="h-8 w-48" />;
  return <Button variant="ghost" onClick={async () => setUrl(URL.createObjectURL(await blob(path)))}>▶ Play</Button>;
}

function Upload({ ds, onDone }: { ds: Dataset; onDone: () => void }) {
  const { api, brandId } = useAuth();
  const [files, setFiles] = useState<FileList | null>(null);
  const [manifest, setManifest] = useState<File | null>(null);
  const [meta, setMeta] = useState({ transcript: "", language: ds.languages[0] ?? "hi", speaker_label: "", split: "train" });
  const [text, setText] = useState({ text: "", language: "hi", label: "RESCHEDULE_DELIVERY" });
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const base = `/brands/${brandId}/datasets/${ds.id}`;

  if (ds.task === "nlu") {
    return (
      <form className="flex flex-wrap items-end gap-2" onSubmit={async (e) => {
        e.preventDefault();
        setError(null);
        try {
          await api(`${base}/items/text`, { method: "POST", body: { items: [text] } });
          setText({ ...text, text: "" });
          onDone();
        } catch (err) { setError(err); }
      }}>
        <div className="min-w-64 flex-1"><Label>Customer reply</Label><Input required value={text.text} onChange={(e) => setText({ ...text, text: e.target.value })} /></div>
        <Select value={text.language} onChange={(e) => setText({ ...text, language: e.target.value })}><option value="hi">hi</option><option value="gu">gu</option><option value="en">en</option></Select>
        <Input className="w-64" value={text.label} onChange={(e) => setText({ ...text, label: e.target.value })} />
        <Button type="submit">Add</Button>
        <ErrorText error={error} />
      </form>
    );
  }
  return (
    <form className="space-y-3" onSubmit={async (e) => {
      e.preventDefault();
      if (!files?.length) return;
      setError(null);
      setMsg(null);
      try {
        if (files.length === 1 && !manifest) {
          const fd = new FormData();
          fd.append("file", files[0]);
          Object.entries(meta).forEach(([k, v]) => v && fd.append(k, v));
          const r = await api<Item>(`${base}/items/audio`, { method: "POST", body: fd });
          setMsg(`Uploaded: ${r.status}${r.issues.issues?.length ? ` (${r.issues.issues.join("; ")})` : ""}`);
        } else {
          const fd = new FormData();
          Array.from(files).forEach((f) => fd.append("files", f));
          if (manifest) fd.append("manifest", manifest);
          const r = await api<{ uploaded: number; by_status: Record<string, number>; rejected: { filename: string; error: string }[] }>(`${base}/items/bulk`, { method: "POST", body: fd });
          setMsg(`Uploaded ${r.uploaded}: ${Object.entries(r.by_status).map(([k, v]) => `${k} ${v}`).join(", ")}${r.rejected.length ? ` · rejected ${r.rejected.length}` : ""}`);
        }
        onDone();
      } catch (err) { setError(err); }
    }}>
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <input type="file" multiple accept=".wav,.mp3,.flac,.ogg,.opus,.m4a" onChange={(e) => setFiles(e.target.files)} />
        <span className="text-xs text-zinc-500">Optional CSV manifest (filename, transcript, language, speaker_label, split):</span>
        <input type="file" accept=".csv" onChange={(e) => setManifest(e.target.files?.[0] ?? null)} />
      </div>
      <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
        <div className="col-span-2"><Label>Transcript (single file)</Label><Input value={meta.transcript} onChange={(e) => setMeta({ ...meta, transcript: e.target.value })} /></div>
        <div><Label>Language</Label><Select className="w-full" value={meta.language} onChange={(e) => setMeta({ ...meta, language: e.target.value })}><option value="hi">hi</option><option value="gu">gu</option><option value="en">en</option></Select></div>
        <div><Label>Speaker label</Label><Input value={meta.speaker_label} onChange={(e) => setMeta({ ...meta, speaker_label: e.target.value })} /></div>
        <div className="flex items-end"><Button type="submit" disabled={!files?.length}>Upload</Button></div>
      </div>
      {msg && <p className="text-sm text-emerald-700">{msg}</p>}
      <ErrorText error={error} />
    </form>
  );
}

function Consents({ ds }: { ds: Dataset }) {
  const { api, brandId } = useAuth();
  const [rows, setRows] = useState<Consent[]>([]);
  const [f, setF] = useState({ speaker_label: "", granted_by_name: "", evidence: "", scopes: ["recording", "training"] as string[] });
  const [error, setError] = useState<unknown>(null);
  const base = `/brands/${brandId}/datasets/${ds.id}/consents`;
  const load = useCallback(() => api<Consent[]>(base).then(setRows).catch(setError), [api, base]);
  useEffect(() => { load(); }, [load]);
  return (
    <div className="space-y-3">
      <form className="grid grid-cols-2 gap-2 md:grid-cols-4" onSubmit={async (e) => {
        e.preventDefault();
        setError(null);
        try {
          await api(base, { method: "POST", body: { ...f, granted_at: new Date().toISOString() } });
          setF({ ...f, speaker_label: "", granted_by_name: "", evidence: "" });
          load();
        } catch (err) { setError(err); }
      }}>
        <div><Label>Speaker label</Label><Input required value={f.speaker_label} onChange={(e) => setF({ ...f, speaker_label: e.target.value })} /></div>
        <div><Label>Granted by (name)</Label><Input required minLength={2} value={f.granted_by_name} onChange={(e) => setF({ ...f, granted_by_name: e.target.value })} /></div>
        <div className="col-span-2"><Label>Evidence (where the signed form / recording of consent is kept)</Label><Input required minLength={5} value={f.evidence} onChange={(e) => setF({ ...f, evidence: e.target.value })} /></div>
        <div className="col-span-2 flex flex-wrap items-center gap-3 text-sm md:col-span-3">
          {["recording", "training", "voice_cloning", "commercial_use"].map((s) => (
            <label key={s} className="flex items-center gap-1"><input type="checkbox" checked={f.scopes.includes(s)} onChange={(e) => setF({ ...f, scopes: e.target.checked ? [...f.scopes, s] : f.scopes.filter((x) => x !== s) })} />{s.replace("_", " ")}</label>
          ))}
        </div>
        <div className="flex items-end"><Button type="submit">Record consent</Button></div>
      </form>
      <ErrorText error={error} />
      <Table head={["Speaker", "Scopes", "Granted by", "Evidence", "Status", ""]} empty={rows.length ? undefined : "No consent records."}>
        {rows.map((c) => (
          <tr key={c.id}>
            <td className="px-3 py-2 font-medium">{c.speaker_label}</td>
            <td className="px-3 py-2 text-xs">{c.scopes.join(", ")}</td>
            <td className="px-3 py-2">{c.granted_by_name}</td>
            <td className="max-w-xs px-3 py-2 text-xs text-zinc-500">{c.evidence}</td>
            <td className="px-3 py-2">{c.revoked_at ? <Badge tone="red">revoked</Badge> : <Badge tone="green">active</Badge>}</td>
            <td className="px-3 py-2 text-right">{!c.revoked_at && <Button variant="danger" onClick={async () => { if (confirm(`Revoke consent for ${c.speaker_label}?`)) { await api(`${base}/${c.id}/revoke`, { method: "POST" }).catch(setError); load(); } }}>Revoke</Button>}</td>
          </tr>
        ))}
      </Table>
    </div>
  );
}

function Versions({ ds, rev, onDone }: { ds: Dataset; rev: number; onDone: () => void }) {
  const { api, brandId } = useAuth();
  const [gate, setGate] = useState<Gate | null>(null);
  const [rows, setRows] = useState<Version[]>([]);
  const [error, setError] = useState<unknown>(null);
  const base = `/brands/${brandId}/datasets/${ds.id}`;
  const load = useCallback(() => {
    api<Gate>(`${base}/readiness`).then(setGate).catch(setError);
    api<Version[]>(`${base}/versions`).then(setRows).catch(setError);
  }, [api, base]);
  useEffect(() => { load(); }, [load, rev]);
  return (
    <div className="space-y-3">
      {gate && (
        <div className={`rounded-md p-3 text-sm ${gate.ready ? "bg-emerald-50 text-emerald-800" : "bg-amber-50 text-amber-900"}`}>
          {gate.ready ? `Ready: ${gate.usable_items} usable items.` : "Not ready to version:"}
          {gate.problems.map((p) => <p key={p} className="mt-1">• {p}</p>)}
          {gate.ready && !gate.commercial_use_allowed && <p className="mt-1">Note: this data is not cleared for commercial use.</p>}
        </div>
      )}
      <Button disabled={!gate?.ready} onClick={async () => {
        setError(null);
        try {
          await api(`${base}/versions`, { method: "POST", body: { notes: "" } });
          load();
          onDone();
        } catch (err) { setError(err); }
      }}>Freeze new version</Button>
      <ErrorText error={error} />
      <Table head={["Version", "Items", "Audio", "Commercial", "Manifest SHA-256", "Created", ""]} empty={rows.length ? undefined : "No versions yet."}>
        {rows.map((v) => (
          <tr key={v.id}>
            <td className="px-3 py-2 font-medium">v{v.version}</td>
            <td className="px-3 py-2 tabular-nums">{v.item_count}</td>
            <td className="px-3 py-2 tabular-nums">{(v.total_duration_s / 60).toFixed(1)} min</td>
            <td className="px-3 py-2">{v.commercial_use_allowed ? <Badge tone="green">yes</Badge> : <Badge tone="red">no</Badge>}</td>
            <td className="px-3 py-2 font-mono text-xs text-zinc-500">{v.manifest_sha256.slice(0, 16)}…</td>
            <td className="px-3 py-2 text-zinc-500">{new Date(v.created_at).toLocaleString("en-IN")}</td>
            <td className="px-3 py-2 text-right">
              <Button variant="ghost" onClick={async () => {
                const text = await api<string>(`${base}/versions/${v.id}/manifest`);
                const url = URL.createObjectURL(new Blob([text], { type: "application/x-ndjson" }));
                Object.assign(document.createElement("a"), { href: url, download: `${ds.name}-v${v.version}.jsonl` }).click();
                URL.revokeObjectURL(url);
              }}>Manifest</Button>
            </td>
          </tr>
        ))}
      </Table>
    </div>
  );
}

function DatasetDetail({ ds, onChanged }: { ds: Dataset; onChanged: () => void }) {
  const { api, brandId } = useAuth();
  const [items, setItems] = useState<Item[]>([]);
  const [filter, setFilter] = useState("");
  const [tab, setTab] = useState<"items" | "consent" | "versions">("items");
  const [rev, setRev] = useState(0);
  const base = `/brands/${brandId}/datasets/${ds.id}`;
  const load = useCallback(() => {
    api<Item[]>(`${base}/items?limit=200${filter ? `&status=${filter}` : ""}`).then(setItems).catch(() => setItems([]));
  }, [api, base, filter]);
  useEffect(() => { load(); }, [load]);
  const changed = () => { load(); onChanged(); setRev((x) => x + 1); };

  return (
    <Card title={<span>{ds.name} <Badge>{ds.task}</Badge> <Badge tone={ds.commercial_use_allowed ? "green" : "red"}>{ds.license}</Badge></span>}>
      <div className="mb-4 flex gap-2">
        {(["items", "consent", "versions"] as const).map((t) => (
          <Button key={t} variant={tab === t ? "primary" : "secondary"} onClick={() => setTab(t)}>{t === "consent" ? "Consent" : t === "items" ? "Items" : "Versions"}</Button>
        ))}
      </div>
      {tab === "items" && (
        <div className="space-y-4">
          {ds.status === "active" && <Upload ds={ds} onDone={changed} />}
          <div className="flex items-center gap-2">
            <Select value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter items"><option value="">All items</option>{Object.keys(STATUS_TONE).map((s) => <option key={s}>{s}</option>)}</Select>
            <span className="text-xs text-zinc-500">showing up to 200</span>
          </div>
          <Table head={["File / text", "Status", "Details", "Lang", "Speaker / label", "Split", ""]} empty={items.length ? undefined : "No items."}>
            {items.map((i) => (
              <tr key={i.id}>
                <td className="max-w-sm px-3 py-2">
                  {i.original_filename && <div className="text-xs text-zinc-500">{i.original_filename} · {i.duration_s?.toFixed(1)}s · {i.sample_rate} Hz</div>}
                  <div>{i.transcript ?? <span className="text-zinc-400">(no transcript)</span>} {i.code_switched && <Badge tone="indigo">mixed</Badge>}</div>
                </td>
                <td className="px-3 py-2"><Badge tone={STATUS_TONE[i.status] ?? "zinc"}>{i.status}</Badge></td>
                <td className="max-w-xs px-3 py-2 text-xs">
                  {i.issues.issues?.map((x) => <p key={x} className="text-red-700">{x}</p>)}
                  {i.issues.warnings?.map((x) => <p key={x} className="text-amber-700">{x}</p>)}
                  {i.issues.notes?.map((x) => <p key={x} className="text-zinc-500">{x}</p>)}
                </td>
                <td className="px-3 py-2">{i.language}</td>
                <td className="px-3 py-2 text-xs">{i.speaker_label ?? i.label}</td>
                <td className="px-3 py-2 text-xs">{i.split}</td>
                <td className="whitespace-nowrap px-3 py-2 text-right">
                  {i.kind === "audio" && <AudioButton path={`${base}/items/${i.id}/audio`} />}
                  {ds.status === "active" && (
                    <Button variant="ghost" onClick={async () => { await api(`${base}/items/${i.id}`, { method: "PATCH", body: { excluded: i.status !== "excluded" } }); changed(); }}>
                      {i.status === "excluded" ? "Include" : "Exclude"}
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </Table>
        </div>
      )}
      {tab === "consent" && <Consents ds={ds} />}
      {tab === "versions" && <Versions ds={ds} rev={rev} onDone={onChanged} />}
    </Card>
  );
}

export default function DatasetsPage() {
  const { api, brandId } = useAuth();
  const [rows, setRows] = useState<Dataset[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const load = useCallback(() => {
    if (brandId) api<Dataset[]>(`/brands/${brandId}/datasets`).then(setRows).catch(setError);
  }, [api, brandId]);
  useEffect(() => { load(); }, [load]);
  const current = rows.find((d) => d.id === selected);

  return (
    <div className="space-y-6">
      <PageHeader title="Dataset Manager" description="Licensed or consented audio and text, validated, de-duplicated and frozen into versions for training." />
      <ErrorText error={error} />
      <CreateDataset onDone={load} />
      <Card title={`${rows.length} datasets`}>
        <Table head={["Name", "Purpose", "Source", "Items", "Audio", "Versions", "Commercial"]} empty={rows.length ? undefined : "No datasets yet."}>
          {rows.map((d) => (
            <tr key={d.id} onClick={() => setSelected(d.id)} className={`cursor-pointer hover:bg-zinc-50 ${selected === d.id ? "bg-indigo-50/60" : ""}`}>
              <td className="px-3 py-2 font-medium">{d.name} {d.status !== "active" && <Badge>archived</Badge>}</td>
              <td className="px-3 py-2">{d.task.toUpperCase()}</td>
              <td className="px-3 py-2 text-xs text-zinc-600">{d.source_type.replaceAll("_", " ")}</td>
              <td className="px-3 py-2 text-xs">{Object.entries(d.item_counts).map(([k, v]) => `${k} ${v}`).join(" · ") || "0"}</td>
              <td className="px-3 py-2 tabular-nums">{(d.total_duration_s / 60).toFixed(1)} min</td>
              <td className="px-3 py-2 tabular-nums">{d.versions}</td>
              <td className="px-3 py-2">{d.commercial_use_allowed ? <Badge tone="green">yes</Badge> : <Badge tone="red">no</Badge>}</td>
            </tr>
          ))}
        </Table>
      </Card>
      {current && <DatasetDetail key={current.id} ds={current} onChanged={load} />}
    </div>
  );
}
