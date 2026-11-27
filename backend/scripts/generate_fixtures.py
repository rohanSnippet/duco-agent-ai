from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.extraction import DEMO_TEXT, make_demo_files


ROOT = Path(__file__).resolve().parents[2] / "fixtures"
ROOT.mkdir(exist_ok=True)
files = make_demo_files()
names = {
    "priya_pt_invoice": "priya_pt_invoice.png",
    "aarav_mri_report": "aarav_mri_report.pdf",
    "surgeon_estimate": "surgeon_estimate.png",
    "user_query": "user_query.txt",
}
for key, filename in names.items():
    (ROOT / filename).write_bytes(files[key])
print(f"Generated fictional sample inputs in {ROOT}")
