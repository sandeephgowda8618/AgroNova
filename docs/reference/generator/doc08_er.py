import sys, math
from agn_style import *
from registry import SERVICES, STATES
import datamodel as dm
from reportlab.graphics.shapes import Drawing, Rect, String, Line, Circle
from reportlab.platypus import Flowable

MAIN = __name__ == "__main__"
OUT = sys.argv[1] if MAIN else "/tmp/_unused8.pdf"
doc = AGNDoc(OUT, "AGN-DOC-08", "Conceptual ER Diagram", "1.2", "20 December 2026", "Baseline")


class Fig(Flowable):
    def __init__(self, d, caption):
        super().__init__(); self.d = d; self.caption = caption
    def wrap(self, aw, ah):
        self.aw = aw; return aw, self.d.height + 20
    def draw(self):
        from reportlab.graphics import renderPDF
        renderPDF.draw(self.d, self.canv, (self.aw - self.d.width)/2, 16)
        self.canv.setFont("Sans-It", 8); self.canv.setFillColor(GREY)
        self.canv.drawCentredString(self.aw/2, 2, self.caption)


def key_lines(tname, cols, limit=7):
    out = []
    for c in cols:
        tags = c[3].split()
        mark = "PK" if "PK" in tags else ("FK" if any(t.startswith("FK:") for t in tags) else ("↗" if any(t.startswith("REF:") for t in tags) else ("UQ" if "UQ" in tags else "")))
        if "PK" in tags and any(t.startswith("FK:") for t in tags): mark = "PF"
        if "PK" in tags and any(t.startswith("REF:") for t in tags): mark = "P↗"
        if mark: out.append((mark, c[0]))
    for c in cols:
        if len(out) >= limit: break
        if not c[3] and c[0] not in ("deleted_at",):
            out.append(("", c[0]))
    return out[:limit]


def er_diagram(svc):
    names = dm.tables_of(svc)
    cols = {n: (dm.T[n]["cols"] if n in dm.T else dm.USER_DIRECTORY_COLS) for n in names}
    ncol = 3; bw = 138; gx = (480 - ncol*bw)/(ncol + 1)
    lines = {n: key_lines(n, cols[n]) for n in names}
    hts = {n: 16 + 8.6*len(lines[n]) + 4 for n in names}
    rows = [names[i:i + ncol] for i in range(0, len(names), ncol)]
    rowh = [max(hts[n] for n in r) for r in rows]
    gy = 34
    H = sum(rowh) + gy*(len(rows) - 1) + 40
    d = Drawing(480, H)
    pos = {}
    y = H - 26
    for ri, r in enumerate(rows):
        for ci, n in enumerate(r):
            x = gx + ci*(bw + gx)
            pos[n] = (x, y - hts[n], bw, hts[n])
        y -= rowh[ri] + gy
    # relationships
    rels = []
    for n in names:
        for c in cols[n]:
            for part in c[3].split():
                if part.startswith("FK:"):
                    rels.append((n, part[3:], c[2], "UQ" in c[3].split() or (c[3].split().count("PK") and len([k for k in cols[n] if "PK" in k[3].split()]) == 1)))
    rowof = {n: ri for ri, r in enumerate(rows) for n in r}
    colof = {n: ci for ri, r in enumerate(rows) for ci, n in enumerate(r)}

    def mark_child(px_, py_, ux, uy, unique):
        nx, ny = -uy, ux
        if unique:
            d.add(Line(px_ + ux*6 + nx*4, py_ + uy*6 + ny*4, px_ + ux*6 - nx*4, py_ + uy*6 - ny*4, strokeColor=GREY, strokeWidth=0.8))
        else:
            for sgn in (-1, 0, 1):
                d.add(Line(px_ + ux*8, py_ + uy*8, px_ + nx*4*sgn, py_ + ny*4*sgn, strokeColor=GREY, strokeWidth=0.8))

    def mark_parent(px_, py_, ux, uy, nullable):
        nx, ny = -uy, ux
        d.add(Line(px_ + ux*5 + nx*4, py_ + uy*5 + ny*4, px_ + ux*5 - nx*4, py_ + uy*5 - ny*4, strokeColor=GREY, strokeWidth=0.8))
        if nullable:
            d.add(Circle(px_ + ux*11, py_ + uy*11, 2.6, fillColor=colors.white, strokeColor=GREY, strokeWidth=0.7))
        else:
            d.add(Line(px_ + ux*9 + nx*4, py_ + uy*9 + ny*4, px_ + ux*9 - nx*4, py_ + uy*9 - ny*4, strokeColor=GREY, strokeWidth=0.8))

    def poly(pts):
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            d.add(Line(x1, y1, x2, y2, strokeColor=GREY, strokeWidth=0.7))

    lane = {}
    for k, (child, parent, nullable, unique) in enumerate(rels):
        cx, cy, cw, ch = pos[child]; px, py, pw, ph = pos[parent]
        if child == parent:
            d.add(Line(cx + cw, cy + ch - 14, cx + cw + 10, cy + ch - 14, strokeColor=GREY, strokeWidth=0.7))
            d.add(Line(cx + cw + 10, cy + ch - 14, cx + cw + 10, cy + ch - 26, strokeColor=GREY, strokeWidth=0.7))
            d.add(Line(cx + cw + 10, cy + ch - 26, cx + cw, cy + ch - 26, strokeColor=GREY, strokeWidth=0.7))
            continue
        rc, rp = rowof[child], rowof[parent]
        if rc == rp and abs(colof[child] - colof[parent]) == 1:
            ymid = min(cy + ch, py + ph) - 10
            if colof[child] < colof[parent]:
                a_, b_ = (cx + cw, ymid), (px, ymid); ua = (1, 0)
            else:
                a_, b_ = (cx, ymid), (px + pw, ymid); ua = (-1, 0)
            poly([a_, b_])
            mark_child(a_[0], a_[1], ua[0], ua[1], unique)
            mark_parent(b_[0], b_[1], -ua[0], -ua[1], nullable)
            continue
        if rc == rp:
            gap_y = max(cy + ch, py + ph) + 8 + 5*lane.setdefault(("top", rc), 0); lane[("top", rc)] += 1
            xa = cx + cw/2 + 10; xb = px + pw/2 - 10
            pts = [(xa, cy + ch), (xa, gap_y), (xb, gap_y), (xb, py + ph)]
            poly(pts); mark_child(xa, cy + ch, 0, 1, unique); mark_parent(xb, py + ph, 0, 1, nullable)
        elif rp < rc:   # parent above
            gap_y = cy + ch + gy/2 + 4*(lane.setdefault(("up", rc), 0) % 3); lane[("up", rc)] += 1
            xa = cx + cw/2 + 8*((k % 3) - 1); xb = px + pw/2 + 8*((k % 3) - 1)
            pts = [(xa, cy + ch), (xa, gap_y), (xb, gap_y), (xb, py)]
            poly(pts); mark_child(xa, cy + ch, 0, 1, unique); mark_parent(xb, py, 0, -1, nullable)
        else:           # parent below
            gap_y = cy - gy/2 - 4*(lane.setdefault(("down", rc), 0) % 3); lane[("down", rc)] += 1
            xa = cx + cw/2 + 8*((k % 3) - 1); xb = px + pw/2 + 8*((k % 3) - 1)
            pts = [(xa, cy), (xa, gap_y), (xb, gap_y), (xb, py + ph)]
            poly(pts); mark_child(xa, cy, 0, -1, unique); mark_parent(xb, py + ph, 0, 1, nullable)
    for n in names:
        x, yb, w, h = pos[n]
        rep = n not in dm.T
        d.add(Rect(x, yb, w, h, fillColor=colors.white, strokeColor=EARTH if rep else GREEN, strokeWidth=0.9))
        d.add(Rect(x, yb + h - 14, w, 14, fillColor=colors.HexColor("#F1EEE6") if rep else GREEN_L, strokeColor=EARTH if rep else GREEN, strokeWidth=0.9))
        d.add(String(x + 5, yb + h - 10, n + ("  (replica)" if rep else ""), fontName="Sans-Bold", fontSize=6.6, fillColor=INK))
        yy = yb + h - 24
        for mark, cn in lines[n]:
            d.add(String(x + 5, yy, mark, fontName="Sans-Bold", fontSize=5.6, fillColor=EARTH if "↗" in mark else GREEN))
            d.add(String(x + 22, yy, cn, fontName="Mono", fontSize=6.1, fillColor=INK))
            yy -= 8.6
    return d, rels


def svc_short(s): return f"{s} {SERVICES[s][0]}"


# ---------------------------------------------------------------- story
story = [SP(1)]
story += toc()
story += [H1("1. Document Control"),
          H2("1.1 Version history"),
          T(["Version", "Date", "Author", "Change"],
            [["1.0", "20 Dec 2026", "AgroNova Engineering", f"Baseline: {len(dm.T)} entities across {len(dm.DB_SERVICES)} service databases, relationships, cross-service references, enumerations"],
             ["1.1", "20 Dec 2026", "AgroNova Engineering", "moderation_actions gains author_id (sanction ladder, BR-COM-006); column renames source_references and previous_values (reserved words); found by AGN-DOC-09 and AGN-DOC-10 validation; user_directory gains median_first_reply_s (AGN-DOC-12)"],
             ["1.2", "20 Dec 2026", "AgroNova Engineering", "user_directory replica gains identity_version and profile_version (AGN-DOC-18)"]],
            [0.1, 0.15, 0.22, 0.53]),
          H2("1.2 Purpose"),
          P("This document describes what AgroNova stores and how the pieces relate, grouped by the service that owns "
            "each entity. It is the conceptual and logical view; AGN-DOC-09 adds every column, type, constraint, index "
            "and partitioning decision. Both documents, and the data column of the service cards in AGN-DOC-05, are "
            "generated from the same data model file, so entity names cannot drift between them."),
          H2("1.3 Related documents"),
          T(["Document", "Relationship"],
            [["AGN-DOC-04 Business Rules Catalogue", "Rules that constrain the attributes shown here"],
             ["AGN-DOC-05 Microservices Architecture (v1.1)", "Service ownership, ADR-001, ADR-007, ADR-015"],
             ["AGN-DOC-07 Sequence and State Diagrams", "State machines whose states become the enumerations in Section 16"],
             ["AGN-DOC-09 Relational Database Design", "Physical design of the same entities"]],
            [0.38, 0.62]),
          PageBreak()]

story += [H1("2. Modelling Conventions"),
          T(["Convention", "Rule"],
            [["Entity names", "An entity is named by its table name (plural snake_case, AGN-DOC-01 §14.4); the conceptual name is given beside it"],
             ["Ownership", "Every entity belongs to exactly one service database (agn_&lt;service&gt;); no entity is shared (ADR-001, ADR-007)"],
             ["Keys", "Surrogate primary keys are UUID v7 unless a natural code exists (crop code, district LGD code, AGMARKNET market and commodity IDs); price observations use bigint identity for volume"],
             ["Relationships inside a service", "Foreign keys, enforced by PostgreSQL"],
             ["References across services", "Logical references by ID (marked ↗); never a foreign key; kept consistent by events (Section 15)"],
             ["Replicas", "user_directory tables are read-only replicas built from identity and profile events (ADR-015), drawn in brown"],
             ["Enumerations", "Stored as PostgreSQL enums with UPPER_CASE values; serialised on the wire as lower_snake_case (price_alert, read, queued)"],
             ["Standard tables", "Every service database also holds outbox_events and processed_events (ADR-005); they are omitted from diagrams"],
             ["Common columns", "Every table has created_at; mutable tables also have updated_at and row_version (for ETag, AGN-DOC-06 §3); omitted from diagrams"]],
            [0.25, 0.75], bold_first=True),
          H2("2.1 Diagram notation (Crow's foot)"),
          T(["Symbol", "Meaning"],
            [["Three-pronged foot at an entity", "Many rows of this entity relate to one row at the other end"],
             ["Single bar at an entity", "Exactly one (on the child side: a one-to-one relationship)"],
             ["Double bar at the parent", "Mandatory: the foreign key is NOT NULL"],
             ["Circle and bar at the parent", "Optional: the foreign key may be NULL"],
             ["PK · FK · PF · UQ · ↗ · P↗", "Primary key · foreign key · primary key that is also a foreign key · unique · cross-service reference · primary key that is a cross-service reference"]],
            [0.35, 0.65]),
          PageBreak()]

# overview
counts = [[svc_short(s), SERVICES[s][1], str(len(dm.tables_of(s))),
           str(sum(1 for n in dm.tables_of(s) if n in dm.T for c in dm.T[n]["cols"] for p in c[3].split() if p.startswith("FK:"))),
           str(sum(1 for n in dm.tables_of(s) if n in dm.T for c in dm.T[n]["cols"] for p in c[3].split() if p.startswith("REF:")))] for s in dm.DB_SERVICES]
story += [H1("3. Domain Overview"),
          T(["Service", "Database", "Entities", "Internal FKs", "Cross-service refs"], counts, [0.33, 0.22, 0.13, 0.15, 0.17]),
          P(f"Totals: {len(dm.T)} owned entities, {len(dm.REPLICA_HOLDERS)} user_directory replicas, 2 standard tables per database. "
            "llm-inference-service and speech-language-service hold no database (ADR-008).", "small"),
          PageBreak()]

sec = 4
REL_ROWS = []
for s in dm.DB_SERVICES:
    d, rels = er_diagram(s)
    ents = [[n, dm.T[n]["concept"] if n in dm.T else "User directory (replica)", dm.T[n]["desc"] if n in dm.T else "Roles, status, language, district from identity and profile events"] for n in dm.tables_of(s)]
    relrows = []
    for child, parent, nullable, unique in rels:
        card = "1 : 1" if unique else "N : 1"
        relrows.append([child, card + (" (optional)" if nullable else ""), parent])
        REL_ROWS.append((s, child, card, parent, nullable))
    story += [H1(f"{sec}. {svc_short(s)} — {SERVICES[s][1]}"),
              Fig(d, f"Figure {sec}.1 — Entities of {SERVICES[s][0]}"), SP(4),
              T(["Entity (table)", "Concept", "Description"], ents, [0.27, 0.23, 0.5], bold_first=True)]
    if relrows:
        story += [SP(6), T(["Child", "Cardinality", "Parent"], relrows, [0.38, 0.24, 0.38])]
    story += [PageBreak()]
    sec += 1

# cross-service references
refs = []
for n, t in dm.T.items():
    for c in t["cols"]:
        for p in c[3].split():
            if p.startswith("REF:"):
                ts, tt = p[4:].split(".")
                refs.append((t["svc"], n, c[0], ts, tt))
for s in dm.REPLICA_HOLDERS:
    refs.append((s, "user_directory", "user_id", "SVC-02", "users"))

def keeper(ts, tt):
    if tt == "users": return "identity.user.deleted.v1 (delete or anonymise); identity.role.changed.v1 / user.suspended.v1 for replicas"
    if tt == "media_objects": return "Owner deletes via media-service DeleteObject; user deletion fan-out"
    if tt in ("crops", "districts", "disease_classes"): return "Reference data, versioned seed files; codes never reused"
    if tt in ("documents", "chunks", "index_versions"): return "knowledge.document.retired.v1; citations keep a title snapshot"
    if tt == "series": return "Series IDs are stable; forecasting learns new series from market.price.ingested.v1"
    return "—"

story += [H1(f"{sec}. Cross-service References"),
          P("Every logical reference from one service's data to another's. None is a foreign key; each row names how "
            "consistency is maintained."),
          T(["Holder", "Entity.attribute", "Refers to", "Kept consistent by"],
            [[r[0], f"{r[1]}.{r[2]}", f"{r[3]} {r[4]}", keeper(r[3], r[4])] for r in refs], [0.1, 0.3, 0.2, 0.4]),
          PageBreak()]
sec += 1

story += [H1(f"{sec}. Enumerations"),
          P("Enumerations derived from state machines (AGN-DOC-07) are marked ST. Values are stored UPPER_CASE and "
            "serialised lower_snake_case in JSON."),
          T(["Enum", "Values", "Source"],
            [[f"<font name='Mono' size='7.4'>{k}</font>", ", ".join(v), "ST (AGN-DOC-07)" if k in STATES else "Domain"] for k, v in dm.ENUMS.items()],
            [0.27, 0.55, 0.18]),
          H2(f"{sec}.1 Media purposes and buckets"),
          T(["Purpose", "Bucket (media-service)"], [[k, v] for k, v in dm.BUCKETS.items()], [0.5, 0.5]),
          PageBreak()]
sec += 1

story += [H1(f"{sec}. Design Notes"),
          T(["Topic", "Decision"],
            [["Message receipts", "Stored as per-participant watermarks (last_delivered_seq, last_read_seq) instead of one row per message per recipient. A message is DELIVERED or READ for a recipient when its seq is at or below the watermark; this realises ST-03 and the up_to_seq frames of AGN-DOC-06 with O(participants) storage"],
             ["Price series identity", "series.id = &lt;crop_code&gt;:&lt;market_code&gt;:&lt;measure&gt; (e.g. onion:KA-hubballi:modal); used unchanged in alerts, forecasting and events"],
             ["Demand series identity", "demand:&lt;district_code&gt;:&lt;category&gt; in forecasting; aggregated weekly from dealer inquiries"],
             ["Revisions", "price_observations keeps the latest value; previous values move to price_observation_revisions (BR-MKT-002)"],
             ["Replicated reference data", "district centroids are replicated into dealer-service for search origins; crop and disease codes are shared constants, not replicated tables"],
             ["Snapshots", "citations keep title, publisher and section so answers stay readable after a document is retired"],
             ["Deletion", "Personal data is deleted or anonymised per BR-IDN-007 by each owning service on identity.user.deleted.v1"]],
            [0.22, 0.78], bold_first=True),
          H1(f"{sec + 1}. Open Questions"),
          T(["ID", "Question", "Resolved in"],
            [["OQ-ER-01", "Embedding dimension (1024 assumed) once MDL-02 is chosen", "AGN-DOC-14"],
             ["OQ-ER-02", "Partitioning and retention of audit_log and raw_payloads", "AGN-DOC-09"]],
            [0.13, 0.62, 0.25])]

if MAIN:
    build(doc, story)
    print("ok")
