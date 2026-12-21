"""Cross-document reference checker for the AgroNova documentation set.
Usage: python3 check_refs.py <pdf_dir>
Fails (exit 1) if any referenced ID is undefined or any FR lacks a use case."""
import re, sys, glob, subprocess, importlib.util, os

HERE = os.path.dirname(os.path.abspath(__file__))
pdf_dir = sys.argv[1]


def src(name):
    return open(os.path.join(HERE, name)).read()


# ---- definitions
FR = set(re.findall(r'\["(FR-[A-Z]{3}-\d{3})"', src("doc02_prd.py")))
NFR = set(re.findall(r'\["(NFR-[A-Z]{3}-[A-Z]{3,4}-\d{3})"', src("doc02_prd.py")))
UC = set(re.findall(r'id="(UC-[A-Z]{3}-\d{2})"', src("doc03_usecases.py")))
spec = importlib.util.spec_from_file_location("registry", os.path.join(HERE, "registry.py"))
reg = importlib.util.module_from_spec(spec); spec.loader.exec_module(reg)
BR = set(reg.BR)
SVC = {f"SVC-{i:02d}" for i in range(1, 16)}
DOCS = {f"AGN-DOC-{i:02d}" for i in range(1, 24)}
OBJ = {f"O-{i:02d}" for i in range(1, 9)}
EVT = set(reg.EVENTS); ADRS = set(reg.ADR)
sys.path.insert(0, HERE)
import doc06_contracts as _d6
ERRS = set(_d6.ALL_ERR); APIS = set(_d6.API_IDS)
import datamodel as _dm   # validates keys, FKs, REFs and enums on import
import queries as _q
DBS = {v[1] for v in reg.SERVICES.values() if v[1]}
DBS |= {f"{d}_{r}" for d in list(DBS) for r in ("owner", "app", "ro")}
DEF = {"FR": FR, "NFR": NFR, "UC": UC, "BR": BR, "SVC": SVC, "AGN-DOC": DOCS, "EVT": EVT, "ADR": ADRS, "ERR": ERRS, "API": APIS, "DB": DBS, "QRY": set(_q.QIDS), "MDL": set(reg.MODELS)}

PAT = {"FR": r"\bFR-[A-Z]{3}-\d{3}\b", "NFR": r"\bNFR-[A-Z]{3}-[A-Z]{3,4}-\d{3}\b", "UC": r"\bUC-[A-Z]{3}-\d{2}\b",
       "BR": r"\bBR-[A-Z]{3}-\d{3}\b", "SVC": r"\bSVC-\d{2}\b", "AGN-DOC": r"\bAGN-DOC-\d{2}\b",
       "EVT": r"\b[a-z]+\.[a-z]+\.[a-z]+\.v\d\b", "ADR": r"\bADR-\d{3}\b",
       "ERR": r"\b(?:IDN|AST|DIS|MKT|COM|DLR|MSG|VOX|PLT)_[A-Z][A-Z_]*[A-Z]\b", "API": r"\bAPI-\d{2}-\d{3}\b", "DB": r"\bagn_[a-z_]+[a-z]\b", "QRY": r"\bQ-[A-Z]{3}-\d{3}\b", "MDL": r"\bMDL-(?:\d{2}E?|B\d)\b"}
# examples deliberately shown in convention tables
EXAMPLES = {"Q-DLR-002", "agn_service", "ADR-007", "FR-MKT-012", "UC-DIS-03", "BR-MSG-004", "BR-DIS-007", "BR-MSG-002", "UC-AST-02", "TC-COM-0031",
            "FR-IDN-004", "FR-DLR-003", "FR-VOX-006", "NFR-PLT-PERF-001"}

errors = []
for pdf in sorted(glob.glob(os.path.join(pdf_dir, "AgroNova_*.pdf"))):
    txt = subprocess.run(["pdftotext", "-layout", pdf, "-"], capture_output=True, text=True).stdout
    txt = re.sub(r"-\n\s*", "-", txt)
    for kind, pat in PAT.items():
        for ref in set(re.findall(pat, txt)):
            if kind == "FR" and ref.startswith("NFR"): continue
            if ref not in DEF[kind] and ref not in EXAMPLES:
                errors.append(f"{os.path.basename(pdf)}: undefined {kind} {ref}")

# ---- coverage: every FR realised by >= 1 use case (expand shorthand like 'FR-AST-001, 003' and 'FR-DIS-001 to 006')
covered = set()
for frs in re.findall(r'fr="([^"]+)"', src("doc03_usecases.py")):
    mod = None
    for tok in re.split(r",\s*", frs):
        m = re.match(r"FR-([A-Z]{3})-(\d{3})(?: to (?:FR-[A-Z]{3}-)?(\d{3}))?", tok)
        if m:
            mod = m.group(1); a = int(m.group(2)); b = int(m.group(3) or a)
            covered |= {f"FR-{mod}-{i:03d}" for i in range(a, b + 1)}
        elif mod and re.fullmatch(r"\d{3}( to \d{3})?", tok.strip()):
            p = tok.split(" to "); a = int(p[0]); b = int(p[-1])
            covered |= {f"FR-{mod}-{i:03d}" for i in range(a, b + 1)}
missing = sorted(FR - covered)
for m in missing:
    errors.append(f"coverage: {m} not realised by any use case")

# ---- every BR cited by some use case or requirement
uc_br = set(re.findall(r'"(BR-[A-Z]{3}-\d{3})"', src("doc03_usecases.py")))
for b in sorted(BR - uc_br):
    errors.append(f"coverage: {b} not referenced by any use case")

print(f"Defined: {len(FR)} FR, {len(NFR)} NFR, {len(UC)} UC, {len(BR)} BR, {len(EVT)} events, {len(ADRS)} ADRs, {len(ERRS)} error codes, {len(APIS)} endpoints, {len(_dm.T)} tables, {len(_q.QIDS)} queries, {len(reg.MODELS)} models")
if errors:
    print("\n".join(errors)); sys.exit(1)
print("All references consistent.")
