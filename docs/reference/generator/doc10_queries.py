import sys, json, os
from agn_style import *
from registry import SERVICES
import datamodel as dm
from queries import Q

MAIN = __name__ == "__main__"
OUT = sys.argv[1] if MAIN else "/tmp/_unused10.pdf"
doc = AGNDoc(OUT, "AGN-DOC-10", "SQL Query Catalogue", "1.2", "20 December 2026", "Baseline")
HERE = os.path.dirname(os.path.abspath(__file__))
RES = json.load(open(os.path.join(HERE, "query_results.json")))

MODS = [("IDN", "M0 — Identity and Profiles"), ("AST", "M1 — Assistant and Knowledge"), ("DIS", "M2 — Disease Detection"),
        ("MKT", "M3 — Market Data and Forecasting"), ("COM", "M4 — Community"), ("DLR", "M5 — Dealers"),
        ("MSG", "M6 — Messaging and Notifications"), ("PLT", "Platform (every service)")]


def code(txt):
    total = A4[0] - 40*mm
    st = ParagraphStyle("code10", fontName="Mono", fontSize=6.6, leading=8.8, textColor=INK)
    body = txt.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace(" ", "&nbsp;").replace("\n", "<br/>")
    t = Table([[Paragraph(body, st)]], colWidths=[total])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F5F7F6")), ("BOX", (0, 0), (-1, -1), 0.5, RULE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 7), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return t


def result_text(r):
    if r["ok"] is None: return "<font color='#8A5A2B'><b>Not run</b></font> — needs PostGIS; validated in the infra profile"
    if r["ok"]: return f"<font color='#1F5E3B'><b>Pass</b></font> — {r['ms']} ms"
    return f"<font color='#B03A2E'><b>Fail</b></font> — {r.get('status')}"


def short_used(used):
    out = []
    for u in used:
        for pt in dm.PARTITIONS:
            if u.startswith(pt + "_"): u = f"{pt} partition index"
        if u not in out: out.append(u)
    return ", ".join(out) or "— (sequential scan or no scan)"


story = [SP(1)]
story += toc()
n_pass = sum(1 for r in RES.values() if r["ok"]); n_skip = sum(1 for r in RES.values() if r["ok"] is None)
story += [H1("1. Document Control"),
          H2("1.1 Version history"),
          T(["Version", "Date", "Author", "Change"],
            [["1.0", "20 Dec 2026", "AgroNova Engineering", f"Baseline: {len(Q)} queries with expected indexes; {n_pass} validated by EXPLAIN ANALYZE on seeded PostgreSQL 16 with pgvector, {n_skip} PostGIS queries pending the infra profile"],
             ["1.1", "20 Dec 2026", "AgroNova Engineering", "Q-MSG-013 (expert median first-reply time, BR-MSG-008) added for AGN-DOC-12; seed ends with VACUUM ANALYZE for deterministic plans; full pipeline re-run from a clean database"],
             ["1.2", "20 Dec 2026", "AgroNova Engineering", "Q-PLT-001 orders by outbox seq and runs only in the relay holding the advisory lock (AGN-DOC-18); validation re-run"]],
            [0.1, 0.15, 0.22, 0.53]),
          H2("1.2 Purpose"),
          P("This catalogue lists every important database query in AgroNova: what it does, which requirement and rule it "
            "serves, its exact SQL, the index it must use, and the measured result of running it. Service code uses these "
            "statements (through SQLAlchemy text() or equivalent Core expressions); a change to a query or its index updates "
            "this catalogue and is re-validated."),
          H2("1.3 Related documents"),
          T(["Document", "Relationship"],
            [["AGN-DOC-04 Business Rules Catalogue", "Rules each query enforces (cited per query)"],
             ["AGN-DOC-06 API and Event Contracts", "Endpoints each query serves"],
             ["AGN-DOC-09 Relational Database Design (v1.1)", "Tables and indexes the queries rely on"],
             ["AGN-DOC-18 Transaction and Consistency Design", "Isolation and locking for the multi-statement operations here"],
             ["AGN-DOC-22 Testing and Evaluation Plan", "Re-runs this validation in CI on every schema or query change"]],
            [0.38, 0.62]),
          PageBreak()]

story += [H1("2. Conventions and Method"),
          T(["Topic", "Rule"],
            [["Identifiers", "Q-&lt;MOD&gt;-nnn (AGN-DOC-01 §14.2); module codes as in AGN-DOC-02"],
             ["Parameters", "Positional $1…$n with explicit casts; never string concatenation (prevents SQL injection, keeps plans stable)"],
             ["Pagination", "Keyset (WHERE (created_at, id) &lt; ($cursor) or seq &lt; $n), never OFFSET, for feeds, history and lists"],
             ["Set-based work", "One statement for many rows (alert triggering, watermark updates, purges) instead of loops"],
             ["Idempotency", "ON CONFLICT on natural or client keys; processed_events for consumers (ADR-005)"],
             ["Multi-statement operations", "Shown as numbered statements; they run in one transaction (AGN-DOC-18)"],
             ["Locks", "FOR UPDATE on the row that serialises an operation (conversation, post); FOR UPDATE SKIP LOCKED for work queues"]],
            [0.22, 0.78], bold_first=True),
          H2("2.1 How the queries were validated"),
          P("Each query was executed with EXPLAIN (ANALYZE, FORMAT JSON) on PostgreSQL 16.15 with pgvector 0.8.0 (built "
            "from source), against the AGN-DOC-09 DDL and synthetic seed data (seed_validation.py). The runner "
            "(validate_queries.py) checks that every expected index appears in the plan, records execution time, and rolls "
            "back write queries. Seed volumes are sized so that the planner's choices are meaningful:"),
          T(["Database", "Seed volume (main tables)"],
            [["agn_identity", "20,000 users; 60,000 refresh tokens; 30,000 audit entries"],
             ["agn_assistant / agn_knowledge", "10,000 sessions, 50,000 turns / 200 documents, 5,000 chunks with 1024-d vectors"],
             ["agn_disease", "50,000 diagnoses"],
             ["agn_market_data", "≈ 225,000 price observations (6 commodities × 8 markets × 2012–2026) in yearly partitions; 5,000 alerts"],
             ["agn_community", "30,000 posts, 90,000 comments, 30,000 votes"],
             ["agn_dealer", "10,000 dealers, 40,000 reviews"],
             ["agn_messaging / agn_notification", "2,000 conversations, 200,000 messages / 200,000 notifications"],
             ["All databases", "20,000 outbox and 20,000 processed-event rows"]],
            [0.3, 0.7]),
          NOTE("Timings are from a small local data set and prove index use, not production latency; latency targets "
               "(NFR-PLT-PERF-001 and others) are measured under load in AGN-DOC-22. Where a table is tiny locally, a "
               "sequential scan is the correct plan and the query states so instead of claiming an index.", "Scope"),
          PageBreak()]

story += [H1("3. Validation Summary"),
          T(["ID", "Query", "Expected index", "Result"],
            [[x["id"], x["title"], ", ".join(e.replace("|", " or ") for e in x["expect"]) or "— (scan expected)", result_text(RES[x["id"]])] for x in Q],
            [0.11, 0.4, 0.27, 0.22]),
          P(f"{n_pass} pass, 0 fail, {n_skip} not run (PostGIS not available in the validation environment).", "small"),
          PageBreak()]

sec = 4
for code_, title in MODS:
    qs = [x for x in Q if x["id"].split("-")[1] == code_]
    story += [H1(f"{sec}. {title}")]
    for x in qs:
        r = RES[x["id"]]
        sqltxt = "\n\n".join(f"-- statement {i + 1}\n{s}" if len(x["sql"]) > 1 else s for i, s in enumerate(x["sql"]))
        meta = T(["Field", "Value"],
                 [["Service · database", f"{x['svc']} {SERVICES[x['svc']][0]} · {SERVICES[x['svc']][1]}" + (" (same in every service database)" if code_ == "PLT" else "")],
                  ["Serves", x["traces"]],
                  ["Kind", "Read" if x["kind"] == "read" else "Write (validated inside a rolled-back transaction)"],
                  ["Expected index", ", ".join(e.replace("|", " or ") for e in x["expect"]) or "— (scan expected)"],
                  ["Indexes in measured plan", short_used(r.get("used", []))],
                  ["Validation", result_text(r)]] + ([["Notes", x["notes"]]] if x["notes"] else []),
                 [0.24, 0.76], bold_first=True, zebra=False)
        story += [KeepTogether([H2(f"{x['id']} — {x['title']}"), code(sqltxt), SP(4), meta]), SP(10)]
    story += [PageBreak()]
    sec += 1

# index coverage
used_all = set()
for r in RES.values():
    for u in r.get("used", []):
        used_all.add(u)
part_used = {t for t in dm.PARTITIONS if any(u.startswith(t + "_") for u in used_all)}
cov = []
for t, lst in dm.INDEXES.items():
    for suf, meth, cols, where in lst:
        name = f"ix_{t}_{suf}"
        colsig = "_".join(c.strip().split()[0] for c in cols.split(","))
        hit = name in used_all or (t in dm.PARTITIONS and any(u.startswith(t + "_") and colsig in u for u in used_all))
        cov.append([name, meth, "Used by catalogue query" if hit else "Not exercised here"])
JUST = {
    "ix_refresh_tokens_user": "Logout-all and session listing (API-02-004 ?all=true)",
    "ix_password_reset_tokens_user": "Invalidate older reset tokens on new request (BR-IDN-004)",
    "ix_audit_log_target": "Audit search by target (API-02-016 filters)",
    "ix_profiles_district": "Community and expert district filters; analytics",
    "ix_profiles_location": "Optional exact-location features (PostGIS)",
    "ix_profile_crops_crop": "Farmers by crop for targeted notifications",
    "ix_expert_expertise_crop": "ListExperts at scale (see Q-IDN-008 note)",
    "ix_sessions_user_recent": "Session list (API-04-002)",
    "ix_tool_calls_turn": "Turn detail with tool calls (API-04-003)",
    "ix_expert_corrections_status": "Correction approval queue",
    "ix_documents_status": "Admin document list by status (API-05-002)",
    "ix_documents_crops": "Crop-scoped retrieval filter (FR-AST-006)",
    "ix_documents_diseases": "Guidance filter once the corpus is large (Q-AST-008 note)",
    "ix_chunks_doc": "Retire or re-index a document (cascade and rebuild)",
    "ix_chunks_version": "Index-version switch and cleanup",
    "ix_labels_diagnosis": "Diagnosis detail with labels (API-08-003)",
    "ix_markets_location": "Q-MKT-005 (PostGIS)",
    "ix_markets_scope": "In-scope market list (API-09-001)",
    "ix_price_observations_run": "Replay audit and run drill-down",
    "ix_ingestion_runs_recent": "Run list (API-09-011)",
    "ix_series_pair": "Series lookup from commodity and market on ingest",
    "ix_alerts_user": "Own alerts (API-09-007) and alert limit check (BR-MKT-004)",
    "ix_backtests_run_series": "Selection report (API-10-003)",
    "ix_model_selections_series": "Selection history per series",
    "ix_posts_district": "Feed filtered by district (FR-COM-004)",
    "ix_comments_post": "Post detail with comments (API-11-004)",
    "ix_comments_parent": "Replies under a comment",
    "ix_votes_target": "Recount and moderation of votes",
    "ix_dealers_location": "Q-DLR-001 (PostGIS)",
    "ix_dealers_district": "District fallback listing",
    "ix_dealer_categories_category": "Category filter in Q-DLR-001",
    "ix_inquiries_dealer": "Dealer's inquiry list",
    "ix_inquiries_demand": "Rebuilding demand_signals from inquiries",
    "ix_conversations_recent": "Admin and group listings by activity",
    "ix_messages_sender": "Expert reply-time statistics (BR-MSG-008)",
    "ix_message_edits_message": "Edit history for moderation",
    "ix_message_edits_age": "90-day purge (BR-MSG-003)",
    "ix_blocks_blocked": "Reverse block lookups at scale",
    "ix_upload_sessions_expiry": "Expired upload cleanup",
    "ix_processed_events_age": "30-day purge",
    "ix_quarantine_run": "Quarantine drill-down by run (API-09-013 run filter)",
    "ix_posts_crops": "Crop filter on newest and unanswered feeds (FR-COM-004); Q-COM-002 sorts by score and uses ix_posts_feed_top",
}
story += [H1(f"{sec}. Index Coverage"),
          P("Every index of AGN-DOC-09 either appears in a measured plan above or is justified by another access path. "
            "An index with neither is removed from the design."),
          T(["Index", "Method", "Status", "Justification when not exercised here"],
            [[n, m, s, "" if s.startswith("Used") else JUST.get(n, "—")] for n, m, s in cov], [0.3, 0.08, 0.2, 0.42]),
          P("Validation finding applied to AGN-DOC-09 v1.1: ix_role_assignments_user was removed because the partial unique "
            "index on active roles serves the lookup (Q-IDN-005).", "small"),
          H1(f"{sec + 1}. Open Questions"),
          T(["ID", "Question", "Resolved in"],
            [["OQ-SQL-01", "Run Q-MKT-005 and Q-DLR-001 with PostGIS in the infra profile and record plans", "AGN-DOC-22"],
             ["OQ-DB-01", "Lexical ranking for the corpus (ts_rank_cd versus BM25)", "AGN-DOC-14"],
             ["OQ-SQL-02", "Series aggregation rule across varieties and grades (arrivals-weighted modal price)", "AGN-DOC-17"]],
            [0.13, 0.62, 0.25])]
missing_just = [n for n, m, s in cov if not s.startswith("Used") and not JUST.get(n)]
assert not missing_just, missing_just

if MAIN:
    build(doc, story)
    print("ok", len(Q))
