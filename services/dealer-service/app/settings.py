from agn_common.config import ServiceSettings


class DealerSettings(ServiceSettings):
    service_name: str = "dealer-service"
    grpc_port: int | None = None
    messaging_grpc_target: str = "messaging-service:9113"
    radius_options_km: list[int] = [5, 10, 25, 50]  # BR-DLR-001
    radius_default_km: int = 10
    prior_mean: float = 3.5  # BR-DLR-002
    prior_weight: int = 5
    review_text_max: int = 1000  # BR-DLR-003
