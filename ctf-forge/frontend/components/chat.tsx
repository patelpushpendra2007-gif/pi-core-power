"use client";
import { ArrowDown, FileText, Play, RotateCcw, Send, Square } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "@/lib/api";
import type { Message, Step } from "@/lib/types";
import type { SessionState } from "@/lib/use-session";
import { FlagCard } from "./flag-card";
import { Markdown } from "./markdown";
import { StepCard } from "./step-card";
import { Button, cn, Modal, Notice } from "./ui";

type Item = { at: string; message?: Message; step?: Step };

export function Chat({ sid, state }: { sid: string; state: SessionState }) {
  const { detail, draft, error, setError, connected, justSolved, act } = state;
  const [text, setText] = useState("");
  const [mode, setMode] = useState<"solve" | "chat">("solve");
  const [resetting, setResetting] = useState(false);
  const [pinned, setPinned] = useState(true);
  const scroller = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const running = detail?.session.status === "running";
  const base = `/sessions/${sid}`;

  const items = useMemo<Item[]>(() => !detail ? [] : [
    ...detail.messages.map((message) => ({ at: message.created_at, message })),
    ...detail.steps.map((step) => ({ at: step.created_at, step })),
  ].sort((a, b) => a.at.localeCompare(b.at)), [detail]);
  const flag = detail?.flags.find((f) => f.accepted);

  useEffect(() => {
    if (pinned) scroller.current?.scrollTo({ top: scroller.current.scrollHeight });
  }, [items, draft, pinned, flag]);
  useEffect(() => { if (justSolved) setPinned(true); }, [justSolved]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      if (e.key === "." && running) { e.preventDefault(); void act(() => api(`${base}/stop`, "POST")); }
      if (e.key === "/") { e.preventDefault(); input.current?.focus(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [running, act, base]);

  const send = async () => {
    const content = text.trim();
    if (!content || running) return;
    setPinned(true);
    if (await act(() => api(`${base}/messages`, "POST", { content, mode }))) setText("");
  };

  return (
    <section className="flex h-full min-h-0 flex-col" aria-label="Chat">
      <div className="flex flex-wrap items-center gap-2 border-b border-line/60 px-4 py-2">
        <h1 className="mr-auto min-w-0 truncate font-semibold">{detail?.session.title ?? <span className="skeleton inline-block h-5 w-40" />}</h1>
        {running
          ? <Button size="sm" variant="danger" onClick={() => act(() => api(`${base}/stop`, "POST"))}><Square size={13} /> Stop agent</Button>
          : detail?.can_resume && detail.session.status !== "solved" && <Button size="sm" onClick={() => act(() => api(`${base}/resume`, "POST"))}><Play size={13} /> Resume</Button>}
        <Button size="sm" onClick={() => setResetting(true)}><RotateCcw size={13} /> Reset sandbox</Button>
        {!!detail?.steps.length && !running && (["md", "pdf"] as const).map((format) => (
          <Button key={format} size="sm" asChild><a href={`/api${base}/writeup?format=${format}`} download><FileText size={13} /> {format === "md" ? "Markdown" : "PDF"}<span className="sr-only"> writeup</span></a></Button>
        ))}
      </div>

      <div className="relative min-h-0 flex-1">
        <div ref={scroller} className="h-full overflow-y-auto px-4 py-5"
          onScroll={(e) => { const el = e.currentTarget; setPinned(el.scrollHeight - el.scrollTop - el.clientHeight < 60); }}>
          <div className="mx-auto max-w-3xl space-y-3">
            {!detail && !error && <><div className="skeleton h-16" /><div className="skeleton h-24 w-4/5" /></>}
            {detail && !items.length && !draft && (
              <div className="py-14 text-center">
                <p className="text-lg font-medium">Give the agent something to work on</p>
                <p className="mx-auto mt-1 max-w-md text-sm text-dim">Add the challenge files on the right, then paste the challenge text below. The agent shows each step as it works.</p>
              </div>
            )}
            {items.map(({ message, step }) => step
              ? <StepCard key={step.id} step={step} />
              : message && (message.role === "user"
                ? <div key={message.id} className="ml-auto w-fit max-w-[85%] whitespace-pre-wrap break-words rounded-xl rounded-br-sm border border-cyan/30 bg-cyan/10 px-4 py-2.5 text-[15px]">{message.content}</div>
                : <Markdown key={message.id} text={message.content} />))}
            {draft && <div aria-live="polite"><Markdown text={draft} /></div>}
            {running && !draft && <p className="animate-pulse text-sm text-cyan" role="status">Working</p>}
            {flag && <FlagCard flag={flag} celebrate={justSolved} />}
          </div>
        </div>
        {!pinned && <Button size="icon" aria-label="Jump to the latest" className="absolute bottom-3 left-1/2 bg-panel" onClick={() => setPinned(true)}><ArrowDown size={15} /></Button>}
      </div>

      <div className="mx-auto w-full max-w-3xl space-y-2 px-4 pb-4">
        {error && <Notice onClose={() => setError("")}>{error}</Notice>}
        {detail && !connected && <p className="text-xs text-amber">Live updates are disconnected. Reconnecting.</p>}
        <form className="glass rounded-xl p-2" onSubmit={(e) => { e.preventDefault(); void send(); }}>
          <textarea ref={input} value={text} onChange={(e) => setText(e.target.value)} rows={Math.min(8, Math.max(2, text.split("\n").length))} aria-label="Message"
            placeholder={mode === "solve" ? "Paste the challenge text, or give a hint" : "Ask a question. Nothing is run in this mode."}
            className="w-full resize-none bg-transparent px-2 py-1.5 text-[15px] outline-none placeholder:text-dim"
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(); } }} />
          <div className="flex items-center justify-between">
            <div role="radiogroup" aria-label="Mode" className="flex rounded-md border border-line p-0.5">
              {(["solve", "chat"] as const).map((m) => (
                <button key={m} type="button" role="radio" aria-checked={mode === m} onClick={() => setMode(m)}
                  className={cn("rounded px-3 py-1 text-[13px]", mode === m ? "bg-line/60 text-ink" : "text-dim hover:text-ink")}>{m === "solve" ? "Solve" : "Chat"}</button>
              ))}
            </div>
            <Button type="submit" size="sm" variant="primary" disabled={!text.trim() || running}><Send size={14} /> Send</Button>
          </div>
        </form>
      </div>

      <Modal open={resetting} onClose={() => setResetting(false)} title="Reset the sandbox?">
        <p className="text-sm text-dim">This deletes everything created in the sandbox and stops the agent. Your uploaded files, the chat and the steps stay.</p>
        <div className="mt-5 flex justify-end gap-2">
          <Button onClick={() => setResetting(false)}>Keep it</Button>
          <Button variant="danger" onClick={() => { setResetting(false); void act(() => api(`${base}/reset`, "POST")); }}>Reset sandbox</Button>
        </div>
      </Modal>
    </section>
  );
}
