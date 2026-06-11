"""
vectorizer: dense+sparse embeddings → Milvus bulk insert.

Dense:  embed_texts() from common/clients/llm.py
Sparse: rank-bm25 BM25Okapi, token hashed to uint32 space
"""
from __future__ import annotations

import json

import xxhash
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from common.clients.llm import embed_texts
from common.clients.milvus import bulk_insert, delete_by_paper
from common.config import settings
from common.logging import logger
from services.indexing.chunker import Chunk


_SPARSE_FALLBACK = {1: 0.001}


def _tokenize(s: str) -> list[str]:
    return s.lower().split()


def _is_english(text: str) -> bool:
    if not text:
        return False
    ascii_chars = sum(1 for c in text if ord(c) < 128)
    return ascii_chars / len(text) > 0.6


def _zh_embedding_text(chunk: Chunk) -> str:
    content_zh = chunk.content_zh.strip() if chunk.content_zh else ""
    if content_zh and not (_is_english(content_zh) and len(content_zh) <= 200):
        return content_zh
    return chunk.content_en


def _token_id(token: str) -> int:
    return xxhash.xxh32(token).intdigest() % (2**20)


def _bm25_sparse(chunks: list[Chunk]) -> list[dict[int, float]]:
    from rank_bm25 import BM25Okapi

    corpus = [_tokenize(c.content_en) for c in chunks]
    if not any(corpus):
        return [_SPARSE_FALLBACK.copy() for _ in chunks]

    bm25 = BM25Okapi(corpus)
    avgdl: float = bm25.avgdl
    k1: float = bm25.k1
    b: float = bm25.b

    sparse_vecs: list[dict[int, float]] = []
    for doc_tokens in corpus:
        if not doc_tokens:
            sparse_vecs.append(_SPARSE_FALLBACK.copy())
            continue
        dl = len(doc_tokens)
        # Count term frequency in this document.
        tf_map: dict[str, int] = {}
        for t in doc_tokens:
            tf_map[t] = tf_map.get(t, 0) + 1
        # Build per-term BM25 score: idf * BM25-TF for each unique token.
        vec: dict[int, float] = {}
        for token, tf in tf_map.items():
            idf = bm25.idf.get(token, 0.0)
            if idf <= 0:
                continue
            score = idf * (tf * (k1 + 1)) / (tf + k1 * (1 - b + b * dl / avgdl))
            if score > 0:
                tid = _token_id(token)
                vec[tid] = max(vec.get(tid, 0.0), score)
        sparse_vecs.append(vec if vec else _SPARSE_FALLBACK.copy())
    return sparse_vecs


async def vectorize_and_store(
    chunks: list[Chunk],
    user_id: int,
    paper_id: int,
    folder_id: int | None,
    db: AsyncSession,
) -> None:
    if not chunks:
        return

    logger.info(f"[vectorizer] vectorizing {len(chunks)} chunks for paper_id={paper_id}")

    content_en_list = [c.content_en for c in chunks]
    # Batch en and zh together to avoid a second embedding round-trip.
    content_zh_list = [_zh_embedding_text(c) for c in chunks]
    all_vecs = await embed_texts(content_en_list + content_zh_list)
    n = len(chunks)
    dense_vecs = all_vecs[:n]
    dense_zh_vecs = all_vecs[n:]
    sparse_vecs = _bm25_sparse(chunks)

    await delete_by_paper(user_id, paper_id)

    records: list[dict] = []
    for chunk, dense, dense_zh, sparse in zip(chunks, dense_vecs, dense_zh_vecs, sparse_vecs):
        chunk_id = xxhash.xxh64(chunk.content_en + str(paper_id)).hexdigest()
        records.append({
            "id":           chunk_id,
            "dense_vec":    dense,
            "dense_vec_zh": dense_zh,
            "sparse_vec":   sparse if sparse else _SPARSE_FALLBACK.copy(),
            "content_en": chunk.content_en[:8192],
            "content_zh": (chunk.content_zh or "")[:4096],
            "user_id":    user_id,
            "paper_id":   paper_id,
            "folder_id":  folder_id if folder_id is not None else 0,
            "acl":        "",
            "chunk_type": chunk.block_type,
            "section":    (chunk.section or "")[:512],
            "page_num":   chunk.page_num or 0,
            "bbox":       json.dumps(chunk.bbox) if chunk.bbox else "",
            "block_id":   chunk.block_id or 0,
            "image_key":  chunk.image_key or "",
        })

    await bulk_insert(records)

    await db.execute(
        text("""
            UPDATE papers
            SET chunk_count = :count
            WHERE id = :paper_id AND user_id = :user_id
        """),
        {"count": len(records), "paper_id": paper_id, "user_id": user_id},
    )
    await db.commit()
    logger.info(f"[vectorizer] done: {len(records)} chunks, paper_id={paper_id}")
