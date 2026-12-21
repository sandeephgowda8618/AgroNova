"""Operator command: backfill price history from downloaded archive CSV files (FR-MKT-002, AGN-DOC-17 §3).

  python -m app.backfill FILE.csv [FILE.csv ...]

Each file becomes one BACKFILL run over the dates it contains, through the same validation, quarantine, upsert and
event path as daily ingestion. Running a file again changes nothing (BR-MKT-002). Uses the service's own settings
(AGN_DATABASE_URL), so run it inside the service container:  docker compose exec market-data-service python -m ...
"""
from __future__ import annotations

import asyncio
import pathlib
import sys

from agn_common.db import make_engine, make_sessionmaker

from app.ingest import Ingestor
from app.settings import MarketSettings
from app.source import ArchiveCsvSource, normalise


async def backfill(paths: list[pathlib.Path]) -> int:
    import csv
    import io

    s = MarketSettings()
    engine = make_engine(s.database_url)
    try:
        ing = Ingestor(make_sessionmaker(engine))
        for path in paths:
            data = path.read_bytes()
            days = sorted({r["trade_date"] for r in map(normalise, csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))
                           if r["trade_date"]})
            if not days:
                print(f"{path.name}: no dated rows")
                continue
            run_id = await ing.start_run("BACKFILL", "ARCHIVE", days[0], days[-1], None)
            st = await ing.execute(run_id, ArchiveCsvSource(data, path.name), days[0], days[-1])
            print(f"{path.name}: {days[0]}..{days[-1]} records={st.records_in} upserted={st.upserted} "
                  f"unchanged={st.unchanged} quarantined={st.quarantined} run={run_id}")
    finally:
        await engine.dispose()
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(asyncio.run(backfill([pathlib.Path(p) for p in sys.argv[1:]])))
