from agn_common.config import ServiceSettings


class MediaSettings(ServiceSettings):
    service_name: str = "media-service"
    grpc_port: int | None = 9115
    minio_endpoint: str = "minio:9000"
    minio_public_endpoint: str = "localhost:9000"  # host the browser uses for presigned URLs
    minio_access_key: str = "agnminio"
    minio_secret_key: str = "agnminio-dev-secret"
    minio_secure: bool = False
    minio_region: str = "us-east-1"  # fixed so presigning never needs a network lookup
    staging_bucket: str = "uploads-staging"
    upload_ttl_s: int = 15 * 60
    signed_url_ttl_s: int = 10 * 60  # AGN-DOC-20: signed URLs valid 10 minutes
    max_megapixels: int = 40
