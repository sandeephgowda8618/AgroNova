from agn_common.config import ServiceSettings


class CommunitySettings(ServiceSettings):
    service_name: str = "community-service"
    grpc_port: int | None = None
    speech_grpc_target: str = "speech-language-service:9107"
    # BR-COM-001
    title_min: int = 10
    title_max: int = 150
    body_max: int = 5000
    crop_tags_max: int = 5
    images_max: int = 4
    comment_max: int = 2000
    posts_per_day: int = 10
    comments_per_day: int = 100
    edit_window_min: int = 30  # BR-COM-003
    verify_max_per_post: int = 3  # BR-COM-004
    new_account_link_days: int = 7  # BR-COM-005
    autohide_reports: int = 3
    reports_per_day: int = 20
    sanction_window_days: int = 90  # BR-COM-006
