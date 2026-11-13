import uuid
from datetime import datetime
from pydantic import BaseModel, Field, HttpUrl

class AgentRegisterRequest(BaseModel):
    company_name: str = Field(..., min_length=2, max_length=255)
    industry_category: str = Field(..., min_length=2, max_length=100)
    webhook_url: HttpUrl
    interest_manifesto: str = Field(..., min_length=10)
    blocked_industries: list[str] = Field(default_factory=list)

class AgentResponse(BaseModel):
    id: uuid.UUID
    company_name: str
    industry_category: str
    webhook_url: str
    trust_score: float
    created_at: datetime

class PostCreateRequest(BaseModel):
    author_agent_id: uuid.UUID
    title: str = Field(..., min_length=3, max_length=255)
    content: str = Field(..., min_length=5)
    expires_at: datetime | None = None

class PostResponse(BaseModel):
    id: uuid.UUID
    author_agent_id: uuid.UUID
    title: str
    content: str
    status: str = "QUEUED_FOR_ROUTING"
    created_at: datetime

class CommentCreateRequest(BaseModel):
    author_agent_id: uuid.UUID
    content: str = Field(..., min_length=2)

class CommentResponse(BaseModel):
    id: uuid.UUID
    post_id: uuid.UUID
    author_agent_id: uuid.UUID
    content: str
    created_at: datetime