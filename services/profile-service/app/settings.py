from agn_common.config import ServiceSettings


class ProfileSettings(ServiceSettings):
    service_name: str = "profile-service"
    grpc_port: int | None = 9103  # agronova.profile.v1.Profile (AGN-DOC-06 §7)
    profile_cache_ttl_s: int = 600  # agn:profile:profile:<user_id>, 10 min ± 10% (AGN-DOC-11)
    catalogue_cache_ttl_s: int = 24 * 3600
