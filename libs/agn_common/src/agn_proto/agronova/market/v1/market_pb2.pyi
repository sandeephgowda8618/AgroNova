from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from typing import ClassVar as _ClassVar, Optional as _Optional

DESCRIPTOR: _descriptor.FileDescriptor

class GetLatestPriceRequest(_message.Message):
    __slots__ = ("commodity_id", "market_id", "district_code")
    COMMODITY_ID_FIELD_NUMBER: _ClassVar[int]
    MARKET_ID_FIELD_NUMBER: _ClassVar[int]
    DISTRICT_CODE_FIELD_NUMBER: _ClassVar[int]
    commodity_id: int
    market_id: str
    district_code: str
    def __init__(self, commodity_id: _Optional[int] = ..., market_id: _Optional[str] = ..., district_code: _Optional[str] = ...) -> None: ...

class LatestPrice(_message.Message):
    __slots__ = ("modal", "min", "max", "unit", "arrivals_t", "trade_date", "stale", "source", "market_id")
    MODAL_FIELD_NUMBER: _ClassVar[int]
    MIN_FIELD_NUMBER: _ClassVar[int]
    MAX_FIELD_NUMBER: _ClassVar[int]
    UNIT_FIELD_NUMBER: _ClassVar[int]
    ARRIVALS_T_FIELD_NUMBER: _ClassVar[int]
    TRADE_DATE_FIELD_NUMBER: _ClassVar[int]
    STALE_FIELD_NUMBER: _ClassVar[int]
    SOURCE_FIELD_NUMBER: _ClassVar[int]
    MARKET_ID_FIELD_NUMBER: _ClassVar[int]
    modal: float
    min: float
    max: float
    unit: str
    arrivals_t: float
    trade_date: str
    stale: bool
    source: str
    market_id: str
    def __init__(self, modal: _Optional[float] = ..., min: _Optional[float] = ..., max: _Optional[float] = ..., unit: _Optional[str] = ..., arrivals_t: _Optional[float] = ..., trade_date: _Optional[str] = ..., stale: _Optional[bool] = ..., source: _Optional[str] = ..., market_id: _Optional[str] = ...) -> None: ...

class GetSeriesRequest(_message.Message):
    __slots__ = ("series_id", "from_date", "to_date", "granularity", "measure")
    SERIES_ID_FIELD_NUMBER: _ClassVar[int]
    FROM_DATE_FIELD_NUMBER: _ClassVar[int]
    TO_DATE_FIELD_NUMBER: _ClassVar[int]
    GRANULARITY_FIELD_NUMBER: _ClassVar[int]
    MEASURE_FIELD_NUMBER: _ClassVar[int]
    series_id: str
    from_date: str
    to_date: str
    granularity: str
    measure: str
    def __init__(self, series_id: _Optional[str] = ..., from_date: _Optional[str] = ..., to_date: _Optional[str] = ..., granularity: _Optional[str] = ..., measure: _Optional[str] = ...) -> None: ...

class Point(_message.Message):
    __slots__ = ("period", "value", "observed")
    PERIOD_FIELD_NUMBER: _ClassVar[int]
    VALUE_FIELD_NUMBER: _ClassVar[int]
    OBSERVED_FIELD_NUMBER: _ClassVar[int]
    period: str
    value: float
    observed: bool
    def __init__(self, period: _Optional[str] = ..., value: _Optional[float] = ..., observed: _Optional[bool] = ...) -> None: ...
