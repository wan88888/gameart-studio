"""Stable API contracts for Studio jobs, assets and integrations."""

from typing import Literal

from pydantic import BaseModel, Field


class LoginResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"]
    expires_in: int


class Submission(BaseModel):
    ids: list[str]
    batch: str


class JobStatus(BaseModel):
    timeline: list[dict] = Field(default_factory=list)
    tool: str = ""
    brief: str
    style: str
    size: str
    templates: dict[str, str]
    model: str | None
    paid: bool
    id: str
    name: str
    kind: str
    status: Literal["queued", "running", "done", "cancelled", "failed"]
    asset: str | None
    error: str
    created: int
    batch: str
    parent: str
    stage: str
    qc: str
    cancel_requested: int
    verdict: str | None
    packaged: int
    view: str
    mode: str
    action: str
    cells: str
    split: int = 0


class SaveAsset(BaseModel):
    timing: dict | None = None
    origin: str = ""
    name: str
    kind: str
    source: str = Field(description="PNG、JPEG 或 WebP 的 Base64 data URL")
    family: str | None = None
    cols: int = Field(1, ge=1, le=128)
    rows: int = Field(1, ge=1, le=128)
    count: int | None = Field(None, ge=1, le=256)
    fps: int = Field(10, ge=1, le=30)
