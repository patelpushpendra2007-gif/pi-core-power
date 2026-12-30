"use client";
import { useState } from "react";
import { api, errorText } from "@/lib/api";
import type { User } from "@/lib/types";
import { Button, Notice } from "./ui";

export function SignIn({ onUser }: { onUser: (u: User) => void }) {
  const [isNew, setNew] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true); setError("");
    try { onUser(await api<User>(isNew ? "/auth/register" : "/auth/login", "POST", { email: form.get("email"), password: form.get("password") })); }
    catch (e) { setError(errorText(e)); setBusy(false); }
  };
  return (
    <main className="grid min-h-screen place-items-center p-4">
      <form onSubmit={submit} className="glass w-full max-w-sm space-y-4 rounded-xl p-7">
        <div>
          <h1 className="font-mono text-2xl font-semibold tracking-tight">ctf<span className="text-green">{"{forge}"}</span></h1>
          <p className="mt-1 text-sm text-dim">Solve challenges in your own sandbox.</p>
        </div>
        <label className="block text-sm">Email<input className="field mt-1" name="email" type="email" autoComplete="email" required /></label>
        <label className="block text-sm">Password
          <input className="field mt-1" name="password" type="password" minLength={10} required autoComplete={isNew ? "new-password" : "current-password"} />
          {isNew && <span className="mt-1 block text-xs text-dim">At least 10 characters.</span>}
        </label>
        {error && <Notice>{error}</Notice>}
        <Button type="submit" variant="primary" className="w-full" disabled={busy}>{isNew ? "Create account" : "Sign in"}</Button>
        <button type="button" className="w-full text-center text-sm text-dim hover:text-ink" onClick={() => { setNew(!isNew); setError(""); }}>
          {isNew ? "I already have an account" : "Create a new account"}
        </button>
      </form>
    </main>
  );
}
