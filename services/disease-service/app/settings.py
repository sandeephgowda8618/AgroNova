from agn_common.config import ServiceSettings


class DiseaseSettings(ServiceSettings):
    request_deadline_s: float = 15.0  # AI-backed requests (AGN-DOC-19 §4)
    service_name: str = "disease-service"
    grpc_port: int | None = 9108
    replica_id: str = "disease-1"
    model_store: str = "ml/models"
    classifier_model: str = "leaf-classifier"  # MDL-07 (versions under <store>/leaf-classifier/<version>/)
    gate_model: str = "clip-vit-b32-int8"  # MDL-08, INT8 image encoder (RC-041); falls back to the FP32 export
    gate_fallback_model: str = "clip-vit-b32"
    media_grpc_target: str = "media-service:9115"
    knowledge_grpc_target: str = "knowledge-service:9105"
    speech_grpc_target: str = "speech-language-service:9107"
    # BR-DIS-001 … 003 and AGN-DOC-16
    image_max_bytes: int = 10 * 1024 * 1024
    min_px: int = 224
    brightness: tuple[float, float] = (40.0, 220.0)
    # OQ-DIS-03, measured (RC-048): at 400 the check refused 19 % of the sharp PlantVillage test photos and 41 % of
    # PlantDoc field photos. At 150 it still refuses 59/60 lab and 60/60 field photos given a clear blur (Gaussian,
    # radius 3 at 512 px) and passes 97 % of lab and 89 % of field originals.
    min_laplacian_var: float = 150.0
    gate_min_leaf_score: float = 0.50
    max_inflight: int = 4  # dis.inference.max_inflight: beyond this, API-08-001 queues (202)
    stuck_after_s: int = 300  # Q-DIS-002
    guidance_passages: int = 3
    guidance_cache_ttl_s: int = 7 * 24 * 3600  # RC-041: agn:disease:guidance per (class, language)
    guidance_warm: bool = True  # RC-041: warm every class × language in the background
    threads: int = 2
