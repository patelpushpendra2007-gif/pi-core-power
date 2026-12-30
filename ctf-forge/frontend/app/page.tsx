"use client";
import { Menu, Plus, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Header } from "@/components/header";
import { Button, cn, Modal, Notice } from "@/components/ui";
import { Workspace } from "@/components/workspace";
import { api, errorText } from "@/lib/api";
import { CATEGORIES, type Category, type Session } from "@/lib/types";

const LABEL: Record<Category, string> = { web: "Web", crypto: "Crypto", pwn: "Pwn", reversing: "Reversing", forensics: "Forensics", stego: "Stego", osint: "OSINT", misc: "Misc" };
const DOT: Record<Session["status"], string> = { idle: "bg-line", running: "bg-cyan animate-pulse", stopped: "bg-amber", solved: "bg-green", failed: "bg-red" };

export default function Home() {
  const [sessions, setSessions] = useState<Session[] | null>(null);
  const [sid, setSid] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [deleting, setDeleting] = useState<Session | null>(null);
  const [category, setCategory] = useState<Category>("misc");
  const [title, setTitle] = useState("");
  const [menu, setMenu] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try { setSessions(await api<Session[]>("/sessions")); } catch (e) { setError(errorText(e)); }
  }, []);
  const open = (id: string | null) => { setSid(id); setMenu(false); window.history.replaceState(null, "", id ? `/#${id}` : "/"); };
  useEffect(() => { void load(); if (window.location.hash.length > 1) setSid(window.location.hash.slice(1)); }, [load]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setCreating(true); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const session = await api<Session>("/sessions", "POST", { title, category });
      setCreating(false); setTitle(""); setError(""); await load(); open(session.id);
    } catch (err) { setError(errorText(err)); }
  };
  const remove = async (session: Session) => {
    setDeleting(null);
    try { await api(`/sessions/${session.id}`, "DELETE"); if (session.id === sid) open(null); await load(); } catch (e) { setError(errorText(e)); }
  };
  const current = sessions?.some((s) => s.id === sid) ? sid : null;

  return (
    <div className="flex h-screen flex-col">
      <Header><Button variant="ghost" size="icon" className="md:hidden" aria-label="Challenge list" onClick={() => setMenu(!menu)}><Menu size={17} /></Button></Header>
      <div className="relative flex min-h-0 flex-1">
        <aside className={cn("glass w-64 shrink-0 flex-col border-y-0 border-l-0 md:flex", menu ? "absolute inset-y-0 left-0 z-20 flex bg-panel" : "hidden")}>
          <div className="p-3"><Button variant="primary" className="w-full" title="Ctrl+K" onClick={() => setCreating(true)}><Plus size={15} /> New challenge</Button></div>
          <nav aria-label="Challenges" className="min-h-0 flex-1 space-y-0.5 overflow-y-auto px-2 pb-3">
            {!sessions && !error && [1, 2, 3].map((n) => <div key={n} className="skeleton m-1 h-11" />)}
            {sessions?.map((s) => (
              <div key={s.id} className={cn("group flex items-center rounded-md", s.id === current ? "bg-line/50" : "hover:bg-line/25")}>
                <button type="button" onClick={() => open(s.id)} aria-current={s.id === current} className="flex min-w-0 flex-1 items-center gap-2.5 px-2.5 py-2 text-left">
                  <span className={cn("h-2 w-2 shrink-0 rounded-full", DOT[s.status])} aria-hidden />
                  <span className="min-w-0"><span className="block truncate text-sm">{s.title}</span><span className="block text-xs text-dim">{LABEL[s.category]}, {s.status === "idle" ? "ready" : s.status}</span></span>
                </button>
                <Button variant="ghost" size="icon" aria-label={`Delete ${s.title}`} className="opacity-0 focus-visible:opacity-100 group-hover:opacity-100" onClick={() => setDeleting(s)}><Trash2 size={14} /></Button>
              </div>
            ))}
          </nav>
          <p className="border-t border-line/60 px-3 py-2 text-xs leading-relaxed text-dim">Ctrl+K new, Ctrl+/ message, Ctrl+. stop, Ctrl+` shell</p>
        </aside>
        <main className="min-w-0 flex-1">
          {current ? <Workspace key={current} sid={current} onChange={load} /> : sessions && (
            <div className="grid h-full place-items-center p-6 text-center"><div>
              {error && <div className="mb-4"><Notice>{error}</Notice></div>}
              <h1 className="text-2xl font-semibold tracking-tight">{sessions.length ? "Pick a challenge" : "Start your first challenge"}</h1>
              <p className="mt-2 max-w-sm text-sm text-dim">Each challenge gets its own chat, files and locked-down Linux sandbox.</p>
              <Button variant="primary" className="mt-5" onClick={() => setCreating(true)}><Plus size={15} /> New challenge</Button>
            </div></div>
          )}
        </main>
      </div>
      <Modal open={creating} onClose={() => { setCreating(false); setError(""); }} title="New challenge">
        <form onSubmit={create} className="space-y-4">
          <label className="block text-sm">Name<input autoFocus className="field mt-1" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} required /></label>
          <fieldset><legend className="mb-1.5 text-sm">Category</legend>
            <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-4">{CATEGORIES.map((c) => (
              <label key={c} className={cn("cursor-pointer rounded-md border px-2 py-1.5 text-center text-sm focus-within:outline focus-within:outline-2 focus-within:outline-cyan", c === category ? "border-green bg-green/10 text-green" : "border-line text-dim hover:text-ink")}>
                <input type="radio" name="category" className="sr-only" checked={c === category} onChange={() => setCategory(c)} />{LABEL[c]}</label>
            ))}</div></fieldset>
          {error && <Notice>{error}</Notice>}
          <Button type="submit" variant="primary" className="w-full">Create challenge</Button>
        </form>
      </Modal>
      <Modal open={!!deleting} onClose={() => setDeleting(null)} title={`Delete ${deleting?.title ?? ""}?`}>
        <p className="text-sm text-dim">This deletes the chat, files, writeup and sandbox. The command audit log stays.</p>
        <div className="mt-5 flex justify-end gap-2"><Button onClick={() => setDeleting(null)}>Keep it</Button><Button variant="danger" onClick={() => deleting && remove(deleting)}>Delete challenge</Button></div>
      </Modal>
    </div>
  );
}
