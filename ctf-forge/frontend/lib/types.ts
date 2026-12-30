export const CATEGORIES = ["web", "crypto", "pwn", "reversing", "forensics", "stego", "osint", "misc"] as const;
export type Category = (typeof CATEGORIES)[number];

export interface UserSettings {
  model_profile: string; flag_formats: string[]; max_steps: number; command_timeout: number;
  default_targets: string[]; theme: "dark" | "light";
}
export interface User { id: string; email: string; disclaimer_at: string | null; settings: UserSettings }
export interface Session {
  id: string; title: string; category: Category; status: "idle" | "running" | "stopped" | "solved" | "failed";
  flag: string | null; created_at: string; updated_at: string; solved_at: string | null;
}
export interface Message { id: string; role: "user" | "assistant" | "system"; content: string; created_at: string }
export interface Step {
  id: string; index: number; tool: string; args: Record<string, unknown>; observation: string; hypothesis: string;
  approach: string; output: string; ok: boolean | null; exit_code: number | null; duration_ms: number | null; created_at: string;
}
export interface Triage {
  type?: string; mime?: string; entropy?: number; entropy_slices?: number[]; errors?: string[];
  strings?: { count: number; interesting: string[]; sample: string[] };
  exif?: Record<string, string>; checksec?: Record<string, string | number | boolean>;
  binwalk?: { offset: number; description: string }[];
  archive?: { dest: string; file_count: number; bytes: number; encrypted: boolean; error: string | null;
    skipped: string[]; files: { path: string; size: number; type: string }[] };
}
export interface FileInfo {
  id: string; name: string; size: number; sha256: string; status: "triaging" | "ready" | "failed";
  triage: Triage | null; created_at: string;
}
export interface Flag { value: string; source: string; accepted: boolean; created_at: string }
export interface Target { id: string; host: string; port: number; ip: string; alias: string }
export interface Detail {
  session: Session; messages: Message[]; steps: Step[]; files: FileInfo[]; flags: Flag[]; targets: Target[];
  has_writeup: boolean; can_resume: boolean; sandbox_running: boolean;
}
export interface Preview { kind: "image" | "text" | "binary"; size: number; offset: number; hex: string; text: string | null }
export interface Stats {
  sessions: number; solved: number; commands: number; avg_steps: number | null; median_minutes: number | null;
  categories: { category: Category; total: number; solved: number }[];
  daily: { date: string; solved: number }[]; recent: Session[];
}
export interface ModelInfo { id: string; label: string; model: string; available: boolean; hint: string | null }
export type ServerEvent =
  | { type: "ready" } | { type: "token"; text: string } | { type: "message"; message: Message }
  | { type: "message.discard" } | { type: "step"; step: Step } | { type: "output"; step_id: string; data: string }
  | { type: "flag"; flag: Flag } | { type: "session"; session: Session } | { type: "file"; file: FileInfo }
  | { type: "sandbox"; state: "starting" | "running" | "stopped" } | { type: "error"; message: string } | { type: "writeup" };
