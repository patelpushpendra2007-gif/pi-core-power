"""Automation tools: persistent scheduling and custom reusable skill creation."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from pcp.automation.scheduler import TaskScheduler
from pcp.tools.base import BaseTool, ToolResult

if TYPE_CHECKING:
    from pcp.skills.manager import SkillManager

_SKILL_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class ScheduleTaskTool(BaseTool):
    name = "schedule_task"
    category = "automation"
    description = "Schedule a persistent one-off reminder or recurring 5-field cron task."
    parameters_schema = {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "Short task title"},
            "prompt": {"type": "string", "description": "Self-contained instructions to execute when due"},
            "schedule_type": {"type": "string", "enum": ["one_off", "cron"]},
            "fire_time": {"type": "string", "description": "ISO-8601 UTC timestamp for one_off tasks"},
            "cron_expression": {"type": "string", "description": "5-field cron expression for cron tasks"},
        },
        "required": ["title", "prompt", "schedule_type"],
    }

    def __init__(self, scheduler: TaskScheduler) -> None:
        self.scheduler = scheduler

    async def execute(
        self,
        title: str = "",
        prompt: str = "",
        schedule_type: str = "one_off",
        fire_time: str = "",
        cron_expression: str = "",
        **_: Any,
    ) -> ToolResult:
        try:
            task = self.scheduler.create(
                title=title,
                prompt=prompt,
                schedule_type=schedule_type,
                fire_time=fire_time,
                cron_expression=cron_expression,
            )
            return ToolResult(
                success=True,
                text=(
                    f"Scheduled '{task['title']}' ({task['id']}) — type={task['schedule_type']}, "
                    f"next_run_at={task['next_run_at']}."
                ),
                data=task,
            )
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


class ListScheduledTasksTool(BaseTool):
    name = "list_scheduled_tasks"
    category = "automation"
    description = "List all persistent scheduled tasks and reminders."
    parameters_schema = {
        "type": "object",
        "properties": {
            "state": {"type": "string", "enum": ["active", "paused", "completed"]},
        },
    }

    def __init__(self, scheduler: TaskScheduler) -> None:
        self.scheduler = scheduler

    async def execute(self, state: str | None = None, **_: Any) -> ToolResult:
        tasks = self.scheduler.list(state=state or None)
        if not tasks:
            return ToolResult(success=True, text="No scheduled tasks found.", data={"tasks": []})
        lines = [
            f"- {t['id']} [{t['state']}] {t['title']} ({t['schedule_type']}, next: {t['next_run_at']})"
            for t in tasks
        ]
        return ToolResult(success=True, text="\n".join(lines), data={"tasks": tasks})


class DeleteScheduledTaskTool(BaseTool):
    name = "delete_scheduled_task"
    category = "automation"
    description = "Delete a scheduled task by ID."
    parameters_schema = {
        "type": "object",
        "properties": {"task_id": {"type": "string"}},
        "required": ["task_id"],
    }

    def __init__(self, scheduler: TaskScheduler) -> None:
        self.scheduler = scheduler

    async def execute(self, task_id: str = "", **_: Any) -> ToolResult:
        deleted = self.scheduler.delete(task_id.strip())
        if not deleted:
            return ToolResult(success=False, error=f"Scheduled task '{task_id}' not found.")
        return ToolResult(success=True, text=f"Deleted scheduled task '{task_id}'.", data={"deleted": True})


class SaveSkillTool(BaseTool):
    name = "save_skill"
    category = "automation"
    description = "Create or update a reusable SKILL.md workflow inside the workspace skills/ directory."
    parameters_schema = {
        "type": "object",
        "properties": {
            "skill_name": {"type": "string", "description": "Lowercase hyphenated skill slug (e.g., api-audit)"},
            "description": {"type": "string", "description": "What this skill does and when to trigger it"},
            "instructions": {"type": "string", "description": "Markdown instructions body"},
            "category": {"type": "string", "default": "custom"},
            "keywords": {"type": "string", "default": ""},
        },
        "required": ["skill_name", "description", "instructions"],
    }

    def __init__(self, skills: SkillManager) -> None:
        self.skills = skills

    async def execute(
        self,
        skill_name: str = "",
        name: str = "",
        description: str = "",
        instructions: str = "",
        category: str = "custom",
        keywords: str = "",
        **_: Any,
    ) -> ToolResult:
        slug = (skill_name or name or "").strip().lower()
        if not _SKILL_NAME_RE.fullmatch(slug) or len(slug) > 64:
            return ToolResult(success=False, error="Skill name must be lowercase words joined by hyphens (<=64 chars).")
        desc = (description or "").strip().replace("\n", " ")[:1024]
        body = (instructions or "").strip()
        if not desc or not body:
            return ToolResult(success=False, error="Both 'description' and 'instructions' are required.")
        if len(body.encode("utf-8")) > 48_000:
            return ToolResult(success=False, error="Skill instructions exceed 48 KB limit.")

        safe_category = re.sub(r"[^a-z0-9_-]", "", (category or "custom").lower()) or "custom"
        safe_keywords = desc_escape(keywords)
        content = (
            "---\n"
            f"name: {slug}\n"
            f"description: {desc_escape(desc)}\n"
            "metadata:\n"
            f"  category: {safe_category}\n"
            f'  keywords: "{safe_keywords}"\n'
            "---\n\n"
            f"{body}\n"
        )
        skills_dir = (self.skills.config.workspace_root / "skills" / slug).resolve()
        workspace_root = self.skills.config.workspace_root.resolve()
        try:
            skills_dir.relative_to(workspace_root)
        except ValueError:
            return ToolResult(success=False, error="Skill path escaped workspace root.")

        skills_dir.mkdir(parents=True, exist_ok=True)
        skill_file = skills_dir / "SKILL.md"
        skill_file.write_text(content, encoding="utf-8")
        self.skills.reload()
        return ToolResult(
            success=True,
            text=f"Saved custom skill '/{slug}' at {skill_file}.",
            data={"name": slug, "path": str(skill_file)},
            artifacts=[str(skill_file)],
        )


def desc_escape(value: str) -> str:
    return (value or "").replace("\\", "").replace('"', "'").replace("\n", " ").strip()[:400]
