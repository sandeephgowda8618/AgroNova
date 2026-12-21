from collections.abc import Iterable as _Iterable
from collections.abc import Mapping as _Mapping
from typing import ClassVar as _ClassVar

from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from google.protobuf.internal import containers as _containers

DESCRIPTOR: _descriptor.FileDescriptor

class ListDiagnosesRequest(_message.Message):
    __slots__ = ("user_id", "limit")
    USER_ID_FIELD_NUMBER: _ClassVar[int]
    LIMIT_FIELD_NUMBER: _ClassVar[int]
    user_id: str
    limit: int
    def __init__(self, user_id: str | None = ..., limit: int | None = ...) -> None: ...

class Diagnosis(_message.Message):
    __slots__ = ("id", "crop", "top_class", "confidence", "outcome", "created_at", "user_id", "model_version")
    ID_FIELD_NUMBER: _ClassVar[int]
    CROP_FIELD_NUMBER: _ClassVar[int]
    TOP_CLASS_FIELD_NUMBER: _ClassVar[int]
    CONFIDENCE_FIELD_NUMBER: _ClassVar[int]
    OUTCOME_FIELD_NUMBER: _ClassVar[int]
    CREATED_AT_FIELD_NUMBER: _ClassVar[int]
    USER_ID_FIELD_NUMBER: _ClassVar[int]
    MODEL_VERSION_FIELD_NUMBER: _ClassVar[int]
    id: str
    crop: str
    top_class: str
    confidence: float
    outcome: str
    created_at: str
    user_id: str
    model_version: str
    def __init__(self, id: str | None = ..., crop: str | None = ..., top_class: str | None = ..., confidence: float | None = ..., outcome: str | None = ..., created_at: str | None = ..., user_id: str | None = ..., model_version: str | None = ...) -> None: ...

class ListDiagnosesResponse(_message.Message):
    __slots__ = ("diagnoses",)
    DIAGNOSES_FIELD_NUMBER: _ClassVar[int]
    diagnoses: _containers.RepeatedCompositeFieldContainer[Diagnosis]
    def __init__(self, diagnoses: _Iterable[Diagnosis | _Mapping] | None = ...) -> None: ...

class GetDiagnosisRequest(_message.Message):
    __slots__ = ("diagnosis_id",)
    DIAGNOSIS_ID_FIELD_NUMBER: _ClassVar[int]
    diagnosis_id: str
    def __init__(self, diagnosis_id: str | None = ...) -> None: ...
