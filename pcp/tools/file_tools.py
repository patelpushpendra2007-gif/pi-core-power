"""Multi-format File Reader & Writer (PDF, DOCX, XLSX, CSV, Images, JSON, Markdown, TXT)."""

from __future__ import annotations

import csv
import json
import os
import re
from pathlib import Path
from typing import Any


from pcp.config.loader import PCPConfig
from pcp.tools.base import BaseTool, ToolResult


class _FileAccessError(ValueError):
    pass


def _resolve_allowed_path(config: PCPConfig, raw_path: str, for_write: bool = False) -> Path:
    """Resolve path and verify it stays inside project workspace, uploads, or outputs."""
    if not raw_path or not raw_path.strip():
        raise _FileAccessError("File path cannot be empty.")

    candidate = Path(raw_path.strip())
    if not candidate.is_absolute():
        base = config.resolve_path(config.settings.system.outputs_dir) / "files" if for_write else config.root_dir
        target = (base / candidate).resolve()
    else:
        target = candidate.resolve()

    if any(part.casefold().startswith(".env") for part in target.parts):
        raise _FileAccessError("Access denied: environment files are protected.")

    if os.name != "nt" and re.match(r"[A-Za-z]:[\\/]", str(raw_path)):
        raise _FileAccessError("Access denied: that is a Windows path and this computer does not use them.")

    allowed_roots = [
        config.root_dir.resolve(),
        config.resolve_path(config.settings.system.uploads_dir),
        config.resolve_path(config.settings.system.outputs_dir),
        config.resolve_path(config.settings.system.data_dir),
    ]
    if not any(_is_within(target, root) for root in allowed_roots):
        raise _FileAccessError(
            f"Access denied outside workspace directories: '{target}'. Place files inside project, uploads/, or outputs/."
        )
    if for_write:
        target.parent.mkdir(parents=True, exist_ok=True)
    return target


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


class FileReaderTool(BaseTool):
    """Read and extract structured content from PDF, DOCX, XLSX, CSV, Images, and text files."""

    name = "file_reader"
    category = "file"
    description = "Read PDF, DOCX, XLSX, CSV, Image metadata, JSON, Markdown, or TXT files."
    parameters_schema = {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Path to file to read"},
            "max_chars": {"type": "integer", "default": 15000},
        },
        "required": ["path"],
    }

    def __init__(self, config: PCPConfig) -> None:
        self.config = config

    async def execute(self, path: str = "", max_chars: int = 15000, **_: Any) -> ToolResult:
        try:
            target = _resolve_allowed_path(self.config, path, for_write=False)
        except _FileAccessError as exc:
            return ToolResult(success=False, error=str(exc))

        if not target.exists() or not target.is_file():
            return ToolResult(success=False, error=f"File not found: '{target}'.")

        ext = target.suffix.lower()
        try:
            if ext == ".pdf":
                return self._read_pdf(target, max_chars)
            if ext == ".docx":
                return self._read_docx(target, max_chars)
            if ext == ".xlsx":
                return self._read_xlsx(target, max_chars)
            if ext == ".csv":
                return self._read_csv(target, max_chars)
            if ext in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}:
                return self._read_image_info(target)
            text = target.read_text(encoding="utf-8", errors="replace")[:max_chars]
            return ToolResult(
                success=True,
                text=text,
                data={"path": str(target), "extension": ext, "chars": len(text)},
            )
        except ImportError:
            return ToolResult(
                success=False,
                error=f"'{target.name}' is a {ext} file, which this deployment cannot read. Text and code files work.",
            )
        except Exception as exc:
            return ToolResult(success=False, error=f"Failed reading '{target.name}': {exc}")

    @staticmethod
    def _read_pdf(path: Path, max_chars: int) -> ToolResult:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        pages_text: list[str] = []
        for idx, page in enumerate(reader.pages, start=1):
            extracted = (page.extract_text() or "").strip()
            if extracted:
                pages_text.append(f"--- Page {idx} ---\n{extracted}")
        joined = "\n\n".join(pages_text)[:max_chars]
        return ToolResult(
            success=True,
            text=joined or "(PDF contained no extractable text)",
            data={"path": str(path), "page_count": len(reader.pages)},
        )

    @staticmethod
    def _read_docx(path: Path, max_chars: int) -> ToolResult:
        from docx import Document as DocxDocument

        doc = DocxDocument(str(path))
        parts = [p.text for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                parts.append(" | ".join(cell.text.strip() for cell in row.cells))
        joined = "\n".join(parts)[:max_chars]
        return ToolResult(
            success=True,
            text=joined or "(DOCX document is empty)",
            data={"path": str(path), "paragraphs": len(doc.paragraphs), "tables": len(doc.tables)},
        )

    @staticmethod
    def _read_xlsx(path: Path, max_chars: int) -> ToolResult:
        import openpyxl

        wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
        sheets_summary: list[str] = []
        sheet_data: dict[str, list[list[Any]]] = {}
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows_out: list[list[Any]] = []
            lines: list[str] = [f"### Sheet: {sheet_name}"]
            for idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
                vals = ["" if v is None else v for v in row]
                if any(v != "" for v in vals):
                    rows_out.append(vals)
                    if idx <= 50:
                        lines.append(" | ".join(str(v) for v in vals))
            sheet_data[sheet_name] = rows_out[:200]
            sheets_summary.append("\n".join(lines))
        wb.close()
        joined = "\n\n".join(sheets_summary)[:max_chars]
        return ToolResult(
            success=True,
            text=joined or "(XLSX workbook is empty)",
            data={"path": str(path), "sheets": wb.sheetnames, "preview": sheet_data},
        )

    @staticmethod
    def _read_csv(path: Path, max_chars: int) -> ToolResult:
        with path.open("r", encoding="utf-8", errors="replace", newline="") as fh:
            rows = list(csv.reader(fh))
        lines = [" | ".join(r) for r in rows[:100]]
        joined = "\n".join(lines)[:max_chars]
        return ToolResult(
            success=True,
            text=joined or "(CSV file is empty)",
            data={"path": str(path), "row_count": len(rows), "headers": rows[0] if rows else []},
        )

    @staticmethod
    def _read_image_info(path: Path) -> ToolResult:
        from PIL import Image

        with Image.open(path) as img:
            info = {
                "path": str(path),
                "format": img.format,
                "mode": img.mode,
                "width": img.width,
                "height": img.height,
            }
        return ToolResult(
            success=True,
            text=f"Image '{path.name}': {info['width']}x{info['height']} ({info['format']}, mode={info['mode']})",
            data=info,
        )


class FileWriterTool(BaseTool):
    """Write structured content to PDF, DOCX, XLSX, CSV, PNG/JPG, JSON, Markdown, or TXT."""

    name = "file_writer"
    category = "file"
    description = "Create or export files in PDF, DOCX, XLSX, CSV, JSON, Markdown, TXT, or resized/converted images."
    parameters_schema = {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Destination file path (relative paths save under outputs/files/)"},
            "content": {"type": "string", "description": "Text content (for TXT/MD/PDF/DOCX) or JSON string"},
            "rows": {"type": "array", "description": "Tabular rows (list of lists or dicts) for CSV/XLSX"},
            "title": {"type": "string", "description": "Optional document title for PDF/DOCX"},
            "source_image": {"type": "string", "description": "Optional source image path to resize/convert"},
            "width": {"type": "integer", "description": "Optional target width for image conversion"},
            "height": {"type": "integer", "description": "Optional target height for image conversion"},
        },
        "required": ["path"],
    }

    def __init__(self, config: PCPConfig) -> None:
        self.config = config

    async def execute(
        self,
        path: str = "",
        content: str = "",
        rows: list[Any] | None = None,
        title: str = "",
        source_image: str = "",
        width: int | None = None,
        height: int | None = None,
        **_: Any,
    ) -> ToolResult:
        try:
            target = _resolve_allowed_path(self.config, path, for_write=True)
        except _FileAccessError as exc:
            return ToolResult(success=False, error=str(exc))

        ext = target.suffix.lower()
        try:
            if ext == ".pdf":
                self._write_pdf(target, content=content, title=title)
            elif ext == ".docx":
                self._write_docx(target, content=content, title=title)
            elif ext == ".xlsx":
                self._write_xlsx(target, rows=rows, content=content, sheet_title=title or "Sheet1")
            elif ext == ".csv":
                self._write_csv(target, rows=rows, content=content)
            elif ext in {".png", ".jpg", ".jpeg", ".webp"}:
                src = _resolve_allowed_path(self.config, source_image, for_write=False) if source_image else None
                self._write_image(target, source=src, width=width, height=height)
            elif ext == ".json":
                if isinstance(rows, list) and not content:
                    target.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
                else:
                    try:
                        parsed = json.loads(content)
                        target.write_text(json.dumps(parsed, indent=2, ensure_ascii=False), encoding="utf-8")
                    except Exception:
                        target.write_text(content, encoding="utf-8")
            else:
                target.write_text(content, encoding="utf-8")

            return ToolResult(
                success=True,
                text=f"Successfully wrote '{target.name}' at {target}",
                data={"path": str(target), "size_bytes": target.stat().st_size},
                artifacts=[str(target)],
            )
        except Exception as exc:
            return ToolResult(success=False, error=f"Failed writing '{target.name}': {exc}")

    @staticmethod
    def _write_pdf(path: Path, content: str, title: str = "") -> None:
        from fpdf import FPDF

        pdf = FPDF()
        pdf.set_auto_page_break(auto=True, margin=15)
        pdf.add_page()

        # Attempt Unicode TTF font on Windows/Linux so Hindi/UTF-8 works smoothly
        unicode_font = None
        for candidate in (
            Path("C:/Windows/Fonts/Nirmala.ttf"),
            Path("C:/Windows/Fonts/segoeui.ttf"),
            Path("C:/Windows/Fonts/arial.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        ):
            if candidate.exists():
                unicode_font = candidate
                break

        if unicode_font:
            pdf.add_font("PCPUnicode", "", str(unicode_font))
            font_name = "PCPUnicode"
            safe_title = title
            safe_body = content
        else:
            font_name = "Helvetica"
            safe_title = title.encode("latin-1", "replace").decode("latin-1")
            safe_body = content.encode("latin-1", "replace").decode("latin-1")

        if safe_title:
            pdf.set_font(font_name, size=16)
            pdf.multi_cell(0, 9, safe_title)
            pdf.ln(3)

        pdf.set_font(font_name, size=11)
        for para in safe_body.splitlines():
            pdf.multi_cell(0, 6.5, para or " ")
        pdf.output(str(path))

    @staticmethod
    def _write_docx(path: Path, content: str, title: str = "") -> None:
        from docx import Document as DocxDocument

        doc = DocxDocument()
        if title:
            doc.add_heading(title, level=1)
        for line in content.splitlines():
            stripped = line.strip()
            if stripped.startswith("## "):
                doc.add_heading(stripped[3:], level=2)
            elif stripped.startswith("# "):
                doc.add_heading(stripped[2:], level=1)
            elif stripped.startswith("- ") or stripped.startswith("* "):
                doc.add_paragraph(stripped[2:], style="List Bullet")
            else:
                doc.add_paragraph(line)
        doc.save(str(path))

    @staticmethod
    def _write_xlsx(path: Path, rows: list[Any] | None, content: str, sheet_title: str) -> None:
        import openpyxl

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = sheet_title[:31]
        norm_rows = _normalize_rows(rows, content)
        for r in norm_rows:
            ws.append(r)
        wb.save(str(path))

    @staticmethod
    def _write_csv(path: Path, rows: list[Any] | None, content: str) -> None:
        norm_rows = _normalize_rows(rows, content)
        with path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerows(norm_rows)

    @staticmethod
    def _write_image(path: Path, source: Path | None, width: int | None, height: int | None) -> None:
        from PIL import Image, ImageOps

        if source and source.exists():
            with Image.open(source) as img:
                out_img = img.copy()
                if width and height:
                    out_img = out_img.resize((width, height))
                elif width or height:
                    w = width or int(out_img.width * (height / out_img.height))  # type: ignore[operator]
                    h = height or int(out_img.height * (width / out_img.width))  # type: ignore[operator]
                    out_img = ImageOps.contain(out_img, (w, h))
                if path.suffix.lower() in {".jpg", ".jpeg"} and out_img.mode in {"RGBA", "P"}:
                    out_img = out_img.convert("RGB")
                out_img.save(str(path))
        else:
            img = Image.new("RGB", (width or 512, height or 512), color=(24, 32, 48))
            img.save(str(path))


def _normalize_rows(rows: list[Any] | None, content: str) -> list[list[Any]]:
    if rows:
        if isinstance(rows[0], dict):
            headers = list(rows[0].keys())
            out: list[list[Any]] = [headers]
            for item in rows:
                out.append([item.get(h, "") for h in headers])
            return out
        return [list(r) if isinstance(r, (list, tuple)) else [r] for r in rows]

    if content.strip():
        try:
            parsed = json.loads(content)
            if isinstance(parsed, list):
                return _normalize_rows(parsed, "")
        except Exception:
            pass
        return [[cell.strip() for cell in line.split(",")] for line in content.splitlines() if line.strip()]
    return []
