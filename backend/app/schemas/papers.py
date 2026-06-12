import json
from datetime import datetime
from typing import Any, List, Optional

from pydantic import BaseModel, Field, field_validator


class FolderCreate(BaseModel):
    name: str
    parent_id: Optional[int] = None


class FolderResponse(BaseModel):
    id: str
    name: str
    parent_id: Optional[str] = None
    paper_count: int = 0
    created_at: datetime

    @field_validator("id", "parent_id", mode="before")
    @classmethod
    def stringify_ids(cls, value: Any) -> str | None:
        if value is None:
            return None
        return str(value)


class PaperResponse(BaseModel):
    id: str
    title: str
    authors: List[str] = Field(default_factory=list)
    journal: Optional[str] = None
    year: Optional[int] = None
    abstract: Optional[str] = None
    folder_id: Optional[str] = None
    status: str  # "pending", "parsing", "indexing", "completed", "failed"
    file_key: str
    file_size: int = 0
    pages: int = 0
    created_at: datetime
    updated_at: Optional[datetime] = None
    batch_id: Optional[str] = None

    @field_validator("id", "folder_id", mode="before")
    @classmethod
    def stringify_ids(cls, value: Any) -> str | None:
        if value is None:
            return None
        return str(value)

    @field_validator("authors", mode="before")
    @classmethod
    def normalize_authors(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                try:
                    parsed = json.loads(stripped)
                except json.JSONDecodeError:
                    parsed = None
                if isinstance(parsed, list):
                    return [str(item) for item in parsed if item not in (None, "")]
            return [part.strip() for part in stripped.split(",") if part.strip()]
        if isinstance(value, (list, tuple)):
            return [str(item) for item in value if item not in (None, "")]
        return [str(value)]


class PaperUploadResponse(BaseModel):
    batch_id: str
    tasks: List[str]


class PaperDetailResponse(PaperResponse):
    meta_data: Optional[dict[str, Any]] = None
