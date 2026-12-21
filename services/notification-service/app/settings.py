from agn_common.config import ServiceSettings


class NotificationSettings(ServiceSettings):
    service_name: str = "notification-service"
    grpc_port: int | None = None
    retention_days: int = 90  # BR-MSG-007
    unread_cache_s: int = 600  # AGN-DOC-11: agn:notification:unread:<user>
