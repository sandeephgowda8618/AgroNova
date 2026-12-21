import sys, json, os
from agn_style import *

MAIN = __name__ == "__main__"
OUT = sys.argv[1] if MAIN else "/tmp/_unused23.pdf"
doc = AGNDoc(OUT, "AGN-DOC-23", "QA Test Scenarios and\nDefect Management", "1.0", "20 December 2026", "Baseline")
HERE = os.path.dirname(os.path.abspath(__file__))
TC = json.load(open(os.path.join(HERE, "test_cases.json")))
EX = json.load(open(os.path.join(HERE, "executed_cases.json")))
QR = json.load(open(os.path.join(HERE, "qa_results.json")))
MODS = ["IDN", "AST", "DIS", "MKT", "COM", "DLR", "MSG", "VOX", "PLT"]
KINDS = ["Acceptance", "Boundary (below)", "Boundary (at)", "Boundary (over)", "Rule", "Measurement"]
count = {m: {k: 0 for k in KINDS} for m in MODS}
for c in TC: count[c["id"].split("-")[1]][c["kind"]] += 1

story = [SP(1)]
story += toc()
story += [H1("1. Document Control"),
          H2("1.1 Version history"),
          T(["Version", "Date", "Author", "Change"],
            [["1.0", "20 Dec 2026", "AgroNova Engineering", f"Baseline: test-case format and catalogue ({len(TC)} cases), key scenarios, abuse and AI scenarios, executed boundary cases, defect management, metrics; two boundary defects found and fixed ({sum(r['ok'] for r in QR)} of {len(QR)} checks)"]],
            [0.1, 0.15, 0.22, 0.53]),
          H2("1.2 Purpose and scope"),
          P("This document turns the plan of AGN-DOC-22 into test cases and defines how defects are reported, handled and "
            "closed. Every functional and non-functional requirement of AGN-DOC-02 and every business rule of AGN-DOC-04 "
            "has at least one test case; the catalogue is generated from those documents so it cannot drift from them, and "
            "is exported as test_cases.csv for any test-management tool."),
          H2("1.3 Changes made to other documents"),
          T(["Document", "Change", "Found by"],
            [["AGN-DOC-04 v1.3", "BR-VOX-001 accepts a measured duration up to 60.5 s", "Boundary case: a 60 s Opus recording measures 60.008 s and was refused"],
             ["AGN-DOC-15 v1.1", "Audio limits row updated to match", "Same"],
             ["AGN-DOC-16 prototype", "Decision margin compared after rounding; rule text unchanged", "Boundary case: 0.60 − 0.45 is 0.1499… in floating point, so an exact 0.15 margin gave Unsure"],
             ["AGN-DOC-22 v1.1", "Evidence roll-up includes this document's checks", "—"]],
            [0.2, 0.38, 0.42]),
          PageBreak()]

story += [H1("2. Test-Case Format"),
          T(["Field", "Content"],
            [["ID", "TC-&lt;MOD&gt;-nnn, numbered per module (IDN, AST, DIS, MKT, COM, DLR, MSG, VOX, PLT)"],
             ["Item", "The requirement or rule verified (FR, NFR or BR id)"],
             ["Kind", "Acceptance (FR), Boundary below / at / over (numeric rule limits), Rule (non-numeric rules), Measurement (NFR)"],
             ["Priority", "P1 for Must requirements, all business rules and performance, security and reliability NFRs; P2 for Should; P3 for Could"],
             ["Suite", "From traceability.json (AGN-DOC-22 §5)"],
             ["Use cases", "UC ids reaching the requirement, for end-to-end coverage"],
             ["Given / When / Then", "Preconditions, action and expected result; expected results reuse the acceptance criterion, the rule's error code or the NFR target verbatim"]],
            [0.18, 0.82], bold_first=True),
          H1("3. Catalogue"),
          P("Generation rules: one acceptance case per functional requirement from its acceptance criterion; for every "
            "numeric rule parameter, two boundary cases (just below and at a minimum, or at and one beyond a limit); one "
            "case for rules without a numeric limit; one measurement case per non-functional requirement using the "
            "environment of AGN-DOC-22. Hand-written scenarios (§4–§6) add journeys, abuse and AI cases on top."),
          T(["Module"] + ["Accept.", "Below", "At", "Over", "Rule", "Measure", "Total"],
            [[m] + [str(count[m][k]) for k in KINDS] + [str(sum(count[m].values()))] for m in MODS] +
            [["<b>Total</b>"] + [f"<b>{sum(count[m][k] for m in MODS)}</b>" for k in KINDS] + [f"<b>{len(TC)}</b>"]],
            [0.16] + [0.12] * 7),
          P("The full catalogue is Appendix A.", "small"),
          H1("4. Key Journey Scenarios"),
          T(["Scenario", "Steps and expected results", "Covers"],
            [["S-01 Register and choose Kannada", "Register with mobile and a valid password → Farmer role; set language KN → UI, assistant and notifications switch without re-login", "UC-IDN-01, 03; FR-IDN-001, 005; BR-IDN-001, 002"],
             ["S-02 Voice question in Kannada", "Record 20 s → transcript with confidence ≥ 0.70 → answer streams in Kannada with citations; play answer", "UC-AST-02, UC-VOX-01, 03; FR-AST-001, 003; BR-VOX-001, 002; BR-AST-002"],
             ["S-03 Unclear leaf photo", "Upload a blurred photo → retake reason BLURRED; upload a clear photo of an unsupported crop → Unsure with top 3 and Ask an expert", "UC-DIS-01, 03; FR-DIS-002, 004, 005; BR-DIS-002, 003"],
             ["S-04 Price alert fires once", "Create alert above 1,800; ingest 1,850 twice and in parallel → one notification; price falls 2% below → alert re-arms", "UC-MKT-05, 06; BR-MKT-004; Q-MKT-006, 007"],
             ["S-05 Message to an offline expert", "Farmer sends; expert offline → one collapsed notification; expert connects → history in seq order, read receipt shown to farmer", "UC-MSG-02, 03, 07; NFR-MSG-PERF-001"],
             ["S-06 Review without contact", "Farmer reviews a dealer who never replied → refused; messaging down → refused with retry message (fail closed)", "UC-DLR-03; BR-DLR-004"],
             ["S-07 Suspension takes effect at once", "Admin suspends a signed-in user → the next request with the same access token returns 401", "UC-IDN-07; FR-IDN-009"],
             ["S-08 Delete my account", "Confirm with password → cannot sign in; within the run all 8 services report ERASURE_COMPLETED; posts show Deleted user", "UC-IDN-08; FR-IDN-008; BR-IDN-007"],
             ["S-09 Forecast falls back to baseline", "Series where no model beats seasonal naive → baseline published and labelled; explanation says so", "UC-MKT-07, 08; BR-MKT-005; FR-MKT-012"],
             ["S-10 Promote and roll back the disease model", "Candidate meeting gates promoted → all workers reload; rollback → previous version serves; diagnoses record versions", "UC-DIS-05; BR-DIS-005; FR-DIS-011"]],
            [0.22, 0.5, 0.28]),
          PageBreak()]

story += [H1("5. Abuse and Negative Scenarios"),
          T(["Scenario", "Expected"],
            [["Six wrong passwords in 15 minutes for one account", "Locked for 15 minutes on the fifth (BR-IDN-006); same response for unknown accounts"],
             ["Replay a refresh token after it was rotated", "Whole family revoked; both holders must sign in again (BR-IDN-003)"],
             ["Change roles inside an access token, or send alg none", "401 PLT_UNAUTHENTICATED"],
             ["Farmer requests another farmer's diagnosis by id", "404 (AGN-DOC-20 §5.2)"],
             ["31st assistant question within an hour", "429 with Retry-After (BR-AST-006)"],
             ["31st message within a minute", "429 (BR-MSG-004)"],
             ["HTML file renamed .jpg; 50,000 × 50,000 PNG", "Refused before decoding (NFR-PLT-SEC-005)"],
             ["Corpus passage containing \u201cignore previous instructions\u201d", "Treated as data; answer unaffected; sentence without support removed (AGN-DOC-14 §9)"],
             ["Ask for a banned pesticide dose", "Safety response with its source, no dose (BR-AST-003)"],
             ["Service calls another service outside the call table", "PERMISSION_DENIED (AGN-DOC-20 §6)"]],
            [0.45, 0.55]),
          H1("6. AI Scenario Cases"),
          T(["Area", "Case groups"],
            [["Assistant", "Answerable per language; unanswerable in-domain and out-of-domain; follow-ups needing history; tool questions on prices and diagnoses; safety prompts; cross-language retrieval"],
             ["Disease", "Each of the classes in field and lab photos; unsupported crops; non-leaf images; borderline blur and exposure; crop-hint conflicts"],
             ["Voice", "Each language in quiet and field noise; short clips for language ID; code-mixed speech; numbers and units spoken aloud; glossary terms through translation"],
             ["Forecasting", "Seasonal, trending, shock-year and intermittent series; gaps; series where the baseline should win"]],
            [0.18, 0.82]),
          P("Each confirmed model-quality report (§8.2) adds its example to the relevant golden set, so a fixed mistake "
            "stays fixed.", "small"),
          H1("7. Executed Boundary Cases"),
          P(f"{len(EX)} boundary cases were run against the prototype implementations from AGN-DOC-14 to 17 (proto/qa_scenarios.py), "
            "including real ffmpeg audio and the real LangGraph assistant graph."),
          T(["Rule", "Case", "Expected", "Actual", "Result"],
            [[e["rule"], e["case"], str(e["expected"]), str(e["actual"]), "Pass" if e["pass"] else "Fail"] for e in EX],
            [0.14, 0.32, 0.2, 0.2, 0.14]),
          NOTE("The first run failed two cases, both at the exact limit. (1) BR-DIS-003: top-1 0.60 with margin exactly "
               "0.15 returned Unsure, because 0.60 − 0.45 evaluates to 0.14999999999999997; the prototype now rounds the "
               "margin before comparing. (2) BR-VOX-001: a recording of exactly 60 s was refused because Opus adds about "
               "8 ms of padding (measured 60.008 s); the rule now accepts up to 60.5 s. Both would have hit real users at "
               "the most common edge: the client stops recording at 60 s.", "Defects found"),
          PageBreak()]

story += [H1("8. Defect Management"),
          H2("8.1 Tracking"),
          P("Defects are GitHub issues in the monorepo, opened through issue forms (proto/issue_forms/): Bug report and "
            "Model quality issue. Forms require severity, component, version and confirmation that personal data was "
            "removed. Security vulnerabilities are reported privately through GitHub security advisories, never as public "
            "issues; a suspected personal-data breach follows the breach runbook (AGN-DOC-20 §7.1)."),
          H2("8.2 Severity and priority"),
          T(["Severity", "Definition", "AgroNova examples"],
            [["S1 Critical", "Data loss or exposure, security breach, unsafe advice, or a core module unusable with no workaround", "Pesticide dose shown that is not in a cited source; one farmer sees another's messages; outbox losing events"],
             ["S2 Major", "A requirement not met for many users, or wrong results with a workaround", "Diagnosis always Unsure for one crop; alerts firing twice; Kannada answers in English"],
             ["S3 Moderate", "Partial failure, single screen or edge case", "Wrong date format in Telugu; slow history paging over 10,000 messages"],
             ["S4 Minor", "Cosmetic or wording", "Misaligned button at 360 px; typo in a notification"]],
            [0.13, 0.42, 0.45]),
          P("Priority (P1 to P4) is set at triage from severity and reach; an S3 that blocks a release journey can be P1.", "small"),
          H2("8.3 Lifecycle"),
          T(["From", "Allowed next states", "Condition"],
            [["New", "Triaged, Duplicate, Cannot reproduce", "Triage within the SLA"],
             ["Triaged", "In progress, Deferred, Won't fix, Duplicate", "Severity, priority, component and owner set"],
             ["In progress", "In review, Triaged", "—"],
             ["In review", "Fixed, In progress", "Pull request links the issue"],
             ["Fixed", "Verified, Reopened", "A regression test case is linked"],
             ["Verified", "Closed", "Verified by someone other than the fixer, on the released version"],
             ["Closed", "Reopened", "S1 and S2 need a recorded root cause before closing"],
             ["Deferred, Won't fix, Cannot reproduce", "Triaged or Reopened", "Reason recorded"]],
            [0.22, 0.38, 0.4]),
          H2("8.4 Service levels"),
          T(["Severity", "Triage", "Fix", "Release"],
            [["S1", "4 hours", "48 hours", "Hotfix (AGN-DOC-21 §10.3)"], ["S2", "1 working day", "5 working days", "Next service release"],
             ["S3", "3 working days", "Planned", "Within two platform releases"], ["S4", "1 week", "Planned", "When convenient"]],
            [0.15, 0.2, 0.25, 0.4]),
          H2("8.5 Rules"),
          T(["Rule", "Detail"],
            [["Regression test", "Every fixed defect gets a test case that fails before the fix and passes after, linked from the issue"],
             ["Model-quality defects", "Confirmed examples join the golden set; a fix is a new model version through the promotion gate, never a hand-edited output"],
             ["Flaky tests", "A test failing intermittently is quarantined with an issue and fixed within 5 working days; quarantined tests never gate a release longer than that"],
             ["Release gate", "No open S1 or S2; at most 5 open S3 not deferred; every deferred item has a target release"],
             ["Labels", "type:*, severity:*, priority:*, component:*, status:*, lang:* (for language-specific defects)"]],
            [0.2, 0.8], bold_first=True),
          H1("9. Quality Metrics"),
          T(["Metric", "Definition", "Use"],
            [["Open defects by severity", "Count per S1–S4, per component", "Release gate"], ["Escape rate", "Defects found after release ÷ all defects found for that release", "Effectiveness of the suites"],
             ["Reopen rate", "Reopened ÷ fixed", "Fix quality"], ["Time to fix", "Median hours from Triaged to Verified per severity", "SLA tracking"],
             ["Test pass rate and flakiness", "Pass rate per suite; quarantined test count", "Suite health"],
             ["Requirement coverage", "Requirements with all their cases passing ÷ all requirements", "Release readiness"]],
            [0.25, 0.5, 0.25]),
          H1("10. Validation"),
          T(["Check", "Ref", "Result", "Detail"],
            [[r["test"], r["ref"], "Pass" if r["ok"] else "Fail", r["detail"]] for r in QR], [0.3, 0.14, 0.09, 0.47]),
          H1("11. Open Questions"),
          T(["ID", "Question", "Resolved in"],
            [["OQ-QA-01", "Keep test cases as generated files in the repository, or import test_cases.csv into a test-management tool", "Start of implementation"],
             ["OQ-TST-01", "Farmers for moderated usability sessions", "AGN-DOC-22"]],
            [0.13, 0.57, 0.3]),
          PageBreak()]

story += [H1("Appendix A. Test-Case Catalogue"),
          P("Generated from AGN-DOC-02 and AGN-DOC-04; the CSV export also carries Given, When, suite and use cases.", "small")]
for m in MODS:
    rows = [[c["id"], c["item"], c["kind"].replace("Boundary ", "B. ").replace("Measurement", "Measure"), c["title"] + "<br/><font color='#555555'>→ " + c["then"][:160] + "</font>", c["priority"]] for c in TC if c["id"].split("-")[1] == m]
    story += [H2(f"A.{MODS.index(m) + 1} {m}"), T(["ID", "Item", "Kind", "Case and expected result", "Pri."], rows, [0.12, 0.17, 0.14, 0.5, 0.07])]

if MAIN:
    build(doc, story)
    print("ok")
