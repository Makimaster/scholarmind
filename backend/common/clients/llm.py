"""
OpenAI-compatible client for LLM / Embedding / Rerank / VLM.
All providers (qwen, deepseek, openai, dashscope) share the same interface.
"""
import asyncio
import json
import re
from collections.abc import AsyncGenerator
from typing import Any

import httpx
from openai import AsyncOpenAI

from common.config import settings
from common.logging import logger
from common.prompts import load_prompt, render_prompt

LLM_TIMEOUT = 120
LLM_MAX_RETRIES = 2
EMBED_TIMEOUT = 60
EMBED_MAX_RETRIES = 2
VLM_TIMEOUT = 60
VLM_MAX_RETRIES = 2
RERANK_TIMEOUT = 30


# ---------------------------------------------------------------------------
# Client singletons
# ---------------------------------------------------------------------------

def _llm_client() -> AsyncOpenAI:
    return AsyncOpenAI(
        base_url=settings.LLM_BASE_URL,
        api_key=settings.LLM_API_KEY,
        timeout=LLM_TIMEOUT,
        max_retries=LLM_MAX_RETRIES,
    )


def _embedding_client() -> AsyncOpenAI:
    return AsyncOpenAI(
        base_url=settings.EMBEDDING_BASE_URL,
        api_key=settings.EMBEDDING_API_KEY or "none",
        timeout=EMBED_TIMEOUT,
        max_retries=EMBED_MAX_RETRIES,
    )


# ---------------------------------------------------------------------------
# LLM
# ---------------------------------------------------------------------------

async def chat_complete(
    prompt: str,
    *,
    system: str = "You are a helpful assistant.",
    model: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    json_mode: bool = False,
) -> str:
    client = _llm_client()
    kwargs: dict[str, Any] = {
        "model": model or settings.LLM_MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        "temperature": temperature if temperature is not None else settings.LLM_TEMPERATURE,
        "max_tokens": max_tokens or settings.LLM_MAX_TOKENS,
    }
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}

    resp = await client.chat.completions.create(**kwargs)
    return resp.choices[0].message.content or ""


async def chat_complete_stream(
    prompt: str,
    *,
    system: str = "You are a helpful assistant.",
    model: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> AsyncGenerator[str, None]:
    client = _llm_client()
    stream = await client.chat.completions.create(
        model=model or settings.LLM_MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        temperature=temperature if temperature is not None else settings.LLM_TEMPERATURE,
        max_tokens=max_tokens or settings.LLM_MAX_TOKENS,
        stream=True,
    )
    async for chunk in stream:
        choices = getattr(chunk, "choices", None) or []
        if not choices:
            continue
        delta = getattr(choices[0], "delta", None)
        content = getattr(delta, "content", None)
        if content:
            yield content


async def chat_complete_json(prompt: str, **kwargs) -> Any:
    """Call LLM and parse the response as JSON. Retries once on parse failure."""
    kwargs["json_mode"] = True
    text = await chat_complete(prompt, **kwargs)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Strip markdown code fences if present
        cleaned = re.sub(r"```(?:json)?\s*|\s*```", "", text).strip()
        return json.loads(cleaned)


# ---------------------------------------------------------------------------
# VLM (multimodal)
# ---------------------------------------------------------------------------

async def vlm_describe_image(image_url: str, caption: str = "") -> str:
    """Generate a Chinese description for a figure using VLM."""
    user_prompt = render_prompt(load_prompt("figure_caption"), caption=caption)

    client = AsyncOpenAI(
        base_url=settings.VLM_BASE_URL,
        api_key=settings.VLM_API_KEY,
        timeout=VLM_TIMEOUT,
        max_retries=VLM_MAX_RETRIES,
    )
    resp = await client.chat.completions.create(
        model=settings.VLM_MODEL,
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": image_url}},
                    {"type": "text", "text": user_prompt},
                ],
            }
        ],
        max_tokens=256,  # VLM image description max tokens
    )
    return resp.choices[0].message.content or ""


# ---------------------------------------------------------------------------
# Embedding
# ---------------------------------------------------------------------------

async def embed_texts(texts: list[str]) -> list[list[float]]:
    """Batch embed texts, respecting EMBEDDING_BATCH size."""
    client = _embedding_client()
    results: list[list[float]] = []
    batch = max(1, min(settings.EMBEDDING_BATCH, 10))

    for i in range(0, len(texts), batch):
        chunk = texts[i : i + batch]
        resp = await client.embeddings.create(
            model=settings.EMBEDDING_MODEL,
            input=chunk,
        )
        results.extend([item.embedding for item in resp.data])
    return results


# ---------------------------------------------------------------------------
# Rerank
# ---------------------------------------------------------------------------

async def rerank(query: str, documents: list[str], top_n: int | None = None) -> list[dict]:
    """
    Call the rerank endpoint. Returns list of {index, score} sorted by score desc.
    Supports dashscope (OpenAI-compatible rerank) and local TEI /rerank.
    """
    top_n = top_n or settings.RERANK_TOP_N

    if settings.RERANK_PROVIDER == "dashscope":
        return await _rerank_dashscope(query, documents, top_n)
    else:
        return await _rerank_tei(query, documents, top_n)


async def _rerank_dashscope(query: str, documents: list[str], top_n: int) -> list[dict]:
    async with httpx.AsyncClient(timeout=RERANK_TIMEOUT) as client:
        resp = await client.post(
            f"{settings.RERANK_BASE_URL}/rerank",
            headers={
                "Authorization": f"Bearer {settings.RERANK_API_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "model": settings.RERANK_MODEL,
                "query": query,
                "documents": documents,
                "top_n": top_n,
                "return_documents": False,
            },
        )
        resp.raise_for_status()
        data = resp.json()
        # Dashscope returns {"results": [{"index": int, "relevance_score": float}]}
        results = data.get("results", [])
        return [{"index": r["index"], "score": r.get("relevance_score", 0.0)} for r in results]


def _normalize_rerank_items(data: Any, document_count: int) -> list[dict[str, float | int]]:
    if isinstance(data, dict):
        raw_items = data.get("results") or data.get("data") or []
    else:
        raw_items = data
    if not isinstance(raw_items, list):
        return []

    normalized: list[dict[str, float | int]] = []
    for fallback_index, item in enumerate(raw_items):
        if not isinstance(item, dict):
            continue
        raw_index = item.get("index", fallback_index)
        try:
            index = int(raw_index)
        except (TypeError, ValueError):
            continue
        if index < 0 or index >= document_count:
            continue
        raw_score = item.get("score", item.get("relevance_score", 0.0))
        try:
            score = float(raw_score)
        except (TypeError, ValueError):
            continue
        normalized.append({"index": index, "score": score})
    return sorted(normalized, key=lambda x: x["score"], reverse=True)


async def _rerank_tei(query: str, documents: list[str], top_n: int) -> list[dict]:
    async with httpx.AsyncClient(timeout=RERANK_TIMEOUT) as client:
        resp = await client.post(
            settings.RERANK_BASE_URL,
            json={"query": query, "texts": documents, "truncate": True},
        )
        resp.raise_for_status()
        data = resp.json()
        return _normalize_rerank_items(data, len(documents))[:top_n]
