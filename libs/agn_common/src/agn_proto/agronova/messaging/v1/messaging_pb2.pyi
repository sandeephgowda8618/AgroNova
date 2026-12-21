from typing import ClassVar as _ClassVar

from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message

DESCRIPTOR: _descriptor.FileDescriptor

class HasDealerRepliedRequest(_message.Message):
    __slots__ = ("farmer_id", "dealer_id")
    FARMER_ID_FIELD_NUMBER: _ClassVar[int]
    DEALER_ID_FIELD_NUMBER: _ClassVar[int]
    farmer_id: str
    dealer_id: str
    def __init__(self, farmer_id: str | None = ..., dealer_id: str | None = ...) -> None: ...

class HasDealerRepliedResponse(_message.Message):
    __slots__ = ("replied",)
    REPLIED_FIELD_NUMBER: _ClassVar[int]
    replied: bool
    def __init__(self, replied: bool | None = ...) -> None: ...
