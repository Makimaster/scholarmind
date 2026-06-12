from datetime import datetime
from typing import Any, List, Optional

from pydantic import BaseModel, field_validator


class IngestBatchResponse(BaseModel):
    batch_id: str
    status: str  # "pending", "processing", "completed", "failed"
    total_tasks: int
    completed_tasks: int
    failed_tasks: int
    created_at: datetime


class IngestTaskResponse(BaseModel):
    id: str
    paper_id: Optional[str] = None
    status: str  # "pending", "parsing", "indexing", "completed", "failed"
    stage: str  # "parsing", "indexing", "completed", "failed"
    progress: float  # 0.0 to 100.0
    error: Optional[str] = None
    updated_at: datetime

    @field_validator("id", "paper_id", mode="before")
    @classmethod
    def stringify_ids(cls, value: Any) -> str | None:
        if value is None:
            return None
        return str(value)


class TaskRetryResponse(BaseModel):
    task_id: str
    status: str
    message: str
