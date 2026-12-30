"use client";
import { Trash2 } from "lucide-react";
import { useState } from "react";
import { api } from "@/lib/api";
import type { SessionState } from "@/lib/use-session";
import { Button } from "./ui";

export function Targets({ sid, state }: { sid: string; state: SessionState }) {
  const [address, setAddress] = useState("");
  const [authorized, setAuthorized] = useState(false);
  const targets = state.detail?.targets ?? [];
  const add = async (e: React.FormEvent) => {
    e.preventDefault();
    if (await state.act(() => api(`/sessions/${sid}/targets`, "POST", { address, authorized }))) { setAddress(""); setAuthorized(false); }
  };
  return (
    <div className="h-full space-y-4 overflow-y-auto p-3 text-sm">
      <p className="text-dim">{targets.length ? "The sandbox can reach only these addresses." : "The sandbox has no network. Add the challenge server if there is one."}</p>
      <ul className="space-y-1.5">
        {targets.map((t) => (
          <li key={t.id} className="glass flex items-center gap-2 rounded-lg px-3 py-2">
            <span className="min-w-0 flex-1"><code className="block truncate font-mono">{t.host}:{t.port}</code>
              {t.alias !== t.host && <span className="text-xs text-dim">Inside the sandbox: <code className="font-mono">{t.alias}:{t.port}</code></span>}</span>
            <Button size="icon" variant="ghost" aria-label={`Remove ${t.host}:${t.port}`} onClick={() => state.act(() => api(`/sessions/${sid}/targets/${t.id}`, "DELETE"))}><Trash2 size={14} /></Button>
          </li>
        ))}
      </ul>
      <form onSubmit={add} className="space-y-3">
        <label className="block">Host and port<input className="field mt-1 font-mono" value={address} onChange={(e) => setAddress(e.target.value)} placeholder="chal.example.com:1337" required /></label>
        <label className="flex items-start gap-2"><input type="checkbox" className="mt-0.5 accent-[rgb(var(--green))]" checked={authorized} onChange={(e) => setAuthorized(e.target.checked)} /> I am authorized to test this target</label>
        <Button type="submit" disabled={!address.trim() || !authorized}>Allow target</Button>
      </form>
    </div>
  );
}
