"""Thin wrapper around the Pinecone SDK using integrated embeddings.

We use Pinecone's hosted inference: upsert raw text + metadata, query by
text. Pinecone embeds server-side via the model configured at
index-creation time. No embedding round-trip lives in our code.

The index is a *document* index (schema-based), so all reads and writes go
through the Documents API (`index.documents.*`). The legacy Records API
(`upsert_records` / `search`) rejects document indexes with
"reads must go through the documents API".

Rate-limit handling: upserts retry with exponential backoff (tenacity).
If all retries exhaust, the records are buffered in memory and drained
on the next successful upsert call. Nothing surfaces to the user.
"""

import logging
import threading
from collections import deque
from dataclasses import dataclass
from typing import Any, Iterable

from pinecone import Pinecone, RateLimitError, TextQuery
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
    before_sleep_log,
)

from config.settings import settings
from rag.formatter import FormattedRecord

logger = logging.getLogger(__name__)

_pinecone: Pinecone | None = None
_index = None
_text_field: str | None = None

_pending_buffer: deque[list[dict]] = deque()
_buffer_lock = threading.Lock()


def _reset_for_tests() -> None:
    """Hook for tests: drop the module-level Pinecone client + index handle."""
    global _pinecone, _index, _text_field
    _pinecone = None
    _index = None
    _text_field = None


def _client() -> Pinecone:
    global _pinecone
    if _pinecone is None:
        _pinecone = Pinecone(api_key=settings.pinecone_api_key)
    return _pinecone


def _index_handle():
    global _index
    if _index is None:
        _index = _client().Index(settings.pinecone_index_name)
    return _index


def _text_field_name() -> str:
    """Name of the index field Pinecone embeds (from the index schema).

    Read once from the control plane and cached. The name is whatever the
    index was created with (e.g. ``values_text``); we look for the schema
    field carrying the embedding config. Falls back to ``values_text`` if
    the schema cannot be read.
    """
    global _text_field
    if _text_field is None:
        field = None
        try:
            schema = _client().indexes.describe(settings.pinecone_index_name).schema
            for name, spec in (schema.fields or {}).items():
                if getattr(spec, "embed", None) or getattr(spec, "model", None):
                    field = name
                    break
        except Exception as e:  # noqa: BLE001 — best-effort; fall back below
            logger.warning(f"Pinecone: could not read index schema ({e}); assuming 'values_text'")
        _text_field = field or "values_text"
    return _text_field


def ensure_index() -> None:
    """Create the configured index if it doesn't exist. Idempotent."""
    client = _client()
    if client.has_index(settings.pinecone_index_name):
        return
    client.create_index_for_model(
        name=settings.pinecone_index_name,
        cloud=settings.pinecone_cloud,
        region=settings.pinecone_region,
        embed={
            "model": settings.pinecone_embed_model,
            "field_map": {"text": "values_text"},
        },
    )


@retry(
    retry=retry_if_exception_type(RateLimitError),
    stop=stop_after_attempt(4),
    wait=wait_exponential(multiplier=2, min=2, max=30),
    before_sleep=before_sleep_log(logger, logging.WARNING),
    reraise=True,
)
def _upsert_batch(payload: list[dict]) -> None:
    _index_handle().documents.upsert(
        namespace=settings.pinecone_namespace,
        documents=payload,
    )


def _drain_buffer() -> int:
    """Try to flush any previously buffered records. Returns count flushed."""
    flushed = 0
    with _buffer_lock:
        while _pending_buffer:
            batch = _pending_buffer[0]
            try:
                _upsert_batch(batch)
                _pending_buffer.popleft()
                flushed += len(batch)
            except RateLimitError:
                break
    return flushed


def upsert_texts(records: Iterable[FormattedRecord], user_id: str) -> dict[str, int]:
    """Upsert FormattedRecords to Pinecone, stamping each with user_id.

    Records all live in the same namespace; per-user scoping is enforced
    at query time via a metadata filter on `user_id`.
    """
    records_list = list(records)
    if not records_list:
        return {"indexed": 0}

    payload = [
        {"_id": r.id, _text_field_name(): r.values_text, "user_id": user_id, **r.metadata}
        for r in records_list
    ]

    drained = _drain_buffer()
    if drained:
        logger.info(f"Pinecone: flushed {drained} buffered records")

    try:
        _upsert_batch(payload)
    except RateLimitError:
        with _buffer_lock:
            _pending_buffer.append(payload)
        logger.warning(f"Pinecone: rate-limited, buffered {len(payload)} records ({len(_pending_buffer)} batches pending)")

    return {"indexed": len(records_list)}


def forget(user_id: str) -> dict[str, Any]:
    """Delete every document belonging to a user (right-to-be-forgotten).

    Deletes by metadata filter on `user_id` within the shared namespace.
    The Documents API supports filtered delete, so this works on a
    schema-based (document) index.
    """
    _index_handle().documents.delete(
        namespace=settings.pinecone_namespace,
        filter={"user_id": {"$eq": user_id}},
    )
    return {"deleted": True}


def delete_ids(ids: list[str], user_id: str) -> dict[str, Any]:
    """Delete specific documents by id — but only those owned by ``user_id``.

    The Documents API rejects ``ids`` and ``filter`` in the same call, so
    ownership is verified with a fetch first; ids that belong to another
    user are left untouched.
    """
    if not ids:
        return {"deleted": 0}

    fetched = _index_handle().documents.fetch(
        namespace=settings.pinecone_namespace,
        ids=list(ids),
    )
    owned = [
        doc_id
        for doc_id, doc in fetched.documents.items()
        if doc.get("user_id") == user_id
    ]
    if not owned:
        return {"deleted": 0}

    _index_handle().documents.delete(
        namespace=settings.pinecone_namespace,
        ids=owned,
    )
    return {"deleted": len(owned)}


@dataclass(frozen=True)
class QueryHit:
    id: str
    score: float
    values_text: str
    metadata: dict[str, Any]


def query(
    text: str,
    user_id: str,
    top_k: int = 8,
    time_range: tuple[int, int] | None = None,
) -> list[QueryHit]:
    """Query Pinecone by text, scoped to user_id, optionally within a time range.

    The user_id filter is mandatory — without it, the result set would
    include other users' vectors that share the same namespace.
    """
    text_field = _text_field_name()
    metadata_filter: dict[str, Any] = {"user_id": {"$eq": user_id}}
    if time_range is not None:
        lo, hi = time_range
        metadata_filter["timestamp"] = {"$gte": lo, "$lte": hi}
    response = _index_handle().documents.search(
        namespace=settings.pinecone_namespace,
        score_by=[TextQuery(query=text, fields=[text_field])],
        top_k=top_k,
        include_fields=["*"],
        filter=metadata_filter,
    )
    hits = []
    for match in response.matches:
        doc = match.to_dict()
        hits.append(QueryHit(
            id=str(doc.get("_id", "")),
            score=float(doc.get("_score") or 0.0),
            values_text=doc.get(text_field, ""),
            metadata={k: v for k, v in doc.items()
                      if k not in ("_id", "_score", text_field)},
        ))
    return hits
