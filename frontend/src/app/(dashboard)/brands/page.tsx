"use client";

import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { Badge, Button, Card, ErrorText, Input, Label, PageHeader, Select, Table } from "@/components/ui";
import type { Brand } from "@/lib/api";

export default function BrandsPage() {
  const { api, me, brandId, can, reloadMe } = useAuth();
  const [brands, setBrands] = useState<Brand[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [form, setForm] = useState({ name: "", slug: "", default_language: "hi" });
  const [edit, setEdit] = useState<Partial<Brand> | null>(null);

  const load = useCallback(() => api<Brand[]>("/brands").then(setBrands).catch(setError), [api]);
  useEffect(() => {
    load();
  }, [load]);

  const current = brands.find((b) => b.id === brandId);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await api("/brands", { method: "POST", body: form });
      setForm({ name: "", slug: "", default_language: "hi" });
      await Promise.all([load(), reloadMe()]);
    } catch (err) {
      setError(err);
    }
  }

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!current || !edit) return;
    setError(null);
    try {
      await api(`/brands/${current.id}`, { method: "PATCH", body: edit });
      setEdit(null);
      await Promise.all([load(), reloadMe()]);
    } catch (err) {
      setError(err);
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader title="Brand Management" description="Each brand is an isolated tenant: its data is never visible to other brands." />
      <ErrorText error={error} />

      {current && can("brand:manage") && (
        <Card title={`Edit ${current.name}`}>
          <form onSubmit={save} className="grid grid-cols-1 gap-4 md:grid-cols-4">
            <div>
              <Label>Name</Label>
              <Input defaultValue={current.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} />
            </div>
            <div>
              <Label>Timezone</Label>
              <Input defaultValue={current.timezone} onChange={(e) => setEdit({ ...edit, timezone: e.target.value })} />
            </div>
            <div>
              <Label>Default language</Label>
              <Select defaultValue={current.default_language} className="w-full"
                      onChange={(e) => setEdit({ ...edit, default_language: e.target.value })}>
                <option value="hi">Hindi</option>
                <option value="gu">Gujarati</option>
                <option value="en">English</option>
              </Select>
            </div>
            <div className="flex items-end">
              <Button type="submit" disabled={!edit}>Save changes</Button>
            </div>
          </form>
        </Card>
      )}

      {me?.is_super_admin && (
        <Card title="Create brand">
          <form onSubmit={create} className="grid grid-cols-1 gap-4 md:grid-cols-4">
            <div>
              <Label>Name</Label>
              <Input required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
            </div>
            <div>
              <Label>Slug (lowercase-with-dashes)</Label>
              <Input required pattern="[a-z0-9]+(-[a-z0-9]+)*" value={form.slug}
                     onChange={(e) => setForm({ ...form, slug: e.target.value })} />
            </div>
            <div>
              <Label>Default language</Label>
              <Select className="w-full" value={form.default_language}
                      onChange={(e) => setForm({ ...form, default_language: e.target.value })}>
                <option value="hi">Hindi</option>
                <option value="gu">Gujarati</option>
                <option value="en">English</option>
              </Select>
            </div>
            <div className="flex items-end">
              <Button type="submit">Create brand</Button>
            </div>
          </form>
        </Card>
      )}

      <Card title={me?.is_super_admin ? "All brands" : "Your brands"}>
        <Table head={["Name", "Slug", "Language", "Timezone", "Status"]} empty={brands.length ? undefined : "No brands"}>
          {brands.map((b) => (
            <tr key={b.id}>
              <td className="px-3 py-2 font-medium text-zinc-900">{b.name}</td>
              <td className="px-3 py-2 text-zinc-500">{b.slug}</td>
              <td className="px-3 py-2">{b.default_language}</td>
              <td className="px-3 py-2">{b.timezone}</td>
              <td className="px-3 py-2">
                <Badge tone={b.status === "active" ? "green" : "amber"}>{b.status}</Badge>
              </td>
            </tr>
          ))}
        </Table>
      </Card>
    </div>
  );
}
