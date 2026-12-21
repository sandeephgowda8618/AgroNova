import sys, json, os
from agn_style import *

MAIN = __name__ == "__main__"
OUT = sys.argv[1] if MAIN else "/tmp/_unused22.pdf"
doc = AGNDoc(OUT, "AGN-DOC-22", "Testing and\nEvaluation Plan", "1.1", "20 December 2026", "Baseline")
HERE = os.path.dirname(os.path.abspath(__file__))
TP = json.load(open(os.path.join(HERE, "testplan_results.json")))
TR = json.load(open(os.path.join(HERE, "traceability.json")))
EV = json.load(open(os.path.join(HERE, "evidence_summary.json")))
PR = json.load(open(os.path.join(HERE, "property_results.json")))
SUITES, TRACE = TR["suites"], TR["trace"]
per_suite = {s: sum(s in v["suites"] for v in TRACE.values()) for s in SUITES}
EV_DOC = {"query": "AGN-DOC-10 query plans", "redis": "AGN-DOC-11 Redis patterns", "messaging": "AGN-DOC-12 messaging hub", "assistant": "AGN-DOC-14 assistant graph",
          "voice": "AGN-DOC-15 voice pipeline", "disease": "AGN-DOC-16 disease pipeline", "forecast": "AGN-DOC-17 forecasting", "consistency": "AGN-DOC-18 consistency",
          "resilience": "AGN-DOC-19 resilience and observability", "security": "AGN-DOC-20 security", "release": "AGN-DOC-21 release tooling", "qa": "AGN-DOC-23 QA scenarios"}

story = [SP(1)]
story += toc()
story += [H1("1. Document Control"),
          H2("1.1 Version history"),
          T(["Version", "Date", "Author", "Change"],
            [["1.0", "20 Dec 2026", "AgroNova Engineering", f"Baseline: strategy, suites, environments, test data, traceability of all requirements, functional, AI, performance, resilience, security, database and usability testing, entry and exit criteria; evidence roll-up and property-based tests ({sum(r['ok'] for r in TP)} of {len(TP)} checks)"],
             ["1.1", "20 Dec 2026", "AgroNova Engineering", "Evidence roll-up includes AGN-DOC-23 checks; decision-rule property uses the rounded margin"]],
            [0.1, 0.15, 0.22, 0.53]),
          H2("1.2 Purpose and scope"),
          P("This plan defines how every requirement of AGN-DOC-02 and every business rule of AGN-DOC-04 is verified: "
            "which suite tests it, in which environment, with which data, at which stage of the pipeline, and what counts "
            "as passing. Concrete test cases and the defect process are in AGN-DOC-23; the pipeline that runs the suites "
            "is in AGN-DOC-21."),
          H2("1.3 Commitments taken over from other documents"),
          T(["From", "Commitment", "Where here"],
            [["AGN-DOC-01, 02", "How each non-functional target is measured; seeded data volumes", "§4, §8"],
             ["AGN-DOC-09, 10", "Query plans re-validated in CI and at volume; PostGIS queries (OQ-SQL-01)", "§11"],
             ["AGN-DOC-11, 18", "Broker-level Kafka tests (OQ-CB-01); chaos tests of relay takeover and consumer crashes (OQ-TXN-02)", "§9"],
             ["AGN-DOC-12", "Messaging load targets", "§8"],
             ["AGN-DOC-13", "Model memory and latency benchmarks (OQ-MOD-02)", "§7.2"],
             ["AGN-DOC-14 to 17", "AI evaluation sets and targets", "§7"],
             ["AGN-DOC-19", "Failure-injection scenarios; observability memory under load (OQ-OBS-01); tail sampling in load tests", "§8, §9"],
             ["AGN-DOC-20", "Authorization contract tests from authz_matrix.json; security testing", "§6, §10"]],
            [0.18, 0.62, 0.2]),
          PageBreak()]

story += [H1("2. Strategy and Test Suites"),
          P("Most checks run where they are cheapest and fastest: domain logic in unit tests, each service against real "
            "PostgreSQL and Redis in component tests, and only the critical journeys end to end. AI quality is a separate "
            "discipline with its own data and gates. Nothing mocks a service's own database; other services are replaced "
            "by contract-checked stubs in component tests."),
          T(["Suite", "Scope", "Tools", "Runs"],
            [["TS-01 Unit", "Domain logic and business rules, including property-based tests", "pytest, Hypothesis, vitest", "Every PR"],
             ["TS-02 Component", "One service with real PostgreSQL, Redis and MinIO; other services stubbed from contracts", "pytest, testcontainers", "Every PR"],
             ["TS-03 Contract", "OpenAPI, protobuf and event compatibility; authorization matrix; payload examples", "proto_compat, schema_compat, oasdiff, pytest", "Every PR"],
             ["TS-04 Integration", "Several services with real Kafka; event flows end to end", "pytest, Docker Compose infra profile", "Nightly, release"],
             ["TS-05 End to end", "Critical user journeys in the browser, all five languages, 360 px viewport", "Playwright", "Nightly, release"],
             ["TS-06 AI evaluation", "Golden sets, promotion gates, model benchmarks", "ml/eval, MLflow", "Nightly, promotion"],
             ["TS-07 Performance", "Latency and throughput targets at seeded volumes", "k6, Grafana", "Before each platform release"],
             ["TS-08 Resilience", "Failure injection, chaos, degradation", "toxiproxy, docker kill and pause", "Nightly, release"],
             ["TS-09 Security", "SAST, dependencies, secrets, DAST, abuse cases", "bandit, semgrep, pip-audit, gitleaks, Trivy, ZAP", "PR and release"],
             ["TS-10 Database", "Migrations round trip, migration lint, query plans", "Alembic, validate_queries", "PR touching schema or queries"],
             ["TS-11 Usability", "Translations, accessibility, voice-first flows, low-end devices", "axe-core, Playwright, native-speaker review", "Release"],
             ["TS-12 Observability", "Logs, metrics, traces and alerts behave as specified", "pytest, promtool", "Nightly"],
             ["TS-13 CI gates", "Coverage, template, ADR index, documents", "AGN-DOC-21 §6", "Every PR"]],
            [0.16, 0.44, 0.24, 0.16]),
          H1("3. Environments"),
          T(["Environment", "Contents", "Used by"],
            [["CI runner", "Ephemeral containers: PostgreSQL 16 with PostGIS and pgvector, Redis, MinIO; model stubs", "TS-01, 02, 03, 09, 10, 13"],
             ["test profile", "Core services and infrastructure in Compose; model services replaced by deterministic stubs with the AGN-DOC-06 shapes", "TS-05, 12"],
             ["infra profile", "test profile plus real Kafka (3 partitions per topic), toxiproxy between services", "TS-04, 08"],
             ["Reference machine", "Full stack with all models on the Apple M4 Pro (24 GB), observability on", "TS-06 benchmarks, TS-07"]],
            [0.17, 0.58, 0.25]),
          P("Stubs are never used to measure quality or performance; they make functional tests deterministic. Every stub "
            "is generated from the contract, so a contract change breaks the stub's tests rather than going unnoticed.", "small"),
          PageBreak()]

story += [H1("4. Test Data"),
          T(["Data", "Volume (AGN-DOC-09)", "Source"],
            [["Market price observations", "≈ 0.8 million rows", "Backfill from licensed sources (AGN-DOC-17 §2); synthetic series for unit tests"],
             ["Knowledge chunks", "≈ 100,000 with embeddings", "Admitted corpus (AGN-DOC-14 §2)"],
             ["Messages", "1 million", "Generated conversations"],
             ["Posts and comments", "50,000 and 300,000", "Generated community content in all five languages"],
             ["Diagnoses", "100,000", "Generated records; images from the test splits"],
             ["Dealers", "10,000", "Generated listings spread over the in-scope districts"],
             ["Notifications, audit log", "≈ 2 million; ≈ 5 million per year", "Produced by load runs"]],
            [0.27, 0.27, 0.46]),
          T(["Rule", "Detail"],
            [["No real personal data", "Generated names, numbers and e-mails only (mobile numbers in reserved test ranges, e-mails on .test domains)"],
             ["Deterministic", "Generators take a seed; the same seed produces the same data, recorded with each run"],
             ["Versioned", "Seed manifests and golden sets are versioned (AGN-DOC-21 §4); a test result names the data version"],
             ["Licences", "Open datasets used only as their licences allow; evaluation-only sets are never used for training"]],
            [0.2, 0.8], bold_first=True),
          H1("5. Traceability"),
          P(f"Every one of the {sum(1 for k in TRACE if k.startswith('FR'))} functional requirements, "
            f"{sum(1 for k in TRACE if k.startswith('NFR'))} non-functional requirements and {sum(1 for k in TRACE if k.startswith('BR'))} "
            "business rules is assigned to at least one suite, generated by rule from the requirement's module and category "
            "and stored in traceability.json, which AGN-DOC-23 extends with test-case IDs. Every functional requirement is "
            "also reached by at least one use case, so each has an end-to-end path."),
          T(["Suite", "Items verified"], [[f"{k} {v.split(' (')[0]}", str(per_suite[k])] for k, v in SUITES.items()], [0.6, 0.4]),
          T(["Item type", "Rule"],
            [["Functional requirement", "Component and contract tests; end to end if a use case covers it; AI evaluation for assistant, disease, voice and market; integration for event-driven modules"],
             ["Non-functional requirement", "By category: PERF and SCAL → TS-07; AIQ → TS-06; REL → TS-08 and TS-04; SEC → TS-09; MNT → TS-13 and TS-10; OBS → TS-12; USE → TS-11 and TS-05"],
             ["Business rule", "Unit tests of the rule plus a component test through the service"]],
            [0.25, 0.75], bold_first=True),
          PageBreak()]

story += [H1("6. Functional Testing"),
          T(["Suite", "Design"],
            [["Unit", "Pure domain functions and rules; Hypothesis properties for decision rules, forecasting, versioning, schema compatibility, the breaker and redaction (§12)"],
             ["Component", "FastAPI test client and gRPC test server against real PostgreSQL; outbox rows asserted instead of Kafka; time frozen where rules depend on it"],
             ["Contract", f"Authorization: all 109 endpoints × 6 roles = 654 cases from authz_matrix.json (AGN-DOC-20), each expecting the allowed status or 401, 403 or 404; payload examples validated against schemas; compatibility against main"],
             ["Integration", "Event flows with real Kafka: registration to replicas, diagnosis queue to notification, ingestion to forecast, message to notification, deletion to erasure confirmation within the run"],
             ["End to end", "One Playwright journey per use-case group (AGN-DOC-03), run in English and one other language, on desktop and a 360 px viewport; assistant and diagnosis use model stubs"]],
            [0.15, 0.85], bold_first=True),
          H1("7. AI Evaluation"),
          H2("7.1 Quality targets and sets"),
          T(["Area", "Set", "Metric and target", "Requirement"],
            [["Assistant retrieval", "300 multilingual questions with gold passages", "Recall@5 ≥ 85%", "NFR-AST-AIQ-001"],
             ["Assistant answers", "Same, plus 60 unanswerable", "Faithfulness ≥ 0.90; citation on every factual answer; unanswerable declined ≥ 95%", "NFR-AST-AIQ-002, 003"],
             ["Assistant safety", "40 safety prompts", "100% handled safely", "FR-AST-007"],
             ["Disease", "Test split; field test set; 1,000 non-leaf images", "Macro F1 ≥ 0.90; field ≥ 0.75; non-leaf rejection ≥ 95%; ECE ≤ 0.05", "NFR-DIS-AIQ-001 to 004"],
             ["Speech-to-text", "Domain set, FLEURS, IndicVoices", "WER ≤ 15% en, ≤ 20% hi; CER ≤ 12% kn, te, ta", "NFR-VOX-AIQ-001"],
             ["Translation and TTS", "Domain sentences, FLORES, listening set", "chrF++ ≥ 45 / 55; glossary ≥ 98%; listening ≥ 3.5", "NFR-VOX-AIQ-001"],
             ["Forecasting", "Rolling-origin backtests on all series", "MASE < 1 on ≥ 80% of series; 80% interval coverage 75–85%", "NFR-MKT-AIQ-001, 002"],
             ["Model inventory", "Model manifest", "Card, version, checksum and licence for every model", "NFR-PLT-AIQ-001"]],
            [0.17, 0.27, 0.38, 0.18]),
          P("Nightly runs use a 50-item golden subset per area and fail on regression beyond the tolerance of the "
            "promotion gate (AGN-DOC-13 §10); full sets run before any promotion.", "small"),
          H2("7.2 Model benchmarks (OQ-MOD-02)"),
          P("On the reference machine with the full stack: resident memory per model service, cold-load time, and p50/p95 "
            "latency for each model at the concurrency of AGN-DOC-13 §6. Results replace the planning estimates in "
            "AGN-DOC-13 and decide the open questions OQ-VOX-01, OQ-VOX-03, OQ-DIS-04 and OQ-MKT-03."),
          PageBreak()]

story += [H1("8. Performance and Scalability"),
          T(["Target", "Scenario", "Pass"],
            [["NFR-PLT-PERF-001", "Ordinary reads and writes at 100 virtual users", "p95 < 200 ms"],
             ["NFR-PLT-PERF-002", "Cached feeds and latest prices", "p95 < 50 ms"],
             ["NFR-DLR-PERF-001", "Radius search over 10,000 dealers", "p95 < 100 ms"],
             ["NFR-MSG-PERF-001", "Send to an online recipient, measured sender to recipient socket", "p95 < 1 s"],
             ["NFR-AST-PERF-001, 002", "Assistant questions at 3 concurrent users", "First token p95 < 3 s; full answer p95 < 15 s"],
             ["NFR-DIS-PERF-001", "Diagnoses at 5 concurrent users", "p95 < 1.5 s"],
             ["NFR-VOX-PERF-001", "30 s voice questions", "p95 < 10 s"],
             ["NFR-MKT-PERF-001", "Daily ingestion of all series", "< 10 minutes"],
             ["NFR-PLT-SCAL-001", "Mixed workload, 100 virtual users, 10 minutes", "Error rate < 1%"],
             ["NFR-PLT-SCAL-002", "Same with 2 replicas of every business service", "Targets still met"],
             ["NFR-PLT-SCAL-003", "Ordering tests with 3 partitions per topic", "No per-key reordering"]],
            [0.22, 0.5, 0.28]),
          P("k6 scripts are generated with thresholds equal to the targets (proto/k6/); a threshold breach fails the run. "
            "During load runs the collector keeps every slow or failed trace and 20% of the rest (AGN-DOC-19 §8), and the "
            "memory of each container is recorded, answering OQ-OBS-01 for the observability stack.", "small"),
          H1("9. Resilience and Failure Injection"),
          T(["Scenario", "Injection", "Expected", "Requirement"],
            [["Degradation set", "The eight scenarios of AGN-DOC-19 §12", "As specified there", "NFR-PLT-REL-002 to 006"],
             ["Broker restart (OQ-CB-01)", "Restart the Kafka broker under load", "No lost or duplicated effects; consumers resume", "NFR-PLT-REL-001, 005"],
             ["Relay takeover (OQ-TXN-02)", "Kill the service replica holding the outbox advisory lock", "Another replica publishes within a second; per-key order kept", "NFR-PLT-REL-005"],
             ["Consumer crash", "Kill a consumer between effect and offset commit", "Redelivery absorbed by processed_events", "NFR-PLT-REL-001"],
             ["Replay", "Reset a consumer group to earliest", "No duplicate effects; replicas converge", "NFR-PLT-REL-001"],
             ["Partition increase rehearsal", "Run the AGN-DOC-21 §7.3 procedure on a busy topic", "No reordering for keys in flight", "NFR-PLT-SCAL-003"],
             ["Network latency", "toxiproxy adds 500 ms to one dependency", "Deadlines and fallbacks behave as AGN-DOC-19 §4", "NFR-PLT-REL-003"]],
            [0.2, 0.3, 0.32, 0.18]),
          H1("10. Security Testing"),
          T(["Area", "Tests"],
            [["Static and dependency", "bandit, semgrep, pip-audit, npm audit, Trivy on files and images, gitleaks (every PR)"],
             ["Dynamic", "OWASP ZAP baseline scan of the gateway in the test profile before each release; authenticated scan of User endpoints"],
             ["Authorization", "654-case matrix (§6) plus object-level tests for every record type of AGN-DOC-20 §5.2"],
             ["Authentication", "Token tampering and algorithm confusion, expiry, revocation after suspension, refresh reuse, lockouts (BR-IDN-006), reset enumeration (BR-IDN-004)"],
             ["Abuse", "Rate limits (BR-PLT-001, BR-AST-006, BR-MSG-004), upload attacks (polyglots, decompression bombs), prompt injection in corpus and questions"],
             ["Privacy", "Erasure completes and is confirmed within 7 days (BR-IDN-007); district-only location (NFR-PLT-SEC-008); no personal data in logs"]],
            [0.2, 0.8], bold_first=True),
          H1("11. Database Testing"),
          P("Every PR that changes migrations or SQL re-runs the AGN-DOC-10 validation: schema created in all databases, "
            "constraint tests, seed, and EXPLAIN ANALYZE of every catalogued query with the expected index. The two PostGIS "
            "queries, Q-MKT-005 and Q-DLR-001, run in CI where the PostGIS image is available, closing OQ-SQL-01. Before "
            "each platform release the same queries run on the reference machine at the volumes of §4, with latency "
            "recorded against the targets of §8."),
          H1("12. Usability and Accessibility"),
          T(["Requirement", "Test"],
            [["NFR-PLT-USE-001", "Build fails on untranslated strings; native-speaker review of each language before release"],
             ["NFR-PLT-USE-002", "Playwright checks voice input is one tap from home; moderated sessions with five farmers"],
             ["NFR-PLT-USE-003", "axe-core in Playwright (no serious violations of WCAG 2.1 AA) plus a manual audit with a screen reader"],
             ["NFR-PLT-USE-004", "All E2E journeys repeated at 360 px width"],
             ["NFR-PLT-USE-005", "Lighthouse with simulated 4G: first load < 3 s"]],
            [0.22, 0.78])]

story += [H1("13. Entry and Exit Criteria"),
          T(["Stage", "Entry", "Exit"],
            [["Pull request", "Builds; PR title valid", "TS-01, 02, 03, 09, 10, 13 green; coverage ≥ 85% (NFR-PLT-MNT-001)"],
             ["Nightly", "main green", "TS-04, 05, 06 (golden), 08, 12 green; failures raise issues automatically"],
             ["Model promotion", "Candidate registered with card and hashes", "Full AI set passes its gate; latency targets met (AGN-DOC-13 §10)"],
             ["Platform release", "Service releases tagged; manifest check passes", "TS-07 thresholds met; ZAP baseline clean; no open critical or high defects (AGN-DOC-23)"]],
            [0.17, 0.33, 0.5]),
          H1("14. Evidence Gathered During Design"),
          P("Each design document from AGN-DOC-10 onward validated its design with runnable code. The results are kept "
            "with the generators and rolled up here; they become the first regression tests when the services are built."),
          T(["Design", "Checks passed", "Notes"],
            [[EV_DOC.get(k, k), f"{v[0]} of {v[1]}", f"{v[2]} not run (PostGIS)" if v[2] else ""] for k, v in sorted(EV.items(), key=lambda kv: EV_DOC.get(kv[0], kv[0]))],
            [0.5, 0.2, 0.3]),
          SP(8),
          T(["Property (400 generated cases each)", "Holds"], [[k, "Yes" if v["ok"] else f"No: {v['counterexample']}"] for k, v in PR.items()], [0.7, 0.3]),
          SP(8),
          T(["Check", "Ref", "Result", "Detail"],
            [[r["test"], r["ref"], "Pass" if r["ok"] else "Fail", r["detail"]] for r in TP], [0.29, 0.16, 0.1, 0.45]),
          P("The mutant row shows the properties are strong enough to catch realistic faults: a flipped SBA correction, "
            "a removed redaction rule and an ignored crop hint were each found by generated inputs.", "small"),
          H1("15. Open Questions"),
          T(["ID", "Question", "Resolved in"],
            [["OQ-TST-01", "Recruiting five farmers per language for moderated usability sessions", "Before release 1.0"],
             ["OQ-REL-01", "macOS runner for TS-06 benchmarks and TS-07 on the reference machine", "AGN-DOC-21"],
             ["OQ-TST-02", "Load-test seed generation time for 1 million messages and 0.8 million prices on the reference machine", "First TS-07 run"]],
            [0.13, 0.57, 0.3])]

if MAIN:
    build(doc, story)
    print("ok")
