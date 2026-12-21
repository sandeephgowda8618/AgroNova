from typing import ClassVar as _ClassVar

from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message

DESCRIPTOR: _descriptor.FileDescriptor

class GetObjectRequest(_message.Message):
    __slots__ = ("media_id",)
    MEDIA_ID_FIELD_NUMBER: _ClassVar[int]
    media_id: str
    def __init__(self, media_id: str | None = ...) -> None: ...

class ObjectChunk(_message.Message):
    __slots__ = ("data", "content_type", "size")
    DATA_FIELD_NUMBER: _ClassVar[int]
    CONTENT_TYPE_FIELD_NUMBER: _ClassVar[int]
    SIZE_FIELD_NUMBER: _ClassVar[int]
    data: bytes
    content_type: str
    size: int
    def __init__(self, data: bytes | None = ..., content_type: str | None = ..., size: int | None = ...) -> None: ...

class GetSignedUrlRequest(_message.Message):
    __slots__ = ("media_id", "ttl_s")
    MEDIA_ID_FIELD_NUMBER: _ClassVar[int]
    TTL_S_FIELD_NUMBER: _ClassVar[int]
    media_id: str
    ttl_s: int
    def __init__(self, media_id: str | None = ..., ttl_s: int | None = ...) -> None: ...

class SignedUrl(_message.Message):
    __slots__ = ("url", "expires_at")
    URL_FIELD_NUMBER: _ClassVar[int]
    EXPIRES_AT_FIELD_NUMBER: _ClassVar[int]
    url: str
    expires_at: str
    def __init__(self, url: str | None = ..., expires_at: str | None = ...) -> None: ...

class DeleteObjectRequest(_message.Message):
    __slots__ = ("media_id",)
    MEDIA_ID_FIELD_NUMBER: _ClassVar[int]
    media_id: str
    def __init__(self, media_id: str | None = ...) -> None: ...

class DeleteObjectResponse(_message.Message):
    __slots__ = ("deleted",)
    DELETED_FIELD_NUMBER: _ClassVar[int]
    deleted: bool
    def __init__(self, deleted: bool | None = ...) -> None: ...

class PutObjectRequest(_message.Message):
    __slots__ = ("owner_id", "purpose", "content_type", "data")
    OWNER_ID_FIELD_NUMBER: _ClassVar[int]
    PURPOSE_FIELD_NUMBER: _ClassVar[int]
    CONTENT_TYPE_FIELD_NUMBER: _ClassVar[int]
    DATA_FIELD_NUMBER: _ClassVar[int]
    owner_id: str
    purpose: str
    content_type: str
    data: bytes
    def __init__(self, owner_id: str | None = ..., purpose: str | None = ..., content_type: str | None = ..., data: bytes | None = ...) -> None: ...

class PutObjectResponse(_message.Message):
    __slots__ = ("media_id", "size")
    MEDIA_ID_FIELD_NUMBER: _ClassVar[int]
    SIZE_FIELD_NUMBER: _ClassVar[int]
    media_id: str
    size: int
    def __init__(self, media_id: str | None = ..., size: int | None = ...) -> None: ...
