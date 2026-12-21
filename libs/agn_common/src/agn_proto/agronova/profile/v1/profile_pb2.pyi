from google.protobuf.internal import containers as _containers
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class GetProfileRequest(_message.Message):
    __slots__ = ("user_id",)
    USER_ID_FIELD_NUMBER: _ClassVar[int]
    user_id: str
    def __init__(self, user_id: _Optional[str] = ...) -> None: ...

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
    def __init__(self, user_id: _Optional[str] = ..., display_name: _Optional[str] = ..., language: _Optional[str] = ..., state_code: _Optional[str] = ..., district_code: _Optional[str] = ..., crops: _Optional[_Iterable[str]] = ..., expertise: _Optional[_Iterable[str]] = ..., roles: _Optional[_Iterable[str]] = ..., profile_version: _Optional[int] = ...) -> None: ...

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
    def __init__(self, crop_id: _Optional[str] = ..., district_code: _Optional[str] = ..., state_code: _Optional[str] = ..., limit: _Optional[int] = ...) -> None: ...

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
    def __init__(self, user_id: _Optional[str] = ..., crops: _Optional[_Iterable[str]] = ..., district_code: _Optional[str] = ..., display_name: _Optional[str] = ...) -> None: ...

class ListExpertsResponse(_message.Message):
    __slots__ = ("experts",)
    EXPERTS_FIELD_NUMBER: _ClassVar[int]
    experts: _containers.RepeatedCompositeFieldContainer[Expert]
    def __init__(self, experts: _Optional[_Iterable[_Union[Expert, _Mapping]]] = ...) -> None: ...
