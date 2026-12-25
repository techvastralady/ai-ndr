"use client";

import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { Badge, Button, Card, ErrorText, Input, Label, PageHeader, Select, Table } from "@/components/ui";
import { API_URL, type Ndr, type NdrDetail, REASON_LABEL, STATUS_LABEL, STATUS_TONE } from "@/lib/api";

type ImportReport = {
  total_rows: number;
  created: number;
  duplicates: number;
  error_count: number;
  enrolled: number;
  errors: { row: number; errors: string[]; awb?: string }[];
  format?: string;
  skipped?: Record<string, number>;
  matched?: Record<string, number>;
};

function ImportDaily({ onDone }: { onDone: () => void }) {
  const { api, brandId } = useAuth();
  const [report, setReport] = useState<File | null>(null);
  const [orders, setOrders] = useState<File | null>(null);
  const [result, setResult] = useState<ImportReport | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const accept = ".csv,text/csv,.xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
  return (
    <Card title="Daily import: Delhivery NDR report + sale-order export">
      <p className="mb-3 text-xs text-zinc-500">
        Upload both files you get every day. Only the customers of the report&apos;s parcels are taken from the
        sale-order export (phone, address, product), so the full export is not stored.
      </p>
      <form
        className="grid gap-3 md:grid-cols-[1fr_1fr_auto] md:items-end"
        onSubmit={async (e) => {
          e.preventDefault();
          if (!report || !orders) return;
          setBusy(true);
          setError(null);
          try {
            const fd = new FormData();
            fd.append("report", report);
            fd.append("orders", orders);
            setResult(await api<ImportReport>(`/brands/${brandId}/imports/ndr-with-orders`, { method: "POST", body: fd }));
            onDone();
          } catch (err) {
            setError(err);
          } finally {
            setBusy(false);
          }
        }}
      >
        <label className="text-sm">
          <span className="mb-1 block text-xs font-medium text-zinc-600">1. Delhivery NDR report (.xlsx)</span>
          <input type="file" accept={accept} onChange={(e) => setReport(e.target.files?.[0] ?? null)} className="text-sm" />
        </label>
        <label className="text-sm">
          <span className="mb-1 block text-xs font-medium text-zinc-600">2. Sale-order export (.csv, up to 100 MB)</span>
          <input type="file" accept={accept} onChange={(e) => setOrders(e.target.files?.[0] ?? null)} className="text-sm" />
        </label>
        <Button type="submit" disabled={!report || !orders || busy}>{busy ? "Importing…" : "Import both"}</Button>
      </form>
      <div className="mt-3 space-y-1">
        <ErrorText error={error} />
        {result && (
          <div className="rounded-md bg-zinc-50 p-3 text-sm">
            <p>
              NDR rows {result.total_rows} · <span className="text-emerald-700">created {result.created}</span> · duplicates{" "}
              {result.duplicates} · queued for calling {result.enrolled}
            </p>
            {result.matched && (
              <p className="mt-1 text-xs text-zinc-600">
                Found in the sale-order export {result.matched.orders_found_in_export ?? 0} · phone by tracking number{" "}
                {result.matched.by_waybill ?? 0} · by order number {result.matched.by_order_number ?? 0} ·{" "}
                <span className={result.matched.no_match ? "text-amber-700" : ""}>no match {result.matched.no_match ?? 0}</span>
              </p>
            )}
            {result.skipped &&
              Object.entries(result.skipped).map(([why, n]) => (
                <p key={why} className="text-xs text-zinc-600">
                  Not imported on purpose: {n} ({why})
                </p>
              ))}
            {result.errors.slice(0, 10).map((e) => (
              <p key={`${e.row}-${e.awb ?? ""}`} className="text-xs text-red-700">
                Row {e.row}
                {e.awb ? ` (waybill ${e.awb})` : ""}: {e.errors.join("; ")}
              </p>
            ))}
          </div>
        )}
      </div>
    </Card>
  );
}

function ImportCsv({ onDone }: { onDone: () => void }) {
  const { api, brandId } = useAuth();
  const [file, setFile] = useState<File | null>(null);
  const [report, setReport] = useState<ImportReport | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  return (
    <Card title="Import (order export, Delhivery's NDR report, or our CSV template)">
      <ol className="mb-3 list-decimal space-y-1 pl-5 text-xs text-zinc-500">
        <li>
          Upload your <b>order export</b> (Shopify or Unicommerce, .csv or .xlsx) with order number, phone, name,
          address and tracking number. This only saves customers&apos; contact details; it starts no calls.
        </li>
        <li>
          Upload <b>Delhivery&apos;s NDR report</b> as it is. Each row finds the customer&apos;s phone through the
          tracking number or order number; rows that cannot be matched are listed below.
        </li>
      </ol>
      <form
        className="flex flex-wrap items-center gap-3"
        onSubmit={async (e) => {
          e.preventDefault();
          if (!file) return;
          setBusy(true);
          setError(null);
          try {
            const fd = new FormData();
            fd.append("file", file);
            setReport(await api<ImportReport>(`/brands/${brandId}/imports/csv`, { method: "POST", body: fd }));
            onDone();
          } catch (err) {
            setError(err);
          } finally {
            setBusy(false);
          }
        }}
      >
        <input type="file" accept=".csv,text/csv,.xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="text-sm" />
        <Button type="submit" disabled={!file || busy}>{busy ? "Importing…" : "Import"}</Button>
        <a className="text-sm text-indigo-600 hover:underline" href={`${API_URL}/brands/${brandId}/imports/template.csv`} onClick={async (e) => {
          e.preventDefault();
          const text = await api<string>(`/brands/${brandId}/imports/template.csv`).catch(() => null);
          if (typeof text !== "string") return;
          const url = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
          Object.assign(document.createElement("a"), { href: url, download: "ndr_import_template.csv" }).click();
          URL.revokeObjectURL(url);
        }}>Download template</a>
      </form>
      <div className="mt-3 space-y-2">
        <ErrorText error={error} />
        {report && (
          <div className="rounded-md bg-zinc-50 p-3 text-sm">
            <p>
              Rows: {report.total_rows} · <span className="text-emerald-700">created {report.created}</span> · duplicates {report.duplicates} ·{" "}
              <span className={report.error_count ? "text-red-700" : ""}>errors {report.error_count}</span> · queued for calling {report.enrolled}
            </p>
            {report.format === "order_export" && report.matched && (
              <p className="mt-1 text-xs text-zinc-600">
                Order export · orders new {report.created} · updated {report.matched.orders_updated ?? 0} · new
                customers {report.matched.customers_created ?? 0} · tracking numbers added{" "}
                {report.matched.tracking_numbers_added ?? 0}. Now upload Delhivery&apos;s NDR report.
              </p>
            )}
            {report.format === "delhivery_report" && report.matched && (
              <p className="mt-1 text-xs text-zinc-600">
                Delhivery report · phone found by waybill {report.matched.by_waybill ?? 0} · by order number{" "}
                {report.matched.by_order_number ?? 0} · from the report {report.matched.phone_in_report ?? 0} ·{" "}
                <span className={report.matched.no_match ? "text-amber-700" : ""}>no match {report.matched.no_match ?? 0}</span>
              </p>
            )}
            {report.skipped &&
              Object.entries(report.skipped).map(([why, n]) => (
                <p key={why} className="mt-1 text-xs text-zinc-600">
                  Not imported on purpose: {n} ({why})
                </p>
              ))}
            {report.errors.slice(0, 10).map((e) => (
              <p key={`${e.row}-${e.awb ?? ""}`} className="mt-1 text-xs text-red-700">
                Row {e.row}
                {e.awb ? ` (waybill ${e.awb})` : ""}: {e.errors.join("; ")}
              </p>
            ))}
          </div>
        )}
      </div>
    </Card>
  );
}

function ActionPanel({ ndr, onDone }: { ndr: NdrDetail; onDone: () => void }) {
  const { api, brandId, can } = useAuth();
  const [type, setType] = useState("reattempt");
  const [date, setDate] = useState("");
  const [addr, setAddr] = useState({ line1: "", city: "", state: "", pincode: "" });
  const [error, setError] = useState<unknown>(null);
  if (!can("orders:manage") || ndr.status === "resolved") return null;
  return (
    <form
      className="mt-4 space-y-3 rounded-md border border-zinc-200 p-3"
      onSubmit={async (e) => {
        e.preventDefault();
        setError(null);
        try {
          await api(`/brands/${brandId}/ndr-events/${ndr.id}/actions`, {
            method: "POST",
            body: { action_type: type, preferred_date: type === "reschedule" ? date : null, new_address: type === "update_address" ? addr : null },
          });
          onDone();
        } catch (err) {
          setError(err);
        }
      }}
    >
      <p className="text-xs font-semibold uppercase tracking-wide text-zinc-500">Take action</p>
      <div className="flex flex-wrap items-end gap-2">
        <Select value={type} onChange={(e) => setType(e.target.value)}>
          <option value="reattempt">Re-attempt delivery</option>
          <option value="reschedule">Reschedule to date</option>
          <option value="update_address">Update address</option>
          <option value="rto">Return to origin</option>
          <option value="cancel">Cancel order</option>
        </Select>
        {type === "reschedule" && <Input type="date" required value={date} onChange={(e) => setDate(e.target.value)} className="w-44" />}
        <Button type="submit">Send</Button>
      </div>
      {type === "update_address" && (
        <div className="grid grid-cols-2 gap-2">
          {(["line1", "city", "state", "pincode"] as const).map((k) => (
            <div key={k}>
              <Label>{k === "line1" ? "Address" : k}</Label>
              <Input required value={addr[k]} onChange={(e) => setAddr({ ...addr, [k]: e.target.value })} />
            </div>
          ))}
        </div>
      )}
      <p className="text-xs text-zinc-500">The NDR is only marked resolved if the courier/order system confirms the action.</p>
      <ErrorText error={error} />
    </form>
  );
}

function Detail({ id, onChanged }: { id: string; onChanged: () => void }) {
  const { api, brandId } = useAuth();
  const [d, setD] = useState<NdrDetail | null>(null);
  const [error, setError] = useState<unknown>(null);
  const load = useCallback(() => api<NdrDetail>(`/brands/${brandId}/ndr-events/${id}`).then(setD).catch(setError), [api, brandId, id]);
  useEffect(() => {
    load();
  }, [load]);
  if (error) return <ErrorText error={error} />;
  if (!d) return <p className="text-sm text-zinc-400">Loading…</p>;
  return (
    <div className="space-y-4 text-sm">
      <div>
        <p className="text-base font-semibold text-zinc-900">{d.order_number} · {d.customer_name}</p>
        <p className="text-zinc-500">{d.customer_phone} · {d.city} · {d.payment_mode.toUpperCase()} ₹{Number(d.amount).toLocaleString("en-IN")}</p>
        <p className="mt-2"><Badge tone={STATUS_TONE[d.status]}>{STATUS_LABEL[d.status] ?? d.status}</Badge> <span className="text-zinc-600">{REASON_LABEL[d.reason]}: {d.reason_text}</span></p>
        {d.resolution_note && <p className="mt-1 text-zinc-600">{d.resolution_note}</p>}
      </div>
      <div>
        <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-zinc-500">Calls ({d.calls.length})</p>
        {d.calls.length === 0 && <p className="text-zinc-400">No calls yet.</p>}
        {d.calls.map((c) => (
          <div key={c.id} className="mb-2 rounded-md bg-zinc-50 p-2">
            <p>#{c.attempt_number} · {new Date(c.started_at).toLocaleString("en-IN")} · <b>{c.status}</b>{c.intent && ` · ${c.intent}`} <span className="text-xs text-zinc-400">({c.provider})</span></p>
            {c.transcript.map((t, i) => (
              <p key={i} className="mt-1 text-xs"><span className="font-medium text-zinc-500">{t.speaker}:</span> {t.text}</p>
            ))}
          </div>
        ))}
      </div>
      <div>
        <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-zinc-500">Actions ({d.actions.length})</p>
        {d.actions.map((a) => (
          <p key={a.id} className="mb-1">
            <Badge tone={a.status === "confirmed" ? "green" : a.status === "pending" || a.status === "submitted" ? "amber" : "red"}>{a.status}</Badge>{" "}
            {a.action_type} via {a.requested_via} → {a.adapter} <span className="text-zinc-500">{a.result_message}</span>
          </p>
        ))}
      </div>
      <ActionPanel ndr={d} onDone={() => { load(); onChanged(); }} />
    </div>
  );
}

export default function NdrQueuePage() {
  const { api, brandId, can } = useAuth();
  const [rows, setRows] = useState<Ndr[]>([]);
  const [status, setStatus] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const load = useCallback(() => {
    if (!brandId) return;
    api<Ndr[]>(`/brands/${brandId}/ndr-events?limit=200${status ? `&status=${status}` : ""}`).then(setRows).catch(setError);
  }, [api, brandId, status]);
  useEffect(() => {
    load();
  }, [load]);

  return (
    <div className="space-y-6">
      <PageHeader title="NDR Queue" description="Every failed delivery, its calling status and outcome." />
      {can("orders:manage") && <ImportDaily onDone={load} />}
      {can("orders:manage") && <ImportCsv onDone={load} />}
      <ErrorText error={error} />
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-5">
        <Card className="xl:col-span-3" title={`${rows.length} NDRs`} actions={
          <Select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Filter by status">
            <option value="">All statuses</option>
            {Object.entries(STATUS_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </Select>
        }>
          <Table head={["Order", "Customer", "Reason", "Status", "When"]} empty={rows.length ? undefined : "No NDRs match."}>
            {rows.map((n) => (
              <tr key={n.id} onClick={() => setSelected(n.id)} className={`cursor-pointer hover:bg-zinc-50 ${selected === n.id ? "bg-indigo-50/60" : ""}`}>
                <td className="px-3 py-2 font-medium text-zinc-900">{n.order_number}</td>
                <td className="px-3 py-2">{n.customer_name}<div className="font-mono text-xs text-zinc-500">{n.customer_phone}</div></td>
                <td className="px-3 py-2 text-zinc-600">{REASON_LABEL[n.reason] ?? n.reason}</td>
                <td className="px-3 py-2"><Badge tone={STATUS_TONE[n.status]}>{STATUS_LABEL[n.status] ?? n.status}</Badge></td>
                <td className="whitespace-nowrap px-3 py-2 text-zinc-500">{new Date(n.occurred_at).toLocaleDateString("en-IN")}</td>
              </tr>
            ))}
          </Table>
        </Card>
        <Card className="xl:col-span-2" title="Details">
          {selected ? <Detail key={selected} id={selected} onChanged={load} /> : <p className="text-sm text-zinc-400">Select an NDR to see calls and actions.</p>}
        </Card>
      </div>
    </div>
  );
}
