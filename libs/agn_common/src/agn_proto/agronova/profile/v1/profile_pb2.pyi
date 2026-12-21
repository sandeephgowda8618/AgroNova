from collections.abc import Iterable as _Iterable
from collections.abc import Mapping as _Mapping
from typing import ClassVar as _ClassVar

from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from google.protobuf.internal import containers as _containers

DESCRIPTOR: _descriptor.FileDescriptor

class GetProfileRequest(_message.Message):
    __slots__ = ("user_id",)
    USER_ID_FIELD_NUMBER: _ClassVar[int]
    user_id: str
    def __init__(self, user_id: str | None = ...) -> None: ...

class ProfileView(_message.Message):
    __slots__ = ("user_id", "display_name", "language", "state_code", "district_code", "crops", "expertise", "roles", "profile_version")
    USER_ID_FIELD_NUMBER: _ClassVar[int]
    DISPLAY_NAME_FIELD_NUMBER: _ClassVar[int]
    LANGUAGE_FIELD_NUMBER: _ClassVar[int]
    STATE_CODE_FIELD_NUMBER: _ClassVar[int]
    DISTRICT_CODE_FIELD_NUMBER: _ClassVar[int]
    CROPS_FIELD_NUMBER: _ClassVar[int]
    EXPERTISE_FIELD_NUMBER: _ClassVar[int]
    ROLES_FIELD_NUMBER: _ClassVar[int]
    PROFILE_VERSION_FIELD_NUMBER: _ClassVar[int]
    user_id: str
    display_name: str
    language: str
    state_code: str
    district_code: str
    crops: _containers.RepeatedScalarFieldContainer[str]
    expertise: _containers.RepeatedScalarFieldContainer[str]
    roles: _containers.RepeatedScalarFieldContainer[str]
    profile_version: int
    def __init__(self, user_id: str | None = ..., display_name: str | None = ..., language: str | None = ..., state_code: str | None = ..., district_code: str | None = ..., crops: _Iterable[str] | None = ..., expertise: _Iterable[str] | None = ..., roles: _Iterable[str] | None = ..., profile_version: int | None = ...) -> None: ...

class ListExpertsRequest(_message.Message):
    __slots__ = ("crop_id", "district_code", "state_code", "limit")
    CROP_ID_FIELD_NUMBER: _ClassVar[int]
    DISTRICT_CODE_FIELD_NUMBER: _ClassVar[int]
    STATE_CODE_FIELD_NUMBER: _ClassVar[int]
    LIMIT_FIELD_NUMBER: _ClassVar[int]
    crop_id: str
    district_code: str
    state_code: str
    limit: int
    def __init__(self, crop_id: str | None = ..., district_code: str | None = ..., state_code: str | None = ..., limit: int | None = ...) -> None: ...

class Expert(_message.Message):
    __slots__ = ("user_id", "crops", "district_code", "display_name")
    USER_ID_FIELD_NUMBER: _ClassVar[int]
    CROPS_FIELD_NUMBER: _ClassVar[int]
    DISTRICT_CODE_FIELD_NUMBER: _ClassVar[int]
    DISPLAY_NAME_FIELD_NUMBER: _ClassVar[int]
    user_id: str
    crops: _containers.RepeatedScalarFieldContainer[str]
    district_code: str
    display_name: str
    def __init__(self, user_id: str | None = ..., crops: _Iterable[str] | None = ..., district_code: str | None = ..., display_name: str | None = ...) -> None: ...

class ListExpertsResponse(_message.Message):
    __slots__ = ("experts",)
    EXPERTS_FIELD_NUMBER: _ClassVar[int]
    experts: _containers.RepeatedCompositeFieldContainer[Expert]
    def __init__(self, experts: _Iterable[Expert | _Mapping] | None = ...) -> None: ...
