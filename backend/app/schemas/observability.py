from __future__ import annotations

from datetime import datetime
from typing import Any, List, Optional

from pydantic import BaseModel, field_validator


class QueryLogResponse(BaseModel):
    id: str
    user_id: int
    question: str
    rewritten_query: Optional[str] = None
    retrieved_chunk_ids: List[str] = []
    latency_ms: int
    prompt_tokens: int = 0
    completion_tokens: int = 0
    feedback: Optional[int] = None
    created_at: datetime

    @field_validator("id", mode="before")
    @classmethod
    def stringify_id(cls, value: Any) -> str:
        return str(value)


class IngestionTaskResponse(BaseModel):
    id: str
    paper_id: Optional[str] = None
    title: str
    file_name: str
    status: str
    stage: str
    progress: float
    error_msg: Optional[str] = None
    started_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    @field_validator("id", "paper_id", mode="before")
    @classmethod
    def stringify_ids(cls, value: Any) -> str | None:
        if value is None:
            return None
        return str(value)


class AccessLogResponse(BaseModel):
    id: str
    user_id: Optional[int] = None
    path: str
    method: str
    status_code: int
    ip_address: str
    created_at: datetime

    @field_validator("id", mode="before")
    @classmethod
    def stringify_id(cls, value: Any) -> str:
        return str(value)


class StatsOverviewResponse(BaseModel):
    paper_count: int
    chunk_count: int
    total_queries: int
    average_latency_ms: float
