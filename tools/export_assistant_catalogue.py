"""Write the assistant's tool catalogue (services/assistant-service/app/catalogue.json) from market-data-service's
reference seed, so the price tool matches commodities and markets exactly as market-data-service knows them
(AGN-DOC-14 §10). Run after a catalogue change; CI checks the output is current."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "services/market-data-service/migrations/sql/0002_seed_catalogue.sql"


def main() -> None:
    sql = SEED.read_text()
    commodities = [{"id": int(i), "crop_code": c, "name": n}
                   for i, c, n in re.findall(r"\((\d+), '([a-z_]+)', '([^']+)'\)", sql.split("INSERT INTO markets")[0])]
    markets = [{"code": c, "name": n, "district_code": d}
               for _, c, n, d in re.findall(r"\((\d+), '([A-Z]{2}-[a-z_-]+)', '([^']+)', '([A-Z]{2}-[A-Z]+)'",
                                            sql.split("INSERT INTO markets")[1])]
    out = ROOT / "services/assistant-service/app/catalogue.json"
    out.write_text(json.dumps({"source": str(SEED.relative_to(ROOT)), "commodities": commodities, "markets": markets},
                              indent=1, ensure_ascii=False) + "\n")
    print(f"wrote {out.relative_to(ROOT)} ({len(commodities)} commodities, {len(markets)} markets)")


if __name__ == "__main__":
    main()
