"use client";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api, ApiError, errorText } from "@/lib/api";
import type { User, UserSettings } from "@/lib/types";
import { Button, Modal, Notice } from "./ui";
import { SignIn } from "./sign-in";

interface Account { user: User; save: (s: UserSettings) => Promise<void>; signOut: () => Promise<void>; toggleTheme: () => void }
const Context = createContext<Account | null>(null);
export const useAccount = () => {
  const value = useContext(Context);
  if (!value) throw new Error("useAccount outside Providers");
  return value;
};

function applyTheme(theme: "dark" | "light") {
  document.documentElement.classList.remove("dark", "light");
  document.documentElement.classList.add(theme);
  try { localStorage.setItem("theme", theme); } catch { /* storage blocked */ }
  window.dispatchEvent(new Event("themechange"));
}

export function Providers({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setError("");
    try { setUser(await api<User>("/me")); }
    catch (e) { if (e instanceof ApiError && e.status === 401) setUser(null); else setError(errorText(e)); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => { if (user) applyTheme(user.settings.theme); }, [user]);

  if (error) return <div className="mx-auto max-w-md space-y-3 p-10"><Notice>{error}</Notice><Button onClick={load}>Try again</Button></div>;
  if (user === undefined) return <div className="p-6" aria-busy="true"><div className="skeleton h-9 w-56" /><div className="skeleton mt-6 h-[60vh]" /></div>;
  if (user === null) return <SignIn onUser={setUser} />;

  const save = async (settings: UserSettings) => setUser(await api<User>("/me/settings", "PUT", settings));
  const signOut = async () => { await api("/auth/logout", "POST"); setUser(null); };
  const toggleTheme = () => {
    const theme = user.settings.theme === "dark" ? "light" : "dark";
    void save({ ...user.settings, theme }).catch((e) => setError(errorText(e)));
  };
  return (
    <Context.Provider value={{ user, save, signOut, toggleTheme }}>
      {children}
      <Modal open={!user.disclaimer_at} title="For authorized CTFs and lab use only" locked>
        <ul className="list-disc space-y-2 pl-5 text-sm text-dim">
          <li>Use CTF-Forge only on challenge files you may analyse and on targets you are authorized to test.</li>
          <li>The sandbox has no internet access. It can reach only the exact host and port that you allow.</li>
          <li>Every command is written to an audit log.</li>
        </ul>
        <Button variant="primary" className="mt-5 w-full" onClick={async () => setUser(await api<User>("/me/disclaimer", "POST"))}>
          I understand and agree
        </Button>
      </Modal>
    </Context.Provider>
  );
}
