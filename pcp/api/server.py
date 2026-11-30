"""FastAPI application exposing PCP 6.1 chat, streaming, memory consent, files, voice, and config endpoints."""

from __future__ import annotations

import asyncio
import json
import shutil
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from pcp import __app_name__, __version__
from pcp.core.language import list_supported_languages
from pcp.core.orchestrator import PCPOrchestrator
from pcp.core.types import Attachment, PCPResponse


class ChatRequest(BaseModel):
    message: str
    session_id: str = "default"
    user_id: str = "default"
    preferred_language: str | None = None
    multi_agent: bool = False
    verify: bool | None = None
    skip_clarification: bool = False
    mode: Literal["critical", "balanced", "deep"] = "balanced"
    extended_thinking: bool = False
    response_style: Literal["normal", "concise", "explanatory", "formal", "hinglish_peer"] = "normal"
    project_id: str | None = None
    attachments: list[Attachment] = Field(default_factory=list)


class ModelSwitchRequest(BaseModel):
    provider: str
    model: str | None = None
    persist: bool = True


class MemorySaveRequest(BaseModel):
    user_id: str = "default"
    content: str
    category: str = "preference"


class MemoryConsentRequest(BaseModel):
    proposal_id: str
    approved: bool


class TTSRequest(BaseModel):
    text: str
    language: str = "en"
    voice: str = ""


class WorkspaceWriteRequest(BaseModel):
    path: str
    content: str


class WorkspacePatchRequest(BaseModel):
    path: str
    old_text: str
    new_text: str


class TerminalRequest(BaseModel):
    command: str


class TerminalApprovalRequest(BaseModel):
    approved: bool


class ProjectMemoryRequest(BaseModel):
    content: str
    category: str = "project_context"


class ProjectCreateRequest(BaseModel):
    name: str
    instructions: str = ""


class ProjectInstructionsRequest(BaseModel):
    instructions: str


class FixDecisionRequest(BaseModel):
    approved: bool


class CompactRequest(BaseModel):
    session_id: str = "default"
    user_id: str = "default"
    language: str = "en"


def create_app(orchestrator: PCPOrchestrator | None = None) -> FastAPI:
    pcp_engine = orchestrator or PCPOrchestrator()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
        try:
            await pcp_engine.mcp.connect_all()
            yield
        finally:
            await pcp_engine.mcp.close()

    app = FastAPI(title=__app_name__, version=__version__, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.pcp = pcp_engine

    web_dir = pcp_engine.config.root_dir / "web"
    if web_dir.exists():
        app.mount("/static", StaticFiles(directory=str(web_dir)), name="static")

    @app.get("/", response_class=HTMLResponse)
    async def index() -> HTMLResponse:
        index_file = web_dir / "index.html"
        if index_file.exists():
            return HTMLResponse(index_file.read_text(encoding="utf-8"))
        return HTMLResponse(f"<h1>{__app_name__}</h1><p>API running. Visit <a href='/docs'>/docs</a>.</p>")

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "name": __app_name__,
            "version": __version__,
            "models": pcp_engine.brain.list_status(),
            "tools_count": len(pcp_engine.tools.tool_names()),
            "languages_count": len(list_supported_languages()),
        }

    @app.get("/api/languages")
    async def get_languages() -> dict[str, Any]:
        return {
            "languages": [
                {
                    "code": lang.code,
                    "name": lang.name,
                    "native_name": lang.native_name,
                    "script": lang.script,
                    "tts_voice": lang.tts_voice,
                }
                for lang in list_supported_languages()
            ]
        }

    @app.get("/api/tools")
    async def get_tools() -> dict[str, Any]:
        return {"tools": pcp_engine.tools.list_tools()}

    @app.get("/api/config/model")
    async def get_model_config() -> dict[str, Any]:
        return pcp_engine.brain.list_status()

    @app.post("/api/config/model")
    async def switch_model(req: ModelSwitchRequest) -> dict[str, Any]:
        try:
            switched = pcp_engine.brain.switch_model(req.provider, req.model, persist=req.persist)
            return {"switched": switched, "status": pcp_engine.brain.list_status()}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/chat")
    async def chat(req: ChatRequest) -> dict[str, Any]:
        try:
            resp = await pcp_engine.handle_message(
                text=req.message,
                session_id=req.session_id,
                user_id=req.user_id,
                attachments=req.attachments,
                preferred_language=req.preferred_language,
                force_multi_agent=req.multi_agent,
                force_verify=req.verify,
                skip_clarification=req.skip_clarification,
                mode=req.mode,
                extended_thinking=req.extended_thinking,
                response_style=req.response_style,
                project_id=req.project_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return resp.model_dump()

    @app.post("/api/chat/stream")
    async def chat_stream(req: ChatRequest) -> StreamingResponse:
        if req.project_id:
            try:
                pcp_engine.projects.get_project(req.project_id)
            except ValueError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc

        async def event_gen():
            yield _sse_event({"event": "status", "stage": "Starting", "mode": req.mode})
            events: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
            response: PCPResponse | None = None

            async def on_token(token: str) -> None:
                await events.put({"event": "delta", "text": token})

            async def on_agent_event(event: dict[str, Any]) -> None:
                await events.put(event)

            async def run_chat() -> None:
                nonlocal response
                approval_callback_token = pcp_engine.command_executor.set_approval_event_callback(on_agent_event)
                mcp_approval_token = pcp_engine.mcp.set_approval_callback(on_agent_event)
                try:
                    response = await pcp_engine.handle_message(
                        text=req.message,
                        session_id=req.session_id,
                        user_id=req.user_id,
                        attachments=req.attachments,
                        preferred_language=req.preferred_language,
                        force_multi_agent=req.multi_agent,
                        force_verify=req.verify,
                        skip_clarification=req.skip_clarification,
                        mode=req.mode,
                        extended_thinking=req.extended_thinking,
                        response_style=req.response_style,
                        project_id=req.project_id,
                        on_token=on_token,
                        on_event=on_agent_event,
                    )
                except Exception as exc:
                    await events.put({"event": "error", "message": str(exc)})
                finally:
                    pcp_engine.command_executor.reset_approval_event_callback(approval_callback_token)
                    pcp_engine.mcp.reset_approval_callback(mcp_approval_token)
                    await events.put(None)

            task = asyncio.create_task(run_chat())
            try:
                while True:
                    event = await events.get()
                    if event is None:
                        break
                    yield _sse_event(event)
                await task
                if response is not None:
                    yield _sse_event({"event": "complete", "response": response.model_dump()})
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

        return StreamingResponse(
            event_gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/workspace/files")
    async def workspace_files(path: str = ".") -> dict[str, Any]:
        try:
            files = await asyncio.to_thread(pcp_engine.workspace.list_files, path)
            return {"files": files, "root": str(pcp_engine.workspace.root)}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/workspace/file")
    async def workspace_read_file(path: str) -> dict[str, Any]:
        try:
            return await asyncio.to_thread(pcp_engine.workspace.read_file, path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(status_code=404, detail="Workspace file could not be read.") from exc

    @app.get("/api/workspace/search")
    async def workspace_search(q: str, path: str = ".", limit: int = 100) -> dict[str, Any]:
        try:
            results = await asyncio.to_thread(pcp_engine.workspace.search_code, q, path, limit)
            return {"results": results}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.put("/api/workspace/file")
    async def workspace_write_file(req: WorkspaceWriteRequest) -> dict[str, Any]:
        try:
            return await asyncio.to_thread(pcp_engine.workspace.write_file, req.path, req.content)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"Workspace file could not be written: {exc}") from exc

    @app.patch("/api/workspace/file")
    async def workspace_patch_file(req: WorkspacePatchRequest) -> dict[str, Any]:
        try:
            return await asyncio.to_thread(
                pcp_engine.workspace.patch_file,
                req.path,
                req.old_text,
                req.new_text,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"Workspace file could not be patched: {exc}") from exc

    @app.get("/api/workspace/rules")
    async def workspace_read_rules() -> dict[str, Any]:
        try:
            path = pcp_engine.workspace.resolve("PCP_RULES.md")
            if not path.exists():
                return {"content": ""}
            return await asyncio.to_thread(pcp_engine.workspace.read_file, "PCP_RULES.md")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.put("/api/workspace/rules")
    async def workspace_write_rules(req: WorkspaceWriteRequest) -> dict[str, Any]:
        if req.path.casefold() not in {"pcp_rules.md", ".\\pcp_rules.md", "./pcp_rules.md"}:
            raise HTTPException(status_code=400, detail="Workspace rules must be saved as PCP_RULES.md.")
        try:
            result = await asyncio.to_thread(
                pcp_engine.workspace.write_file,
                "PCP_RULES.md",
                req.content,
            )
            return result
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/workspace/memory")
    async def workspace_memory() -> dict[str, Any]:
        memories = await asyncio.to_thread(
            pcp_engine.memory.long_term.list_memories,
            pcp_engine.workspace_memory_id,
        )
        return {"memories": [memory.model_dump() for memory in memories]}

    @app.post("/api/workspace/memory")
    async def save_workspace_memory(req: ProjectMemoryRequest) -> dict[str, Any]:
        if not req.content.strip():
            raise HTTPException(status_code=400, detail="Project memory content cannot be empty.")
        item = await asyncio.to_thread(
            pcp_engine.memory.long_term.save_memory,
            pcp_engine.workspace_memory_id,
            req.content.strip(),
            req.category,
            "explicit",
        )
        return {"memory": item.model_dump()}

    @app.post("/api/workspace/terminal")
    async def workspace_terminal(req: TerminalRequest) -> dict[str, Any]:
        try:
            return await pcp_engine.command_executor.execute(req.command)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/workspace/terminal/{approval_id}")
    async def workspace_terminal_approval(
        approval_id: str,
        req: TerminalApprovalRequest,
    ) -> dict[str, Any]:
        try:
            return await pcp_engine.command_executor.decide(approval_id, req.approved)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/projects")
    async def list_projects() -> dict[str, Any]:
        return {"projects": pcp_engine.projects.list_projects()}

    @app.post("/api/projects")
    async def create_project(req: ProjectCreateRequest) -> dict[str, Any]:
        try:
            return {"project": pcp_engine.projects.create_project(req.name, req.instructions)}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.patch("/api/projects/{project_id}")
    async def update_project(project_id: str, req: ProjectInstructionsRequest) -> dict[str, Any]:
        try:
            return {"project": pcp_engine.projects.update_instructions(project_id, req.instructions)}
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.delete("/api/projects/{project_id}")
    async def delete_project(project_id: str) -> dict[str, Any]:
        try:
            pcp_engine.projects.delete_project(project_id)
            return {"deleted": True, "project_id": project_id}
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/projects/{project_id}/files")
    async def upload_project_file(project_id: str, file: UploadFile = File(...)) -> dict[str, Any]:
        content = await file.read(10 * 1024 * 1024 + 1)
        try:
            return await asyncio.to_thread(
                pcp_engine.projects.ingest_file,
                project_id,
                file.filename or "",
                content,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (OSError, RuntimeError) as exc:
            raise HTTPException(status_code=500, detail=f"Project file indexing failed: {exc}") from exc

    @app.get("/api/mcp")
    async def mcp_status() -> dict[str, Any]:
        return pcp_engine.mcp.status()

    @app.post("/api/mcp/approvals/{approval_id}")
    async def resolve_mcp_approval(approval_id: str, req: FixDecisionRequest) -> dict[str, Any]:
        try:
            return await pcp_engine.mcp.decide_approval(approval_id, req.approved)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/code/init")
    async def code_init() -> dict[str, Any]:
        try:
            return await asyncio.to_thread(pcp_engine.code_workflows.initialize_workspace)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/code/review")
    async def code_review() -> dict[str, Any]:
        try:
            return await pcp_engine.code_workflows.review_changes()
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/code/fix")
    async def code_fix(req: ProjectMemoryRequest) -> dict[str, Any]:
        try:
            return await pcp_engine.code_workflows.propose_fix(req.content)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @app.post("/api/code/fix/{approval_id}")
    async def code_fix_decision(approval_id: str, req: FixDecisionRequest) -> dict[str, Any]:
        try:
            return await asyncio.to_thread(
                pcp_engine.code_workflows.decide_fix,
                approval_id,
                req.approved,
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/code/test")
    async def code_test() -> dict[str, Any]:
        try:
            return await pcp_engine.code_workflows.run_tests()
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/code/compact")
    async def code_compact(req: CompactRequest) -> dict[str, Any]:
        try:
            return await pcp_engine.compact_session(req.session_id, req.user_id, req.language)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/memory")
    async def list_memories(user_id: str = "default") -> dict[str, Any]:
        items = pcp_engine.memory.long_term.list_memories(user_id=user_id)
        pending = pcp_engine.memory.long_term.list_pending_proposals(user_id=user_id)
        return {
            "memories": [m.model_dump() for m in items],
            "pending_proposals": [p.model_dump() for p in pending],
        }

    @app.post("/api/memory")
    async def save_memory(req: MemorySaveRequest) -> dict[str, Any]:
        item = pcp_engine.memory.long_term.save_memory(
            user_id=req.user_id,
            content=req.content,
            category=req.category,
            consent_type="explicit",
        )
        return {"memory": item.model_dump()}

    @app.post("/api/memory/consent")
    async def resolve_memory_consent(req: MemoryConsentRequest) -> dict[str, Any]:
        if req.approved:
            saved = pcp_engine.memory.long_term.approve_proposal(req.proposal_id)
            if saved is None:
                raise HTTPException(status_code=404, detail="Pending proposal not found.")
            return {"status": "approved", "memory": saved.model_dump()}
        ok = pcp_engine.memory.long_term.reject_proposal(req.proposal_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Pending proposal not found.")
        return {"status": "rejected"}

    @app.delete("/api/memory/{memory_id}")
    async def delete_memory(memory_id: str) -> dict[str, Any]:
        ok = pcp_engine.memory.long_term.delete_memory(memory_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Memory item not found.")
        return {"deleted": True, "id": memory_id}

    @app.post("/api/files/upload")
    async def upload_file(file: UploadFile = File(...)) -> dict[str, Any]:
        uploads_dir = pcp_engine.config.resolve_path(pcp_engine.config.settings.system.uploads_dir)
        uploads_dir.mkdir(parents=True, exist_ok=True)
        safe_name = f"{str(uuid4())[:6]}_{Path(file.filename or 'upload.bin').name}"
        dest = uploads_dir / safe_name
        with dest.open("wb") as out:
            shutil.copyfileobj(file.file, out)

        ext = dest.suffix.lower()
        kind = "image" if ext in {".png", ".jpg", ".jpeg", ".webp", ".gif"} else (
            "audio" if ext in {".mp3", ".wav", ".webm", ".ogg", ".m4a"} else "file"
        )
        return {
            "attachment": Attachment(
                path=str(dest),
                kind=kind,  # type: ignore[arg-type]
                filename=file.filename or safe_name,
                mime_type=file.content_type or "",
            ).model_dump()
        }

    @app.get("/api/outputs/file")
    async def download_output_file(path: str) -> FileResponse:
        target = Path(path).resolve()
        outputs_root = pcp_engine.config.resolve_path(pcp_engine.config.settings.system.outputs_dir).resolve()
        try:
            target.relative_to(outputs_root)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail="Access outside outputs directory denied.") from exc
        if not target.exists():
            raise HTTPException(status_code=404, detail="Artifact not found.")
        return FileResponse(str(target), filename=target.name)

    @app.post("/api/voice/speak")
    async def voice_speak(req: TTSRequest) -> dict[str, Any]:
        res, _ = await pcp_engine.tools.invoke("voice_tts", text=req.text, language=req.language, voice=req.voice)
        if not res.success:
            raise HTTPException(status_code=400, detail=res.error)
        return {"path": res.data["path"], "url": f"/api/outputs/file?path={res.data['path']}", "voice": res.data.get("voice")}

    @app.post("/api/voice/transcribe")
    async def voice_transcribe(file: UploadFile = File(...), language: str = Form("auto")) -> dict[str, Any]:
        uploads_dir = pcp_engine.config.resolve_path(pcp_engine.config.settings.system.uploads_dir)
        uploads_dir.mkdir(parents=True, exist_ok=True)
        dest = uploads_dir / f"voice_{str(uuid4())[:6]}_{Path(file.filename or 'audio.webm').name}"
        with dest.open("wb") as out:
            shutil.copyfileobj(file.file, out)
        lang_arg = None if language == "auto" else language
        res, _ = await pcp_engine.tools.invoke("voice_stt", audio_path=str(dest), language=lang_arg)
        if not res.success:
            raise HTTPException(status_code=400, detail=res.error)
        return {"transcript": res.text, "data": res.data}

    return app


def _sse_event(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
