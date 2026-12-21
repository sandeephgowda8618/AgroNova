"""Write contracts/openapi/<service>.json from each service's FastAPI application (AGN-DOC-21 §3 layout).

The REST compatibility gate (tools/release.py compat) compares these files with the previous release. The service
version is left out of the file: contract versions are independent of service versions (AGN-DOC-06 §2.1), and
REST breaking changes are versioned by the path prefix (/api/v1). `--check` fails if a file is out of date.
"""
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "contracts" / "openapi"
DUMP = ("import json; from app.main import app; d = app.openapi(); d['info'].pop('version', None); "
        "print(json.dumps(d, indent=1, sort_keys=True, ensure_ascii=False))")


def export(service: pathlib.Path) -> str | None:
    out = subprocess.run([sys.executable, "-c", DUMP], cwd=service, capture_output=True, text=True, check=True).stdout
    return out if json.loads(out)["paths"] else None


def main() -> int:
    check = "--check" in sys.argv
    OUT.mkdir(parents=True, exist_ok=True)
    stale = []
    for svc in sorted((ROOT / "services").glob("*-service")):
        doc = export(svc)
        path = OUT / f"{svc.name}.json"
        if doc is None:  # gRPC-only services (llm-inference, speech-language) have no REST contract
            continue
        if check:
            if not path.exists() or path.read_text() != doc:
                stale.append(path.name)
        else:
            path.write_text(doc)
    if stale:
        print("out of date, run tools/export_openapi.py:", ", ".join(stale))
        return 1
    print("contracts/openapi " + ("up to date" if check else f"written ({len(list(OUT.glob('*.json')))} services)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
