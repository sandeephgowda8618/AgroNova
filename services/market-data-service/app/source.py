"""Market data sources (AGN-DOC-17 §2–3). Records are normalised to one shape before validation."""
import csv
import io
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Protocol

import httpx
from agn_common.logging import get_logger

log = get_logger(__name__)


HEADERS = {"User-Agent": "AgroNova-market-data/1.0"}  # generic client name: no personal details


@dataclass
class SourcePage:
    request: dict[str, Any]
    raw: bytes                       # exact response body, archived in raw_payloads
    records: list[dict[str, Any]] = field(default_factory=list)


class MarketSource(Protocol):
    name: str  # API | ARCHIVE

    async def fetch(self, *, state: str, commodity: str, day: date | None) -> list[SourcePage]: ...


def parse_date(value: str | None) -> date | None:
    if not value:
        return None
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d-%b-%Y"):
        try:
            return datetime.strptime(value.strip(), fmt).date()
        except ValueError:
            continue
    return None


def num(value: Any) -> float | None:
    if value in (None, "", "NR", "NA", "-"):
        return None
    try:
        return float(str(value).replace(",", ""))
    except ValueError:
        return None


def first(g: dict[str, Any], *keys: str) -> Any:
    """First present (not None or empty) value: a real 0 must survive, so `or` chaining is not used."""
    for k in keys:
        if g.get(k) not in (None, ""):
            return g[k]
    return None


def market_name(raw: str) -> str:
    """AGMARKNET renamed markets to "<name> APMC" during 2025-26 ("Chintamani" became "Chintamani APMC"), while the
    catalogue and ten years of history use the plain name: without this, every new record for an in-scope market
    failed the key check and was quarantined."""
    name = " ".join(str(raw).split())
    return name[:-5].rstrip() if name.upper().endswith(" APMC") else name


def normalise(rec: dict[str, Any]) -> dict[str, Any]:
    """Map a data.gov.in / AGMARKNET record (field names vary by resource) to the ingestion shape."""
    g = {k.strip().lower().replace(" ", "_"): v for k, v in rec.items()}
    return {
        "state": (g.get("state") or "").strip(),
        "market": market_name(g.get("market") or g.get("market_name") or ""),
        "commodity": (g.get("commodity") or "").strip(),
        "variety": (g.get("variety") or "Other").strip() or "Other",
        "grade": (g.get("grade") or "FAQ").strip() or "FAQ",
        "trade_date": parse_date(g.get("arrival_date") or g.get("price_date") or g.get("date")),
        "min_price": num(first(g, "min_price", "min_x0020_price")),
        "max_price": num(first(g, "max_price", "max_x0020_price")),
        "modal_price": num(first(g, "modal_price", "modal_x0020_price")),
        "arrivals_tonnes": num(first(g, "arrivals_tonnes", "arrivals", "arrival_quantity")),
        "raw": rec,
    }


class DataGovSource:
    """data.gov.in API, filtered by state and commodity, paged 1,000 records per call."""

    name = "API"

    def __init__(self, base_url: str, resource_id: str, api_key: str, page_size: int = 1000,
                 timeout_s: float = 30.0, client: httpx.AsyncClient | None = None) -> None:
        self.url = f"{base_url.rstrip('/')}/{resource_id}"
        self.api_key, self.page_size, self.timeout_s = api_key, page_size, timeout_s
        self.client = client

    async def fetch(self, *, state: str, commodity: str, day: date | None) -> list[SourcePage]:
        pages: list[SourcePage] = []
        offset = 0
        # data.gov.in stalls requests that carry httpx's default User-Agent until they time out (measured 2026-12-22:
        # 20 s timeout against 0.8 s with a named client), so every scheduled ingest failed. Name the client.
        async with (self.client or httpx.AsyncClient(timeout=self.timeout_s, headers=HEADERS)) as client:
            while True:
                params = {"format": "json", "limit": self.page_size, "offset": offset,
                          "filters[state.keyword]": state, "filters[commodity]": commodity}
                if day is not None:
                    params["filters[arrival_date]"] = day.strftime("%d/%m/%Y")
                resp = await client.get(self.url, params={**params, "api-key": self.api_key})
                resp.raise_for_status()
                body = resp.json()
                records = [normalise(r) for r in body.get("records", [])]
                pages.append(SourcePage(request=params, raw=resp.content, records=records))  # key not archived
                offset += self.page_size
                if len(records) < self.page_size or offset >= int(body.get("total", 0) or 0):
                    return pages


class ArchiveCsvSource:
    """Backfill from downloaded archive files (India Data Portal / data.gov.in history), one CSV per call."""

    name = "ARCHIVE"

    def __init__(self, csv_bytes: bytes, label: str) -> None:
        self.csv_bytes, self.label = csv_bytes, label
        self._recs: list[dict[str, Any]] | None = None

    async def fetch(self, *, state: str, commodity: str, day: date | None) -> list[SourcePage]:
        if self._recs is None:  # parsed once: ingestion asks once per state, commodity and day
            self._recs = [normalise(r) for r in csv.DictReader(io.StringIO(self.csv_bytes.decode("utf-8-sig")))]
        recs = [r for r in self._recs if (not state or r["state"] == state)
                and (not commodity or r["commodity"] == commodity) and (day is None or r["trade_date"] == day)]
        return [SourcePage(request={"archive": self.label, "state": state, "commodity": commodity}, raw=self.csv_bytes,
                           records=recs)]


class StaticSource:
    """Test and replay source: returns the pages it was given."""

    def __init__(self, records: list[dict[str, Any]], name: str = "API") -> None:
        self.records, self.name = records, name

    async def fetch(self, *, state: str, commodity: str, day: date | None) -> list[SourcePage]:
        recs = [normalise(r) for r in self.records]
        recs = [r for r in recs if r["state"] == state and r["commodity"] == commodity
                and (day is None or r["trade_date"] == day)]
        body = {"records": [r["raw"] for r in recs]}
        return [SourcePage(request={"state": state, "commodity": commodity, "day": str(day)},
                           raw=json.dumps(body).encode(), records=recs)] if recs else []
