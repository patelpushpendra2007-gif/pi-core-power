from __future__ import annotations

import asyncio
import logging
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from sqlalchemy import select

from ..agent.tools import hexdump, printable
from ..db import db as database
from ..models import File
from ..sandbox.base import SandboxError
from ..schemas import FileOut, UploadIn, UploadOut
from ..security import DB, OwnSession
from ..services import services
from ..storage import Upload, safe_filename

log = logging.getLogger("forge.files")
router = APIRouter(prefix="/api/sessions/{session_id}", tags=["files"])
# Only raster formats: an SVG or HTML file could run script on our origin.
IMAGES = {b"\x89PNG": "image/png", b"\xff\xd8\xff": "image/jpeg", b"GIF8": "image/gif", b"BM": "image/bmp"}


def _upload(session_id: str, upload_id: str) -> Upload:
    upload = services.storage.get(upload_id)
    if upload is None or upload.session_id != session_id:
        raise HTTPException(404, "Upload not found.")
    return upload


def _view(upload: Upload) -> UploadOut:
    return UploadOut(id=upload.id, chunk_bytes=upload.chunk_bytes, chunks=upload.chunks,
                     received=services.storage.received(upload))


@router.post("/uploads", status_code=201)
async def begin_upload(body: UploadIn, session: OwnSession) -> UploadOut:
    s = services.settings
    if body.size > s.max_upload_bytes:
        raise HTTPException(413, f"Files can be at most {s.max_upload_bytes // (1024 * 1024)} MB.")
    return _view(services.storage.begin(session.id, safe_filename(body.name), body.size, s.chunk_bytes))


@router.get("/uploads/{upload_id}")
async def upload_status(upload_id: str, session: OwnSession) -> UploadOut:
    """Which chunks arrived, so that an interrupted upload can continue."""
    return _view(_upload(session.id, upload_id))


@router.put("/uploads/{upload_id}/{index}", status_code=204)
async def put_chunk(upload_id: str, index: int, request: Request, session: OwnSession) -> None:
    upload = _upload(session.id, upload_id)
    if not 0 <= index < upload.chunks:
        raise HTTPException(422, "No such chunk.")
    expected, received = upload.expected(index), 0
    temp = services.storage.part(upload, index).with_suffix(".tmp")
    with temp.open("wb") as out:
        async for block in request.stream():
            received += len(block)
            if received > expected:
                break
            await asyncio.to_thread(out.write, block)
    if received != expected:
        temp.unlink(missing_ok=True)
        raise HTTPException(422, f"Chunk {index} must have {expected} bytes.")
    temp.replace(services.storage.part(upload, index))


@router.post("/uploads/{upload_id}/complete", status_code=201)
async def complete_upload(upload_id: str, session: OwnSession, db: DB) -> FileOut:
    upload = _upload(session.id, upload_id)
    if len(services.storage.received(upload)) != upload.chunks:
        raise HTTPException(409, "Some chunks are missing.")
    taken = set((await db.scalars(select(File.name).where(File.session_id == session.id))).all())
    name, n = upload.name, 1
    while name in taken:
        stem, dot, ext = upload.name.rpartition(".")
        name, n = (f"{stem}-{n}.{ext}" if dot else f"{upload.name}-{n}"), n + 1
    row = File(session_id=session.id, name=name, size=upload.size, sha256="")
    db.add(row)
    await db.flush()
    row.sha256 = await asyncio.to_thread(services.storage.finish, upload, row.id)
    await db.commit()
    services.spawn(triage(row.id))
    return FileOut.model_validate(row)


async def triage(file_id: str) -> None:
    """Copy the file into the sandbox and analyse it there."""
    async with database.session() as db:
        row = await db.get_one(File, file_id)
        sid = row.session_id
        try:
            await services.sandboxes.add_file(sid, services.storage.path(sid, row.id), row.name)
            row.triage, row.status = _clean(await services.sandboxes.triage(sid, row.name)), "ready"
            if row.triage["sha256"] != row.sha256:
                raise SandboxError("The copy in the sandbox does not match the upload.")
        except SandboxError as exc:
            row.triage, row.status = {"errors": [str(exc)]}, "failed"
        except Exception:
            log.exception("triage failed")
            row.triage, row.status = {"errors": ["Triage failed. The backend log has details."]}, "failed"
        await db.commit()
        await services.hub.publish(sid, {"type": "file", "file": FileOut.model_validate(row).model_dump(mode="json")})


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        return value.replace("\0", "")
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items()}
    return [_clean(v) for v in value] if isinstance(value, list) else value


async def _file(db: DB, session_id: str, file_id: str) -> File:
    row = await db.get(File, file_id)
    if row is None or row.session_id != session_id:
        raise HTTPException(404, "File not found.")
    return row


@router.get("/files/{file_id}/preview")
async def preview(file_id: str, session: OwnSession, db: DB, offset: Annotated[int, Query(ge=0)] = 0,
                  length: Annotated[int, Query(ge=16, le=65536)] = 4096) -> dict[str, Any]:
    row = await _file(db, session.id, file_id)
    with services.storage.path(session.id, row.id).open("rb") as fh:
        head = fh.read(512)
        fh.seek(offset)
        data = fh.read(length)
    image = next((mime for magic, mime in IMAGES.items() if head.startswith(magic)), None)
    is_text = printable(head)
    return {"kind": "image" if image else "text" if is_text else "binary", "size": row.size, "offset": offset,
            "hex": hexdump(data, offset), "text": data.decode("utf-8", "replace") if is_text else None}


@router.get("/files/{file_id}/image")
async def image(file_id: str, session: OwnSession, db: DB) -> Response:
    row = await _file(db, session.id, file_id)
    path = services.storage.path(session.id, row.id)
    with path.open("rb") as fh:
        head = fh.read(8)
    mime = next((m for magic, m in IMAGES.items() if head.startswith(magic)), None)
    if mime is None:
        raise HTTPException(415, "Not a previewable image.")
    return FileResponse(path, media_type=mime, headers={"Content-Security-Policy": "default-src 'none'; sandbox"})


@router.get("/files/{file_id}/download")
async def download(file_id: str, session: OwnSession, db: DB) -> FileResponse:
    row = await _file(db, session.id, file_id)
    return FileResponse(services.storage.path(session.id, row.id), media_type="application/octet-stream",
                        filename=row.name)
