"use client";
import * as Tabs from "@radix-ui/react-tabs";
import dynamic from "next/dynamic";
import { useEffect, useState } from "react";
import { Panel, PanelGroup, PanelResizeHandle } from "react-resizable-panels";
import { useSession, type SessionState } from "@/lib/use-session";
import { Chat } from "./chat";
import { Files } from "./files";
import { Targets } from "./targets";
import { cn } from "./ui";

const AgentTerminal = dynamic(() => import("./terminal").then((m) => m.AgentTerminal), { ssr: false });
const Shell = dynamic(() => import("./terminal").then((m) => m.Shell), { ssr: false });
const tab = "h-9 px-3 text-sm text-dim border-b-2 border-transparent hover:text-ink data-[state=active]:border-green data-[state=active]:text-ink";
const Handle = ({ vertical }: { vertical?: boolean }) => (
  <PanelResizeHandle aria-label="Resize" className={cn("bg-line/60 transition-colors hover:bg-cyan data-[resize-handle-state=drag]:bg-cyan", vertical ? "h-1" : "w-1")} />
);

function Inputs({ sid, state }: { sid: string; state: SessionState }) {
  return (
    <Tabs.Root defaultValue="files" className="flex h-full flex-col">
      <Tabs.List className="flex border-b border-line/60">
        <Tabs.Trigger className={tab} value="files">Files {state.detail?.files.length || ""}</Tabs.Trigger>
        <Tabs.Trigger className={tab} value="network">Network {state.detail?.targets.length || ""}</Tabs.Trigger>
      </Tabs.List>
      <Tabs.Content value="files" className="min-h-0 flex-1"><Files sid={sid} state={state} /></Tabs.Content>
      <Tabs.Content value="network" className="min-h-0 flex-1"><Targets sid={sid} state={state} /></Tabs.Content>
    </Tabs.Root>
  );
}

function Terminals({ sid, state }: { sid: string; state: SessionState }) {
  const [view, setView] = useState("agent");
  const [shell, setShell] = useState(false); // connect only when the user first opens it
  useEffect(() => { if (view === "shell") setShell(true); }, [view]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key === "`") { e.preventDefault(); setView((v) => (v === "shell" ? "agent" : "shell")); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return (
    <Tabs.Root value={view} onValueChange={setView} className="flex h-full flex-col">
      <Tabs.List className="flex items-center border-b border-line/60">
        <Tabs.Trigger className={tab} value="agent">Agent terminal</Tabs.Trigger>
        <Tabs.Trigger className={tab} value="shell">Your shell</Tabs.Trigger>
        <span className="ml-auto pr-3 text-xs text-dim">{state.detail?.sandbox_running ? "Sandbox running" : "Sandbox off"}</span>
      </Tabs.List>
      <Tabs.Content forceMount value="agent" className="min-h-0 flex-1 data-[state=inactive]:hidden"><AgentTerminal key={sid} state={state} /></Tabs.Content>
      <Tabs.Content forceMount value="shell" className="min-h-0 flex-1 data-[state=inactive]:hidden">{shell && <Shell sid={sid} />}</Tabs.Content>
    </Tabs.Root>
  );
}

/** Mounted with key={sid}: each session starts from clean state. */
export function Workspace({ sid, onChange }: { sid: string; onChange: () => void }) {
  const state = useSession(sid, onChange);
  const [wide, setWide] = useState<boolean | null>(null);
  useEffect(() => {
    const query = window.matchMedia("(min-width: 1024px)");
    const update = () => setWide(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  if (wide === null) return null;
  if (wide) return (
    <PanelGroup direction="horizontal" autoSaveId="forge-main">
      <Panel defaultSize={58} minSize={35}><Chat sid={sid} state={state} /></Panel>
      <Handle />
      <Panel defaultSize={42} minSize={25}>
        <PanelGroup direction="vertical" autoSaveId="forge-side">
          <Panel defaultSize={42} minSize={15}><Inputs sid={sid} state={state} /></Panel>
          <Handle vertical />
          <Panel defaultSize={58} minSize={20}><Terminals sid={sid} state={state} /></Panel>
        </PanelGroup>
      </Panel>
    </PanelGroup>
  );
  return (
    <Tabs.Root defaultValue="chat" className="flex h-full flex-col">
      <Tabs.List className="flex shrink-0 border-b border-line/60">
        <Tabs.Trigger className={tab} value="chat">Chat</Tabs.Trigger><Tabs.Trigger className={tab} value="inputs">Files</Tabs.Trigger><Tabs.Trigger className={tab} value="terminal">Terminal</Tabs.Trigger>
      </Tabs.List>
      <Tabs.Content forceMount value="chat" className="min-h-0 flex-1 data-[state=inactive]:hidden"><Chat sid={sid} state={state} /></Tabs.Content>
      <Tabs.Content value="inputs" className="min-h-0 flex-1"><Inputs sid={sid} state={state} /></Tabs.Content>
      <Tabs.Content value="terminal" className="min-h-0 flex-1"><Terminals sid={sid} state={state} /></Tabs.Content>
    </Tabs.Root>
  );
}
