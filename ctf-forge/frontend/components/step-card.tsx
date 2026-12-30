"use client";
import { AnimatePresence, motion } from "framer-motion";
import { Check, ChevronRight, Loader2, X } from "lucide-react";
import { useState } from "react";
import type { Step } from "@/lib/types";
import { cn, CopyButton } from "./ui";

const TITLES: Record<string, string> = {
  run_command: "Run a command", read_file: "Read a file", write_file: "Write a file", list_dir: "List a folder",
  search_knowledge_base: "Search the notes", submit_flag: "Submit the flag",
};
const subject = (s: Step) => String(s.args.command ?? s.args.path ?? s.args.query ?? s.args.flag ?? "");

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return <div className="grid gap-1 sm:grid-cols-[6.5rem_1fr]"><dt className="text-[13px] text-dim">{label}</dt><dd className="min-w-0 text-sm">{children}</dd></div>;
}
const Block = ({ text }: { text: string }) => (
  <pre className="max-h-72 overflow-auto whitespace-pre-wrap break-all rounded-md bg-bg/80 p-2.5 font-mono text-[12.5px]">{text}</pre>
);

/** One agent step. The row reads as a line; opening it shows Observe, Hypothesis, Command, Result. */
export function StepCard({ step }: { step: Step }) {
  const [open, setOpen] = useState(false);
  const Icon = step.ok === null ? Loader2 : step.ok ? Check : X;
  const state = step.ok === null ? "running" : step.ok ? "worked" : "failed";
  return (
    <div className="relative pl-9" data-testid="step">
      <span className="absolute bottom-[-0.75rem] left-[0.7rem] top-0 w-px bg-line" aria-hidden />
      <span title={state} className={cn("absolute left-0 top-1.5 grid h-6 w-6 place-items-center rounded-full border bg-bg",
        step.ok === null ? "border-cyan text-cyan" : step.ok ? "border-green/70 text-green" : "border-red/70 text-red")}>
        <Icon size={13} className={step.ok === null ? "animate-spin" : ""} /><span className="sr-only">{state}</span>
      </span>
      <div className="glass rounded-lg">
        <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="flex w-full items-center gap-2 px-3 py-2 text-left">
          <ChevronRight size={14} className={cn("shrink-0 text-dim transition-transform", open && "rotate-90")} />
          <span className="shrink-0 text-sm font-medium">{step.approach || TITLES[step.tool] || step.tool}</span>
          <code className="min-w-0 flex-1 truncate font-mono text-xs text-dim">{subject(step)}</code>
          {step.duration_ms !== null && <span className="shrink-0 text-xs tabular-nums text-dim">{(step.duration_ms / 1000).toFixed(1)} s</span>}
        </button>
        <AnimatePresence initial={false}>
          {open && (
            <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.18 }} className="overflow-hidden">
              <dl className="space-y-3 border-t border-line/60 p-3">
                {step.observation && <Row label="Observe">{step.observation}</Row>}
                {step.hypothesis && <Row label="Hypothesis">{step.hypothesis}</Row>}
                <Row label={step.tool === "run_command" ? "Command" : "Action"}>
                  <Block text={step.tool === "write_file" ? `${subject(step)}\n\n${String(step.args.content ?? "")}` : subject(step)} />
                </Row>
                {step.output && <Row label="Result"><Block text={step.output} /><CopyButton text={step.output} label="Copy result" /></Row>}
              </dl>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </div>
  );
}
