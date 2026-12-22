"use client";

import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { Button, Card, ErrorText, Input, Label, PageHeader, Select, Table } from "@/components/ui";

type Member = { membership_id: string; email: string; full_name: string; role: string; is_active: boolean };
const ROLES = [
  ["brand_admin", "Brand Admin"],
  ["ops_manager", "Operations Manager"],
  ["calling_agent", "Calling Agent"],
  ["analyst", "Read-only Analyst"],
] as const;

export default function TeamPage() {
  const { api, brandId, can } = useAuth();
  const [members, setMembers] = useState<Member[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [form, setForm] = useState({ email: "", full_name: "", role: "analyst", initial_password: "" });
  const manage = can("team:manage");
  const base = `/brands/${brandId}/members`;

  const load = useCallback(() => api<Member[]>(base).then(setMembers).catch(setError), [api, base]);
  useEffect(() => {
    if (brandId) load();
  }, [brandId, load]);

  async function run(fn: () => Promise<unknown>) {
    setError(null);
    try {
      await fn();
      await load();
    } catch (err) {
      setError(err);
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader title="Team Management" description="Users and roles for the current brand." />
      <ErrorText error={error} />
      {manage && (
        <Card title="Add member">
          <form
            className="grid grid-cols-1 gap-4 md:grid-cols-5"
            onSubmit={(e) => {
              e.preventDefault();
              run(async () => {
                await api(base, { method: "POST", body: { ...form, initial_password: form.initial_password || null } });
                setForm({ email: "", full_name: "", role: "analyst", initial_password: "" });
              });
            }}
          >
            <div>
              <Label>Email</Label>
              <Input type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
            </div>
            <div>
              <Label>Full name</Label>
              <Input value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
            </div>
            <div>
              <Label>Role</Label>
              <Select className="w-full" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
                {ROLES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </Select>
            </div>
            <div>
              <Label>Initial password (new users, min 12)</Label>
              <Input type="password" autoComplete="new-password" value={form.initial_password}
                     onChange={(e) => setForm({ ...form, initial_password: e.target.value })} />
            </div>
            <div className="flex items-end">
              <Button type="submit">Add</Button>
            </div>
          </form>
          <p className="mt-3 text-xs text-zinc-500">No invitation emails are sent (sending messages needs owner approval). Share the initial password securely; the user should change it in Settings.</p>
        </Card>
      )}
      <Card title={`${members.length} members`}>
        <Table head={["Email", "Name", "Role", ""]}>
          {members.map((m) => (
            <tr key={m.membership_id}>
              <td className="px-3 py-2 font-medium text-zinc-900">{m.email}</td>
              <td className="px-3 py-2 text-zinc-600">{m.full_name}</td>
              <td className="px-3 py-2">
                {manage ? (
                  <Select value={m.role} aria-label={`Role for ${m.email}`}
                          onChange={(e) => run(() => api(`${base}/${m.membership_id}`, { method: "PATCH", body: { role: e.target.value } }))}>
                    {ROLES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                  </Select>
                ) : (
                  ROLES.find(([v]) => v === m.role)?.[1] ?? m.role
                )}
              </td>
              <td className="px-3 py-2 text-right">
                {manage && (
                  <Button variant="danger" onClick={() => {
                    if (confirm(`Remove ${m.email} from this brand?`)) run(() => api(`${base}/${m.membership_id}`, { method: "DELETE" }));
                  }}>
                    Remove
                  </Button>
                )}
              </td>
            </tr>
          ))}
        </Table>
      </Card>
    </div>
  );
}
