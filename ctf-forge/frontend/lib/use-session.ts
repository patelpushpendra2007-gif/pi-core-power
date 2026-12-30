"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, errorText, wsUrl } from "./api";
import type { Detail, ServerEvent } from "./types";

const upsert = <T,>(list: T[], item: T, key: (t: T) => string): T[] => {
  const i = list.findIndex((x) => key(x) === key(item));
  return i < 0 ? [...list, item] : list.map((x, n) => (n === i ? item : x));
};

/** One session: its stored state, kept live by the event stream. */
export function useSession(sid: string, onSessionChange: () => void) {
  const [detail, setDetail] = useState<Detail | null>(null);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState("");
  const [connected, setConnected] = useState(false);
  const [justSolved, setJustSolved] = useState(false);
  const listeners = useRef(new Set<(e: ServerEvent) => void>());
  const version = useRef(0); // counts events that change the stored state
  const changed = useRef(onSessionChange);
  changed.current = onSessionChange;

  const reload = useCallback(async () => {
    try {
      // An event that arrives during the request is newer than the answer, so ask again.
      for (let tries = 0; tries < 20; tries++) {
        const before = version.current;
        const next = await api<Detail>(`/sessions/${sid}`);
        if (version.current === before) { setDetail(next); return; }
      }
    } catch (e) { setError(errorText(e)); }
  }, [sid]);

  useEffect(() => {
    let socket: WebSocket, timer: ReturnType<typeof setTimeout>, closed = false, wait = 500;
    const apply = (event: ServerEvent) => {
      listeners.current.forEach((fn) => fn(event));
      if (event.type !== "token" && event.type !== "output" && event.type !== "ready") version.current++;
      switch (event.type) {
        case "ready": wait = 500; setConnected(true); void reload(); return;
        case "token": setDraft((d) => d + event.text); return;
        case "message.discard": setDraft(""); return;
        case "error": setDraft(""); setError(event.message); return;
        case "session":
          if (event.session.status !== "running") setDraft("");
          if (event.session.status === "solved" && event.session.flag) setJustSolved(true);
          changed.current();
      }
      setDetail((d) => {
        if (!d) return d;
        switch (event.type) {
          case "message": setDraft(""); return { ...d, messages: upsert(d.messages, event.message, (m) => m.id) };
          case "step": return { ...d, can_resume: true, steps: upsert(d.steps, event.step, (s) => s.id) };
          case "flag": return { ...d, flags: upsert(d.flags, event.flag, (f) => f.value) };
          case "file": return { ...d, files: upsert(d.files, event.file, (f) => f.id) };
          case "session": return { ...d, session: event.session };
          case "sandbox": return { ...d, sandbox_running: event.state === "running" };
          case "writeup": return { ...d, has_writeup: true };
          default: return d;
        }
      });
    };
    const connect = () => {
      socket = new WebSocket(wsUrl(`/ws/sessions/${sid}`));
      socket.onmessage = (m) => apply(JSON.parse(m.data as string) as ServerEvent);
      socket.onclose = () => {
        setConnected(false);
        if (!closed) { timer = setTimeout(connect, wait); wait = Math.min(wait * 2, 10_000); }
      };
    };
    void reload();
    connect();
    return () => { closed = true; clearTimeout(timer); socket.close(); };
  }, [sid, reload]);

  const subscribe = useCallback((fn: (e: ServerEvent) => void) => {
    listeners.current.add(fn);
    return () => { listeners.current.delete(fn); };
  }, []);

  /** Run a request and show its error in the session. */
  const act = useCallback(async (work: () => Promise<unknown>) => {
    setError("");
    try { await work(); await reload(); return true; } catch (e) { setError(errorText(e)); return false; }
  }, [reload]);

  return { detail, draft, error, setError, connected, justSolved, setJustSolved, subscribe, act };
}
export type SessionState = ReturnType<typeof useSession>;
