"""Fetch the tested BlackAxiom sources beside this checkout. Never update existing work."""
from pathlib import Path
import subprocess


REVISIONS = {
    "host": "e165e9860def4b79bd2e475cd289df2f887e5ec5",
    "nexus": "7a1c2a7f497503046372438849bea39ec2aa41ac",
    "edict": "a43a3c086e7817d67fdf8ed866060324e75e4ec1",
    "animus": "26b68fb713f89ddec08a1e2729d606ca54ef3e09",
    "omen": "07281d29e8bc7cc113941a34e81a8ff1a9c89b72",
    "oracle": "b08b2f54bf3d61ebebfc1b483868bf1865a0cf3f",
    "scribe": "e058288a840b09ba13eecad3a848afb14a75e272",
    "sdk": "367572b51c503e86f4dfbd0173c1c4f3720ae14f",
}


def main():
    workspace = Path(__file__).resolve().parent.parent
    for part, revision in REVISIONS.items():
        name = f"blackaxiom-{part}"
        folder = workspace / name
        if not folder.exists():
            subprocess.run(["git", "clone", "--no-checkout",
                            f"https://github.com/barnstorm/{name}.git", folder], check=True)
            subprocess.run(["git", "checkout", "--detach", revision], cwd=folder, check=True)
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=folder, text=True).strip()
        if head != revision or subprocess.check_output(["git", "status", "--porcelain", "-uno"], cwd=folder):
            raise SystemExit(f"{folder} differs from the tested revision {revision}. "
                             "Left it untouched. Use a clean workspace to reproduce the build.")
        print(f"{name} {head}")


if __name__ == "__main__":
    main()
