"""Phase 1 environment diagnostics.

Usage (from the project root):  python tools/doctor.py
Writes data/doctor/environment_report.json and .md (local, not tracked).
Read-only: it inspects the machine and never changes settings, PATH, Forge or LM Studio.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine.diagnostics.doctor import collect, summarize, write_reports  # noqa: E402


def main() -> int:
    report = collect()
    write_reports(report, ROOT / "data" / "doctor" / "environment_report.json", ROOT / "data" / "doctor" / "environment_report.md")
    print(summarize(report))
    print(f"JSON report: {ROOT / 'data' / 'doctor' / 'environment_report.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
