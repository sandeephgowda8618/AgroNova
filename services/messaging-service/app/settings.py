from agn_common.config import ServiceSettings


class MessagingSettings(ServiceSettings):
    service_name: str = "messaging-service"
    grpc_port: int | None = 9113
    speech_grpc_target: str = "speech-language-service:9107"
    media_grpc_target: str = "media-service:9115"
    replica_id: str = "messaging-1"
    text_max: int = 4000  # BR-MSG-004
    rate_per_minute: int = 30
    edit_window_min: int = 15  # BR-MSG-003
    delete_all_window_min: int = 60
    edit_history_days: int = 90
    group_max_participants: int = 50  # BR-MSG-002
    group_max_admins: int = 3
    groups_per_user: int = 20
    expert_suggestions: int = 5  # BR-MSG-008
    ping_interval_s: float = 25.0
    presence_ttl_s: int = 60
