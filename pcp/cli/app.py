"""Typer + Rich CLI and Interactive REPL for Pi Core Power 6.1."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

import typer
import uvicorn
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table

from pcp import __app_name__, __version__
from pcp.core.language import list_supported_languages
from pcp.core.orchestrator import PCPOrchestrator
from pcp.core.types import Attachment, PCPResponse

app = typer.Typer(name="pcp", help="Pi Core Power 6.1 (PCP 6.1) CLI & Web Server", no_args_is_help=False)
console = Console()


@app.callback(invoke_without_command=True)
def default_cmd(ctx: typer.Context) -> None:
    """Launch interactive chat if no subcommand is given."""
    if ctx.invoked_subcommand is None:
        chat()


@app.command()
def chat(
    session: str = typer.Option("cli-default", "--session", "-s", help="Conversation session ID"),
    language: Optional[str] = typer.Option(None, "--lang", "-l", help="Preferred language code (en, hi, hinglish, etc.)"),
    multi_agent: bool = typer.Option(False, "--team", "-t", help="Enable Multi-Agent Mode for all turns"),
) -> None:
    """Start interactive Pi Core Power 6.1 terminal chat REPL."""
    pcp_engine = PCPOrchestrator()
    console.print(
        Panel.fit(
            f"[bold cyan]{__app_name__}[/bold cyan] v{__version__}\n"
            f"Active Brain: [green]{pcp_engine.brain.active_provider_name}:{pcp_engine.brain.active_model_name}[/green]\n"
            "Type your request in Hindi, Hinglish, English, or 25+ languages.\n"
            "Commands: [yellow]/model <provider> [model][/yellow] | [yellow]/team[/yellow] | [yellow]/verify[/yellow] | "
            "[yellow]/memory[/yellow] | [yellow]/tools[/yellow] | [yellow]/file <path>[/yellow] | [yellow]/clear[/yellow] | [yellow]/exit[/yellow]",
            border_style="cyan",
        )
    )

    pending_attachments: list[Attachment] = []
    team_mode = multi_agent
    force_verify: bool | None = None
    pref_lang = language

    while True:
        try:
            user_input = console.input("\n[bold green]You>[/bold green] ").strip()
        except (EOFError, KeyboardInterrupt):
            console.print("\n[dim]Goodbye from PCP 6.1![/dim]")
            break

        if not user_input:
            continue

        if user_input in ("/exit", "/quit", "exit", "quit"):
            console.print("[dim]Goodbye from PCP 6.1![/dim]")
            break

        if user_input == "/help":
            console.print(
                "/model <gemini|claude|openai|local> [model] — Switch LLM\n"
                "/team — Toggle Multi-Agent Mode\n"
                "/verify — Cycle verification (auto/on/off)\n"
                "/lang <code> — Set language (hi, hinglish, en, auto)\n"
                "/file <path> — Attach file/image/audio to next prompt\n"
                "/memory — List saved ChromaDB memories & approve pending\n"
                "/tools — List loaded plugin tools\n"
                "/clear — Clear short-term session history"
            )
            continue

        if user_input.startswith("/model"):
            parts = user_input.split()
            if len(parts) == 1:
                console.print(pcp_engine.brain.list_status())
            else:
                prov = parts[1]
                mod = parts[2] if len(parts) >= 3 else None
                try:
                    res = pcp_engine.brain.switch_model(prov, mod, persist=True)
                    console.print(f"[green]Switched active Brain to {res['provider']}:{res['model']}[/green]")
                except ValueError as exc:
                    console.print(f"[red]{exc}[/red]")
            continue

        if user_input == "/team":
            team_mode = not team_mode
            console.print(f"[cyan]Multi-Agent Mode: {'ON' if team_mode else 'OFF'}[/cyan]")
            continue

        if user_input == "/verify":
            force_verify = True if force_verify is None else (False if force_verify else None)
            console.print(f"[cyan]Verification Mode: {force_verify if force_verify is not None else 'AUTO'}[/cyan]")
            continue

        if user_input.startswith("/lang"):
            parts = user_input.split()
            if len(parts) == 1:
                console.print(", ".join(l.code for l in list_supported_languages()))
            else:
                pref_lang = None if parts[1] == "auto" else parts[1]
                console.print(f"[cyan]Preferred language: {pref_lang or 'auto'}[/cyan]")
            continue

        if user_input.startswith("/file "):
            fpath = Path(user_input[6:].strip()).expanduser()
            if not fpath.exists():
                console.print(f"[red]File not found: {fpath}[/red]")
                continue
            ext = fpath.suffix.lower()
            kind = "image" if ext in {".png", ".jpg", ".jpeg", ".webp"} else ("audio" if ext in {".mp3", ".wav", ".ogg", ".m4a"} else "file")
            pending_attachments.append(Attachment(path=str(fpath), kind=kind, filename=fpath.name))  # type: ignore[arg-type]
            console.print(f"[green]Attached {fpath.name} ({kind}) for next message.[/green]")
            continue

        if user_input == "/tools":
            table = Table(title="Loaded Plugin Tools")
            table.add_column("Name", style="cyan")
            table.add_column("Category", style="magenta")
            table.add_column("Description")
            for t in pcp_engine.tools.list_tools():
                table.add_row(t["name"], t["category"], t["description"])
            console.print(table)
            continue

        if user_input == "/memory":
            mems = pcp_engine.memory.long_term.list_memories()
            pending = pcp_engine.memory.long_term.list_pending_proposals()
            console.print(f"[bold]Saved Long-Term Memories ({len(mems)}):[/bold]")
            for m in mems:
                console.print(f"  • [{m.category}] {m.content} ([dim]{m.id[:8]}[/dim])")
            for p in pending:
                ans = console.input(f"[yellow]{p.prompt_text} (y/n): [/yellow]").strip().lower()
                if ans in ("y", "yes", "haan"):
                    pcp_engine.memory.long_term.approve_proposal(p.proposal_id)
                    console.print("[green]Saved to ChromaDB![/green]")
                else:
                    pcp_engine.memory.long_term.reject_proposal(p.proposal_id)
                    console.print("[dim]Declined.[/dim]")
            continue

        if user_input == "/clear":
            pcp_engine.memory.short_term.clear_session(session)
            console.print("[cyan]Session short-term history cleared.[/cyan]")
            continue

        resp = asyncio.run(
            pcp_engine.handle_message(
                text=user_input,
                session_id=session,
                attachments=pending_attachments,
                preferred_language=pref_lang,
                force_multi_agent=team_mode,
                force_verify=force_verify,
            )
        )
        pending_attachments.clear()
        _render_response(resp, pcp_engine)


@app.command()
def ask(
    prompt: str = typer.Argument(..., help="Prompt to send to PCP 6.1"),
    team: bool = typer.Option(False, "--team", "-t", help="Use Multi-Agent Mode"),
    verify: bool = typer.Option(False, "--verify", "-v", help="Force Verification Engine"),
) -> None:
    """Run a single prompt through PCP 6.1 and exit."""
    pcp_engine = PCPOrchestrator()
    resp = asyncio.run(
        pcp_engine.handle_message(
            text=prompt,
            force_multi_agent=team,
            force_verify=True if verify else None,
        )
    )
    _render_response(resp, pcp_engine)


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host", help="Bind host"),
    port: int = typer.Option(8000, "--port", "-p", help="Bind port"),
) -> None:
    """Start the PCP 6.1 FastAPI backend & Web Studio UI."""
    console.print(f"[bold cyan]Starting {__app_name__} Web Studio at http://{host}:{port}[/bold cyan]")
    uvicorn.run("pcp.api.server:create_app", host=host, port=port, factory=True, reload=False)


@app.command()
def doctor() -> None:
    """Inspect PCP 6.1 configuration, providers, memory, and loaded plugins."""
    pcp_engine = PCPOrchestrator()
    status = pcp_engine.brain.list_status()
    table = Table(title=f"{__app_name__} Diagnostics")
    table.add_column("Component", style="cyan")
    table.add_column("Status", style="green")
    table.add_row("Active Brain", f"{status['active']['provider']} : {status['active']['model']}")
    for name, info in status["providers"].items():
        table.add_row(f"Provider: {name}", "CONFIGURED" if info["configured"] else f"Missing {info['api_key_env']}")
    table.add_row("Plugin Tools", ", ".join(pcp_engine.tools.tool_names()))
    table.add_row("Supported Languages", str(len(list_supported_languages())))
    table.add_row("ChromaDB Memories", str(len(pcp_engine.memory.long_term.list_memories())))
    console.print(table)


def _render_response(resp: PCPResponse, pcp_engine: PCPOrchestrator) -> None:
    badge = ""
    if resp.verification:
        v = resp.verification
        color = "green" if v.confidence_band == "high" else ("yellow" if v.confidence_band == "medium" else "red")
        badge = f"[{color}]{v.confidence_band.upper()} {v.confidence_score:.0%}[/{color}]"

    header = f"PCP 6.1 [{resp.language.name} | {resp.route.primary_intent.value}]"
    if badge:
        header += f" • {badge}"

    console.print(Panel(Markdown(resp.answer), title=header, border_style="blue"))

    if resp.verification and resp.verification.sources:
        console.print("[bold dim]Sources:[/bold dim]")
        for i, s in enumerate(resp.verification.sources[:5], 1):
            console.print(f"  [dim][{i}] {s.title} — {s.url}[/dim]")

    if resp.artifacts:
        console.print(f"[green]Generated Artifacts:[/green] {', '.join(resp.artifacts)}")

    for prop in resp.pending_memory_proposals:
        ans = console.input(f"\n[yellow]{prop.prompt_text} (y/n): [/yellow]").strip().lower()
        if ans in ("y", "yes", "haan", "ok"):
            pcp_engine.memory.long_term.approve_proposal(prop.proposal_id)
            console.print("[green]Saved preference to ChromaDB long-term memory.[/green]")
        else:
            pcp_engine.memory.long_term.reject_proposal(prop.proposal_id)
            console.print("[dim]Okay, not saved.[/dim]")


def main() -> None:
    app()
