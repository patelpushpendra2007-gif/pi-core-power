"use client";
import { FitAddon } from "@xterm/addon-fit";
import { Terminal as XTerm, type ITheme } from "@xterm/xterm";
import { useEffect, useRef, useState } from "react";
import { wsUrl } from "@/lib/api";
import type { Step } from "@/lib/types";
import type { SessionState } from "@/lib/use-session";
import { Button } from "./ui";

function theme(): ITheme {
  const style = getComputedStyle(document.documentElement);
  const color = (name: string) => `rgb(${style.getPropertyValue(`--${name}`).trim().split(/\s+/).join(",")})`;
  return { background: color("bg"), foreground: color("ink"), cursor: color("green"), green: color("green"), cyan: color("cyan"),
    red: color("red"), yellow: color("amber"), brightGreen: color("green"), brightCyan: color("cyan"), selectionBackground: "rgba(56,214,255,0.3)" };
}

/** Creates an xterm that follows its box and the theme. Returns a cleanup function. */
function mount(box: HTMLElement, options: ConstructorParameters<typeof XTerm>[0]) {
  const term = new XTerm({ fontFamily: '"JetBrains Mono Variable", monospace', fontSize: 13, scrollback: 10_000, theme: theme(), ...options });
  const fit = new FitAddon();
  term.loadAddon(fit);
  term.open(box);
  const refit = () => { if (box.clientWidth > 40 && box.clientHeight > 40) fit.fit(); };
  refit();
  void document.fonts.ready.then(refit);
  const observer = new ResizeObserver(refit);
  observer.observe(box);
  const recolor = () => { term.options.theme = theme(); };
  window.addEventListener("themechange", recolor);
  return { term, dispose: () => { observer.disconnect(); window.removeEventListener("themechange", recolor); term.dispose(); } };
}

const command = (s: Step) => s.tool === "run_command" ? String(s.args.command ?? "") : null;
const prompt = (text: string) => `\x1b[1;32magent\x1b[0m \x1b[36m$\x1b[0m ${text.replace(/[\x00-\x09\x0b-\x1f]/g, "")}\n`;

/** Read-only view of the agent's own commands, live. */
export function AgentTerminal({ state }: { state: SessionState }) {
  const box = useRef<HTMLDivElement>(null);
  const history = useRef<Step[]>([]);
  history.current = state.detail?.steps ?? [];
  const loaded = state.detail !== null;
  const { subscribe } = state;

  useEffect(() => {
    if (!box.current || !loaded) return;
    const { term, dispose } = mount(box.current, { disableStdin: true, convertEol: true, cursorBlink: false });
    const seen = new Set<string>();
    for (const step of history.current) {
      const text = command(step);
      if (text === null) continue;
      seen.add(step.id);
      term.write(prompt(text) + (step.output ? `${step.output.replace(/^\[[^\n]*\]\n/, "")}\n` : ""));
    }
    if (!seen.size) term.write("\x1b[90mThe agent's commands appear here while it works.\x1b[0m\n");
    const off = subscribe((event) => {
      if (event.type === "step") {
        const text = command(event.step);
        if (text === null) return;
        if (!seen.has(event.step.id)) { seen.add(event.step.id); term.write("", () => term.write((term.buffer.active.cursorX ? "\n" : "") + prompt(text))); }
        else if (event.step.ok === false) term.write(`\x1b[0m\x1b[31m[exit ${event.step.exit_code ?? "stopped"}]\x1b[0m\n`);
      } else if (event.type === "output") term.write(event.data);
    });
    return () => { off(); dispose(); };
  }, [loaded, subscribe]);
  return <div ref={box} data-testid="agent-terminal" className="h-full overflow-hidden p-2" />;
}

/** A real shell in the same sandbox. */
export function Shell({ sid }: { sid: string }) {
  const box = useRef<HTMLDivElement>(null);
  const [attempt, setAttempt] = useState(0);
  const [closed, setClosed] = useState(false);

  useEffect(() => {
    if (!box.current) return;
    setClosed(false);
    const { term, dispose } = mount(box.current, { cursorBlink: true });
    term.write("\x1b[90mStarting the sandbox\x1b[0m\r\n");
    const socket = new WebSocket(wsUrl(`/ws/sessions/${sid}/terminal?cols=${term.cols}&rows=${term.rows}`));
    socket.binaryType = "arraybuffer";
    const encoder = new TextEncoder();
    const isOpen = () => socket.readyState === WebSocket.OPEN;
    let mine = true;
    socket.onmessage = (m) => term.write(new Uint8Array(m.data as ArrayBuffer));
    socket.onclose = () => { if (mine) { term.write("\r\n\x1b[33m[shell closed]\x1b[0m\r\n"); setClosed(true); } };
    const resize = () => { if (isOpen()) socket.send(JSON.stringify({ cols: term.cols, rows: term.rows })); };
    socket.onopen = resize;
    term.onData((data) => { if (isOpen()) for (let i = 0; i < data.length; i += 8192) socket.send(encoder.encode(data.slice(i, i + 8192))); });
    term.onResize(resize);
    term.focus();
    return () => { mine = false; socket.close(); dispose(); };
  }, [sid, attempt]);

  return (
    <div className="relative h-full">
      <div ref={box} data-testid="shell" className="h-full overflow-hidden p-2" />
      {closed && <Button size="sm" className="absolute bottom-3 right-3 bg-panel" onClick={() => setAttempt((n) => n + 1)}>Open a new shell</Button>}
    </div>
  );
}
