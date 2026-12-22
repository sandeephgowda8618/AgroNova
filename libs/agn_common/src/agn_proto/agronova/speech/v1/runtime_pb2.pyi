from google.protobuf.internal import containers as _containers
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional

DESCRIPTOR: _descriptor.FileDescriptor

class RuntimeLoadRequest(_message.Message):
    __slots__ = ("model",)
    MODEL_FIELD_NUMBER: _ClassVar[int]
    model: str
    def __init__(self, model: _Optional[str] = ...) -> None: ...

class RuntimeLoadResponse(_message.Message):
    __slots__ = ("loaded", "model_version")
    LOADED_FIELD_NUMBER: _ClassVar[int]
    MODEL_VERSION_FIELD_NUMBER: _ClassVar[int]
    loaded: bool
    model_version: str
    def __init__(self, loaded: _Optional[bool] = ..., model_version: _Optional[str] = ...) -> None: ...

class RuntimeAudio(_message.Message):
    __slots__ = ("pcm_s16le", "language")
    PCM_S16LE_FIELD_NUMBER: _ClassVar[int]
    LANGUAGE_FIELD_NUMBER: _ClassVar[int]
    pcm_s16le: bytes
    language: str
    def __init__(self, pcm_s16le: _Optional[bytes] = ..., language: _Optional[str] = ...) -> None: ...

class RuntimeLanguageProbs(_message.Message):
    __slots__ = ("probs",)
    class ProbsEntry(_message.Message):
        __slots__ = ("key", "value")
        KEY_FIELD_NUMBER: _ClassVar[int]
        VALUE_FIELD_NUMBER: _ClassVar[int]
        key: str
        value: float
        def __init__(self, key: _Optional[str] = ..., value: _Optional[float] = ...) -> None: ...
    PROBS_FIELD_NUMBER: _ClassVar[int]
    probs: _containers.ScalarMap[str, float]
    def __init__(self, probs: _Optional[_Mapping[str, float]] = ...) -> None: ...

class RuntimeTranscript(_message.Message):
    __slots__ = ("text", "confidence")
    TEXT_FIELD_NUMBER: _ClassVar[int]
    CONFIDENCE_FIELD_NUMBER: _ClassVar[int]
    text: str
    confidence: float
    def __init__(self, text: _Optional[str] = ..., confidence: _Optional[float] = ...) -> None: ...

class RuntimeTranslateRequest(_message.Message):
    __slots__ = ("sentences", "source", "target")
    SENTENCES_FIELD_NUMBER: _ClassVar[int]
    SOURCE_FIELD_NUMBER: _ClassVar[int]
    TARGET_FIELD_NUMBER: _ClassVar[int]
    sentences: _containers.RepeatedScalarFieldContainer[str]
    source: str
    target: str
    def __init__(self, sentences: _Optional[_Iterable[str]] = ..., source: _Optional[str] = ..., target: _Optional[str] = ...) -> None: ...

class RuntimeTranslateResponse(_message.Message):
    __slots__ = ("sentences",)
    SENTENCES_FIELD_NUMBER: _ClassVar[int]
    sentences: _containers.RepeatedScalarFieldContainer[str]
    def __init__(self, sentences: _Optional[_Iterable[str]] = ...) -> None: ...

class RuntimeSynthesizeRequest(_message.Message):
    __slots__ = ("sentence", "language", "voice")
    SENTENCE_FIELD_NUMBER: _ClassVar[int]
    LANGUAGE_FIELD_NUMBER: _ClassVar[int]
    VOICE_FIELD_NUMBER: _ClassVar[int]
    sentence: str
    language: str
    voice: str
    def __init__(self, sentence: _Optional[str] = ..., language: _Optional[str] = ..., voice: _Optional[str] = ...) -> None: ...

class RuntimeSynthesizeResponse(_message.Message):
    __slots__ = ("pcm_s16le", "sample_rate")
    PCM_S16LE_FIELD_NUMBER: _ClassVar[int]
    SAMPLE_RATE_FIELD_NUMBER: _ClassVar[int]
    pcm_s16le: bytes
    sample_rate: int
    def __init__(self, pcm_s16le: _Optional[bytes] = ..., sample_rate: _Optional[int] = ...) -> None: ...
