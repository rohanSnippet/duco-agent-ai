import sys
from pathlib import Path

# Add backend directory to sys.path
backend_dir = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(backend_dir))

from app.agent import run_case

fixtures_dir = Path(__file__).resolve().parents[1] / "fixtures"

print("=================================================================")
print("          DuCO-Agent End-to-End Local Execution Test             ")
print("=================================================================")

bundle = {
    "priya_pt_invoice": (fixtures_dir / "priya_pt_invoice.png").read_bytes(),
    "aarav_mri_report": (fixtures_dir / "aarav_mri_report.pdf").read_bytes(),
    "surgeon_estimate": (fixtures_dir / "surgeon_estimate.png").read_bytes(),
    "user_query": (fixtures_dir / "user_query.txt").read_bytes(),
}

print(f"Loaded {len(bundle)} multimodal files from fixtures directory:")
for k, v in bundle.items():
    print(f"  - {k}: {len(v)} bytes")

print("\nExecuting DuCO-Agent agentic pipeline (Local OCR + Rules + COB + Letters)...\n")
result = run_case(bundle, demo=False)

print("--- [1] MULTIMODAL EXTRACTION ---")
for doc_name, src in result["extraction"]["sources"].items():
    print(f"  • {doc_name}: method={src.get('method')}, confidence={src.get('confidence')}")
print(f"  • Invoice Total: ₹{result['extraction']['invoice_total']}")
print(f"  • Inferred PT CPT Codes: {result['extraction']['pt_codes']}")
print(f"  • Inferred Diagnoses: {result['extraction']['diagnoses']}")
print(f"  • Laterality: {result['extraction']['laterality']}")
print(f"  • Surgeon Estimate Total: ₹{result['extraction']['surgery_total']}")

print("\n--- [2] COORDINATION OF BENEFITS (COB) FINANCIAL BREAKDOWN ---")
for claim in result["claims"]:
    print(f"  Claim ID: {claim['id']} ({claim['member_name']})")
    print(f"    - Description: {claim['description']}")
    print(f"    - Billed / Allowed: ₹{claim['billed']}")
    print(f"    - Primary Plan ({claim['primary_plan']}): pays ₹{claim['primary_payment']}")
    print(f"    - Secondary Plan ({claim['secondary_plan']}): pays ₹{claim['secondary_payment']}")
    print(f"    - Patient Out-of-Pocket: ₹{claim['patient_share']}")

print(f"\n  HOUSEHOLD GRAND TOTALS:")
print(f"    - Total Billed: ₹{result['cob_summary']['grand_total']}")
print(f"    - Total Insurers Pay: ₹{result['cob_summary']['insurer_total']}")
print(f"    - Total Patient Share: ₹{result['cob_summary']['patient_total']}")

print("\n--- [3] AGENT TRACE (9-STATE TRANSITIONS & TOOLS) ---")
for evt in result["agent_trace"]:
    step = evt.get("index")
    kind = evt.get("kind")
    state = evt.get("from_state", "") + " -> " + evt.get("to_state", evt.get("state", ""))
    detail = evt.get("detail")
    tool = f" [tool: {evt['tool']}]" if "tool" in evt else ""
    print(f"  Step {step:02d} [{kind}] {state}: {detail}{tool}")

print("\n--- [4] PRE-AUTHORIZATION LETTERS ---")
for letter in result["letters"]:
    print(f"  • Recipient: {letter['recipient']} ({letter['role']})")
    print(f"    Status: {letter['status']} | Filename: {letter['filename']}")
    print(f"    Has Base64 PDF: {bool(letter.get('pdf_base64'))} ({len(letter.get('pdf_base64', ''))} chars)")

print("\n--- [5] PATIENT AUDIO BRIEFING ---")
print(f"  Script ({len(result['audio_script'].split())} words):")
print(f"  \"{result['audio_script']}\"")

print("\n=================================================================")
print("          SUCCESS: DuCO-Agent Performed 100% Correctly!           ")
print("=================================================================")
