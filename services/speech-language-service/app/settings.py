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
    tts_read_ahead_parts: int = 2  # RC-050: parts rendered ahead of the one asked for (was the whole rest)
    cache_ttl_s: int = 30 * 24 * 3600  # agn:speech:tr / agn:speech:tts, 30 days (AGN-DOC-11)
    glossary_keep_terms: bool = True  # RC-048: Indic→en adds the approved English term the translation lost
    tm_ttl_s: int = 180 * 24 * 3600  # agn:speech:tm phrase memory, 180 days; keyed by model and glossary version (RC-040)
    threads: int = 2
    # RC-036 deployment role: "all" runs every model in this process (tests, single container); "api" serves the
    # Speech API and calls the model containers below; "stt", "mt" and "tts" are those containers.
    role: str = "all"
    stt_grpc_target: str = "speech-stt-runtime:9107"
    mt_grpc_target: str = "speech-mt-runtime:9107"
    tts_grpc_target: str = "speech-tts-runtime:9107"
    # AGN-DOC-15 §6 specifies MDL-05 as int8 (CTranslate2). Until a CTranslate2 conversion exists (RC-015) the PyTorch
    # model's Linear layers are quantised to int8 at load: 5× faster on the stack (0.25 s against 1.37 s a sentence),
    # which keeps Translate inside its 3 s deadline (AGN-DOC-05 §6.1). RC-034 has the fidelity check.
    mt_int8: bool = True
    # MDL-04 IndicConformer encoder in INT8 (RC-036): 2.2x faster, 0.84 GB instead of 2.4 GB, CER within 0.3 points on
    # 160 FLEURS test sentences. Used when ml/models/indic-conformer-600m-int8 is installed.
    stt_conformer_int8: bool = True
    # MDL-06 speed (RC-035): the decoder's Linear layers in dynamic int8 (2.7x faster), and the DAC codec through ONNX
    # Runtime with its own threads (2.5x faster than PyTorch on Linux arm64). The model is loaded only while speaking.
    tts_int8: bool = False  # RC-035: int8 measured less clear (en WER 51.2 vs 33.7 %) and heavier (6.7 vs 4.2 GB)
    tts_codec_threads: int = 4
    # RC-047: FastSpeech2-HS speaks these languages (about 1 s a sentence, as clear as Parler-TTS on the
    # transcribe-back check); Parler-TTS speaks the rest. Its worker process uses tts_fast_threads.
    tts_fast_languages: tuple[str, ...] = ("hi", "kn", "ta", "te")
    tts_fast_threads: int = 4
