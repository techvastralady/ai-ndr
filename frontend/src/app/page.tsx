import { ApiStatus } from "@/components/ApiStatus";

export default function Home() {
  return (
    <main className="mx-auto w-full max-w-2xl flex-1 px-6 py-16">
      <h1 className="text-2xl font-semibold tracking-tight">NDR Voice AI</h1>
      <p className="mt-2 text-zinc-600">
        Multi-brand NDR voice automation. Phase 1 shell: the full dashboard arrives in Phase 2.
      </p>
      <section className="mt-10 rounded-lg border border-zinc-200 p-6">
        <h2 className="mb-4 font-medium">System health</h2>
        <ApiStatus />
      </section>
    </main>
  );
}
