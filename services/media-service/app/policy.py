"""Per-purpose upload rules: bucket, accepted content (by signature), size limits.

BR-DIS-001 (diagnosis images JPEG/PNG ≤ 10 MB), BR-COM-001 (community images ≤ 5 MB), BR-MSG-004 (message images
follow BR-DIS-001), BR-VOX-001 (audio WebM/WAV/M4A, ≤ 5 MB, 1–60.5 s), BR-IDN-005 (verification documents PDF/JPEG/PNG
≤ 5 MB), AGN-DOC-20 NFR-PLT-SEC-005 (type decided by content signature). Buckets per AGN-DOC-05 SVC-15.
"""
from dataclasses import dataclass

MB = 1024 * 1024
IMAGES = frozenset({"image/jpeg", "image/png"})
AUDIO = frozenset({"audio/webm", "audio/wav", "audio/mp4"})
PDF = frozenset({"application/pdf"})


@dataclass(frozen=True)
class Purpose:
    bucket: str
    types: frozenset[str]
    max_bytes: int
    error_code: str
    rule: str
    client_upload: bool = True
    shared_read: bool = False          # any signed-in user may read (public content)
    erased_on_account_delete: bool = True  # BR-IDN-007


PURPOSES: dict[str, Purpose] = {
    "diagnosis_image": Purpose("diagnosis-images", IMAGES, 10 * MB, "DIS_UNSUPPORTED_IMAGE", "BR-DIS-001"),
    "community_image": Purpose("community-images", IMAGES, 5 * MB, "DIS_UNSUPPORTED_IMAGE", "BR-COM-001",
                               shared_read=True, erased_on_account_delete=False),
    "message_image": Purpose("message-media", IMAGES, 10 * MB, "DIS_UNSUPPORTED_IMAGE", "BR-MSG-004",
                             erased_on_account_delete=False),
    "voice_note": Purpose("message-media", AUDIO, 5 * MB, "VOX_AUDIO_INVALID", "BR-VOX-001"),
    "assistant_audio": Purpose("assistant-audio", AUDIO, 5 * MB, "VOX_AUDIO_INVALID", "BR-VOX-001"),
    "verification_document": Purpose("identity-docs", IMAGES | PDF, 5 * MB, "IDN_EVIDENCE_INVALID", "BR-IDN-005"),
    "knowledge_document": Purpose("knowledge-docs", PDF, 50 * MB, "AST_DOCUMENT_REJECTED", "BR-AST-005",
                                  erased_on_account_delete=False),
    "tts_audio": Purpose("tts-cache", frozenset({"audio/wav", "audio/ogg", "audio/mpeg"}), 20 * MB,
                         "VOX_AUDIO_INVALID", "FR-VOX-004", client_upload=False, erased_on_account_delete=False),
    "dealer_photo": Purpose("dealer-photos", IMAGES, 5 * MB, "DIS_UNSUPPORTED_IMAGE", "FR-DLR-001", shared_read=True),
}
EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "audio/webm": "webm", "audio/wav": "wav", "audio/mp4": "m4a",
              "application/pdf": "pdf", "audio/ogg": "ogg", "audio/mpeg": "mp3"}
AUDIO_MIN_S, AUDIO_MAX_S = 1.0, 60.5
