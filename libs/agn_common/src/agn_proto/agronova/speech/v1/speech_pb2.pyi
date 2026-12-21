from typing import ClassVar as _ClassVar

from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message

DESCRIPTOR: _descriptor.FileDescriptor

class TranscribeRequest(_message.Message):
    __slots__ = ("media_id", "language_hint")
    MEDIA_ID_FIELD_NUMBER: _ClassVar[int]
    LANGUAGE_HINT_FIELD_NUMBER: _ClassVar[int]
    media_id: str
    language_hint: str
    def __init__(self, media_id: str | None = ..., language_hint: str | None = ...) -> None: ...

class TranscribeResponse(_message.Message):
    __slots__ = ("text", "language", "language_probability", "confidence", "duration_s", "model_version")
    TEXT_FIELD_NUMBER: _ClassVar[int]
    LANGUAGE_FIELD_NUMBER: _ClassVar[int]
    LANGUAGE_PROBABILITY_FIELD_NUMBER: _ClassVar[int]
    CONFIDENCE_FIELD_NUMBER: _ClassVar[int]
    DURATION_S_FIELD_NUMBER: _ClassVar[int]
    MODEL_VERSION_FIELD_NUMBER: _ClassVar[int]
    text: str
    language: str
    language_probability: float
    confidence: float
    duration_s: float
    model_version: str
    def __init__(self, text: str | None = ..., language: str | None = ..., language_probability: float | None = ..., confidence: float | None = ..., duration_s: float | None = ..., model_version: str | None = ...) -> None: ...

class DetectLanguageRequest(_message.Message):
    __slots__ = ("text",)
    TEXT_FIELD_NUMBER: _ClassVar[int]
    text: str
    def __init__(self, text: str | None = ...) -> None: ...

class DetectLanguageResponse(_message.Message):
    __slots__ = ("language", "probability")
    LANGUAGE_FIELD_NUMBER: _ClassVar[int]
    PROBABILITY_FIELD_NUMBER: _ClassVar[int]
    language: str
    probability: float
    def __init__(self, language: str | None = ..., probability: float | None = ...) -> None: ...

class TranslateRequest(_message.Message):
    __slots__ = ("text", "source_language", "target_language", "use_glossary")
    TEXT_FIELD_NUMBER: _ClassVar[int]
    SOURCE_LANGUAGE_FIELD_NUMBER: _ClassVar[int]
    TARGET_LANGUAGE_FIELD_NUMBER: _ClassVar[int]
    USE_GLOSSARY_FIELD_NUMBER: _ClassVar[int]
    text: str
    source_language: str
    target_language: str
    use_glossary: bool
    def __init__(self, text: str | None = ..., source_language: str | None = ..., target_language: str | None = ..., use_glossary: bool | None = ...) -> None: ...

class TranslateResponse(_message.Message):
    __slots__ = ("text", "pivoted", "model_version")
    TEXT_FIELD_NUMBER: _ClassVar[int]
    PIVOTED_FIELD_NUMBER: _ClassVar[int]
    MODEL_VERSION_FIELD_NUMBER: _ClassVar[int]
    text: str
    pivoted: bool
    model_version: str
    def __init__(self, text: str | None = ..., pivoted: bool | None = ..., model_version: str | None = ...) -> None: ...

class SynthesizeRequest(_message.Message):
    __slots__ = ("text", "language", "voice")
    TEXT_FIELD_NUMBER: _ClassVar[int]
    LANGUAGE_FIELD_NUMBER: _ClassVar[int]
    VOICE_FIELD_NUMBER: _ClassVar[int]
    text: str
    language: str
    voice: str
    def __init__(self, text: str | None = ..., language: str | None = ..., voice: str | None = ...) -> None: ...

class SynthesizeResponse(_message.Message):
    __slots__ = ("media_id", "duration_s", "model_version")
    MEDIA_ID_FIELD_NUMBER: _ClassVar[int]
    DURATION_S_FIELD_NUMBER: _ClassVar[int]
    MODEL_VERSION_FIELD_NUMBER: _ClassVar[int]
    media_id: str
    duration_s: float
    model_version: str
    def __init__(self, media_id: str | None = ..., duration_s: float | None = ..., model_version: str | None = ...) -> None: ...
