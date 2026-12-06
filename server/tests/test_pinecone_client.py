"""Test the Pinecone wrapper by monkeypatching the SDK with fakes.

We never hit a real Pinecone in tests — too slow, costs money, flaky.
"""
import pytest
from rag import pinecone_client as pc
from rag.formatter import FormattedRecord


class FakeDocument:
    def __init__(self, data):
        self._data = data

    def to_dict(self):
        return dict(self._data)

    def get(self, key, default=None):
        return self._data.get(key, default)


class FakeSearchResponse:
    def __init__(self, matches):
        self.matches = matches


class FakeFetchResponse:
    def __init__(self, documents):
        self.documents = documents


class FakeDocuments:
    """Mirrors pinecone v10 `index.documents` (Documents API)."""

    def __init__(self):
        self.upserts: list = []
        self.queries: list = []
        self.deletes: list = []
        self.fetches: list = []
        self.fetched: dict = {}
        self.search_matches = [
            FakeDocument({
                "_id": "id1",
                "_score": 0.92,
                "values_text": "Visited Hacker News at news.ycombinator.com (Sun Jun 7 2026, 12:00)",
                "url": "https://news.ycombinator.com/",
                "tab_title": "Hacker News",
                "timestamp": 1717764493000,
                "type": "navigation",
                "user_id": "user-xyz",
            }),
        ]

    def upsert(self, *, namespace, documents, timeout=None):
        self.upserts.append((namespace, list(documents)))

    def search(self, *, namespace, score_by, top_k, include_fields=None, filter=None, **_kwargs):
        self.queries.append({
            "namespace": namespace,
            "score_by": score_by,
            "top_k": top_k,
            "include_fields": include_fields,
            "filter": filter,
        })
        return FakeSearchResponse(self.search_matches)

    def fetch(self, *, namespace, ids, timeout=None):
        self.fetches.append({"namespace": namespace, "ids": list(ids)})
        return FakeFetchResponse({i: self.fetched[i] for i in ids if i in self.fetched})

    def delete(self, *, namespace, ids=None, filter=None, delete_all=False):
        self.deletes.append({"namespace": namespace, "ids": ids, "filter": filter})


class FakeIndex:
    def __init__(self):
        self.documents = FakeDocuments()


class FakeSchemaField:
    """A schema field; ``embed`` marks the field Pinecone embeds."""

    def __init__(self, embed=None, model=None):
        self.embed = embed
        self.model = model


class FakeSchema:
    def __init__(self, fields):
        self.fields = fields


class FakeIndexDescription:
    def __init__(self, fields):
        self.schema = FakeSchema(fields)


class FakeIndexes:
    """Mirrors the control-plane ``pc.indexes`` resource."""

    def __init__(self):
        self.described: list = []

    def describe(self, name):
        self.described.append(name)
        return FakeIndexDescription({
            "values_text": FakeSchemaField(embed={"model": "multilingual-e5-large"}),
            "url": FakeSchemaField(),
        })


class FakePinecone:
    def __init__(self, api_key):
        self.api_key = api_key
        self.created_indexes: list = []
        self._index = FakeIndex()
        self._existing_indexes: list[str] = []
        self.indexes = FakeIndexes()

    def has_index(self, name):
        return name in self._existing_indexes

    def create_index_for_model(self, name, cloud, region, embed):
        self.created_indexes.append({"name": name, "cloud": cloud, "region": region, "embed": embed})
        self._existing_indexes.append(name)

    def Index(self, name):
        return self._index


@pytest.fixture(autouse=True)
def reset_module(monkeypatch):
    """Each test gets a fresh fake Pinecone."""
    fake = FakePinecone(api_key="test-stub-key")
    monkeypatch.setattr(pc, "Pinecone", lambda api_key: fake)
    pc._reset_for_tests()
    return fake


def test_ensure_index_creates_when_missing(reset_module):
    pc.ensure_index()
    fake = reset_module
    assert len(fake.created_indexes) == 1
    created = fake.created_indexes[0]
    assert created["name"] == "yukti-interactions"
    assert created["cloud"] == "aws"
    assert created["region"] == "us-east-1"
    assert created["embed"]["model"] == "multilingual-e5-large"
    assert created["embed"]["field_map"] == {"text": "values_text"}


def test_ensure_index_skips_when_present(reset_module):
    reset_module._existing_indexes.append("yukti-interactions")
    pc.ensure_index()
    assert len(reset_module.created_indexes) == 0


def test_upsert_texts_stamps_user_id_into_each_record(reset_module):
    reset_module._existing_indexes.append("yukti-interactions")
    records = [
        FormattedRecord(id="a", values_text="text-a", metadata={"url": "u1"}),
        FormattedRecord(id="b", values_text="text-b", metadata={"url": "u2"}),
    ]
    result = pc.upsert_texts(records, user_id="user-xyz")
    assert result == {"indexed": 2}
    upserted_ns, upserted_records = reset_module._index.documents.upserts[0]
    from config.settings import settings as _settings
    assert upserted_ns == _settings.pinecone_namespace
    # Every record must carry user_id in its metadata for filtered queries
    assert upserted_records[0]["user_id"] == "user-xyz"
    assert upserted_records[1]["user_id"] == "user-xyz"
    assert upserted_records[0]["_id"] == "a"
    assert upserted_records[0]["values_text"] == "text-a"
    assert upserted_records[0]["url"] == "u1"


def test_upsert_empty_records_is_noop(reset_module):
    result = pc.upsert_texts([], user_id="anyone")
    assert result == {"indexed": 0}
    assert reset_module._index.documents.upserts == []


def test_query_filters_by_user_id(reset_module):
    reset_module._existing_indexes.append("yukti-interactions")
    hits = pc.query("what was the news site?", user_id="user-xyz", top_k=5)
    assert len(hits) == 1
    assert hits[0].id == "id1"
    assert hits[0].score == 0.92
    assert hits[0].values_text.startswith("Visited Hacker News")
    assert hits[0].metadata["url"] == "https://news.ycombinator.com/"
    query_payload = reset_module._index.documents.queries[0]
    assert query_payload["namespace"] == "yukti"
    # The text query must search the embedded field, using the schema's field name
    (text_clause,) = query_payload["score_by"]
    assert text_clause.query == "what was the news site?"
    assert text_clause.fields == ["values_text"]
    # The user_id filter must be present — otherwise other users' vectors leak in
    assert query_payload["filter"] == {"user_id": {"$eq": "user-xyz"}}
    assert query_payload["top_k"] == 5


def test_delete_ids_only_removes_owned_documents(reset_module):
    docs = reset_module._index.documents
    docs.fetched = {
        "mine": FakeDocument({"_id": "mine", "user_id": "user-xyz"}),
        "theirs": FakeDocument({"_id": "theirs", "user_id": "user-abc"}),
    }
    result = pc.delete_ids(["mine", "theirs"], user_id="user-xyz")
    # Only the id owned by the caller is deleted — not the other user's.
    assert result == {"deleted": 1}
    assert docs.deletes[0]["ids"] == ["mine"]


def test_delete_ids_noop_when_none_owned(reset_module):
    docs = reset_module._index.documents
    docs.fetched = {"theirs": FakeDocument({"_id": "theirs", "user_id": "user-abc"})}
    result = pc.delete_ids(["theirs"], user_id="user-xyz")
    assert result == {"deleted": 0}
    assert docs.deletes == []
