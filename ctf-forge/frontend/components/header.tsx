"use client";
import { BarChart3, LogOut, Moon, Settings, Sun, Terminal } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useAccount } from "./providers";
import { Button, cn } from "./ui";

const LINKS = [["/", "Challenges", Terminal], ["/dashboard", "Dashboard", BarChart3], ["/settings", "Settings", Settings]] as const;

export function Header({ children }: { children?: React.ReactNode }) {
  const { user, signOut, toggleTheme } = useAccount();
  const path = usePathname();
  return (
    <header className="glass z-10 flex h-13 shrink-0 items-center gap-2 border-x-0 border-t-0 px-3 py-2">
      {children}
      <span className="mr-3 hidden font-mono font-semibold sm:block">ctf<span className="text-green">{"{forge}"}</span></span>
      <nav className="flex gap-1">
        {LINKS.map(([href, label, Icon]) => (
          <Link key={href} href={href} aria-label={label} aria-current={path === href ? "page" : undefined}
            className={cn("flex h-8 items-center gap-2 rounded-md px-2.5 text-sm", path === href ? "bg-line/50 text-ink" : "text-dim hover:text-ink")}>
            <Icon size={15} /><span className="hidden md:inline">{label}</span>
          </Link>
        ))}
      </nav>
      <span className="ml-auto hidden truncate text-xs text-dim lg:block">{user.email}</span>
      <Button variant="ghost" size="icon" className="ml-auto lg:ml-0" onClick={toggleTheme} aria-label="Switch theme">
        {user.settings.theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
      </Button>
      <Button variant="ghost" size="icon" onClick={signOut} aria-label="Sign out"><LogOut size={16} /></Button>
    </header>
  );
}
