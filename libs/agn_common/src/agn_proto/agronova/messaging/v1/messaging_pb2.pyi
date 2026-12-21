from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from typing import ClassVar as _ClassVar, Optional as _Optional

DESCRIPTOR: _descriptor.FileDescriptor

class HasDealerRepliedRequest(_message.Message):
    __slots__ = ("farmer_id", "dealer_id")
    FARMER_ID_FIELD_NUMBER: _ClassVar[int]
    DEALER_ID_FIELD_NUMBER: _ClassVar[int]
    farmer_id: str
    dealer_id: str
    def __init__(self, farmer_id: _Optional[str] = ..., dealer_id: _Optional[str] = ...) -> None: ...

class HasDealerRepliedResponse(_message.Message):
    __slots__ = ("replied",)
    REPLIED_FIELD_NUMBER: _ClassVar[int]
    replied: bool
    def __init__(self, replied: _Optional[bool] = ...) -> None: ...
