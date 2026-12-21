import sys, re
from agn_style import *
from registry import SERVICES
import datamodel as dm

MAIN = __name__ == "__main__"
OUT = sys.argv[1] if MAIN else "/tmp/_unused9.pdf"
doc = AGNDoc(OUT, "AGN-DOC-09", "Relational Database Design", "1.2", "20 December 2026", "Baseline")

COUNTERS = {"score", "comment_count", "verified_count", "rating_sum", "rating_count", "records_in", "upserted", "unchanged",
            "quarantined", "series_count", "inquiry_count", "history_weeks", "failed_login_count"}
CASCADE = {("credentials", "user_id"), ("refresh_tokens", "user_id"), ("password_reset_tokens", "user_id"), ("role_assignments", "user_id"),
           ("profile_crops", "user_id"), ("expert_expertise", "user_id"), ("turns", "session_id"), ("citations", "turn_id"),
           ("ratings", "turn_id"), ("tool_calls", "turn_id"), ("expert_corrections", "turn_id"), ("chunks", "document_id"),
           ("chunks", "index_version_id"), ("predictions", "diagnosis_id"), ("labels", "diagnosis_id"), ("market_holidays", "market_id"),
           ("dealer_categories", "dealer_id"), ("review_replies", "review_id"), ("participants", "conversation_id"),
           ("messages", "conversation_id"), ("message_edits", "message_id"), ("post_translations", "post_id"), ("comments", "post_id"),
           ("comments", "parent_id"), ("backtests", "run_id"), ("model_selections", "run_id")}


def ptype(t):
    return t[5:] if t.startswith("enum ") else t


def pk_cols(tname, cols):
    pk = [c[0] for c in cols if "PK" in c[3].split()]
    if tname in dm.PARTITIONS and dm.PARTITIONS[tname][1] not in pk:
        pk.append(dm.PARTITIONS[tname][1])
    return pk


def default_of(tname, c):
    name, typ, nullable = c[0], c[1], c[2]
    if (tname, name) in dm.DEFAULTS: return dm.DEFAULTS[(tname, name)]
    if typ == "boolean" and not nullable: return "false"
    if name in COUNTERS: return "0"
    if name == "status" and typ.startswith("enum "): return f"'{dm.ENUMS[typ[5:]][0]}'"
    if typ.endswith("[]") and not nullable: return "'{}'"
    return None


def table_cols(tname):
    if tname in dm.T: return dm.T[tname]["cols"], dm.T[tname]
    if tname == "user_directory": return dm.USER_DIRECTORY_COLS, dict(mutable=True, append_only=False, extra=[], desc="Replica (ADR-015)")
    return dm.STANDARD[tname], dict(mutable=tname == "outbox_events", append_only=False, extra=[], desc="Standard table (ADR-005)")


def full_cols(tname):
    cols, meta = table_cols(tname)
    out = list(cols)
    names = {c[0] for c in cols}
    if "created_at" not in names: out.append(("created_at", "timestamptz", False, "", "common"))
    if meta.get("mutable") and not meta.get("append_only"):
        out.append(("updated_at", "timestamptz", False, "", "common, trigger"))
        out.append(("row_version", "int", False, "", "common, ETag"))
    return out, meta


def ddl(tname):
    cols, meta = full_cols(tname)
    lines = []
    for c in cols:
        name, typ, nullable = c[0], ptype(c[1]), c[2]
        s = f"  {name} {typ}"
        if (tname, name) in dm.IDENTITY: s += " GENERATED ALWAYS AS IDENTITY"
        if (tname, name) in dm.GENERATED:
            s += f" GENERATED ALWAYS AS ({dm.GENERATED[(tname, name)]}) STORED"
        else:
            if not nullable: s += " NOT NULL"
            dv = default_of(tname, c)
            if name in ("created_at", "updated_at") and dv is None: dv = "now()"
            if name == "row_version": dv = "1"
            if dv: s += f" DEFAULT {dv}"
        lines.append(s)
    pk = pk_cols(tname, cols)
    lines.append(f"  CONSTRAINT pk_{tname} PRIMARY KEY ({', '.join(pk)})")
    for c in cols:
        for part in c[3].split():
            if part == "UQ" and not (tname in dm.PARTITIONS):
                lines.append(f"  CONSTRAINT uq_{tname}_{c[0]} UNIQUE ({c[0]})")
            if part.startswith("FK:"):
                tgt = part[3:]
                if tgt in dm.PARTITIONS: continue   # composite FK given in extras
                tpk = pk_cols(tgt, dm.T[tgt]["cols"])
                od = " ON DELETE CASCADE" if (tname, c[0]) in CASCADE else ""
                lines.append(f"  CONSTRAINT fk_{tname}_{c[0]} FOREIGN KEY ({c[0]}) REFERENCES {tgt} ({tpk[0]}){od}")
    post = []
    for i, x in enumerate(meta.get("extra", []), 1):
        if x.startswith("UNIQUE") and "WHERE" in x:
            m = re.match(r"UNIQUE \(([^)]*)\) WHERE (.*)", x)
            post.append(f"CREATE UNIQUE INDEX uq_{tname}_{i} ON {tname} ({m.group(1)}) WHERE {m.group(2)};")
        elif x.startswith("UNIQUE"):
            lines.append(f"  CONSTRAINT uq_{tname}_{i} {x}")
        elif x.startswith("CHECK"):
            lines.append(f"  CONSTRAINT ck_{tname}_{i} {x}")
        elif x.startswith("FOREIGN KEY"):
            lines.append(f"  CONSTRAINT fk_{tname}_{i} {x}")
    part = f"\nPARTITION BY {dm.PARTITIONS[tname][0]} ({dm.PARTITIONS[tname][1]})" if tname in dm.PARTITIONS else ""
    out = f"CREATE TABLE {tname} (\n" + ",\n".join(lines) + f"\n){part};"
    for suf, meth, cl, where in dm.INDEXES.get(tname, []):
        w = f" WHERE {where}" if where else ""
        withp = " WITH (m = 16, ef_construction = 64)" if meth == "hnsw" else ""
        out += f"\nCREATE INDEX ix_{tname}_{suf} ON {tname} USING {meth} ({cl}){withp}{w};"
    for p in post: out += "\n" + p
    if meta.get("mutable") and not meta.get("append_only"):
        out += f"\nCREATE TRIGGER trg_{tname}_updated BEFORE UPDATE ON {tname} FOR EACH ROW EXECUTE FUNCTION set_updated_at();"
    return out


def db_tables(svc):
    """Owned tables in dependency order (parents before children), then standard tables."""
    names = dm.tables_of(svc)
    deps = {n: {p[3:] for c in table_cols(n)[0] for p in c[3].split() if p.startswith("FK:") and p[3:] != n} for n in names}
    order, seen = [], set()
    def visit(n):
        if n in seen: return
        seen.add(n)
        for d_ in sorted(deps[n]): visit(d_)
        order.append(n)
    for n in names: visit(n)
    return order + ["outbox_events", "processed_events"]


def db_enums(svc):
    used = []
    for t in db_tables(svc):
        cols, _ = full_cols(t)
        for c in cols:
            if c[1].startswith("enum "):
                e = c[1][5:].rstrip("[]")
                if e not in used: used.append(e)
    return used


def db_ext(svc):
    ext = []
    alltypes = " ".join(c[1] for t in db_tables(svc) for c in full_cols(t)[0])
    if "citext" in alltypes: ext.append("citext")
    if "geography" in alltypes: ext.append("postgis")
    if "vector(" in alltypes: ext.append("vector")
    return ext


def code(txt, size=6.8):
    total = A4[0] - 40*mm
    st = ParagraphStyle("code9", fontName="Mono", fontSize=size, leading=size*1.3, textColor=INK)
    body = txt.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace(" ", "&nbsp;").replace("\n", "<br/>")
    t = Table([[Paragraph(body, st)]], colWidths=[total])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F5F7F6")), ("BOX", (0, 0), (-1, -1), 0.5, RULE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 7), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return t


def col_table(tname):
    cols, meta = full_cols(tname)
    rows = []
    for c in cols:
        cons = []
        for part in c[3].split():
            if part == "PK": cons.append("PK")
            elif part == "UQ": cons.append("UQ")
            elif part.startswith("FK:"): cons.append(f"FK → {part[3:]}")
            elif part.startswith("REF:"): cons.append(f"↗ {part[4:]}")
        if tname in dm.PARTITIONS and c[0] == dm.PARTITIONS[tname][1]: cons.append("PK (partition key)")
        dv = "generated" if (tname, c[0]) in dm.GENERATED else (default_of(tname, c) or ("now()" if c[0] in ("created_at", "updated_at") else ("1" if c[0] == "row_version" else "")))
        rows.append([f"<font name='Mono' size='7.2'>{c[0]}</font>", f"<font name='Mono' size='7.2'>{ptype(c[1])}</font>",
                     "yes" if c[2] else "no", dv, ", ".join(cons), c[4]])
    return T(["Column", "Type", "Null", "Default", "Keys", "Notes"], rows, [0.2, 0.2, 0.06, 0.12, 0.2, 0.22])


# ---------------------------------------------------------------- story
story = [SP(1)]
story += toc()
n_idx = sum(len(v) for v in dm.INDEXES.values())
story += [H1("1. Document Control"),
          H2("1.1 Version history"),
          T(["Version", "Date", "Author", "Change"],
            [["1.0", "20 Dec 2026", "AgroNova Engineering", f"Baseline: {len(dm.DB_SERVICES)} databases, {len(dm.T)} owned tables plus replicas and standard tables, {len(dm.ENUMS)} enum types, {n_idx} indexes, partitioning, retention, migrations, roles and full DDL"],
             ["1.1", "20 Dec 2026", "AgroNova Engineering", "Findings from AGN-DOC-10 query validation: unique (session_id, seq) on turns and (model_name, version) on model_versions made real constraints; author_id added to moderation_actions with an index for the sanction ladder; index on sessions.last_active_at for purge; redundant ix_role_assignments_user removed; DDL re-validated with real pgvector and HNSW; user_directory.median_first_reply_s added for expert ranking (AGN-DOC-12)"],
             ["1.2", "20 Dec 2026", "AgroNova Engineering", "From AGN-DOC-18 consistency tests: outbox_events gains seq (identity) and the pending index orders by it; user_directory gains identity_version and profile_version"]],
            [0.1, 0.15, 0.22, 0.53]),
          H2("1.2 Purpose"),
          P("This is the physical design of every AgroNova database: columns, types, nullability, defaults, keys, "
            "constraints, indexes, partitioning, retention, migration rules and access roles. It is generated from the "
            "same data model as AGN-DOC-08, and the DDL in Appendix A is the starting point for each service's first "
            "Alembic migration."),
          H2("1.3 Related documents"),
          T(["Document", "Relationship"],
            [["AGN-DOC-04 Business Rules Catalogue", "Limits enforced by constraints (lengths, checks, uniqueness)"],
             ["AGN-DOC-05 Microservices Architecture (v1.1)", "Database per service on one server (ADR-007), outbox (ADR-005)"],
             ["AGN-DOC-08 Conceptual ER Diagram", "Entities and relationships implemented here"],
             ["AGN-DOC-10 SQL Query Catalogue", "Queries these indexes serve"],
             ["AGN-DOC-18 Transaction and Consistency Design", "Isolation levels and locking per operation"]],
            [0.38, 0.62]),
          PageBreak()]

story += [H1("2. Physical Conventions"),
          T(["Topic", "Rule"],
            [["Engine", "PostgreSQL 16; one server; one database per service (agn_&lt;service&gt;)"],
             ["Time", "All timestamps timestamptz in UTC; trade dates are date in IST"],
             ["Identifiers", "UUID v7 generated by the application (time-ordered, index friendly); price_observations.id is bigint identity"],
             ["Common columns", "created_at on every table; updated_at (maintained by trigger set_updated_at) and row_version (incremented by the application, used for ETag / If-Match) on mutable tables"],
             ["Enumerations", "PostgreSQL enum types named as in AGN-DOC-08; values UPPER_CASE"],
             ["Constraint names", "pk_&lt;table&gt;, fk_&lt;table&gt;_&lt;column&gt;, uq_&lt;table&gt;_&lt;column or n&gt;, ck_&lt;table&gt;_&lt;n&gt;, ix_&lt;table&gt;_&lt;purpose&gt;"],
             ["Deletes", "Foreign keys RESTRICT by default; CASCADE only from a parent to rows that cannot exist without it (e.g. turns of a session)"],
             ["Cross-service references", "Plain columns (uuid, code) with no foreign key; integrity maintained by events (AGN-DOC-08 §15)"],
             ["Arrays", "Used only for small, bounded lists owned by the row (crop codes, media IDs ≤ 4), indexed with GIN where filtered"],
             ["Text search", "tsvector generated columns with the simple configuration (no stemming is available for hi, kn, te, ta); ranking strategy for the corpus is decided in AGN-DOC-14"],
             ["Money and quantities", "numeric with explicit precision; never floating point for prices"]],
            [0.22, 0.78], bold_first=True),
          H2("2.1 Shared function"),
          code("""CREATE FUNCTION set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  NEW.updated_at := now();
  RETURN NEW;
END $$;"""),
          PageBreak()]

story += [H1("3. Databases, Extensions and Roles"),
          T(["Service", "Database", "Extensions", "Tables", "Enums"],
            [[f"{s} {SERVICES[s][0]}", SERVICES[s][1], ", ".join(db_ext(s)) or "—", str(len(db_tables(s))), str(len(db_enums(s)))] for s in dm.DB_SERVICES],
            [0.32, 0.2, 0.2, 0.12, 0.16]),
          H2("3.1 Roles and privileges"),
          T(["Role", "Privileges", "Used by"],
            [["agn_&lt;svc&gt;_owner", "Owns the database and all objects; DDL", "Alembic migrations only (CI and local migrate command)"],
             ["agn_&lt;svc&gt;_app", "CONNECT; SELECT, INSERT, UPDATE, DELETE on tables; USAGE on sequences; for append-only tables INSERT, SELECT only", "The service's api, worker and scheduler processes"],
             ["agn_&lt;svc&gt;_ro", "CONNECT; SELECT", "Debugging, evaluation notebooks, observability exporters"],
             ["PUBLIC", "CONNECT revoked on every database; no privileges", "—"]],
            [0.2, 0.5, 0.3]),
          P("Append-only tables (application role limited to INSERT, SELECT): " +
            ", ".join(n for n, t in dm.T.items() if t["append_only"]) + ". Partition maintenance on them is done by the owner role.", "small"),
          code("""-- example for messaging-service
REVOKE CONNECT ON DATABASE agn_messaging FROM PUBLIC;
GRANT CONNECT ON DATABASE agn_messaging TO agn_messaging_app, agn_messaging_ro;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO agn_messaging_app;
REVOKE UPDATE, DELETE ON message_edits FROM agn_messaging_app;   -- append-only
GRANT SELECT ON ALL TABLES IN SCHEMA public TO agn_messaging_ro;
ALTER DEFAULT PRIVILEGES FOR ROLE agn_messaging_owner IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO agn_messaging_app;"""),
          PageBreak()]

story += [H1("4. Enumeration Types"),
          T(["Type", "Values", "Databases"],
            [[f"<font name='Mono' size='7.2'>{e}</font>", ", ".join(v), ", ".join(SERVICES[s][1].replace("agn_", "") for s in dm.DB_SERVICES if e in db_enums(s))]
             for e, v in dm.ENUMS.items() if any(e in db_enums(s) for s in dm.DB_SERVICES)],
            [0.24, 0.48, 0.28]),
          P("Adding a value uses ALTER TYPE … ADD VALUE in its own migration. Removing or renaming a value follows the "
            "expand-and-contract procedure in Section 8.", "small"),
          PageBreak()]

sec = 5
for s in dm.DB_SERVICES:
    story += [H1(f"{sec}. {SERVICES[s][1]} ({s} {SERVICES[s][0]})")]
    for i, t in enumerate(dm.tables_of(s), 1):
        cols, meta = table_cols(t)
        tags = []
        if t in dm.PARTITIONS: tags.append(f"partitioned by {dm.PARTITIONS[t][0].lower()} on {dm.PARTITIONS[t][1]}, {dm.PARTITIONS[t][2]} partitions")
        if meta.get("append_only"): tags.append("append-only")
        if t == "user_directory": tags.append("replica, rebuilt from events")
        idx = dm.INDEXES.get(t, [])
        block = [H2(f"{sec}.{i} {t}"),
                 P(meta.get("desc", "") + (f" <i>({'; '.join(tags)})</i>" if tags else ""), "small"),
                 col_table(t)]
        extras = list(meta.get("extra", []))
        if idx or extras:
            rows = [[f"ix_{t}_{suf}", meth, cl, w or "—"] for suf, meth, cl, w in idx] + [["constraint", "—", x, "—"] for x in extras]
            block += [SP(4), T(["Index / constraint", "Method", "Columns / definition", "Partial"], rows, [0.27, 0.1, 0.43, 0.2])]
        story += [KeepTogether(block[:3]), *block[3:], SP(8)]
    story += [H2(f"{sec}.{len(dm.tables_of(s)) + 1} Standard tables"),
              P("outbox_events and processed_events as defined in Section {0}.".format(len(dm.DB_SERVICES) + 5), "small"),
              PageBreak()]
    sec += 1

story += [H1(f"{sec}. Standard Tables (every database)")]
for t in ("outbox_events", "processed_events"):
    story += [H2(t), col_table(t), SP(4),
              T(["Index", "Method", "Columns", "Partial"], [[f"ix_{t}_{a}", b, c, d or "—"] for a, b, c, d in dm.INDEXES.get(t, [])], [0.3, 0.1, 0.35, 0.25]), SP(8)]
story += [PageBreak()]
sec += 1

story += [H1(f"{sec}. Partitioning and Retention"),
          T(["Table", "Method", "Key", "Interval", "Retention"],
            [[t, v[0], v[1], v[2], v[3]] for t, v in dm.PARTITIONS.items()], [0.2, 0.1, 0.13, 0.12, 0.45]),
          P("Partitions are created 3 intervals ahead by the owning service's scheduler; a default partition catches "
            "out-of-range rows and raises an alert. Primary keys and unique constraints of partitioned tables include the "
            "partition key; price_observation_revisions references price_observations by (id, trade_date).", "small"),
          H2(f"{sec}.1 Retention jobs"),
          T(["Table", "Rule", "Source"], [list(r) for r in dm.RETENTION], [0.22, 0.6, 0.18]),
          PageBreak()]
sec += 1

story += [H1(f"{sec}. Migrations"),
          T(["Rule", "Detail"],
            [["Tool", "Alembic per service in services/&lt;service&gt;/migrations; run with the owner role"],
             ["Naming", "&lt;YYYYMMDD_HHMM&gt;_&lt;slug&gt;.py; one logical change per migration"],
             ["Reversibility", "Every migration implements downgrade(); CI runs upgrade → downgrade → upgrade on an empty and a seeded database (NFR-PLT-MNT-004)"],
             ["Expand and contract", "Breaking changes ship in three releases: (1) add new column or table and write both, (2) backfill and switch reads, (3) drop the old structure. Each step is independently reversible"],
             ["Indexes", "CREATE INDEX CONCURRENTLY in migrations marked non-transactional; never on a hot table inside a transaction"],
             ["Locks", "SET lock_timeout = '5s' and statement_timeout in every migration; a timeout fails the migration instead of blocking traffic"],
             ["Enum changes", "ADD VALUE in its own migration (cannot run inside a transaction block with other DDL); removal creates a new type, migrates the column, drops the old type"],
             ["Data migrations", "Separate from schema migrations; batched (10,000 rows), idempotent and restartable"],
             ["Seeds", "Reference data (crops, districts, disease classes, commodities, in-scope markets) loaded by versioned seed migrations; codes are never reused"],
             ["Release link", "The schema head revision of each service is recorded in its release notes (AGN-DOC-21)"]],
            [0.2, 0.8], bold_first=True),
          PageBreak()]
sec += 1

story += [H1(f"{sec}. Capacity Estimates (local reference data set)"),
          T(["Table", "Rows (estimate)", "Basis", "Notes"],
            [["price_observations", "≈ 0.8 million", "48 series pairs × ~2 varieties × ~300 trading days × ~25 years", "Yearly partitions of ~35,000 rows"],
             ["chunks", "≈ 100,000", "≈ 2,000 documents × 50 chunks", "1024-d vectors ≈ 0.4 GB plus HNSW index"],
             ["messages", "1 million (load-test seed)", "Synthetic conversations", "Index on (conversation_id, seq) keeps history paging O(log n)"],
             ["posts / comments", "50,000 / 300,000", "Synthetic community seed", "Feeds served by partial indexes"],
             ["diagnoses", "100,000", "Synthetic plus evaluation runs", "Images in MinIO, not in the database"],
             ["notifications", "≈ 2 million over 90 days", "Fan-out from events", "Purged after 90 days"],
             ["audit_log", "≈ 5 million per year", "All audited actions", "Monthly partitions"]],
            [0.2, 0.18, 0.35, 0.27]),
          P("Targets in AGN-DOC-02 (p95 < 200 ms ordinary, < 50 ms cached, radius search < 100 ms over 10,000 dealers) are "
            "verified against these volumes in AGN-DOC-22.", "small"),
          H1(f"{sec + 1}. Validation of this Design"),
          P("The DDL in Appendix A was executed against PostgreSQL 16.15 with pgvector 0.8.0 on 20 December 2026 (script "
            "validate_ddl.py in the generator folder). All 12 databases were created without error, including the HNSW "
            "vector index. PostGIS was not available in the validation environment, so geography columns were substituted "
            "with bytea and their GiST indexes skipped; they are re-validated in the Docker Compose infra profile. Every "
            "query in AGN-DOC-10 was then run against seeded data to confirm index use. Two defects found by the run were fixed before baseline: a reserved column name (references, now "
            "source_references) and table creation order (tables are now emitted parents first)."),
          T(["Constraint behaviour test", "Rule", "Result"],
            [["Retry of a message with the same client_message_id", "FR-MSG-006", "Rejected"],
             ["Second message with an existing seq in a conversation", "BR-MSG-005", "Rejected"],
             ["Price row with an existing natural key", "BR-MKT-002", "Rejected"],
             ["Price row with modal below min", "BR-MKT-001", "Rejected"],
             ["Email differing only in letter case", "BR-IDN-001", "Rejected"],
             ["User without mobile and without email", "BR-IDN-001", "Rejected"],
             ["Second pending verification application", "UC-IDN-04", "Rejected"],
             ["Review with rating 6; second review by the same farmer", "BR-DLR-003", "Rejected"],
             ["Vote with value 2", "BR-COM-002", "Rejected"],
             ["Valid message, price row, application and review", "—", "Accepted"]],
            [0.55, 0.2, 0.25]),
          H1(f"{sec + 2}. Open Questions"),
          T(["ID", "Question", "Resolved in"],
            [["OQ-ER-02", "Partitioning and retention of audit_log and raw_payloads", "Resolved here (Section " + str(sec - 2) + ")"],
             ["OQ-DB-01", "Lexical ranking for the corpus: ts_rank, an in-application BM25, or a BM25 extension", "AGN-DOC-14"],
             ["OQ-DB-02", "HNSW parameters (m, ef_construction, ef_search) after recall measurement", "AGN-DOC-14"]],
            [0.13, 0.62, 0.25]),
          PageBreak()]

story += [H1("Appendix A. DDL by Database")]
for s in dm.DB_SERVICES:
    head_sql = f"-- {SERVICES[s][1]} ({SERVICES[s][0]})\n" + "".join(f"CREATE EXTENSION IF NOT EXISTS {e};\n" for e in db_ext(s))
    for e in db_enums(s):
        head_sql += f"CREATE TYPE {e} AS ENUM ({', '.join(repr(v) for v in dm.ENUMS[e])});\n"
    story += [H2(f"A.{dm.DB_SERVICES.index(s) + 1} {SERVICES[s][1]}"), code(head_sql.strip()), SP(4)]
    for t in db_tables(s):
        story += [KeepTogether([code(ddl(t))]), SP(4)]
    story += [PageBreak()]

if MAIN:
    build(doc, story)
    print("ok")
