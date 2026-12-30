import type { FileInfo } from "./types";

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function check(response: Response): Promise<Response> {
  if (response.ok) return response;
  let detail: unknown;
  try { detail = (await response.json()).detail; } catch { /* not JSON */ }
  const message = typeof detail === "string" ? detail
    : Array.isArray(detail) ? detail.map((d) => String(d.msg ?? "").replace(/^Value error, /, "")).join(" ")
    : response.status >= 502 ? "The backend does not answer. Check that it is running." : `Request failed (${response.status}).`;
  throw new ApiError(response.status, message);
}

export async function api<T = void>(path: string, method = "GET", body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method, headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch { throw new ApiError(0, "No connection to the server."); }
  await check(response);
  return (response.status === 204 ? undefined : await response.json()) as T;
}

export function wsUrl(path: string): string {
  const { protocol, host, hostname, port } = window.location;
  // `next dev` cannot forward WebSockets, so development talks to the backend directly.
  return `${protocol === "https:" ? "wss" : "ws"}://${port === "3000" ? `${hostname}:8000` : host}${path}`;
}

interface Upload { id: string; chunk_bytes: number; chunks: number }

/** Sends a file in chunks, three at a time, and retries a failed chunk. */
export async function uploadFile(sid: string, file: File, onProgress: (share: number) => void): Promise<FileInfo> {
  const base = `/sessions/${sid}/uploads`;
  const upload = await api<Upload>(base, "POST", { name: file.name, size: file.size });
  let next = 0, done = 0;
  const worker = async () => {
    while (next < upload.chunks) {
      const i = next++;
      const part = file.slice(i * upload.chunk_bytes, (i + 1) * upload.chunk_bytes);
      for (let attempt = 0; ; attempt++) {
        try { await check(await fetch(`/api${base}/${upload.id}/${i}`, { method: "PUT", body: part })); break; }
        catch (error) {
          if (attempt >= 3 || (error instanceof ApiError && error.status < 500)) throw error;
          await new Promise((r) => setTimeout(r, 500 * 2 ** attempt));
        }
      }
      onProgress(++done / upload.chunks);
    }
  };
  await Promise.all([worker(), worker(), worker()]);
  return api<FileInfo>(`${base}/${upload.id}/complete`, "POST");
}

export function bytes(n: number): string {
  if (n < 1024) return `${n} B`;
  const units = ["KB", "MB", "GB"];
  let value = n / 1024, i = 0;
  while (value >= 1024 && i < 2) { value /= 1024; i++; }
  return `${value.toFixed(value < 10 ? 1 : 0)} ${units[i]}`;
}

export const errorText = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong.");
