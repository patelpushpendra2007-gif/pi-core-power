"use client";
import { useEffect, useState } from "react";
import { Header } from "@/components/header";
import { useAccount } from "@/components/providers";
import { Button, Notice } from "@/components/ui";
import { api, errorText } from "@/lib/api";
import type { ModelInfo } from "@/lib/types";

interface Status {
  llm: { ok: boolean; installed: boolean; profile: string; model: string };
  sandbox: { ok: boolean; error?: string; images?: Record<string, boolean> };
  knowledge: { ok: boolean; chunks: number; semantic: boolean };
}
const lines = (text: string) => text.split("\n").map((l) => l.trim()).filter(Boolean);

export default function SettingsPage() {
  const { user, save } = useAccount();
  const [form, setForm] = useState(user.settings);
  const [formats, setFormats] = useState(user.settings.flag_formats.join("\n"));
  const [targets, setTargets] = useState(user.settings.default_targets.join("\n"));
  const [models, setModels] = useState<{ default: string; profiles: ModelInfo[] } | null>(null);
  const [status, setStatus] = useState<Status | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    api<{ default: string; profiles: ModelInfo[] }>("/models").then(setModels, (e) => setError(errorText(e)));
    api<Status>("/status").then(setStatus, () => undefined);
  }, []);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); setMessage(""); setError("");
    try { await save({ ...form, theme: user.settings.theme, flag_formats: lines(formats), default_targets: lines(targets) }); setMessage("Settings saved."); }
    catch (err) { setError(errorText(err)); }
  };
  const checks = status && [
    ["Model", status.llm.ok && status.llm.installed, !status.llm.ok ? "No model server answers." : status.llm.installed ? `${status.llm.model} is ready.` : `${status.llm.model} is not installed.`],
    ["Sandbox", status.sandbox.ok, status.sandbox.ok ? "Docker and both images are ready." : status.sandbox.error ?? "The sandbox images are not built."],
    ["Notes", status.knowledge.chunks > 0, status.knowledge.chunks ? `${status.knowledge.chunks} entries, ${status.knowledge.semantic ? "search by meaning" : "search by keyword"}.` : "The knowledge base is empty."],
  ] as const;
  return (
    <div className="min-h-screen"><Header />
      <main className="mx-auto max-w-2xl p-6">
        <h1 className="text-2xl font-semibold tracking-tight">Settings</h1>
        {checks && <ul className="my-5 space-y-1 text-sm">{checks.map(([label, ok, text]) => <li key={label} className="flex gap-3"><span className="w-20 text-dim">{label}</span><span className={ok ? "text-green" : "text-amber"}>{ok ? "Ready" : "Check"}</span><span className="text-dim">{text}</span></li>)}</ul>}
        <form onSubmit={submit} className="mt-6 space-y-5">
          <label className="block text-sm">Model<select className="field mt-1" value={form.model_profile} onChange={(e) => setForm({ ...form, model_profile: e.target.value })}>
            <option value="">Server default</option>{models?.profiles.map((m) => <option key={m.id} value={m.id} disabled={!m.available}>{m.label}{m.hint ? ` (${m.hint})` : ""}</option>)}</select></label>
          <label className="block text-sm">Flag formats, one per line<textarea className="field mt-1 font-mono" rows={5} value={formats} onChange={(e) => setFormats(e.target.value)} /><span className="mt-1 block text-xs text-dim">Write ... where the secret goes, for example picoCTF{"{...}"}. Start a line with re: to use a regular expression.</span></label>
          <div className="grid gap-5 sm:grid-cols-2">
            <label className="block text-sm">Steps per run<input className="field mt-1" type="number" min={1} max={100} value={form.max_steps} onChange={(e) => setForm({ ...form, max_steps: Number(e.target.value) })} /></label>
            <label className="block text-sm">Command time limit, seconds<input className="field mt-1" type="number" min={5} max={600} value={form.command_timeout} onChange={(e) => setForm({ ...form, command_timeout: Number(e.target.value) })} /></label>
          </div>
          <label className="block text-sm">Network targets for new challenges, one host:port per line<textarea className="field mt-1 font-mono" rows={3} value={targets} onChange={(e) => setTargets(e.target.value)} /><span className="mt-1 block text-xs text-dim">Add only targets you are authorized to test. Leave empty to start without a network.</span></label>
          {error && <Notice>{error}</Notice>}
          <div className="flex items-center gap-3"><Button type="submit" variant="primary">Save settings</Button><span role="status" className="text-sm text-green">{message}</span></div>
        </form>
      </main>
    </div>
  );
}
