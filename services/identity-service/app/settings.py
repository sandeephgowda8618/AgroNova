from agn_common.config import ServiceSettings


class IdentitySettings(ServiceSettings):
    service_name: str = "identity-service"
    signing_key_dir: str = "/run/secrets/agn/identity"
    generate_dev_keys: bool = True  # local runs only: create a key if the directory is empty

    access_ttl_s: int = 15 * 60  # BR-IDN-003
    refresh_ttl_s: int = 30 * 24 * 3600
    max_sessions: int = 5
    reset_ttl_s: int = 30 * 60  # BR-IDN-004
    reset_max_per_hour: int = 3
    lockout_account_attempts: int = 5  # BR-IDN-006
    lockout_ip_attempts: int = 20
    lockout_window_s: int = 15 * 60
    delete_completion_days: int = 7  # BR-IDN-007
    reapply_after_days: int = 7  # BR-IDN-005

    smtp_host: str = "mailpit"  # development mail catcher (UC-IDN-06)
    smtp_port: int = 1025
    mail_from: str = "no-reply@agronova.local"
    reset_link_base: str = "http://localhost:5173/reset-password"
    refresh_cookie_secure: bool = False  # True behind TLS

    bootstrap_admin_email: str | None = None  # creates the first administrator at startup if set
    bootstrap_admin_password: str | None = None
