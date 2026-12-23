from agn_common.config import ServiceSettings


class ForecastSettings(ServiceSettings):
    service_name: str = "forecasting-service"
    grpc_port: int | None = None  # SVC-10 serves no RPCs; it calls market-data-service GetSeries (call table)
    market_grpc_target: str = "market-data-service:9109"
    history_weeks: int = 416  # 8 years requested (FR-MKT-002); 5 years available under licence (AGN-DOC-17 §2)
    training_schedule_ist: str = "SUN 02:00"  # BR-MKT-007
    training_enabled: bool = True
    drift_check_ist: str = "06:00"  # FR-MKT-013: daily drift check, at most one retrain per series a day
    chronos_enabled: bool = True  # MDL-09 challenger
    model_store: str = "/models"
    pipeline_version: str = "1.1.0"  # RC-039: arrivals coverage gate, weather-model mask
    mlflow_tracking_uri: str | None = None
    monthly_prices: bool = True
    weather_enabled: bool = True  # RC-039: local weather as LightGBM features for volatile prices
    input_hash_window: int = 60  # RC-039: observations fingerprinted per series for incremental runs
    incremental_enabled: bool = True  # RC-039: daily run of changed series before the drift check
