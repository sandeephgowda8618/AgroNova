from collections.abc import Iterable as _Iterable
from collections.abc import Mapping as _Mapping
from typing import ClassVar as _ClassVar

from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from google.protobuf.internal import containers as _containers

DESCRIPTOR: _descriptor.FileDescriptor

class SearchFilters(_message.Message):
    __slots__ = ("crop_ids", "disease_code", "district_code")
    CROP_IDS_FIELD_NUMBER: _ClassVar[int]
    DISEASE_CODE_FIELD_NUMBER: _ClassVar[int]
    DISTRICT_CODE_FIELD_NUMBER: _ClassVar[int]
    crop_ids: _containers.RepeatedScalarFieldContainer[str]
    disease_code: str
    district_code: str
    def __init__(self, crop_ids: _Iterable[str] | None = ..., disease_code: str | None = ..., district_code: str | None = ...) -> None: ...

class SearchRequest(_message.Message):
    __slots__ = ("query", "language", "filters", "top_k")
    QUERY_FIELD_NUMBER: _ClassVar[int]
    LANGUAGE_FIELD_NUMBER: _ClassVar[int]
    FILTERS_FIELD_NUMBER: _ClassVar[int]
    TOP_K_FIELD_NUMBER: _ClassVar[int]
    query: str
    language: str
    filters: SearchFilters
    top_k: int
    def __init__(self, query: str | None = ..., language: str | None = ..., filters: SearchFilters | _Mapping | None = ..., top_k: int | None = ...) -> None: ...

class Passage(_message.Message):
    __slots__ = ("chunk_id", "document_id", "text", "title", "publisher", "section", "language", "hybrid_score", "rerank_score")
    CHUNK_ID_FIELD_NUMBER: _ClassVar[int]
    DOCUMENT_ID_FIELD_NUMBER: _ClassVar[int]
    TEXT_FIELD_NUMBER: _ClassVar[int]
    TITLE_FIELD_NUMBER: _ClassVar[int]
    PUBLISHER_FIELD_NUMBER: _ClassVar[int]
    SECTION_FIELD_NUMBER: _ClassVar[int]
    LANGUAGE_FIELD_NUMBER: _ClassVar[int]
    HYBRID_SCORE_FIELD_NUMBER: _ClassVar[int]
    RERANK_SCORE_FIELD_NUMBER: _ClassVar[int]
    chunk_id: str
    document_id: str
    text: str
    title: str
    publisher: str
    section: str
    language: str
    hybrid_score: float
    rerank_score: float
    def __init__(self, chunk_id: str | None = ..., document_id: str | None = ..., text: str | None = ..., title: str | None = ..., publisher: str | None = ..., section: str | None = ..., language: str | None = ..., hybrid_score: float | None = ..., rerank_score: float | None = ...) -> None: ...

class SearchResponse(_message.Message):
    __slots__ = ("passages", "index_version")
    PASSAGES_FIELD_NUMBER: _ClassVar[int]
    INDEX_VERSION_FIELD_NUMBER: _ClassVar[int]
    passages: _containers.RepeatedCompositeFieldContainer[Passage]
    index_version: int
    def __init__(self, passages: _Iterable[Passage | _Mapping] | None = ..., index_version: int | None = ...) -> None: ...

class GetDocumentRequest(_message.Message):
    __slots__ = ("document_id",)
    DOCUMENT_ID_FIELD_NUMBER: _ClassVar[int]
    document_id: str
    def __init__(self, document_id: str | None = ...) -> None: ...

class Document(_message.Message):
    __slots__ = ("document_id", "title", "publisher", "language", "source_url", "status", "crop_ids", "published_on")
    DOCUMENT_ID_FIELD_NUMBER: _ClassVar[int]
    TITLE_FIELD_NUMBER: _ClassVar[int]
    PUBLISHER_FIELD_NUMBER: _ClassVar[int]
    LANGUAGE_FIELD_NUMBER: _ClassVar[int]
    SOURCE_URL_FIELD_NUMBER: _ClassVar[int]
    STATUS_FIELD_NUMBER: _ClassVar[int]
    CROP_IDS_FIELD_NUMBER: _ClassVar[int]
    PUBLISHED_ON_FIELD_NUMBER: _ClassVar[int]
    document_id: str
    title: str
    publisher: str
    language: str
    source_url: str
    status: str
    crop_ids: _containers.RepeatedScalarFieldContainer[str]
    published_on: str
    def __init__(self, document_id: str | None = ..., title: str | None = ..., publisher: str | None = ..., language: str | None = ..., source_url: str | None = ..., status: str | None = ..., crop_ids: _Iterable[str] | None = ..., published_on: str | None = ...) -> None: ...
