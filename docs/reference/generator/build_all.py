"""Rebuild every AgroNova reference document into one folder, then check cross-document consistency.
Usage: python build_all.py [output_dir]   (default ../pdf). Exit code is non-zero on any failure (CI gate, AGN-DOC-21)."""
import os, subprocess, sys

DOCS = [
    ("doc01_blueprint.py", "AgroNova_Project_Blueprint"), ("doc02_prd.py", "AgroNova_Product_Requirements_Document"),
    ("doc03_usecases.py", "AgroNova_Use_Case_Model"), ("doc04_rules.py", "AgroNova_Business_Rules_Catalogue"),
    ("doc05_architecture.py", "AgroNova_Microservices_Architecture"), ("doc06_contracts.py", "AgroNova_API_and_Event_Contracts"),
    ("doc07_sequences.py", "AgroNova_Sequence_and_State_Diagrams"), ("doc08_er.py", "AgroNova_Conceptual_ER_Diagram"),
    ("doc09_relational.py", "AgroNova_Relational_Database_Design"), ("doc10_queries.py", "AgroNova_SQL_Query_Catalogue"),
    ("doc11_cache_broker.py", "AgroNova_Caching_and_Event_Broker_Design"), ("doc12_messaging.py", "AgroNova_In_App_Messaging_and_Notifications_Design"),
    ("doc13_models.py", "AgroNova_Local_AI_Model_Integration_Plan"), ("doc14_rag.py", "AgroNova_RAG_and_LangGraph_Assistant_Design"),
    ("doc15_voice.py", "AgroNova_Multilingual_Voice_Pipeline_Design"), ("doc16_disease.py", "AgroNova_Crop_Disease_Detection_Design"),
    ("doc17_market.py", "AgroNova_Market_Intelligence_and_Forecasting_Design"), ("doc18_consistency.py", "AgroNova_Transaction_and_Consistency_Design"),
    ("doc19_resilience.py", "AgroNova_Fault_Tolerance_and_Observability_Design"), ("doc20_security.py", "AgroNova_Security_and_Authorization_Design"),
    ("doc21_release.py", "AgroNova_CI_CD_Release_and_Versioning"), ("doc22_testing.py", "AgroNova_Testing_and_Evaluation_Plan"), ("doc23_qa.py", "AgroNova_QA_Test_Scenarios_and_Defect_Management"),
]

def main():
    here = os.path.dirname(os.path.abspath(__file__))
    out = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "..", "pdf")); os.makedirs(out, exist_ok=True)
    failed = []
    for script, name in DOCS:
        if not os.path.exists(os.path.join(here, script)): continue
        r = subprocess.run([sys.executable, script, os.path.join(out, name + ".pdf")], cwd=here, capture_output=True, text=True)
        print(("ok    " if r.returncode == 0 else "FAIL  ") + name)
        if r.returncode: failed.append(name); print(r.stderr[-800:])
    r = subprocess.run([sys.executable, "check_refs.py", out], cwd=here, capture_output=True, text=True)
    print(r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr[-500:])
    sys.exit(1 if failed or r.returncode or "consistent" not in r.stdout else 0)

if __name__ == "__main__":
    main()
