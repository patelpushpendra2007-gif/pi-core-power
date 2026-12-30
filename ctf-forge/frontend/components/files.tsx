"use client";
import { Archive, Binary, FileImage, FileText, Loader2, Network, UploadCloud } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, bytes, errorText, uploadFile } from "@/lib/api";
import type { FileInfo, Preview } from "@/lib/types";
import type { SessionState } from "@/lib/use-session";
import { Button, cn, CopyButton, Modal, Notice } from "./ui";

function iconFor(f: FileInfo) {
  const type = `${f.triage?.mime ?? ""} ${f.triage?.type ?? ""} ${f.name}`.toLowerCase();
  if (type.includes("image/")) return FileImage;
  if (/zip|tar|7z|gzip|compress/.test(type)) return Archive;
  if (type.includes("pcap")) return Network;
  return type.includes("text") ? FileText : Binary;
}

/** Entropy along the file. High and flat means compressed or encrypted. */
function Entropy({ slices, overall }: { slices: number[]; overall: number }) {
  return (
    <figure>
      <div className="flex h-10 items-end gap-px" role="img" aria-label={`Entropy ${overall} of 8 bits per byte`}>
        {slices.map((v, i) => <span key={i} title={`Part ${i + 1} of ${slices.length}: ${v}`} className="min-w-0 flex-1 bg-cyan/70 hover:bg-cyan" style={{ height: `${Math.max(3, (v / 8) * 100)}%` }} />)}
      </div>
      <figcaption className="mt-1 text-xs text-dim">Entropy {overall} of 8{overall > 7.5 ? ", probably compressed or encrypted" : ""}</figcaption>
    </figure>
  );
}

function PreviewPane({ sid, file }: { sid: string; file: FileInfo }) {
  const [preview, setPreview] = useState<Preview | null>(null);
  const [offset, setOffset] = useState(0);
  const [hex, setHex] = useState(false);
  const [error, setError] = useState("");
  const size = 4096;
  useEffect(() => {
    let live = true;
    api<Preview>(`/sessions/${sid}/files/${file.id}/preview?offset=${offset}&length=${size}`)
      .then((p) => live && setPreview(p), (e) => live && setError(errorText(e)));
    return () => { live = false; };
  }, [sid, file.id, offset]);
  if (error) return <Notice>{error}</Notice>;
  if (!preview) return <div className="skeleton h-64" />;
  const asHex = hex || preview.kind === "binary";
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        {preview.kind !== "binary" && <Button size="sm" onClick={() => setHex(!hex)}>{hex ? `Show ${preview.kind}` : "Show hex"}</Button>}
        {(asHex || preview.kind === "text") && preview.size > size && <>
          <Button size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - size))}>Previous</Button>
          <Button size="sm" disabled={offset + size >= preview.size} onClick={() => setOffset(offset + size)}>Next</Button>
          <span className="text-xs tabular-nums text-dim">{offset} to {Math.min(offset + size, preview.size)} of {preview.size} bytes</span>
        </>}
        <Button size="sm" asChild className="ml-auto"><a href={`/api/sessions/${sid}/files/${file.id}/download`} download>Download</a></Button>
      </div>
      {preview.kind === "image" && !asHex
        // eslint-disable-next-line @next/next/no-img-element
        ? <img src={`/api/sessions/${sid}/files/${file.id}/image`} alt={file.name} className="mx-auto max-h-96 rounded-md border border-line [image-rendering:pixelated]" />
        : <pre className={cn("max-h-96 overflow-auto rounded-md bg-bg/80 p-3 font-mono text-xs", !asHex && "whitespace-pre-wrap break-all")}>{asHex ? preview.hex : preview.text}</pre>}
    </div>
  );
}

function Report({ file }: { file: FileInfo }) {
  const t = file.triage;
  if (!t) return null;
  const list = (title: string, rows: string[]) => rows.length > 0 && (
    <details className="text-sm"><summary className="cursor-pointer text-dim hover:text-ink">{title} ({rows.length})</summary>
      <pre className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap break-all rounded-md bg-bg/80 p-2 font-mono text-xs">{rows.join("\n")}</pre></details>
  );
  return (
    <div className="space-y-3">
      {t.type && <p className="break-words text-sm">{t.type}</p>}
      {t.checksec && <div className="flex flex-wrap gap-1.5">{Object.entries(t.checksec).map(([k, v]) => <span key={k} className="rounded border border-line px-1.5 py-0.5 font-mono text-xs"><span className="text-dim">{k}</span> {String(v)}</span>)}</div>}
      {!!t.entropy_slices?.length && <Entropy slices={t.entropy_slices} overall={t.entropy ?? 0} />}
      {t.archive && (t.archive.error ? <Notice>{t.archive.error}</Notice>
        : <p className="text-sm text-dim">Extracted {t.archive.file_count} files ({bytes(t.archive.bytes)}) to <code className="font-mono text-ink">{t.archive.dest}</code>{t.archive.encrypted && ". It needs a password."}</p>)}
      {list("Extracted files", t.archive?.files.map((f) => `${f.path}  ${bytes(f.size)}`) ?? [])}
      {list("Interesting strings", t.strings?.interesting ?? [])}
      {list("Embedded data", t.binwalk?.map((b) => `${b.offset}  ${b.description}`) ?? [])}
      {list("Metadata", Object.entries(t.exif ?? {}).map(([k, v]) => `${k}: ${v}`))}
      {t.errors?.map((e) => <Notice key={e}>{e}</Notice>)}
      <div className="flex items-center gap-2 text-xs text-dim"><code className="truncate font-mono">SHA-256 {file.sha256}</code><CopyButton text={file.sha256} /></div>
    </div>
  );
}

export function Files({ sid, state }: { sid: string; state: SessionState }) {
  const { detail, act } = state;
  const picker = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [uploads, setUploads] = useState<Record<string, number>>({});
  const [openId, setOpenId] = useState<string | null>(null);
  const opened = detail?.files.find((f) => f.id === openId);

  const add = async (list: FileList | null) => {
    for (const file of Array.from(list ?? [])) {
      const key = `${file.name}-${file.size}`;
      setUploads((u) => ({ ...u, [key]: 0 }));
      await act(() => uploadFile(sid, file, (share) => setUploads((u) => ({ ...u, [key]: share }))));
      setUploads(({ [key]: _done, ...rest }) => rest);
    }
  };
  return (
    <div className="h-full space-y-3 overflow-y-auto p-3">
      <button type="button" onClick={() => picker.current?.click()} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); void add(e.dataTransfer.files); }}
        className={cn("flex w-full flex-col items-center gap-1 rounded-lg border border-dashed px-3 py-5 text-sm transition-colors", over ? "border-green bg-green/10" : "border-line hover:border-cyan/60")}>
        <UploadCloud size={20} className="text-cyan" />Drop files here, or choose them<span className="text-xs text-dim">Up to 500 MB each</span>
      </button>
      <input ref={picker} type="file" multiple hidden onChange={(e) => { void add(e.target.files); e.target.value = ""; }} />
      {Object.entries(uploads).map(([key, share]) => (
        <div key={key} className="text-sm"><div className="mb-1 truncate text-dim">Uploading {key.replace(/-\d+$/, "")}</div>
          <div role="progressbar" aria-valuenow={Math.round(share * 100)} aria-label="Upload" className="h-1.5 overflow-hidden rounded bg-line/60"><div className="h-full bg-green transition-[width]" style={{ width: `${share * 100}%` }} /></div></div>
      ))}
      <ul className="space-y-1.5">
        {detail?.files.map((f) => {
          const Icon = f.status === "triaging" ? Loader2 : iconFor(f);
          return (
            <li key={f.id}><button type="button" onClick={() => setOpenId(f.id)} className="glass flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left hover:border-cyan/60">
              <Icon size={18} className={cn("shrink-0 text-cyan", f.status === "triaging" && "animate-spin")} />
              <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium">{f.name}</span>
                <span className={cn("block truncate text-xs", f.status === "failed" ? "text-red" : "text-dim")}>
                  {f.status === "triaging" ? "Analysing" : f.status === "failed" ? f.triage?.errors?.[0] ?? "Analysis failed" : f.triage?.type}</span></span>
              <span className="shrink-0 text-xs tabular-nums text-dim">{bytes(f.size)}</span>
            </button></li>
          );
        })}
      </ul>
      <Modal open={!!opened} onClose={() => setOpenId(null)} title={opened?.name ?? ""} wide>
        {opened && <div className="grid gap-6 md:grid-cols-2 [&>*]:min-w-0"><Report file={opened} /><PreviewPane sid={sid} file={opened} /></div>}
      </Modal>
    </div>
  );
}
