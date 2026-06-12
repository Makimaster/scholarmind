"""
Shared prompt loading utilities.

Load prompts from prompts/*.md files and fill template variables.
All services should use this instead of duplicating _load_prompt.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

PROMPT_DIR = Path(__file__).resolve().parents[2] / "prompts"


@lru_cache(maxsize=32)
def load_prompt(name: str) -> str:
    path = PROMPT_DIR / f"{name}.md"
    text = path.read_text(encoding="utf-8")
    match = re.search(r"```\s*\n(.*?)\n```", text, re.DOTALL)
    return match.group(1) if match else text


def render_prompt(template: str, **values: Any) -> str:
    for key, value in values.items():
        rendered = "" if value is None else str(value)
        pattern = r"\{" + re.escape(key) + r"\}"
        template = re.sub(pattern, lambda _: rendered, template)
    return template
