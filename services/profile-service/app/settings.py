from agn_common.config import ServiceSettings


class ProfileSettings(ServiceSettings):
    service_name: str = "profile-service"
    profile_cache_ttl_s: int = 600  # agn:profile:profile:<user_id>, 10 min ± 10% (AGN-DOC-11)
    catalogue_cache_ttl_s: int = 24 * 3600
