"use client";
import { motion, useReducedMotion } from "framer-motion";
import { Flag as FlagIcon } from "lucide-react";
import type { Flag } from "@/lib/types";
import { CopyButton } from "./ui";

export function FlagCard({ flag, celebrate }: { flag: Flag; celebrate: boolean }) {
  const still = useReducedMotion();
  const burst = celebrate && !still;
  return (
    <motion.section data-testid="flag" initial={burst ? { scale: 0.92, opacity: 0 } : false} animate={{ scale: 1, opacity: 1 }}
      transition={{ type: "spring", stiffness: 260, damping: 18 }}
      className="relative rounded-xl border border-green/60 bg-green/10 p-4 shadow-[0_0_40px_-12px_rgb(var(--green)/0.7)]">
      {burst && <div aria-hidden className="pointer-events-none absolute left-1/2 top-1/2">
        {Array.from({ length: 28 }, (_, i) => {
          const angle = (i / 28) * Math.PI * 2, far = 120 + (i % 4) * 45;
          return <motion.span key={i} className={i % 2 ? "absolute h-1.5 w-1.5 rounded-full bg-green" : "absolute h-1.5 w-1.5 bg-cyan"}
            initial={{ x: 0, y: 0, opacity: 1 }} animate={{ x: Math.cos(angle) * far, y: Math.sin(angle) * far, opacity: 0 }}
            transition={{ duration: 1.1, ease: "easeOut" }} />;
        })}
      </div>}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 font-semibold text-green"><FlagIcon size={17} /> Flag found</h2>
        <CopyButton text={flag.value} label="Copy flag" />
      </div>
      <code className="mt-2 block break-all font-mono text-lg">{flag.value}</code>
      <p className="mt-2 text-xs text-dim">Seen in {flag.source}</p>
    </motion.section>
  );
}
