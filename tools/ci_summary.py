"""Turn one pytest JUnit report into a short Markdown block for the GitHub job summary (AGN-DOC-21 §5).

Usage: python3 tools/ci_summary.py "<title>" junit.xml >> "$GITHUB_STEP_SUMMARY"
Standard library only, so it runs before anything is installed.
"""
import sys
import xml.etree.ElementTree as ET  # nosec B405: reads the report this job just wrote


def summary(title: str, path: str) -> str:
    try:
        # the JUnit report this job's own pytest just wrote, not outside input
        root = ET.parse(path).getroot()  # nosec B314  # nosemgrep: python.lang.security.use-defused-xml-parse.use-defused-xml-parse
    except (OSError, ET.ParseError):
        return f"### {title}\n\nNo test report: the job stopped before the tests ran.\n"
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    total = sum(int(s.get("tests", 0)) for s in suites)
    failed = sum(int(s.get("failures", 0)) + int(s.get("errors", 0)) for s in suites)
    skipped = sum(int(s.get("skipped", 0)) for s in suites)
    seconds = sum(float(s.get("time", 0)) for s in suites)
    mark = "❌" if failed else "✅"
    lines = [f"### {mark} {title}", "",
             "| Tests | Passed | Failed | Skipped | Time |", "|---:|---:|---:|---:|---:|",
             f"| {total} | {total - failed - skipped} | {failed} | {skipped} | {seconds:.1f} s |"]
    broken = [c for c in root.iter("testcase") if c.find("failure") is not None or c.find("error") is not None]
    if broken:
        lines += ["", "Failed:"] + [f"- `{c.get('classname')}::{c.get('name')}`" for c in broken[:20]]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(summary(sys.argv[1], sys.argv[2]))
