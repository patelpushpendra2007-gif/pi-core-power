"""Image Understanding (Pillow + Vision LLM) and Image Generation (Gemini / OpenAI)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4

from PIL import Image

from pcp.brain.base import BrainNotConfiguredError
from pcp.brain.manager import BrainManager
from pcp.config.loader import PCPConfig
from pcp.tools.base import BaseTool, ToolResult


class ImageUnderstandTool(BaseTool):
    """Inspect image metadata via Pillow and perform visual Q&A / OCR via Vision LLM."""

    name = "image_understand"
    category = "image"
    description = "Inspect an image file's properties and analyze/OCR its visual contents using the configured Vision LLM."
    parameters_schema = {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Path to the image file"},
            "prompt": {"type": "string", "default": "Describe this image accurately and extract any visible text."},
        },
        "required": ["path"],
    }

    def __init__(self, config: PCPConfig, brain: BrainManager) -> None:
        self.config = config
        self.brain = brain

    async def execute(
        self,
        path: str = "",
        prompt: str = "Describe this image accurately and extract any visible text.",
        **_: Any,
    ) -> ToolResult:
        if not path.strip():
            return ToolResult(success=False, error="Image path is required.")
        img_path = Path(path).resolve()
        if not img_path.exists():
            return ToolResult(success=False, error=f"Image file not found: '{img_path}'.")

        try:
            with Image.open(img_path) as img:
                meta = {
                    "filename": img_path.name,
                    "format": img.format,
                    "mode": img.mode,
                    "width": img.width,
                    "height": img.height,
                }
        except Exception as exc:
            return ToolResult(success=False, error=f"Invalid image file: {exc}")

        vision_analysis = ""
        try:
            vision_analysis = await self.brain.analyze_image(img_path, prompt)
        except BrainNotConfiguredError as exc:
            vision_analysis = (
                f"Metadata extracted ({meta['width']}x{meta['height']} {meta['format']}), "
                f"but visual semantic analysis requires an API key ({exc})."
            )
        except Exception as exc:
            vision_analysis = f"Metadata extracted ({meta['width']}x{meta['height']} {meta['format']}), vision error: {exc}"

        return ToolResult(
            success=True,
            text=vision_analysis,
            data={"metadata": meta, "analysis": vision_analysis},
        )


class ImageGenerateTool(BaseTool):
    """Generate images from text prompts via Gemini Imagen or OpenAI Image models."""

    name = "image_generate"
    category = "image"
    description = "Generate an image from a descriptive prompt and save it under outputs/images/."
    parameters_schema = {
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "Detailed visual prompt for image generation"},
            "filename": {"type": "string", "description": "Optional output PNG filename"},
        },
        "required": ["prompt"],
    }

    def __init__(self, config: PCPConfig, brain: BrainManager) -> None:
        self.config = config
        self.brain = brain

    async def execute(self, prompt: str = "", filename: str = "", **_: Any) -> ToolResult:
        if not prompt.strip():
            return ToolResult(success=False, error="Image prompt cannot be empty.")

        safe_name = Path(filename).name if filename else f"pcp_img_{str(uuid4())[:8]}.png"
        if not safe_name.lower().endswith(".png"):
            safe_name += ".png"
        out_path = self.config.resolve_path(self.config.settings.system.outputs_dir) / "images" / safe_name

        try:
            res = await self.brain.generate_image(prompt=prompt, output_path=out_path)
            return ToolResult(
                success=True,
                text=f"Generated image saved to {res.path} (via {res.provider}/{res.model})",
                data=res.model_dump(),
                artifacts=[res.path],
            )
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))
