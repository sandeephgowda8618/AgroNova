from agn_common.config import ServiceSettings


class SpeechSettings(ServiceSettings):
    request_deadline_s: float = 15.0  # AI-backed requests (AGN-DOC-19 §4)
    service_name: str = "speech-language-service"
    grpc_port: int | None = 9107
    model_store: str = "ml/models"
    media_grpc_target: str = "media-service:9115"
    # AGN-DOC-15 §10 configuration
    audio_max_seconds: float = 60.0  # vox.audio.max_seconds (BR-VOX-001)
    audio_padding_s: float = 0.5  # codec padding tolerated
    audio_max_bytes: int = 5 * 1024 * 1024  # vox.audio.max_size
    audio_min_speech_s: float = 1.0  # vox.audio.min_speech_seconds
    stt_min_confidence: float = 0.70  # vox.stt.min_confidence (BR-VOX-002)
    langid_min_probability: float = 0.80  # vox.langid.min_probability (BR-VOX-003)
    tts_idle_unload_s: int = 600  # vox.tts.idle_unload_s
    tts_bitrate: str = "24k"  # vox.tts.bitrate
    cache_ttl_s: int = 30 * 24 * 3600  # agn:speech:tr / agn:speech:tts, 30 days (AGN-DOC-11)
    threads: int = 2
    # AGN-DOC-15 §6 specifies MDL-05 as int8 (CTranslate2). Until a CTranslate2 conversion exists (RC-015) the PyTorch
    # model's Linear layers are quantised to int8 at load: 5× faster on the stack (0.25 s against 1.37 s a sentence),
    # which keeps Translate inside its 3 s deadline (AGN-DOC-05 §6.1). RC-034 has the fidelity check.
    mt_int8: bool = True
