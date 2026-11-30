"""Pi Core Power 6.1 (PCP 6.1) — Accuracy-first, multilingual, multi-agent AI system."""

from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=True)

__version__ = "6.1.0"
__app_name__ = "Pi Core Power 6.1"
__short_name__ = "PCP 6.1"

from pcp.core.orchestrator import PCPOrchestrator

__all__ = ["PCPOrchestrator", "__version__", "__app_name__", "__short_name__"]
