"""
chunker: split Block list into Chunk list.

table/figure/formula → preserved whole (no split).
text → SentenceSplitter(512 tokens, 80 overlap).
Section headers propagate to child chunks.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from services.parsing.parser import Block


@dataclass
class Chunk:
    content_en: str
    content_zh: str = ""
    block_type: str = "text"
    page_num: int | None = None
    bbox: list | None = None
    block_id: int | None = None
    image_key: str | None = None
    section: str = ""


def _is_section_header(line: Any) -> bool:
    if not isinstance(line, str):
        return False
    stripped = line.strip()
    if not stripped:
        return False
    if stripped.startswith("##"):
        return True
    if len(stripped) > 3 and stripped == stripped.upper() and re.search(r"[A-Z]", stripped):
        return True
    return False


def _node_text(node: Any) -> str:
    text = getattr(node, "text", None)
    if isinstance(text, str):
        return text
    get_text = getattr(node, "get_text", None)
    if callable(get_text):
        value = get_text()
        if isinstance(value, str):
            return value
    get_content = getattr(node, "get_content", None)
    if callable(get_content):
        value = get_content()
        if isinstance(value, str):
            return value
    return ""


def _get_splitter():
    from llama_index.core.node_parser import SentenceSplitter
    return SentenceSplitter(chunk_size=512, chunk_overlap=80)


def chunk_blocks(blocks: list) -> list[Chunk]:
    splitter = _get_splitter()
    chunks: list[Chunk] = []
    current_section = ""

    for block in blocks:
        block_type: str = block.block_type
        raw_content = getattr(block, "content", None)
        if not isinstance(raw_content, str) or not raw_content.strip():
            continue
        content = raw_content
        page_num = block.page_num
        bbox = block.bbox
        block_id = block.block_id
        image_key = block.image_key
        content_zh: str = getattr(block, "content_zh", "") or ""

        if block_type in ("table", "figure", "formula"):
            chunks.append(
                Chunk(
                    content_en=content,
                    content_zh=content_zh,
                    block_type=block_type,
                    page_num=page_num,
                    bbox=bbox,
                    block_id=block_id,
                    image_key=image_key,
                    section=current_section,
                )
            )
            continue

        first_line = content.split("\n", 1)[0]
        if _is_section_header(first_line):
            current_section = first_line.strip().lstrip("#").strip()
            if len(content.strip()) < 200:
                chunks.append(
                    Chunk(
                        content_en=content,
                        block_type="text",
                        page_num=page_num,
                        bbox=bbox,
                        block_id=block_id,
                        image_key=image_key,
                        section=current_section,
                    )
                )
                continue

        try:
            from llama_index.core.schema import Document
            doc = Document(text=content)
            nodes = splitter.get_nodes_from_documents([doc])
            sub_texts = [text for node in nodes if (text := _node_text(node).strip())]
        except Exception:
            sub_texts = [content]

        for sub in sub_texts:
            chunks.append(
                Chunk(
                    content_en=sub,
                    block_type="text",
                    page_num=page_num,
                    bbox=bbox,
                    block_id=block_id,
                    image_key=image_key,
                    section=current_section,
                )
            )

    return chunks
