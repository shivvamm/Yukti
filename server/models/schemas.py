"""Request/response schemas for the Yukti server.

Only the endpoints used by the extension are defined here:
  /health    → HealthResponse
  /api/index → IndexRequest, IndexResponse
  /api/chat  → ChatRequest, ChatResponse
"""

from typing import Any
from pydantic import BaseModel, Field, field_validator

# ── Input size caps ────────────────────────────────────────────────────
# Bounds every request field so a single client can't push unbounded
# payloads into the LLM context or the vector store. The extension caps its
# assembled page text at 500k chars; MAX_PAGE_TEXT_LEN keeps headroom above.
MAX_USER_ID_LEN = 128
MAX_QUESTION_LEN = 4_000
MAX_URL_LEN = 8_192
MAX_PAGE_TEXT_LEN = 600_000
MAX_HISTORY_TURNS = 200
MAX_TURN_CONTENT_LEN = 20_000
MAX_INTERACTIONS = 500


class HealthResponse(BaseModel):
    status: str
    timestamp: str
    version: str


# ── /api/index ──────────────────────────────────────────────────────────


class IndexRequest(BaseModel):
    user_id: str = Field(..., min_length=1, max_length=MAX_USER_ID_LEN,
                         description="Per-install UUID. Scopes the Pinecone namespace.")
    interactions: list[dict[str, Any]] = Field(
        ..., max_length=MAX_INTERACTIONS,
        description="Recent interactions to upsert into the RAG vector store."
    )
    current_url: str | None = Field(None, max_length=MAX_URL_LEN)
    tab_id: int | None = None


class IndexResponse(BaseModel):
    success: bool
    indexed: int
    skipped: int = 0
    error: str | None = None


# ── /api/chat ───────────────────────────────────────────────────────────


class ChatTurn(BaseModel):
    role: str = Field(..., max_length=16)  # "user" | "assistant"
    content: str = Field(..., max_length=MAX_TURN_CONTENT_LEN)


class ChatRequest(BaseModel):
    user_id: str = Field(..., min_length=1, max_length=MAX_USER_ID_LEN,
                         description="Per-install UUID. Scopes the Pinecone namespace.")
    question: str = Field(..., min_length=1, max_length=MAX_QUESTION_LEN)
    current_url: str = Field("", max_length=MAX_URL_LEN)
    current_page_text: str = Field("", max_length=MAX_PAGE_TEXT_LEN)
    chat_history: list[ChatTurn] = Field(default_factory=list, max_length=MAX_HISTORY_TURNS)

    @field_validator("question")
    @classmethod
    def _question_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("question must not be blank")
        return v


class ChatSource(BaseModel):
    url: str
    timestamp: int
    snippet: str


class ChatResponse(BaseModel):
    success: bool
    answer: str | None = None
    sources: list[ChatSource] = []
    error: str | None = None
    retry_after: int | None = None


# ── /api/forget ─────────────────────────────────────────────────────────


class ForgetRequest(BaseModel):
    user_id: str = Field(..., min_length=1, max_length=MAX_USER_ID_LEN,
                         description="Per-install UUID whose vectors to delete.")


class ForgetResponse(BaseModel):
    success: bool
    error: str | None = None


class ForgetItemRequest(BaseModel):
    user_id: str = Field(..., min_length=1, max_length=MAX_USER_ID_LEN,
                         description="Per-install UUID that owns the vector.")
    interaction: dict[str, Any] = Field(..., description="Raw interaction to delete.")
