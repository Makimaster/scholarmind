"""
parse_paper: PDF → doc_blocks (MySQL) + citations (MySQL) + figures (MinIO).
"""
from __future__ import annotations

import asyncio
import base64
import html
import io
import json
import os
import re
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from common.clients.llm import chat_complete_json, vlm_describe_image
from common.clients.minio import download_object, download_pdf, upload_figure
from common.config import settings
from common.logging import logger
from common.prompts import load_prompt, render_prompt


@dataclass
class Block:
    block_type: str
    content: str
    page_num: int | None = None
    bbox: list | None = None
    image_key: str | None = None
    image_bytes: bytes | None = None
    content_zh: str = ""
    block_id: int | None = None


@dataclass
class ParseResult:
    paper_id: int
    user_id: int
    blocks: list[Block] = field(default_factory=list)
    references: list[dict] = field(default_factory=list)
    title: str = ""
    abstract: str = ""



def _first_value(data: dict[str, Any], keys: tuple[str, ...], default: Any = None) -> Any:
    for key in keys:
        value = data.get(key)
        if value not in (None, ""):
            return value
    return default


def _flatten_blocks(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if not isinstance(payload, dict):
        return []
    for key in ("blocks", "content", "items", "layouts", "result", "data"):
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
        if isinstance(value, dict):
            nested = _flatten_blocks(value)
            if nested:
                return nested
    pages = payload.get("pages")
    if isinstance(pages, list):
        blocks: list[dict[str, Any]] = []
        for page in pages:
            if not isinstance(page, dict):
                continue
            page_num = _first_value(page, ("page_num", "page", "page_idx", "page_no"))
            for item in page.get("blocks") or page.get("items") or page.get("layouts") or []:
                if isinstance(item, dict):
                    copied = dict(item)
                    copied.setdefault("page_num", page_num)
                    blocks.append(copied)
        return blocks
    return []


def _normalize_block_type(raw_type: str) -> str:
    value = raw_type.lower()
    if value in {"table"}:
        return "table"
    if value in {"figure", "image", "fig", "picture"}:
        return "figure"
    if value in {"formula", "equation", "inline_formula", "interline_equation"}:
        return "formula"
    return "text"


# ---------------------------------------------------------------------------
# MinerU Cloud API — 精准解析 (vlm 模型)
# ---------------------------------------------------------------------------

def _mineru_headers() -> dict[str, str]:
    return {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {settings.MINERU_API_TOKEN}",
    }


async def _mineru_get_upload_url_and_upload(
    pdf_bytes: bytes,
) -> tuple[str, str]:
    """
    调用 MinerU 云端批量上传接口，获取签名 URL 并上传 PDF。
    返回 (batch_id, upload_url)。
    """
    async with httpx.AsyncClient(timeout=60) as client:
        resp = await client.post(
            f"{settings.MINERU_API_BASE_URL}/file-urls/batch",
            headers=_mineru_headers(),
            json={
                "files": [{"name": f"paper_{int(time.time())}.pdf"}],
                "model_version": settings.MINERU_MODEL_VERSION,
                "enable_formula": True,
                "enable_table": True,
                "language": "ch",
            },
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"MinerU upload URL failed: {data.get('msg')}")
        batch_id = data["data"]["batch_id"]
        upload_url = data["data"]["file_urls"][0]

    # PUT 上传 PDF 到签名 URL
    async with httpx.AsyncClient(timeout=120) as client:
        put_resp = await client.put(upload_url, content=pdf_bytes)
        if put_resp.status_code not in (200, 201):
            raise RuntimeError(
                f"MinerU PDF upload failed: HTTP {put_resp.status_code}"
            )
    logger.info("[parse] MinerU PDF uploaded, batch_id=%s", batch_id)
    return batch_id, upload_url


async def _mineru_poll_result(task_id: str) -> dict:
    """轮询查询 MinerU 解析结果，等待 state=done/failed。"""
    async with httpx.AsyncClient(timeout=60) as client:
        start = time.time()
        while time.time() - start < settings.MINERU_TIMEOUT:
            resp = await client.get(
                f"{settings.MINERU_API_BASE_URL}/extract/task/{task_id}",
                headers=_mineru_headers(),
            )
            resp.raise_for_status()
            data = resp.json()
            if data.get("code") != 0:
                raise RuntimeError(f"MinerU poll error: {data.get('msg')}")
            state = data["data"].get("state", "")
            if state == "done":
                return data["data"]
            if state == "failed":
                return {"state": "failed", "err_msg": data["data"].get("err_msg", "")}
            # pending / running / converting → 继续轮询
            await asyncio.sleep(settings.MINERU_POLL_INTERVAL)
    raise RuntimeError(
        f"MinerU poll timeout after {settings.MINERU_TIMEOUT}s, task_id={task_id}"
    )


async def _mineru_download_zip(url: str) -> bytes:
    """下载 MinerU 解析结果 Zip 包。"""
    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        return resp.content


def _mineru_extract_zip(zip_bytes: bytes) -> dict[str, bytes]:
    """解压 Zip，返回 {filename: bytes}。"""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        return {name: zf.read(name) for name in zf.namelist()}


async def _mineru_result_to_blocks(
    extracted: dict[str, bytes],
    user_id: int,
    paper_id: int,
    pdf_bytes: bytes | None = None,
) -> list[Block]:
    """
    将 MinerU 解析结果 Zip 转换为 Block 列表。
    主要读取 content_list.json（结构化 blocks），
    同时从 Zip 中提取图片并上传到 MinIO。
    """
    content_list_raw = extracted.get("content_list.json", b"")
    content_list: list[dict] = []
    if content_list_raw:
        try:
            parsed = json.loads(content_list_raw)
            if isinstance(parsed, list):
                content_list = parsed
            elif isinstance(parsed, dict):
                for key in ("blocks", "content", "items", "layouts"):
                    val = parsed.get(key)
                    if isinstance(val, list):
                        content_list = val
                        break
        except json.JSONDecodeError:
            pass

    blocks: list[Block] = []
    for i, item in enumerate(content_list, start=1):
        block_type = _normalize_block_type(item.get("block_type", "text"))
        page_num = item.get("page_num")
        bbox = item.get("bbox") or item.get("box") or item.get("coordinates")

        if block_type == "table":
            content = (
                item.get("html")
                or item.get("table_html")
                or item.get("text")
                or item.get("markdown")
                or ""
            )
        elif block_type == "formula":
            content = item.get("latex") or item.get("text") or ""
        elif block_type == "figure":
            content = item.get("caption") or item.get("text") or ""
            # 从 Zip 中提取图片
            image_name = item.get("image") or item.get("image_file")
            if image_name and image_name in extracted:
                image_bytes = extracted[image_name]
                try:
                    key = await upload_figure(
                        user_id, paper_id, f"mineru-figure-{i}.png", image_bytes
                    )
                    block = Block(
                        block_type=block_type,
                        content=content or "",
                        page_num=_to_int(page_num),
                        bbox=bbox if isinstance(bbox, list) else None,
                        image_key=key,
                    )
                    blocks.append(block)
                    continue
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        f"[parse] MinerU figure upload failed "
                        f"paper_id={paper_id} index={i}: {exc}"
                    )
            # 如果没有图片，仍然保留 text block
        else:
            content = (
                item.get("text")
                or item.get("markdown")
                or item.get("content")
                or ""
            )

        if block_type == "figure" and not content:
            continue  # figure 无 caption 可跳过

        blocks.append(
            Block(
                block_type=block_type,
                content=content,
                page_num=_to_int(page_num),
                bbox=bbox if isinstance(bbox, list) else None,
            )
        )

    # 按 page_num + bbox 排序
    blocks.sort(
        key=lambda b: (
            b.page_num or 10**9,
            b.bbox[1] if b.bbox and len(b.bbox) >= 4 else 10**9,
            b.bbox[0] if b.bbox and len(b.bbox) >= 4 else 10**9,
        )
    )
    return blocks


def _mineru_extract_metadata(extracted: dict[str, bytes]) -> dict[str, Any]:
    """从 MinerU 结果中提取论文元数据。"""
    # 优先从 middle.json / layout.json 中获取 metadata
    for json_key in ("middle.json", "layout.json", "metadata.json"):
        raw = extracted.get(json_key)
        if raw:
            try:
                data = json.loads(raw)
                meta = data.get("metadata", {})
                if isinstance(meta, dict):
                    return {
                        "title": meta.get("title") or meta.get("paper_title"),
                        "abstract": meta.get("abstract"),
                        "authors": meta.get("authors"),
                        "year": meta.get("year"),
                        "doi": meta.get("doi"),
                        "num_pages": meta.get("num_pages")
                        or meta.get("page_count")
                        or meta.get("pages"),
                        "lang": meta.get("lang") or meta.get("language"),
                    }
            except json.JSONDecodeError:
                pass

    # fallback: 从 content_list.json 首条提取标题
    cl_raw = extracted.get("content_list.json", b"")
    if cl_raw:
        try:
            cl = json.loads(cl_raw)
            if isinstance(cl, list) and cl:
                first = cl[0]
                return {
                    "title": first.get("title") or first.get("paper_title") or "",
                    "abstract": first.get("abstract"),
                }
        except json.JSONDecodeError:
            pass

    return {}


async def _call_mineru_cloud_api(
    pdf_key: str,
    pdf_bytes: bytes,
    user_id: int,
    paper_id: int,
) -> tuple[list[Block], dict[str, Any]]:
    """
    调用 MinerU 云端精准解析 API，返回 (blocks, metadata)。
    流程：获取上传 URL → 上传 PDF → 轮询 → 下载 Zip → 解析 Blocks
    """
    started = time.perf_counter()
    logger.info(
        "[parse] MinerU cloud API paper_id=%s model=%s",
        paper_id,
        settings.MINERU_MODEL_VERSION,
    )

    # Step 1: 获取签名上传 URL 并上传 PDF
    batch_id, _ = await _mineru_get_upload_url_and_upload(pdf_bytes)

    # Step 2: 轮询等待结果（batch_id 即 task_id）
    result_data = await _mineru_poll_result(batch_id)

    if result_data.get("state") == "failed":
        raise RuntimeError(
            f"MinerU parse failed: {result_data.get('err_msg', 'unknown')}"
        )

    # Step 3: 下载 Zip 包
    zip_url = result_data.get("full_zip_url")
    if not zip_url:
        raise RuntimeError("MinerU returned no full_zip_url")
    zip_bytes = await _mineru_download_zip(zip_url)

    # Step 4: 解压
    extracted = _mineru_extract_zip(zip_bytes)

    # Step 5: 解析为 Blocks
    blocks = await _mineru_result_to_blocks(extracted, user_id, paper_id, pdf_bytes)

    # Step 6: 提取 metadata
    metadata = _mineru_extract_metadata(extracted)

    counts = Counter(block.block_type for block in blocks)
    missing_page = sum(1 for b in blocks if b.page_num is None)
    missing_bbox = sum(1 for b in blocks if b.bbox is None)
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    logger.info(
        "[parse] MinerU returned %d blocks paper_id=%s types=%s "
        "missing_page=%d missing_bbox=%d elapsed_ms=%d",
        len(blocks), paper_id, dict(counts), missing_page, missing_bbox, elapsed_ms,
    )
    return blocks, metadata


async def _detect_best_parser(pdf_bytes: bytes) -> str:
    """
    智能检测：MinerU 可用 → mineru，否则 → docling。
    结果缓存 5 分钟到 Redis。
    """
    # 1. 检查 Token
    if not settings.MINERU_API_TOKEN:
        logger.info("[parse] auto: no MINERU_API_TOKEN, using docling")
        return "docling"

    # 2. 检查文件大小
    size_mb = len(pdf_bytes) / 1024 / 1024
    if size_mb > settings.MINERU_MAX_FILE_SIZE_MB:
        logger.info(
            "[parse] auto: file %.1fMB > %dMB, using docling",
            size_mb, settings.MINERU_MAX_FILE_SIZE_MB,
        )
        return "docling"

    # 3. 检查 Redis 缓存
    cache_key = f"scholarmind:mineru:health:{settings.MINERU_API_TOKEN[:16]}"
    try:
        from common.clients.redis import get_redis
        redis_client = get_redis()
        cached = redis_client.get(cache_key)
        if cached == "mineru":
            return "mineru"
        if cached == "docling":
            return "docling"
    except Exception:
        pass  # Redis unavailable, fall through to real check

    # 4. 实际探测：用 pipeline 轻量模型做一次空请求
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                f"{settings.MINERU_API_BASE_URL}/file-urls/batch",
                headers=_mineru_headers(),
                json={
                    "files": [{"name": "test.pdf"}],
                    "model_version": "pipeline",
                },
            )
            if resp.status_code == 200 and resp.json().get("code") == 0:
                try:
                    from common.clients.redis import get_redis
                    get_redis().setex(cache_key, 300, "mineru")
                except Exception:
                    pass
                logger.info("[parse] auto: MinerU available, using mineru")
                return "mineru"
    except Exception as exc:
        logger.warning("[parse] auto: MinerU probe failed: %s", exc)

    # 5. 缓存不可用结果
    try:
        from common.clients.redis import get_redis
        get_redis().setex(cache_key, 300, "docling")
    except Exception:
        pass
    logger.info("[parse] auto: MinerU unavailable, using docling")
    return "docling"


def _object_to_dict(value: Any) -> dict[str, Any]:
    """Best-effort object-to-dict conversion for version-tolerant Docling adapters."""
    if isinstance(value, dict):
        return value
    for method_name in ("model_dump", "dict"):
        method = getattr(value, method_name, None)
        if callable(method):
            try:
                result = method()
                if isinstance(result, dict):
                    return result
            except Exception:
                pass
    raw = getattr(value, "__dict__", None)
    return raw if isinstance(raw, dict) else {}


def _value_from_any(value: Any, keys: tuple[str, ...], default: Any = None) -> Any:
    data = _object_to_dict(value)
    for key in keys:
        if isinstance(data, dict) and data.get(key) not in (None, ""):
            return data[key]
        attr = getattr(value, key, None)
        if attr not in (None, ""):
            return attr
    return default


def _first_prov(item: Any) -> Any:
    prov = _value_from_any(item, ("prov", "provenance", "provs"))
    if isinstance(prov, list) and prov:
        return prov[0]
    return prov


def _to_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _to_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _extract_docling_page_num(item: Any) -> int | None:
    prov = _first_prov(item)
    return _to_int(
        _value_from_any(prov, ("page_no", "page_num", "page"))
        or _value_from_any(item, ("page_no", "page_num", "page"))
    )


def _bbox_values(raw_bbox: Any) -> list[float] | None:
    if raw_bbox is None:
        return None
    data = _object_to_dict(raw_bbox)
    if isinstance(raw_bbox, (list, tuple)):
        values = [_to_float(item) for item in raw_bbox]
        return [item for item in values if item is not None]
    if isinstance(data, dict):
        key_sets = (
            ("l", "t", "r", "b"),
            ("left", "top", "right", "bottom"),
            ("x0", "y0", "x1", "y1"),
        )
        for keys in key_sets:
            values = [_to_float(data.get(key)) for key in keys]
            if all(item is not None for item in values):
                return [item for item in values if item is not None]
    return None


def _extract_docling_bbox(item: Any, page_num: int | None) -> list | None:
    prov = _first_prov(item)
    raw_bbox = _value_from_any(prov, ("bbox", "box", "coordinates", "coord")) or _value_from_any(
        item, ("bbox", "box", "coordinates", "coord")
    )
    values = _bbox_values(raw_bbox)
    if not values:
        return None
    if len(values) == 5:
        return values[1:]
    if len(values) >= 4:
        return values[:4]
    return None


def _docling_label(item: Any, fallback: str = "text") -> str:
    value = _value_from_any(item, ("label", "type", "category", "name"), fallback)
    return str(value or fallback).lower()


def _docling_block_type(item: Any, source_key: str = "") -> str:
    label = f"{source_key} {_docling_label(item)}".lower()
    if any(token in label for token in ("table", "tabular")):
        return "table"
    if any(token in label for token in ("picture", "figure", "image", "chart")):
        return "figure"
    if any(token in label for token in ("formula", "equation")):
        return "formula"
    return "text"


def _build_docling_ref_lookup(exported: dict[str, Any]) -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = {}
    for value in exported.values():
        if not isinstance(value, list):
            continue
        for item in value:
            if not isinstance(item, dict):
                continue
            ref = item.get("self_ref") or item.get("ref") or item.get("id")
            if ref:
                lookup[str(ref)] = item
    return lookup


def _caption_from_refs(item: Any, ref_lookup: dict[str, dict[str, Any]]) -> str:
    captions = _value_from_any(item, ("captions", "caption_refs"))
    if not isinstance(captions, list):
        direct = _value_from_any(item, ("caption",))
        return str(direct or "")
    parts: list[str] = []
    for caption in captions:
        ref = caption.get("$ref") if isinstance(caption, dict) else caption
        referenced = ref_lookup.get(str(ref)) if ref is not None else None
        text_value = _value_from_any(referenced or caption, ("text", "orig", "content", "caption"))
        if text_value:
            parts.append(str(text_value))
    return "\n".join(parts)


def _table_cells_to_html(data: Any) -> str:
    table_data = _object_to_dict(data)
    cells = table_data.get("table_cells") or table_data.get("cells")
    if not isinstance(cells, list):
        return ""
    rows: dict[int, dict[int, str]] = {}
    for cell in cells:
        cell_data = _object_to_dict(cell)
        row = _to_int(cell_data.get("start_row_offset_idx") or cell_data.get("row") or cell_data.get("row_idx"))
        col = _to_int(cell_data.get("start_col_offset_idx") or cell_data.get("col") or cell_data.get("col_idx"))
        if row is None or col is None:
            continue
        text_value = str(cell_data.get("text") or cell_data.get("content") or "")
        rows.setdefault(row, {})[col] = text_value
    if not rows:
        return ""
    lines = ["<table>"]
    for row_index in sorted(rows):
        lines.append("  <tr>")
        for col_index in sorted(rows[row_index]):
            lines.append(f"    <td>{html.escape(rows[row_index][col_index])}</td>")
        lines.append("  </tr>")
    lines.append("</table>")
    return "\n".join(lines)


def _docling_image_bytes(item: Any) -> bytes | None:
    for key in ("image_bytes", "image", "picture", "data", "uri"):
        value = _value_from_any(item, (key,))
        if isinstance(value, bytes):
            return value
        if isinstance(value, str):
            if value.startswith("data:image") or value.startswith("data:"):
                value = value.split(",", 1)[-1]
            try:
                decoded = base64.b64decode(value, validate=False)
                if len(decoded) >= 8:  # minimum PNG header
                    return decoded
            except Exception:
                pass
        if isinstance(value, dict):
            # Docling may export nested structures like {"image": {"uri": "data:...", "mime": "image/png"}}
            inner = _docling_image_bytes(value)
            if inner is not None:
                return inner

    for method_name in ("get_image", "get_pil_image", "image"):
        method = getattr(item, method_name, None)
        if not callable(method):
            continue
        try:
            image = method()
            save = getattr(image, "save", None)
            if callable(save):
                buffer = BytesIO()
                save(buffer, format="PNG")
                return buffer.getvalue()
        except Exception:
            pass
    return None


def _crop_figure_from_pdf(pdf_bytes: bytes, page_num: int | None, bbox: list | None) -> bytes | None:
    """Crop a figure region from PDF using PyMuPDF; returns PNG bytes or None."""
    if not pdf_bytes or page_num is None or not bbox:
        return None
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        page_index = int(page_num) - 1  # page_num is 1-based
        if page_index < 0 or page_index >= len(doc):
            return None
        page = doc[page_index]
        # bbox may be [page, left, top, right, bottom] (5 elements) or "x0,y0,x1,y1"
        if isinstance(bbox, str):
            parts = [float(v) for v in bbox.replace(",", " ").split()]
        else:
            parts = [float(v) for v in bbox]
        if len(parts) < 4:
            return None
        # If 5+ elements, first is page number — skip it to get [left, y0, right, y1]
        if len(parts) >= 5:
            parts = parts[1:]
        x0, y0, x1, y1 = parts[:4]
        # Docling exports bbox in bottom-up PDF coords (y=0 at page bottom).
        # PyMuPDF uses top-down coords (y=0 at page top). Detect by y0 > y1 and flip.
        if y0 > y1:
            h = page.rect.height
            y0, y1 = h - y0, h - y1
        rect = fitz.Rect(x0, y0, x1, y1)
        if rect.is_empty or rect.is_infinite:
            return None
        clip = page.get_pixmap(clip=rect, dpi=150)
        return clip.tobytes("png")
    except Exception as exc:
        logger.warning(f"[parse] PDF bbox crop failed page={page_num} bbox={bbox}: {exc}")
        return None


def _docling_content_for_item(item: Any, block_type: str, ref_lookup: dict[str, dict[str, Any]]) -> str:
    if block_type == "table":
        for method_name in ("export_to_html", "export_to_markdown"):
            method = getattr(item, method_name, None)
            if callable(method):
                try:
                    rendered = method()
                    if rendered:
                        return str(rendered)
                except Exception:
                    pass
        direct = _value_from_any(item, ("html", "markdown", "text", "orig", "content"))
        if direct:
            return str(direct)
        table_data = _value_from_any(item, ("data", "table_data"))
        return _table_cells_to_html(table_data)
    if block_type == "figure":
        caption = _caption_from_refs(item, ref_lookup)
        if caption:
            return caption
        return str(_value_from_any(item, ("caption", "text", "orig", "content"), ""))
    if block_type == "formula":
        return str(_value_from_any(item, ("latex", "text", "orig", "content"), ""))
    return str(_value_from_any(item, ("text", "orig", "content", "markdown"), ""))


def _docling_top_level_items(exported: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    candidates: list[tuple[str, dict[str, Any]]] = []
    for key in ("texts", "tables", "pictures", "figures", "formulas", "equations"):
        value = exported.get(key)
        if isinstance(value, list):
            candidates.extend((key, item) for item in value if isinstance(item, dict))
    return candidates


def _docling_recursive_items(payload: Any) -> list[tuple[str, dict[str, Any]]]:
    found: list[tuple[str, dict[str, Any]]] = []
    if isinstance(payload, dict):
        has_content = any(key in payload for key in ("text", "orig", "content", "html", "markdown", "data"))
        has_type = any(key in payload for key in ("label", "type", "category"))
        if has_content and has_type:
            found.append((str(payload.get("label") or payload.get("type") or "item"), payload))
        for value in payload.values():
            found.extend(_docling_recursive_items(value))
    elif isinstance(payload, list):
        for item in payload:
            found.extend(_docling_recursive_items(item))
    return found


def _docling_to_blocks(document: Any, exported: dict[str, Any], user_id: int, paper_id: int) -> list[Block]:
    ref_lookup = _build_docling_ref_lookup(exported)
    raw_items = _docling_top_level_items(exported) or _docling_recursive_items(exported)
    blocks: list[Block] = []
    seen: set[str] = set()
    for index, (source_key, item) in enumerate(raw_items, start=1):
        ref = str(item.get("self_ref") or item.get("id") or f"{source_key}:{index}")
        if ref in seen:
            continue
        seen.add(ref)
        block_type = _docling_block_type(item, source_key)
        content = _docling_content_for_item(item, block_type, ref_lookup).strip()
        if not content and block_type != "figure":
            continue
        page_num = _extract_docling_page_num(item)
        bbox = _extract_docling_bbox(item, page_num)
        if page_num is None or bbox is None:
            logger.warning(f"[parse] Docling block missing page_num/bbox paper_id={paper_id} type={block_type}")
        image_bytes = _docling_image_bytes(item) if block_type == "figure" else None
        blocks.append(Block(block_type=block_type, content=content, page_num=page_num, bbox=bbox, image_bytes=image_bytes))

    blocks.sort(key=lambda block: (
        block.page_num or 10**9,
        block.bbox[1] if block.bbox and len(block.bbox) >= 4 else 10**9,
        block.bbox[0] if block.bbox and len(block.bbox) >= 4 else 10**9,
    ))
    return blocks


def _extract_docling_metadata(document: Any, exported: dict[str, Any]) -> dict[str, Any]:
    metadata = exported.get("metadata") if isinstance(exported.get("metadata"), dict) else {}
    # Use document.title only, never document.name — document.name is the stem of the
    # temp file path (e.g. "tmpXXXXXX"), which would silently corrupt the paper title.
    title = metadata.get("title") or _value_from_any(document, ("title",))
    if not title:
        for text_item in exported.get("texts", []) if isinstance(exported.get("texts"), list) else []:
            if _docling_label(text_item) in {"title", "document_title"}:
                title = _value_from_any(text_item, ("text", "orig", "content"))
                break
    return {
        "title": title,
        "abstract": metadata.get("abstract"),
        "authors": metadata.get("authors"),
        "year": metadata.get("year"),
        "doi": metadata.get("doi"),
        "num_pages": metadata.get("num_pages") or metadata.get("page_count") or metadata.get("pages"),
        "lang": metadata.get("lang") or metadata.get("language"),
    }


async def _parse_with_docling(pdf_bytes: bytes, user_id: int, paper_id: int) -> tuple[list[Block], dict[str, Any]]:
    os.environ.setdefault("DOCLING_ARTIFACTS_PATH", settings.DOCLING_ARTIFACTS_PATH)
    started = time.perf_counter()

    def _run_docling() -> tuple[list[Block], dict[str, Any]]:
        try:
            from docling.document_converter import DocumentConverter
        except ModuleNotFoundError as exc:
            raise RuntimeError("docling is not installed in the current Python environment") from exc

        def _build_converter() -> Any:
            try:
                from docling.datamodel.base_models import InputFormat
                from docling.datamodel.pipeline_options import PdfPipelineOptions
                from docling.document_converter import PdfFormatOption

                pipeline_options = PdfPipelineOptions()
                pipeline_options.do_ocr = settings.DOCLING_ENABLE_OCR
                pipeline_options.do_table_structure = settings.DOCLING_ENABLE_TABLE_STRUCTURE
                return DocumentConverter(
                    format_options={
                        InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options),
                    }
                )
            except Exception as exc:  # noqa: BLE001 - Docling option APIs vary across versions.
                logger.warning(f"[parse] Docling option setup failed, using default converter: {exc}")
                return DocumentConverter()

        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
                tmp.write(pdf_bytes)
                tmp.flush()
                tmp_path = Path(tmp.name)

            converter = _build_converter()
            result = converter.convert(str(tmp_path))
            document = result.document
            if hasattr(document, "export_to_dict"):
                exported = document.export_to_dict()
            else:
                exported = _object_to_dict(document)
            if not isinstance(exported, dict):
                exported = {}
            blocks = _docling_to_blocks(document, exported, user_id, paper_id)
            metadata = _extract_docling_metadata(document, exported)
            return blocks, metadata
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)

    blocks, metadata = await asyncio.to_thread(_run_docling)
    counts = Counter(block.block_type for block in blocks)
    missing_page = sum(1 for block in blocks if block.page_num is None)
    missing_bbox = sum(1 for block in blocks if block.bbox is None)
    logger.info(
        f"[parse] Docling returned {len(blocks)} blocks paper_id={paper_id} "
        f"types={dict(counts)} missing_page={missing_page} missing_bbox={missing_bbox} "
        f"elapsed_ms={int((time.perf_counter() - started) * 1000)}"
    )
    return blocks, metadata


async def _parse_document(
    pdf_key: str,
    pdf_bytes: bytes,
    user_id: int,
    paper_id: int,
) -> tuple[list[Block], dict[str, Any]]:
    provider = settings.DOCUMENT_PARSER_PROVIDER.lower().strip()
    fallback_provider = settings.DOCUMENT_PARSER_FALLBACK_PROVIDER.lower().strip()

    # --- auto 模式：智能检测 ---
    if provider == "auto":
        provider = await _detect_best_parser(pdf_bytes)

    async def _run_provider(selected: str) -> tuple[list[Block], dict[str, Any]]:
        if selected == "mineru":
            return await _call_mineru_cloud_api(pdf_key, pdf_bytes, user_id, paper_id)
        if selected == "docling":
            return await _parse_with_docling(pdf_bytes, user_id, paper_id)
        raise RuntimeError(f"Unsupported document parser provider: {selected}")

    # --- 主引擎 ---
    try:
        blocks, metadata = await _run_provider(provider)
        if not blocks:
            raise RuntimeError(f"document parser returned no blocks provider={provider}")
        return blocks, metadata
    except Exception as exc:
        logger.warning(
            f"[parse] provider={provider} failed, "
            f"falling back to {fallback_provider} paper_id={paper_id}: {exc}"
        )
        if fallback_provider == "none" or fallback_provider == provider:
            raise
        blocks, metadata = await _run_provider(fallback_provider)
        if not blocks:
            raise RuntimeError(
                f"fallback provider={fallback_provider} returned no blocks"
            ) from exc
        return blocks, metadata


async def _upload_figures(
    blocks: list[Block],
    user_id: int,
    paper_id: int,
    pdf_bytes: bytes | None = None,
) -> None:
    """
    通用化图片上传。
    - MinerU 已在 _mineru_result_to_blocks 中上传图片。
    - Docling 块需要 PyMuPDF 从 PDF bbox 裁剪图片。
    """
    for index, block in enumerate(blocks, start=1):
        if block.block_type != "figure" or block.image_key:
            continue
        # MinerU 可能已设置 image_bytes（虽然较少见），Docling 通过 image_bytes 字段传递
        image_bytes = block.image_bytes
        if not image_bytes and pdf_bytes:
            # _crop_figure_from_pdf 使用 PyMuPDF (CPU-bound) — 在线程池运行
            image_bytes = await asyncio.to_thread(
                _crop_figure_from_pdf, pdf_bytes, block.page_num, block.bbox
            )
        if not image_bytes:
            continue
        try:
            block.image_key = await upload_figure(
                user_id, paper_id, f"docling-figure-{index}.png", image_bytes
            )
        except Exception as exc:  # noqa: BLE001 - figure upload should not drop parsed text.
            logger.warning(
                f"[parse] figure upload failed paper_id={paper_id} index={index}: {exc}"
            )


async def _describe_figures(blocks: list[Block]) -> None:
    figure_blocks = [b for b in blocks if b.block_type == "figure" and b.image_key]
    if not figure_blocks:
        return

    async def _describe(block: Block) -> None:
        try:
            img_bytes = await download_object(settings.MINIO_BUCKET_FIG, block.image_key or "")
            b64 = base64.b64encode(img_bytes).decode()
            data_url = f"data:image/png;base64,{b64}"
            block.content_zh = await vlm_describe_image(data_url, caption=block.content)
            if block.content_zh:
                block.content = f"{block.content}\n\n中文图像描述：{block.content_zh}".strip()
        except Exception as e:
            logger.warning(f"VLM figure description failed for {block.image_key}: {e}")

    await asyncio.gather(*[_describe(b) for b in figure_blocks])


async def _extract_refs_llm(blocks: list[Block]) -> list[dict]:
    full_text = "\n".join(b.content for b in blocks if b.block_type == "text")
    ref_match = re.search(
        r"\b(?:References|Bibliography|参考文献)\b(.*)$",
        full_text,
        re.DOTALL | re.IGNORECASE,
    )
    if not ref_match:
        logger.info("No references section found in document text")
        return []

    references_text = ref_match.group(1).strip()
    if len(references_text) < 50:
        return []

    prompt_template = load_prompt("extract_references")
    prompt = render_prompt(prompt_template, references_text=references_text[:8000])

    try:
        result = await chat_complete_json(prompt, system="You are an academic reference parser.")
        if isinstance(result, list):
            return [item for item in result if isinstance(item, dict)]
        if isinstance(result, dict):
            for value in result.values():
                if isinstance(value, list):
                    return [item for item in value if isinstance(item, dict)]
    except Exception as e:
        logger.warning(f"LLM reference extraction failed: {e}")

    return []


async def _extract_grobid_metadata_and_refs(pdf_bytes: bytes) -> tuple[dict[str, Any], list[dict]]:
    url = f"{settings.GROBID_BASE_URL}/api/processFulltextDocument"
    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.post(
            url,
            files={"input": ("paper.pdf", pdf_bytes, "application/pdf")},
            data={"consolidateReferences": "0", "teiCoordinates": "ref"},
        )
        resp.raise_for_status()

    return _parse_tei_metadata(resp.text), _parse_tei_references(resp.text)


async def _extract_refs_grobid(pdf_bytes: bytes) -> list[dict]:
    _, references = await _extract_grobid_metadata_and_refs(pdf_bytes)
    return references


def _find_first_text(root: ET.Element, paths: tuple[str, ...], ns: dict[str, str]) -> str:
    for path in paths:
        element = root.find(path, ns)
        if element is not None and element.text:
            return element.text.strip()
    return ""


# ---------------------------------------------------------------------------
# Authors normalizer — normalizes all upstream formats to JSON list
# ---------------------------------------------------------------------------

def _author_name(author: Any) -> str | None:
    if isinstance(author, str):
        name = author.strip()
        return name or None
    data = _object_to_dict(author)
    if not data:
        return None
    direct = _first_value(data, ("name", "full_name", "display_name"))
    if direct:
        name = str(direct).strip()
        return name or None
    given = _first_value(data, ("given", "forename", "forenames", "first_name", "first"), "")
    family = _first_value(data, ("family", "surname", "last_name", "last"), "")
    name = f"{given} {family}".strip()
    return name or None


def _normalize_authors(authors: Any) -> str | None:
    """Normalize authors from any upstream source to a JSON list string, or None."""
    if authors is None:
        return None
    if isinstance(authors, str):
        stripped = authors.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, list):
                    return _normalize_authors(parsed)
            except json.JSONDecodeError:
                pass
        parts = [x.strip() for x in stripped.split(",") if x.strip()]
        if parts:
            return json.dumps(parts, ensure_ascii=False)
        return None
    if isinstance(authors, (list, tuple)):
        names = [_author_name(author) for author in authors]
        names = [name for name in names if name]
        return json.dumps(names, ensure_ascii=False) if names else None
    return None


def _tei_author_names(root: ET.Element, ns: dict[str, str]) -> list[str]:
    authors: list[str] = []
    for author in root.findall(".//tei:fileDesc/tei:sourceDesc//tei:analytic/tei:author", ns):
        pers_name = author.find("tei:persName", ns)
        if pers_name is None:
            continue
        forename = " ".join(item.text.strip() for item in pers_name.findall("tei:forename", ns) if item.text)
        surname = pers_name.findtext("tei:surname", "", ns).strip()
        name = f"{forename} {surname}".strip()
        if name:
            authors.append(name)
    return authors


def _parse_tei_metadata(tei_xml: str) -> dict[str, Any]:
    ns = {"tei": "http://www.tei-c.org/ns/1.0"}
    try:
        root = ET.fromstring(tei_xml)
    except ET.ParseError as e:
        logger.warning(f"GROBID TEI metadata parse error: {e}")
        return {}

    title = _find_first_text(
        root,
        (
            ".//tei:fileDesc/tei:titleStmt/tei:title[@type='main']",
            ".//tei:fileDesc/tei:titleStmt/tei:title",
            ".//tei:analytic/tei:title[@level='a']",
            ".//tei:analytic/tei:title",
        ),
        ns,
    )
    abstract_parts = ["".join(element.itertext()).strip() for element in root.findall(".//tei:profileDesc/tei:abstract", ns)]
    abstract = "\n".join(part for part in abstract_parts if part)
    doi = _find_first_text(root, (".//tei:idno[@type='DOI']", ".//tei:idno[@type='doi']"), ns)
    year_text = ""
    date_el = root.find(".//tei:publicationStmt/tei:date", ns)
    if date_el is None:
        date_el = root.find(".//tei:monogr//tei:date", ns)
    if date_el is not None:
        year_text = date_el.get("when", "") or (date_el.text or "")
    year = int(year_text[:4]) if year_text[:4].isdigit() else None
    page_numbers = {
        int(element.get("n"))
        for element in root.findall(".//tei:pb", ns)
        if element.get("n") and element.get("n", "").isdigit()
    }
    lang = root.get("{http://www.w3.org/XML/1998/namespace}lang")
    return {
        "title": title or None,
        "abstract": abstract or None,
        "authors": _tei_author_names(root, ns) or None,
        "year": year,
        "doi": doi or None,
        "num_pages": max(page_numbers) if page_numbers else None,
        "lang": lang,
    }


def _parse_tei_references(tei_xml: str) -> list[dict]:
    ns = {"tei": "http://www.tei-c.org/ns/1.0"}
    try:
        root = ET.fromstring(tei_xml)
    except ET.ParseError as e:
        logger.warning(f"GROBID TEI parse error: {e}")
        return []

    refs = []
    for bibl in root.findall(".//tei:listBibl/tei:biblStruct", ns):
        title_el = bibl.find(".//tei:title[@level='a']", ns)
        if title_el is None:
            title_el = bibl.find(".//tei:title", ns)
        title = title_el.text if title_el is not None and title_el.text else ""

        authors = []
        for author in bibl.findall(".//tei:author/tei:persName", ns):
            forename = author.findtext("tei:forename", "", ns)
            surname = author.findtext("tei:surname", "", ns)
            name = f"{forename} {surname}".strip()
            if name:
                authors.append(name)

        year_el = bibl.find(".//tei:date[@type='published']", ns)
        year_text = year_el.get("when", "") if year_el is not None else ""
        year = int(year_text[:4]) if year_text and year_text[:4].isdigit() else None
        refs.append({"title": title, "authors": authors, "year": year, "raw_ref": ET.tostring(bibl, encoding="unicode")})

    return refs


async def parse_paper(
    user_id: int,
    paper_id: int,
    pdf_key: str,
    db: AsyncSession,
    *,
    pdf_bytes: bytes | None = None,
) -> ParseResult:
    logger.info(
        f"[parse] paper_id={paper_id} user_id={user_id} "
        f"document_provider={settings.DOCUMENT_PARSER_PROVIDER} reference_provider={settings.REFERENCE_PARSER_PROVIDER}"
    )

    if pdf_bytes is None:
        pdf_bytes = await download_pdf(pdf_key)

    # Clean up old MinIO figures BEFORE parsing, so the new parse can re-upload fresh images.
    await _cleanup_old_figures(user_id, paper_id)

    blocks, metadata = await _parse_document(pdf_key, pdf_bytes, user_id, paper_id)

    await _upload_figures(blocks, user_id, paper_id, pdf_bytes=pdf_bytes)

    vlm_task = asyncio.create_task(_describe_figures(blocks))

    if settings.REFERENCE_PARSER_PROVIDER == "grobid":
        try:
            grobid_metadata, references = await _extract_grobid_metadata_and_refs(pdf_bytes)
            metadata = {**metadata, **{key: value for key, value in grobid_metadata.items() if value not in (None, "", [])}}
        except Exception as exc:  # noqa: BLE001 - reference parsing should not block document ingestion.
            logger.warning(f"[parse] GROBID extraction failed, falling back to LLM references paper_id={paper_id}: {exc}")
            references = await _extract_refs_llm(blocks)
    else:
        references = await _extract_refs_llm(blocks)

    await vlm_task
    logger.info(f"[parse] extracted {len(references)} references")

    await _write_blocks(user_id, paper_id, blocks, db)
    await _write_citations(user_id, paper_id, references, db)
    await _update_paper_metadata(user_id, paper_id, metadata, db)
    await db.commit()

    return ParseResult(
        paper_id=paper_id,
        user_id=user_id,
        blocks=blocks,
        references=references,
        title=str(metadata.get("title") or ""),
        abstract=str(metadata.get("abstract") or ""),
    )


async def _cleanup_old_figures(user_id: int, paper_id: int) -> None:
    """Remove all old figure images from MinIO before re-upload so stale images don't linger."""
    try:
        from common.clients.minio import remove_objects_by_prefix
        prefix = f"{user_id}/{paper_id}/"
        await remove_objects_by_prefix(settings.MINIO_BUCKET_FIG, prefix)
        logger.info(f"[parse] cleaned figures paper_id={paper_id} prefix={prefix}")
    except Exception as exc:
        logger.warning(f"[parse] figure cleanup failed paper_id={paper_id}: {exc}")


async def _write_blocks(user_id: int, paper_id: int, blocks: list[Block], db: AsyncSession) -> None:
    await db.execute(
        text("DELETE FROM doc_blocks WHERE user_id = :user_id AND paper_id = :paper_id"),
        {"user_id": user_id, "paper_id": paper_id},
    )
    if not blocks:
        return
    # Batch insert: 1 round-trip for all blocks
    bind_params = [
        {
            "paper_id": paper_id,
            "user_id": user_id,
            "block_type": block.block_type,
            "content": block.content,
            "content_zh": block.content_zh or None,
            "page_num": block.page_num,
            "bbox": json.dumps(block.bbox) if block.bbox is not None else None,
            "image_key": block.image_key,
        }
        for block in blocks
    ]
    await db.execute(
        text("""
            INSERT INTO doc_blocks (paper_id, user_id, block_type, content, content_zh, page_num, bbox, image_key)
            VALUES (:paper_id, :user_id, :block_type, :content, :content_zh, :page_num, :bbox, :image_key)
        """),
        bind_params,
    )
    # Re-fetch to backfill block_id (LAST_INSERT_ID via manual query for reliability)
    result = await db.execute(
        text("""
            SELECT id FROM doc_blocks
            WHERE paper_id = :paper_id AND user_id = :user_id
            ORDER BY id ASC
        """),
        {"paper_id": paper_id, "user_id": user_id},
    )
    ids = [row[0] for row in result.fetchall()]
    for block, block_id in zip(blocks, ids):
        block.block_id = block_id


async def _write_citations(user_id: int, paper_id: int, references: list[dict], db: AsyncSession) -> None:
    await db.execute(
        text("""
            DELETE FROM citations
            WHERE src_paper_id = :paper_id
              AND EXISTS (
                  SELECT 1
                  FROM papers
                  WHERE papers.id = citations.src_paper_id
                    AND papers.user_id = :user_id
              )
        """),
        {"user_id": user_id, "paper_id": paper_id},
    )
    if not references:
        return

    citation_rows: list[dict[str, Any]] = []
    titles: list[str] = []
    seen_titles: set[str] = set()
    for ref in references:
        title = str(ref.get("title") or "")[:512]
        if title and title not in seen_titles:
            seen_titles.add(title)
            titles.append(title)
        citation_rows.append({
            "src_paper_id": paper_id,
            "dst_title": title,
            "raw_ref": str(ref.get("raw_ref") or "")[:65535],
        })

    title_to_id: dict[str, int] = {}
    if titles:
        match_result = await db.execute(
            text("""
                SELECT id, title
                FROM papers
                WHERE user_id = :user_id AND title IN :titles
            """).bindparams(bindparam("titles", expanding=True)),
            {"user_id": user_id, "titles": titles},
        )
        title_to_id = {str(row._mapping["title"]): int(row._mapping["id"]) for row in match_result.fetchall()}

    ref_bind_params = [
        {
            "src_paper_id": row["src_paper_id"],
            "dst_paper_id": title_to_id.get(row["dst_title"]),
            "dst_title": row["dst_title"],
            "raw_ref": row["raw_ref"],
        }
        for row in citation_rows
    ]
    await db.execute(
        text("""
            INSERT INTO citations (src_paper_id, dst_paper_id, dst_title, raw_ref)
            VALUES (:src_paper_id, :dst_paper_id, :dst_title, :raw_ref)
        """),
        ref_bind_params,
    )


def _metadata_int(value: Any) -> int | None:
    parsed = _to_int(value)
    return parsed if parsed is not None else None


def _metadata_year(value: Any) -> int | None:
    parsed = _metadata_int(value)
    if parsed is None or parsed < 1000 or parsed > 9999:
        return None
    return parsed


def _metadata_page_count(value: Any) -> int | None:
    parsed = _metadata_int(value)
    if parsed is None or parsed <= 0:
        return None
    return parsed


async def _update_paper_metadata(user_id: int, paper_id: int, metadata: dict[str, Any], db: AsyncSession) -> None:
    if not any(metadata.values()):
        return
    await db.execute(
        text("""
            UPDATE papers
            SET
                title = COALESCE(:title, title),
                abstract = COALESCE(:abstract, abstract),
                authors = COALESCE(:authors, authors),
                year = COALESCE(:year, year),
                doi = COALESCE(:doi, doi),
                num_pages = COALESCE(:num_pages, num_pages),
                lang = COALESCE(:lang, lang)
            WHERE id = :paper_id AND user_id = :user_id
        """),
        {
            "paper_id": paper_id,
            "user_id": user_id,
            "title": metadata.get("title"),
            "abstract": metadata.get("abstract"),
            "authors": _normalize_authors(metadata.get("authors")),
            "year": _metadata_year(metadata.get("year")),
            "doi": metadata.get("doi"),
            "num_pages": _metadata_page_count(metadata.get("num_pages")),
            "lang": metadata.get("lang"),
        },
    )
