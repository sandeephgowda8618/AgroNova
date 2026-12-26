"""Rebuild the latency table in perf/README.md from the benchmark runs in perf/results (RC-050).

Each run is one JSON file written by tests/load/bench.js. The table shows every run in time order, so an optimisation
appears as a new column beside the run before it, measured on the same questions. Run after each benchmark:

    python tools/perf_report.py            # rewrites the block between the perf markers in perf/README.md
    python tools/perf_report.py --check    # exits 1 if perf/README.md is out of date
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "perf" / "results"
README = ROOT / "perf" / "README.md"
START, END = "<!-- perf:start -->", "<!-- perf:end -->"

# metric, what it is, design target (AGN-DOC-22 §8, AGN-DOC-15 §8), target in ms for p95
ROWS = [
    ("ask_first_text_ms", "First words on screen", "NFR-AST-PERF-001: p95 < 3 s", 3000),
    ("ask_total_ms", "Full answer", "NFR-AST-PERF-002: p95 < 15 s", 15000),
    ("ask_search_ms", "Knowledge search (inside the answer)", "Search deadline 4 s (call table)", 4000),
    ("ask_generate_ms", "Writing and checking the answer", "", None),
    ("audio_first_part_ms", "First spoken part ready, after the answer", "AGN-DOC-15 §8: 6 s to first audio", 6000),
    ("voice_transcription_ms", "Spoken question to transcript (5 s clips)", "NFR-VOX-PERF-001: 30 s audio < 10 s",
     10000),
]


def runs() -> list[dict]:
    out = []
    for p in sorted(RESULTS.glob("*.json")):
        r = json.loads(p.read_text())
        r["_file"] = p.name
        out.append(r)
    return sorted(out, key=lambda r: r["at"])


def sec(ms: float | None) -> str:
    return "–" if ms is None else f"{ms / 1000:.1f} s"


def cell(r: dict, key: str, target: int | None) -> str:
    v = (r.get("metrics") or {}).get(key)
    if not v:
        return "–"
    mark = "" if target is None else (" ✅" if v["p95"] < target else " ❌")
    return f"{sec(v['med'])} / {sec(v['p95'])}{mark}"


def table(rs: list[dict]) -> str:
    if not rs:
        return "_No benchmark runs stored yet: run `k6 run -e LABEL=<name> tests/load/bench.js`._"
    head = ["Measure (median / p95)", "Design target"] + [f"**{r['label']}**<br>{r['at'][:10]}" for r in rs]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for key, name, target_text, target in ROWS:
        lines.append("| " + " | ".join([name, target_text or "–"] + [cell(r, key, target) for r in rs]) + " |")
    lines.append("| " + " | ".join(["Answered / refused / failed", "–"] + [
        "{answered} / {refused} / {failed}".format(**r["outcomes"]) for r in rs]) + " |")
    notes = [f"- **{r['label']}** ({r['at'][:16].replace('T', ' ')} UTC, commit `{(r.get('commit') or '?')[:7]}`): "
             f"{r.get('notes') or 'no notes'}" for r in rs]
    return "\n".join(lines + ["", *notes])


def block(rs: list[dict]) -> str:
    return "\n".join([
        START,
        "Measured with `tests/load/bench.js` (k6) on one Mac, the whole stack in Docker (20 GB VM, CPU only): "
        f"{rs[-1]['questions'] if rs else 12} typed questions in English, Kannada and Hindi, asked one at a time, and "
        "two spoken questions. Times inside an answer are reported by the assistant in its final event; k6 times "
        "the requests. Each column is one run, oldest first; ✅/❌ compare the p95 with the design target. Times count "
        "the questions that finished: one that timed out (a search over its 4 s deadline) is counted under failed, "
        "so read the last row with the others. "
        "Raw results: `perf/results/`. Regenerate with `python tools/perf_report.py`.",
        "",
        table(rs),
        END,
    ])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    text = README.read_text() if README.exists() else "# Latency benchmark runs\n"
    new_block = block(runs())
    if START in text and END in text:
        a, b = text.index(START), text.index(END) + len(END)
        new = text[:a] + new_block + text[b:]
    else:
        new = text.rstrip() + "\n\n" + new_block + "\n"
    if args.check:
        return 0 if new == text else 1
    README.write_text(new)
    print(f"perf/README.md: {len(runs())} run(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
