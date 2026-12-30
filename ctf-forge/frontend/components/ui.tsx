"use client";
import * as Dialog from "@radix-ui/react-dialog";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { clsx, type ClassValue } from "clsx";
import { Check, Copy, X } from "lucide-react";
import { forwardRef, useState } from "react";
import { twMerge } from "tailwind-merge";

export const cn = (...inputs: ClassValue[]) => twMerge(clsx(inputs));

const button = cva(
  "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-md text-sm font-medium transition-colors disabled:pointer-events-none disabled:opacity-45",
  { variants: {
      variant: {
        primary: "bg-green text-bg hover:bg-green/85",
        outline: "border border-line bg-panel/50 text-ink hover:border-cyan/60 hover:text-cyan",
        ghost: "text-dim hover:bg-line/40 hover:text-ink",
        danger: "border border-red/50 text-red hover:bg-red/10",
      },
      size: { md: "h-9 px-3.5", sm: "h-8 px-2.5 text-[13px]", icon: "h-8 w-8" },
    }, defaultVariants: { variant: "outline", size: "md" } });

type ButtonProps = React.ButtonHTMLAttributes<HTMLButtonElement> & VariantProps<typeof button> & { asChild?: boolean };
export const Button = forwardRef<HTMLButtonElement, ButtonProps>(({ className, variant, size, asChild, ...props }, ref) => {
  const Comp = asChild ? Slot : "button";
  return <Comp ref={ref} type={asChild ? undefined : "button"} className={cn(button({ variant, size }), className)} {...props} />;
});
Button.displayName = "Button";

export function Modal({ open, onClose, title, children, locked, wide }: {
  open: boolean; onClose?: () => void; title: string; children: React.ReactNode; locked?: boolean; wide?: boolean;
}) {
  const hold = (e: Event) => { if (locked) e.preventDefault(); };
  return (
    <Dialog.Root open={open} onOpenChange={(o) => !o && onClose?.()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/65" />
        <Dialog.Content aria-describedby={undefined} onEscapeKeyDown={hold} onPointerDownOutside={hold}
          className={cn("glass fixed left-1/2 top-1/2 z-50 max-h-[88vh] w-[calc(100vw-2rem)] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-xl bg-panel p-6 shadow-2xl", wide ? "max-w-4xl" : "max-w-md")}>
          <div className="mb-4 flex items-start justify-between gap-4">
            <Dialog.Title className="break-all text-lg font-semibold">{title}</Dialog.Title>
            {!locked && <Dialog.Close asChild><Button variant="ghost" size="icon" aria-label="Close"><X size={16} /></Button></Dialog.Close>}
          </div>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); }
    catch { // no clipboard permission, or plain http on another host
      const area = Object.assign(document.createElement("textarea"), { value: text });
      document.body.append(area); area.select(); document.execCommand("copy"); area.remove();
    }
    setDone(true); setTimeout(() => setDone(false), 1500);
  };
  return <Button variant="ghost" size="sm" onClick={copy}>{done ? <Check size={14} /> : <Copy size={14} />}{done ? "Copied" : label}</Button>;
}

export function Notice({ children, onClose }: { children: React.ReactNode; onClose?: () => void }) {
  return (
    <div role="alert" className="flex items-start justify-between gap-3 rounded-md border border-red/40 bg-red/10 px-3 py-2 text-sm text-red">
      <span>{children}</span>
      {onClose && <button type="button" aria-label="Dismiss" onClick={onClose}><X size={15} /></button>}
    </div>
  );
}
