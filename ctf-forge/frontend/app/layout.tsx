import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "@xterm/xterm/css/xterm.css";
import "./globals.css";
import type { Metadata } from "next";
import { Providers } from "@/components/providers";

export const metadata: Metadata = { title: "CTF-Forge", description: "Solve authorized CTF challenges in a sandbox." };

// Applied before the first paint, so a light-theme user never sees a dark flash.
const THEME = `try{if(localStorage.getItem("theme")==="light")document.documentElement.classList.replace("dark","light")}catch{}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark" suppressHydrationWarning>
      <head><script dangerouslySetInnerHTML={{ __html: THEME }} /></head>
      <body><Providers>{children}</Providers></body>
    </html>
  );
}
