"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Header } from "@/components/header";
import { Notice } from "@/components/ui";
import { api, errorText } from "@/lib/api";
import type { Stats } from "@/lib/types";

const name = (c: string) => (c === "osint" ? "OSINT" : c[0]!.toUpperCase() + c.slice(1));
const day = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" });

function ByCategory({ rows }: { rows: Stats["categories"] }) {
  const max = Math.max(1, ...rows.map((r) => r.total));
  return (
    <table className="w-full text-sm">
      <caption className="mb-3 text-left font-medium">Solved by category<span className="block text-xs font-normal text-dim">The bar shows solved, the outline shows all challenges you started.</span></caption>
      <thead className="sr-only"><tr><th>Category</th><th>Share</th><th>Solved of total</th></tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.category} title={`${name(r.category)}: ${r.solved} solved of ${r.total}`} className="hover:bg-line/20">
          <th scope="row" className="w-24 py-1.5 text-left font-normal text-dim">{name(r.category)}</th>
          <td className="py-1.5"><div className="h-3.5 rounded-r border border-green/40" style={{ width: `${(r.total / max) * 100}%`, visibility: r.total ? "visible" : "hidden" }}>
            <div className="h-full rounded-r bg-green" style={{ width: r.total ? `${(r.solved / r.total) * 100}%` : 0 }} /></div></td>
          <td className="w-20 py-1.5 text-right tabular-nums">{r.solved} of {r.total}</td>
        </tr>
      ))}</tbody>
    </table>
  );
}

function Daily({ rows }: { rows: Stats["daily"] }) {
  const [active, setActive] = useState<number | null>(null);
  const max = Math.max(1, ...rows.map((r) => r.solved));
  const shown = active === null ? null : rows[active];
  return (
    <figure>
      <figcaption className="mb-3 text-sm font-medium">Solved in the last 30 days
        <span className="block text-xs font-normal text-dim" aria-live="polite">{shown ? `${day(shown.date)}: ${shown.solved} solved` : `${rows.reduce((n, r) => n + r.solved, 0)} in total, at most ${Math.max(...rows.map((r) => r.solved))} in a day`}</span></figcaption>
      <div className="flex h-40 items-end gap-0.5 border-b border-line" onMouseLeave={() => setActive(null)}>
        {rows.map((r, i) => (
          <div key={r.date} tabIndex={r.solved ? 0 : -1} aria-label={`${day(r.date)}: ${r.solved} solved`} onMouseEnter={() => setActive(i)} onFocus={() => setActive(i)} className="flex h-full flex-1 items-end hover:bg-line/30">
            <div className="w-full rounded-t bg-green" style={{ height: `${(r.solved / max) * 100}%` }} /></div>
        ))}
      </div>
      <div className="mt-1 flex justify-between text-xs text-dim"><span>{day(rows[0]!.date)}</span><span>{day(rows[rows.length - 1]!.date)}</span></div>
    </figure>
  );
}

export default function Dashboard() {
  const [stats, setStats] = useState<Stats | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { api<Stats>("/stats").then(setStats, (e) => setError(errorText(e))); }, []);
  const facts = stats && [
    ["Challenges solved", `${stats.solved} of ${stats.sessions}`], ["Average steps to solve", stats.avg_steps ?? "None yet"],
    ["Median time to solve", stats.median_minutes === null ? "None yet" : stats.median_minutes < 1 ? "Under 1 min" : `${stats.median_minutes} min`], ["Sandbox commands", stats.commands.toLocaleString()],
  ] as const;
  return (
    <div className="min-h-screen"><Header />
      <main className="mx-auto max-w-5xl space-y-8 p-6">
        <h1 className="text-2xl font-semibold tracking-tight">Dashboard</h1>
        {error && <Notice>{error}</Notice>}
        {!stats && !error && <div className="skeleton h-72" />}
        {stats && facts && <>
          <dl className="grid grid-cols-2 gap-x-6 gap-y-5 lg:grid-cols-4">{facts.map(([label, value]) => <div key={label}><dt className="text-sm text-dim">{label}</dt><dd className="mt-0.5 text-2xl font-semibold tabular-nums">{value}</dd></div>)}</dl>
          <div className="grid gap-6 lg:grid-cols-2"><section className="glass rounded-xl p-5"><ByCategory rows={stats.categories} /></section><section className="glass rounded-xl p-5"><Daily rows={stats.daily} /></section></div>
          <section><h2 className="mb-2 font-medium">History</h2>
            {!stats.recent.length ? <p className="text-sm text-dim">No challenges yet. <Link href="/" className="text-cyan underline">Start one</Link></p> :
              <div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead className="text-dim"><tr>{["Challenge", "Category", "Status", "Flag", "Started"].map((h) => <th key={h} className="border-b border-line py-2 pr-4 font-normal">{h}</th>)}</tr></thead>
                <tbody>{stats.recent.map((s) => <tr key={s.id} className="border-b border-line/40"><td className="py-2 pr-4"><Link href={`/#${s.id}`} className="hover:text-cyan">{s.title}</Link></td><td className="pr-4">{name(s.category)}</td><td className="pr-4">{s.status}</td><td className="max-w-56 truncate pr-4 font-mono text-xs">{s.flag ?? ""}</td><td className="whitespace-nowrap text-dim">{new Date(s.created_at).toLocaleString()}</td></tr>)}</tbody></table></div>}
          </section></>}
      </main>
    </div>
  );
}
