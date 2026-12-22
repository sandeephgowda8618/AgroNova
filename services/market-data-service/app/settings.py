from agn_common.config import ServiceSettings


class MarketSettings(ServiceSettings):
    service_name: str = "market-data-service"
    grpc_port: int | None = 9109
    # data.gov.in "Current Daily Price of Various Commodities from Various Markets" (GODL-India), AGN-DOC-17 §2
    datagov_base_url: str = "https://api.data.gov.in/resource"
    datagov_resource_id: str = "9ef84268-d588-465a-a308-a864a43d0070"
    datagov_api_key: str | None = None  # secret; never in the repository
    datagov_page_size: int = 1000
    datagov_timeout_s: float = 30.0
    ingest_schedule_ist: list[str] = ["20:30", "23:30"]  # AGN-DOC-17 §3
    ingest_enabled: bool = True
    alert_max_per_user: int = 20  # BR-MKT-004
    alert_expiry_days: int = 90
    alert_hysteresis: float = 0.02
    stale_after_trading_days: int = 2  # BR-MKT-003
    forecast_outdated_days: int = 14  # BR-MKT-005
    covariates_enabled: bool = True  # RC-038: Open-Meteo forecast + ERA5 refresh, SoilGrids once per market
    covariates_schedule_ist: list[str] = ["05:30"]
