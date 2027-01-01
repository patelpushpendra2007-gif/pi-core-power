"""FastAPI application exposing PCP 6.1 chat, streaming, memory consent, files, voice, and config endpoints."""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from pcp import __app_name__, __version__
from pcp.api.chat_learning import GUEST_MESSAGE, OWNER_MESSAGE, for_chat, install_chat_learning
from pcp.api.security import OWNER_COOKIE, SESSION_SECONDS, AccessPolicy, SecurityMiddleware, cookie_header
from pcp.api.tutor_sync import install_sync
from pcp.core.access import current_access
from pcp.core.language import list_supported_languages
from pcp.core.orchestrator import PCPOrchestrator
from pcp.core.types import Attachment, PCPResponse, TutorHint


class ChatRequest(BaseModel):
    message: str = Field(max_length=OWNER_MESSAGE)
    practice_choices: str | None = Field(default=None, max_length=10, pattern=r"^[ABC]{10}$")
    tutor_hint: TutorHint | None = None
    learn_topics: bool = False
    learn_chat: bool = False
    learn_facts: bool = False
    learn_base: bool = False
    base_only: bool = False
    session_id: str = "default"
    user_id: str = "default"
    preferred_language: str | None = None
    multi_agent: bool = True
    verify: bool | None = None
    skip_clarification: bool = False
    mode: Literal["critical", "balanced", "deep", "code", "browser", "ctf"] = "deep"
    extended_thinking: bool = False
    response_style: Literal["normal", "concise", "explanatory", "formal", "hinglish_peer"] = "normal"
    project_id: str | None = None
    attachments: list[Attachment] = Field(default_factory=list)


class ModelSwitchRequest(BaseModel):
    provider: str
    model: str | None = None
    persist: bool = True


class LoginRequest(BaseModel):
    token: str = Field(max_length=512)


class PresetRequest(BaseModel):
    preset: Literal["best", "balanced", "fast"]


class ToggleRequest(BaseModel):
    enabled: bool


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


class ScheduleCreateRequest(BaseModel):
    title: str = Field(max_length=120)
    prompt: str = Field(max_length=4000)
    schedule_type: Literal["one_off", "cron"]
    fire_time: str = ""
    cron_expression: str = ""


class ScheduleStateRequest(BaseModel):
    state: Literal["active", "paused"]


class SkillCreateRequest(BaseModel):
    name: str = Field(max_length=64)
    description: str = Field(max_length=1024)
    instructions: str = Field(max_length=48000)
    category: str = "custom"
    keywords: str = ""


MAX_UPLOAD_BYTES = 25 * 1024 * 1024
# Vercel refuses request bodies over 4.5 MB, and base64 adds a third.
MAX_INLINE_UPLOAD_BYTES = 3 * 1024 * 1024


def _scope_chat(req: ChatRequest) -> ChatRequest:
    """Give each visitor their own history and refuse the parts of chat that need the owner."""
    access = current_access()
    if access.owner:
        return req
    if req.attachments or req.project_id:
        raise HTTPException(status_code=403, detail="Attachments and projects are only available to the owner.")
    if len(req.message) > GUEST_MESSAGE:
        raise HTTPException(status_code=413, detail="Visitors can send up to 20,000 characters in a message.")
    guest = f"guest:{access.guest_id}"
    return req.model_copy(update={"user_id": guest, "session_id": f"{guest}:{req.session_id[:64]}"})


def _restore_attachments(req: ChatRequest, uploads_dir: Path) -> None:
    """Write back uploads that this server instance never saw (see Attachment.data_b64)."""
    root = uploads_dir.resolve()
    for att in req.attachments:
        if not att.data_b64:
            continue
        target = Path(att.path).resolve()
        if target.exists():
            continue
        if target.parent != root:
            raise HTTPException(status_code=400, detail="Attachment path is outside the uploads folder.")
        try:
            data = base64.b64decode(att.data_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(status_code=400, detail="Attachment data is not valid base64.") from exc
        if len(data) > MAX_INLINE_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Attachment is too large to resend.")
        root.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def _save_upload(file: UploadFile, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    try:
        with dest.open("wb") as out:
            while chunk := file.file.read(1024 * 1024):
                written += len(chunk)
                if written > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="Files can be up to 25 MB.")
                out.write(chunk)
    except HTTPException:
        dest.unlink(missing_ok=True)
        raise


def create_app(orchestrator: PCPOrchestrator | None = None) -> FastAPI:
    pcp_engine = orchestrator or PCPOrchestrator()

    def _uploads_dir() -> Path:
        return pcp_engine.config.resolve_path(pcp_engine.config.settings.system.uploads_dir)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
        scheduler_task: asyncio.Task[None] | None = None
        try:
            await pcp_engine.mcp.connect_all()
            poll_raw = os.getenv("PCP_SCHEDULER_POLL_SECONDS", "").strip()
            if not policy.hosted and poll_raw.isdigit() and int(poll_raw) >= 15:
                interval = int(poll_raw)

                async def _poll_schedules() -> None:
                    while True:
                        await asyncio.sleep(interval)
                        try:
                            await pcp_engine.run_due_schedules()
                        except Exception:
                            pass

                scheduler_task = asyncio.create_task(_poll_schedules())
            yield
        finally:
            if scheduler_task is not None:
                scheduler_task.cancel()
                try:
                    await scheduler_task
                except asyncio.CancelledError:
                    pass
            await pcp_engine.mcp.close()

    app = FastAPI(title=__app_name__, version=__version__, lifespan=lifespan)
    policy = AccessPolicy()
    # No CORS headers: the Web Studio is served from this origin, and no other site should call the API.
    app.add_middleware(SecurityMiddleware, policy=policy)
    app.state.pcp = pcp_engine
    install_sync(app, pcp_engine, policy)
    install_chat_learning(app, pcp_engine, policy)

    @app.post("/api/auth/login")
    async def login(req: LoginRequest) -> JSONResponse:
        if not policy.token:
            raise HTTPException(status_code=400, detail="The owner has not set PCP_ACCESS_TOKEN on this server.")
        if not policy.valid_token(req.token.strip()):
            raise HTTPException(status_code=401, detail="That access token is not correct.")
        cookie = cookie_header(OWNER_COOKIE, policy.make_session(), SESSION_SECONDS, policy.hosted)
        return JSONResponse({"owner": True}, headers={"set-cookie": cookie})

    @app.post("/api/auth/logout")
    async def logout() -> JSONResponse:
        return JSONResponse({"owner": False}, headers={"set-cookie": cookie_header(OWNER_COOKIE, "", 0, policy.hosted)})

    @app.get("/api/auth/status")
    async def auth_status() -> dict[str, Any]:
        practice = pcp_engine.skills.get("web-basics")
        enabled = bool(practice and practice.source == "built-in" and (current_access().owner or policy.guest_chat))
        return {
            "owner": current_access().owner,
            "local_practice": current_access().local and enabled,
            "practice_enabled": enabled,
            "tutor_sync": enabled and app.state.tutor_store is not None,
            "chat_learning": app.state.chat_store is not None and (current_access().owner or policy.guest_chat),
            "login_available": bool(policy.token),
            "guest_chat": policy.guest_chat,
            "hosted": policy.hosted,
        }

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
        return {"tools": pcp_engine.tools.available_tools()}

    @app.get("/api/skills")
    async def get_skills() -> dict[str, Any]:
        errors = pcp_engine.skills.errors if current_access().owner else []
        return {"skills": pcp_engine.skills.list(), "errors": errors}

    @app.get("/api/skills/{name}")
    async def get_skill(name: str) -> dict[str, Any]:
        skill = pcp_engine.skills.get(name)
        if skill is None:
            raise HTTPException(status_code=404, detail="Skill not found.")
        return {**skill.summary(True), "body": skill.body}

    @app.post("/api/skills/reload")
    async def reload_skills() -> dict[str, Any]:
        await asyncio.to_thread(pcp_engine.skills.reload)
        return await get_skills()

    @app.post("/api/skills/create")
    async def create_skill(req: SkillCreateRequest) -> dict[str, Any]:
        res, _ = await pcp_engine.tools.invoke(
            "save_skill",
            skill_name=req.name,
            description=req.description,
            instructions=req.instructions,
            category=req.category,
            keywords=req.keywords,
        )
        if not res.success:
            raise HTTPException(status_code=400, detail=res.error)
        return {"skill": res.data}

    @app.post("/api/skills/{name}")
    async def toggle_skill(name: str, req: ToggleRequest) -> dict[str, Any]:
        try:
            return {"skill": pcp_engine.skills.set_enabled(name, req.enabled)}
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/extensions")
    async def get_extensions() -> dict[str, Any]:
        pcp_engine.plugins.discover()
        return {"plugins": pcp_engine.plugins.list()}

    @app.post("/api/extensions/{name}")
    async def toggle_extension(name: str, req: ToggleRequest) -> dict[str, Any]:
        try:
            return {"plugin": pcp_engine.plugins.set_enabled(name, req.enabled)}
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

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

    @app.post("/api/config/preset")
    async def switch_preset(req: PresetRequest) -> dict[str, Any]:
        return {"switched": pcp_engine.brain.switch_preset(req.preset), "status": pcp_engine.brain.list_status()}

    @app.post("/api/config/models/{provider}/discover")
    async def discover_models(provider: str) -> dict[str, Any]:
        try:
            names = await pcp_engine.brain.discover_models(provider)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"{provider} did not return its model list.") from exc
        return {"models": names, "status": pcp_engine.brain.list_status()}

    @app.post("/api/chat")
    async def chat(req: ChatRequest, request: Request, response: Response) -> dict[str, Any]:
        req = _scope_chat(req)
        _restore_attachments(req, _uploads_dir())
        learner, cookie = for_chat(request, req, policy)
        if cookie:
            response.set_cookie(**cookie)
        try:
            resp = await pcp_engine.handle_message(
                text=req.message,
                chat_learner=learner,
                practice_choices=req.practice_choices,
                tutor_hint=req.tutor_hint,
                learn_topics=req.learn_topics,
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
    async def chat_stream(req: ChatRequest, request: Request) -> StreamingResponse:
        req = _scope_chat(req)
        _restore_attachments(req, _uploads_dir())
        learner, cookie = for_chat(request, req, policy)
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
                        chat_learner=learner,
                        practice_choices=req.practice_choices,
                        tutor_hint=req.tutor_hint,
                        learn_topics=req.learn_topics,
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

        stream = StreamingResponse(
            event_gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
        if cookie:
            stream.set_cookie(**cookie)
        return stream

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
        uploads_dir = _uploads_dir()
        safe_name = f"{str(uuid4())[:6]}_{Path(file.filename or 'upload.bin').name}"
        dest = uploads_dir / safe_name
        await asyncio.to_thread(_save_upload, file, dest)

        ext = dest.suffix.lower()
        kind = "image" if ext in {".png", ".jpg", ".jpeg", ".webp", ".gif"} else (
            "audio" if ext in {".mp3", ".wav", ".webm", ".ogg", ".m4a"} else "file"
        )
        attachment = Attachment(
            path=str(dest),
            kind=kind,  # type: ignore[arg-type]
            filename=file.filename or safe_name,
            mime_type=file.content_type or "",
        ).model_dump()
        size = dest.stat().st_size
        if os.environ.get("VERCEL") and size <= MAX_INLINE_UPLOAD_BYTES:
            attachment["data_b64"] = base64.b64encode(dest.read_bytes()).decode("ascii")
        return {"attachment": attachment}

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
        dest = uploads_dir / f"voice_{str(uuid4())[:6]}_{Path(file.filename or 'audio.webm').name}"
        await asyncio.to_thread(_save_upload, file, dest)
        lang_arg = None if language == "auto" else language
        res, _ = await pcp_engine.tools.invoke("voice_stt", audio_path=str(dest), language=lang_arg)
        if not res.success:
            raise HTTPException(status_code=400, detail=res.error)
        return {"transcript": res.text, "data": res.data}

    @app.get("/api/capabilities")
    async def capabilities() -> dict[str, Any]:
        import importlib.util
        import shutil

        tool_names = set(pcp_engine.tools.tool_names())
        available_names = {t["name"] for t in pcp_engine.tools.available_tools()}
        playwright_ok = importlib.util.find_spec("playwright") is not None
        gh_ok = shutil.which("gh") is not None
        mcp_servers = pcp_engine.mcp.status().get("servers", [])
        skills_list = pcp_engine.skills.list()
        owner_mode = current_access().owner
        schedule_count = len(pcp_engine.scheduler.list()) if owner_mode else 0
        return {
            "active_provider": pcp_engine.brain.active_provider_name,
            "active_model": pcp_engine.brain.active_model_name,
            "total_tools": len(tool_names),
            "available_tools": len(available_names),
            "skills_count": len(skills_list),
            "enabled_skills_count": sum(1 for s in skills_list if s.get("enabled")),
            "scheduled_tasks_count": schedule_count,
            "mcp_connected": sum(1 for s in mcp_servers if s.get("connected")),
            "pillars": [
                {
                    "name": "Software Engineering & Architecture",
                    "ready": {"read_file", "write_file", "patch_file", "workspace_terminal"}.issubset(tool_names),
                    "detail": "Multi-step Coding Agent, diffs, /init /review /fix /test /compact.",
                },
                {
                    "name": "Debugging, Testing & Web Audits",
                    "ready": "python_sandbox" in tool_names and "browser_audit" in tool_names,
                    "detail": f"Python sandbox, CTF helpers, and read-only browser_audit ({'Playwright ready' if playwright_ok else 'install .[practice]'}).",
                },
                {
                    "name": "Web Research & Live Docs",
                    "ready": {"web_search", "web_read"}.issubset(tool_names),
                    "detail": "Live search, direct URL reading, citations, and verification engine.",
                },
                {
                    "name": "Browser Automation & UI Testing",
                    "ready": "browser_open" in tool_names and playwright_ok,
                    "detail": f"browser_open/interact/screenshot/audit/close ({'Playwright installed' if playwright_ok else 'optional .[practice] missing'}).",
                },
                {
                    "name": "Visual Creation & Interactive Artifacts",
                    "ready": "image_understand" in tool_names,
                    "detail": "Sandboxed HTML/JS preview, Mermaid, KaTeX, versioned artifacts, image tools.",
                },
                {
                    "name": "Multi-Agent Parallelism",
                    "ready": "spawn_subagents" in tool_names and pcp_engine.config.settings.multi_agent.enabled,
                    "detail": "Parallel Researcher execution + spawn_subagents (up to 4 concurrent subtasks).",
                },
                {
                    "name": "Automation, Skills & Scheduling",
                    "ready": {"schedule_task", "save_skill"}.issubset(tool_names),
                    "detail": f"SQLite scheduler (one-off + cron, {schedule_count} saved) and custom SKILL.md creator.",
                },
                {
                    "name": "GitHub & Multi-Model Ecosystem",
                    "ready": gh_ok or pcp_engine.brain.has_configured_provider(),
                    "detail": f"gh CLI: {'available' if gh_ok else 'not installed'} | Provider: {pcp_engine.brain.active_provider_name or 'unconfigured'} ({pcp_engine.brain.active_model_name or 'none'}).",
                },
            ],
        }

    @app.get("/api/schedules")
    async def list_schedules(state: str | None = None) -> dict[str, Any]:
        return {"tasks": pcp_engine.scheduler.list(state=state)}

    @app.post("/api/schedules")
    async def create_schedule(req: ScheduleCreateRequest) -> dict[str, Any]:
        try:
            task = pcp_engine.scheduler.create(
                title=req.title,
                prompt=req.prompt,
                schedule_type=req.schedule_type,
                fire_time=req.fire_time,
                cron_expression=req.cron_expression,
            )
            return {"task": task}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/schedules/run-due")
    async def run_due_schedules() -> dict[str, Any]:
        executed = await pcp_engine.run_due_schedules()
        return {"executed": executed, "count": len(executed)}

    @app.post("/api/schedules/{task_id}/state")
    async def update_schedule_state(task_id: str, req: ScheduleStateRequest) -> dict[str, Any]:
        try:
            return {"task": pcp_engine.scheduler.set_state(task_id, req.state)}
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.delete("/api/schedules/{task_id}")
    async def delete_schedule(task_id: str) -> dict[str, Any]:
        if not pcp_engine.scheduler.delete(task_id):
            raise HTTPException(status_code=404, detail="Scheduled task not found.")
        return {"deleted": True, "id": task_id}

    return app


def _sse_event(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
