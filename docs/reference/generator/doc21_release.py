import sys, json, os
from agn_style import *
from registry import SERVICES, EVENTS
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "proto"))
import release_tooling as RT

MAIN = __name__ == "__main__"
OUT = sys.argv[1] if MAIN else "/tmp/_unused21.pdf"
doc = AGNDoc(OUT, "AGN-DOC-21", "CI/CD, Release and\nVersioning", "1.1", "20 December 2026", "Baseline")
HERE = os.path.dirname(os.path.abspath(__file__))
RL = json.load(open(os.path.join(HERE, "release_results.json")))
NAMES = [v[0] for v in SERVICES.values()]

def code(txt):
    st = ParagraphStyle("code21", fontName="Mono", fontSize=6.8, leading=8.9, textColor=INK)
    body = txt.strip("\n").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace(" ", "&nbsp;").replace("\n", "<br/>")
    t = Table([[Paragraph(body, st)]], colWidths=[A4[0] - 40*mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F5F7F6")), ("BOX", (0, 0), (-1, -1), 0.5, RULE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 7), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return KeepTogether([t, SP(6)])

story = [SP(1)]
story += toc()
story += [H1("1. Document Control"),
          H2("1.1 Version history"),
          T(["Version", "Date", "Author", "Change"],
            [["1.0", "20 Dec 2026", "AgroNova Engineering", f"Baseline: branching, commits, versioning of every artefact, CI pipeline and gates, contract evolution, migrations, model releases, service and platform releases, rollback, provenance; validated with real git, protoc, Alembic on PostgreSQL 16 and actionlint ({sum(r['ok'] for r in RL)} of {len(RL)} checks)"],
             ["1.1", "20 Dec 2026", "AgroNova Engineering", "Quality gates: AI quality cites the module AIQ requirements; model inventory gate added for NFR-PLT-AIQ-001"]],
            [0.1, 0.15, 0.22, 0.53]),
          H2("1.2 Purpose and scope"),
          P("AgroNova is not deployed. Here a <b>release</b> is a versioned, tested, signed and reproducible set of "
            "artefacts that anyone can run locally with Docker Compose. This document defines how code becomes such a "
            "release: branching and commit rules, how every kind of artefact is versioned, the CI pipeline and its "
            "quality gates, how contracts, schemas and models evolve without breaking each other, the release process, "
            "and rollback. It covers NFR-PLT-MNT-001 to 006 and supports NFR-PLT-SEC-006 and 007."),
          H2("1.3 Commitments taken over from other documents"),
          T(["From", "Commitment", "Where here"],
            [["AGN-DOC-01 §12", "Full engineering workflow and rollback procedures", "§3–§11"],
             ["AGN-DOC-06 §2.1", "Contract versions independent of service versions; deprecation over two minor platform releases", "§4, §7"],
             ["AGN-DOC-09 Migrations", "Schema head revision recorded in each release", "§8, §10"],
             ["AGN-DOC-11 §9", "Procedure for increasing Kafka partitions", "§7.3"],
             ["AGN-DOC-13", "Release of model versions alongside services", "§9"],
             ["AGN-DOC-20 §9–10", "Supply-chain gates (pinned dependencies, scans, SBOM, model hashes)", "§6, §12"]],
            [0.2, 0.55, 0.25]),
          PageBreak()]

story += [H1("2. Principles"),
          T(["Principle", "Meaning"],
            [["main is always releasable", "Every merge passes all gates; nothing waits for a \u201cstabilisation phase\u201d"],
             ["Everything is versioned", "Services, contracts, schemas, models, datasets, documents and the platform as a whole each carry a version (§4)"],
             ["Automate the boring parts", "Versions, changelogs, tags, images, SBOMs and signatures are produced by the pipeline, never by hand"],
             ["Compatible by default", "Within a major version, contracts and schemas only grow; breaking changes are new versions that run alongside the old"],
             ["Reproducible", "Lock files with hashes, images pinned by digest, model files pinned by SHA-256; a release can be rebuilt bit-for-bit where tools allow"],
             ["No deployment", "Releases are published as GitHub Releases and container packages; running them is a local docker compose up"]],
            [0.25, 0.75], bold_first=True),
          H1("3. Repository, Branching and Commits"),
          T(["Topic", "Rule"],
            [["Layout", "Monorepo: services/&lt;service&gt;/ (15), libs/ (shared Python packages), frontend/, contracts/{openapi,proto,events}/, ml/, infrastructure/, tools/, docs/"],
             ["Branching", "Trunk-based. Short-lived branches (under 3 days) from main; release branches release/&lt;service&gt;/&lt;major.minor&gt; only to patch a published version"],
             ["Pull requests", "Required for main; one approving review; all required checks green; branch up to date via the merge queue; squash merge"],
             ["Commit messages", "Conventional Commits. The squash-merge title is the commit, so the PR title is checked: type(scope): description, with scope = service short name (market-data, disease …) or lib name"],
             ["Types", "feat (minor), fix and perf (patch), refactor, test, docs, build, ci, chore (no release); ! or a BREAKING CHANGE: footer means major"],
             ["Protection", "main and release branches: no force push, no deletion, signed commits required, CODEOWNERS for contracts/ and migrations"],
             ["ADRs", "Significant decisions as ADR files in docs/adr; the index is generated and checked in CI (NFR-PLT-MNT-006)"]],
            [0.17, 0.83], bold_first=True),
          PageBreak()]

story += [H1("4. Versioning Scheme"),
          T(["Artefact", "Scheme", "Bumped when", "Example"],
            [["Platform release", "Calendar version YYYY.MM.N", "A tested combination of service versions is published", "2027.01.0"],
             ["Service", "Semantic version per service, tag &lt;service&gt;/vX.Y.Z", "Conventional Commits since the service's last tag touch services/&lt;service&gt;/ or a lib it depends on", "market-data-service/v1.3.0"],
             ["Frontend", "Semantic version", "As services", "frontend/v1.4.2"],
             ["Shared libraries", "Semantic version, consumed by path within the monorepo", "Their changes release every dependent service", "libs/resilience 0.4.1"],
             ["REST API", "Major in the path", "Breaking change only", "/api/v1"],
             ["gRPC", "Major in the package", "Breaking change only", "agronova.llm.v1"],
             ["Event", "Major in the type", "Breaking change only", "identity.user.deleted.v1"],
             ["Database schema", "Alembic revision per service; head recorded in the service release", "Every migration", "20270105_0900"],
             ["ML model", "Semantic version in the registry, with aliases champion and previous", "§9", "leaf-classifier 1.1.0"],
             ["Dataset and corpus", "Manifest version (date-based)", "Data freeze or index rebuild", "disease-data 2027-01-15"],
             ["Reference documents", "AGN-DOC version (major.minor)", "Any content change; recorded in each document's history", "AGN-DOC-18 v1.1"],
             ["Container image", "Tags X.Y.Z and the git SHA; never latest", "Service release", "…/market-data-service:1.3.0"]],
            [0.17, 0.3, 0.33, 0.2]),
          P("Contract versions are independent of service versions (AGN-DOC-06 §2.1): market-data-service 3.2.0 can still "
            "serve /api/v1 and publish market.price.ingested.v1. Before 1.0.0 a breaking change bumps the minor version.", "small"),
          H1("5. CI Pipeline"),
          P("Four workflows are generated from one configuration and validated with actionlint (proto/workflows/). Path "
            "filters run the service job only for services whose code, shared libraries or contracts changed."),
          T(["Workflow", "Trigger", "Jobs"],
            [["ci", "Pull request, merge queue", "commits (PR title check) · changes (path filter over 15 services) · service matrix (lint, types, template, unit tests, migrations, security) · contracts · frontend · security · docs · images (build and scan, no push)"],
             ["release", "Push to main", "release-please (version PR per changed component) · publish matrix (build, sign, SBOM, provenance, push to GHCR) for each released component"],
             ["platform-release", "Manual, with a YYYY.MM.N version", "Assemble manifest · compatibility check · full system test on the exact images · tag platform/vYYYY.MM.N and publish"],
             ["nightly", "Daily 02:00 IST", "Integration and failure-injection tests with real Kafka (infra profile) · AI golden sets · reports uploaded"]],
            [0.16, 0.22, 0.62]),
          code('''service:                                   # one job per changed service
  needs: changes
  strategy: { matrix: { service: ${{ fromJSON(needs.changes.outputs.services) }} } }
  services: { postgres: { image: postgis/postgis:16-3.4, ... } }
  steps:
    - uv sync --frozen
    - ruff check . && ruff format --check .       # lint and format
    - mypy --strict src                           # types
    - check_template.py                           # NFR-PLT-MNT-002
    - pytest tests/unit --cov=src --cov-fail-under=85      # NFR-PLT-MNT-001
    - migration_roundtrip.py                      # upgrade → downgrade → upgrade (NFR-PLT-MNT-004)
    - lint_migrations.py migrations/versions      # §8
    - bandit -q -r src ; pip-audit --strict       # NFR-PLT-SEC-007'''),
          P("Target: pull-request CI under 15 minutes for a single-service change. Caching: uv and pnpm caches, Docker "
            "layer cache (type=gha). Third-party actions are pinned to full commit SHAs by a scheduled pinning job "
            "(OQ-REL-02).", "small")]

story += [H1("6. Quality Gates"),
          T(["Gate", "Tool", "Threshold", "Requirement"],
            [["Commit title", "check_commit.py", "Conventional Commit with known type and scope", "§3"],
             ["Lint and format", "ruff, eslint, prettier", "No findings", "—"],
             ["Types", "mypy --strict, tsc", "No errors", "—"],
             ["Template conformance", "check_template.py", "Service layout and shared libraries used", "NFR-PLT-MNT-002"],
             ["Unit tests and coverage", "pytest, vitest", "All pass; coverage ≥ 85% for core services", "NFR-PLT-MNT-001"],
             ["Contract compatibility", "proto_compat, schema_compat, oasdiff", "No breaking change within a major version", "NFR-PLT-MNT-003"],
             ["Contract tests", "pytest tests/contract", "Authorization matrix (AGN-DOC-20) and payload examples", "NFR-PLT-SEC-002"],
             ["Migrations", "migration_roundtrip, lint_migrations", "Round trip passes; no ML findings", "NFR-PLT-MNT-004"],
             ["Secrets", "gitleaks", "No findings", "NFR-PLT-SEC-006"],
             ["Vulnerabilities", "pip-audit, npm audit, Trivy (files and images)", "No critical or high", "NFR-PLT-SEC-007"],
             ["Static security", "bandit, semgrep", "No high findings", "AGN-DOC-20 §9"],
             ["Licences", "licence_check.py", "Dependencies and models on the allowed list (ADR-018)", "AGN-DOC-13"],
             ["Reference documents", "build_all.py, check_refs.py", "All documents build; every cross-reference resolves", "This document set"],
             ["AI quality (nightly, promotion)", "Golden sets and promotion gates", "No regression beyond tolerance (AGN-DOC-13 §10)", "NFR-AST-AIQ, NFR-DIS-AIQ, NFR-VOX-AIQ, NFR-MKT-AIQ"],
             ["Model inventory", "Model manifest check", "Card, version, checksum and licence for every model", "NFR-PLT-AIQ-001"]],
            [0.2, 0.27, 0.33, 0.2]),
          H1("7. Contract Evolution"),
          H2("7.1 Compatibility rules"),
          T(["Change", "Events (JSON Schema)", "gRPC (protobuf)", "REST (OpenAPI)"],
            [["Add optional field", "Compatible", "Compatible (new number)", "Compatible"],
             ["Add required field", "Breaking", "n/a (proto3 fields optional)", "Breaking in requests"],
             ["Remove field", "Breaking", "Compatible only if the number and name are reserved", "Breaking in responses"],
             ["Change type", "Breaking", "Breaking", "Breaking"],
             ["Rename field", "Breaking", "Wire-compatible, breaks JSON mapping: warning, needs review", "Breaking"],
             ["Add enum value", "Compatible (tolerant readers)", "Compatible", "Compatible for responses"],
             ["Remove enum value", "Breaking", "Breaking", "Breaking"],
             ["Change streaming or method signature", "—", "Breaking", "—"]],
            [0.22, 0.24, 0.3, 0.24]),
          H2("7.2 Breaking change procedure"),
          T(["Step", "Action"],
            [["1", "Add the new version (/api/v2, package .v2, event .v2) beside the old one; producer dual-publishes events"],
             ["2", "Mark the old version deprecated (Deprecation and Sunset headers; proto deprecated option; schema description)"],
             ["3", "Consumers migrate; the platform manifest check (§10.2) shows who still uses the old version"],
             ["4", "After two minor platform releases with no consumer of the old version, remove it in a major service release"]],
            [0.08, 0.92]),
          H2("7.3 Kafka partition increases"),
          P("Increasing partitions changes which partition a key maps to, which would break per-key ordering for keys in "
            "flight (AGN-DOC-11 §9). Procedure: (1) pause the topic's producers by stopping outbox relays (events queue "
            "safely in the outbox, AGN-DOC-18); (2) wait until all consumer groups of the topic have zero lag; (3) increase "
            "the partition count with kafka-topics --alter; (4) restart the relays. The change is recorded in the topic "
            "configuration file in infrastructure/ and in the platform release notes."),
          PageBreak()]

story += [H1("8. Database Migrations in Releases"),
          P("Each service release carries its schema head revision. Because any release may be rolled back to the previous "
            "image, release N's code and release N−1's code must both run against release N's schema. Migrations are "
            "therefore expand-only by default, and a contract step may only remove what an earlier release already "
            "stopped using."),
          T(["Release", "Schema change", "Code"],
            [["N", "Expand: add the new column or table", "Writes both old and new; reads old"],
             ["N + 1", "Backfill (data migration)", "Reads new; still writes both"],
             ["N + 2", "Contract: drop the old structure", "Uses new only"]],
            [0.15, 0.45, 0.4]),
          T(["Lint rule", "Finding"],
            [[c, m] for c, _, m in RT.LINT] + [["ML-04", "lock_timeout not set in upgrade()"], ["ML-06", "downgrade() missing or empty"],
             ["ML-07", "CONCURRENTLY outside an autocommit block (PostgreSQL refuses it inside a transaction)"]],
            [0.12, 0.88]),
          P("ML-07 was added after the upgrade → downgrade → upgrade run in the prototype failed on a downgrade that "
            "dropped an index concurrently inside the migration transaction, which the first version of the linter had not "
            "caught. Contract steps (ML-03) are allowed when the dropped column was replaced in an earlier release.", "small"),
          H1("9. Model Releases"),
          T(["Version part", "Changes when", "Example"],
            [["Major", "Inputs or outputs change: class list, embedding dimension, feature set", "Disease classes reduced at the data freeze (AGN-DOC-16 §4.3)"],
             ["Minor", "Retrained on new data or architecture change with the same interface", "Leaf classifier retrained with 200 new expert labels"],
             ["Patch", "Calibration or threshold change only", "New temperature after recalibration"]],
            [0.13, 0.5, 0.37]),
          P("Models are released independently of services through the promotion gates of AGN-DOC-13 §10 (and BR-DIS-005 "
            "for the leaf classifier). The model manifest records name, version, source revision, file SHA-256 values and "
            "licence; services declare the model major version they support, and the platform manifest records the "
            "champion version of every model. A model major change requires a service release that supports it."),
          H1("10. Release Process"),
          H2("10.1 Service release"),
          T(["Step", "What happens"],
            [["1", "Merges to main update a release pull request per changed component (release-please, monorepo manifest mode) with the computed version and changelog"],
             ["2", "Merging the release PR tags &lt;service&gt;/vX.Y.Z and creates a GitHub Release with the changelog"],
             ["3", "The publish job builds the image, attaches SLSA provenance and an SBOM, signs it keyless with cosign and pushes it to GHCR"],
             ["4", "Release notes include schema head revision, contract versions served and consumed, and supported model majors"]],
            [0.08, 0.92]),
          H2("10.2 Platform release"),
          P("A platform release fixes one tested combination. The manifest lists every service version and image digest, "
            "schema heads, contract versions produced and consumed, and model champions. The compatibility check fails if "
            "any consumed event version is no longer produced (the prototype detected all 8 consumers of "
            "identity.user.deleted.v1 when its producer switched to .v2 without dual publishing). The full system test runs "
            "on the exact images; then platform/vYYYY.MM.N is tagged with the manifest and release notes."),
          H2("10.3 Hotfix"),
          P("Branch release/&lt;service&gt;/&lt;major.minor&gt; from the tag, commit fix(scope): …, release a patch from that "
            "branch, then cherry-pick the fix to main. Hotfixes go through the same gates."),
          H2("10.4 Release checklist (NFR-PLT-MNT-005)"),
          T(["Check", "Evidence"],
            [["All gates green on the release commit", "Workflow run link"], ["Changelog generated and reviewed", "GitHub Release"],
             ["Image signed, SBOM and provenance attached", "cosign verify output"], ["No critical or high vulnerabilities", "Trivy report"],
             ["Schema head and contract versions in notes", "Release notes"], ["Platform manifest check passes (platform releases)", "Workflow log"]],
            [0.55, 0.45]),
          PageBreak()]

story += [H1("11. Rollback"),
          T(["What", "How", "Safe because"],
            [["Service", "Run the previous image tag (change the version in the Compose override or check out the previous platform tag)", "Schema is expand-only within a release (§8)"],
             ["Migration", "alembic downgrade to the previous head, only for expand steps", "Every migration's downgrade is tested in CI"],
             ["Model", "Re-activate the previous version (API-08-010 for the leaf classifier; registry alias for others)", "Two previous versions kept (AGN-DOC-16 §11)"],
             ["Contract", "Producer keeps publishing the old version until consumers leave it", "Dual publishing (§7.2)"],
             ["Platform", "Check out the previous platform tag and run its manifest", "Each manifest is a tested combination"]],
            [0.14, 0.5, 0.36]),
          H1("12. Artefacts and Provenance"),
          T(["Artefact", "Where", "Integrity"],
            [["Source", "Git tags", "Signed commits and tags"], ["Container images", "GHCR packages", "Digest pinning, cosign keyless signature, SLSA provenance"],
             ["SBOM", "Attached to the image and the GitHub Release", "SPDX JSON"], ["Changelog and release notes", "GitHub Release", "Generated from commits"],
             ["Platform manifest", "GitHub Release of platform/v*", "Lists digests and hashes"], ["Model files", "Local model store; manifest in the repository", "SHA-256 per file"],
             ["Reference documents", "docs/pdf, rebuilt by build_all.py", "check_refs.py in CI"]],
            [0.25, 0.35, 0.4]),
          P("Publishing packages to GHCR is distribution, not deployment: nothing is started anywhere except on a developer's "
            "machine.", "small"),
          H1("13. Prototype Validation"),
          P("proto/release_tooling.py implements the version planner, changelog, compatibility checkers, migration linter "
            "and manifest check; proto/test_release.py runs them against a real git repository, the 25 event payloads of "
            "AGN-DOC-06, protobuf files compiled with protoc, Alembic migrations on a copy of agn_market_data in "
            "PostgreSQL 16, and generates the workflows (proto/workflows/) and release-please configuration, validated with "
            "actionlint. build_all.py rebuilt all reference documents in 14 s and passed the consistency check."),
          T(["Check", "Ref", "Result", "Detail"],
            [[r["test"], r["ref"], "Pass" if r["ok"] else "Fail", r["detail"]] for r in RL], [0.3, 0.17, 0.08, 0.45]),
          H1("14. Open Questions"),
          T(["ID", "Question", "Resolved in"],
            [["OQ-REL-01", "macOS runner (self-hosted Mac or paid hosted) for tests that need Metal and the host llama-server", "Before release 1.0"],
             ["OQ-REL-02", "Automated pinning of third-party actions to commit SHAs (pinact or Renovate)", "Implementation"],
             ["OQ-TXN-02", "Failure injection with real Kafka in the nightly workflow", "AGN-DOC-22"]],
            [0.13, 0.57, 0.3])]

if MAIN:
    build(doc, story)
    print("ok")
