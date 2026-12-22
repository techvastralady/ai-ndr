"use client";

import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { Badge, Card, ErrorText, Input, PageHeader, Table } from "@/components/ui";

type Order = {
  id: string;
  source: string;
  external_id: string;
  order_number: string;
  amount: string;
  payment_mode: string;
  city: string;
  pincode: string;
  customer: { name: string; phone: string; preferred_language: string | null; is_synthetic: boolean };
  created_at: string;
};

export default function OrdersPage() {
  const { api, brandId } = useAuth();
  const [rows, setRows] = useState<Order[]>([]);
  const [q, setQ] = useState("");
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(
    (query: string) => {
      if (!brandId) return;
      const qs = query ? `?q=${encodeURIComponent(query)}&limit=200` : "?limit=200";
      api<Order[]>(`/brands/${brandId}/orders${qs}`).then(setRows).catch(setError);
    },
    [api, brandId],
  );

  useEffect(() => {
    const t = setTimeout(() => load(q), 250);
    return () => clearTimeout(t);
  }, [load, q]);

  return (
    <div className="space-y-6">
      <PageHeader title="Orders" description="Orders that have had at least one delivery failure, from every connected source." />
      <ErrorText error={error} />
      <Card title={`${rows.length} orders`} actions={<Input placeholder="Search order no. or customer" value={q} onChange={(e) => setQ(e.target.value)} className="w-64" />}>
        <Table head={["Order", "Customer", "Phone", "City", "Payment", "Amount", "Source"]} empty={rows.length ? undefined : "No orders yet. Import a CSV on the NDR Queue page or sync a mock integration."}>
          {rows.map((o) => (
            <tr key={o.id}>
              <td className="px-3 py-2 font-medium text-zinc-900">{o.order_number}</td>
              <td className="px-3 py-2">
                {o.customer.name} {o.customer.is_synthetic && <Badge>synthetic</Badge>}
              </td>
              <td className="px-3 py-2 font-mono text-xs text-zinc-600">{o.customer.phone}</td>
              <td className="px-3 py-2 text-zinc-600">{o.city} {o.pincode}</td>
              <td className="px-3 py-2"><Badge tone={o.payment_mode === "cod" ? "amber" : "green"}>{o.payment_mode.toUpperCase()}</Badge></td>
              <td className="px-3 py-2 tabular-nums">₹{Number(o.amount).toLocaleString("en-IN")}</td>
              <td className="px-3 py-2 text-zinc-500">{o.source}</td>
            </tr>
          ))}
        </Table>
      </Card>
    </div>
  );
}
