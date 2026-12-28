"""Fetch the tested BlackAxiom sources beside this checkout. Never update existing work.

`revisions.json` holds the pins. `release.py pins` writes it from an SDK release manifest."""
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent
REVISIONS = json.loads((ROOT / "revisions.json").read_text(encoding="utf8"))


def main():
    for name, pin in REVISIONS.items():
        revision = pin["commit"]
        folder = ROOT.parent / name
        if not folder.exists():
            subprocess.run(["git", "clone", "--no-checkout", pin["remote"] + ".git", folder], check=True)
            subprocess.run(["git", "checkout", "--detach", revision], cwd=folder, check=True)
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=folder, text=True).strip()
        if head != revision or subprocess.check_output(["git", "status", "--porcelain", "-uno"], cwd=folder):
            raise SystemExit(f"{folder} differs from the tested revision {revision}. "
                             "Left it untouched. Use a clean workspace to reproduce the build.")
        print(f"{name} {head}")


if __name__ == "__main__":
    main()
