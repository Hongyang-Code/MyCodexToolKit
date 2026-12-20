"""Run each migrated suite in its own process (the original modules share names)."""
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
suites = sorted({p.parent for p in root.glob("skills/*/tests/test_*.py")})
if not suites:
    raise SystemExit("No tests discovered")
for folder in suites:
    print(folder.parent.name, flush=True)
    subprocess.run([sys.executable, "-X", "utf8", "-m", "unittest", "discover", "-s", "tests"],
                   cwd=folder.parent, check=True)
