"""Build the native wheel and exercise only its installed API.

With --sdk, also check the wheel against that SDK's capabilities. With --out, keep the
wheel that passed. Nothing is written there unless every check passes."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parent
example = root / "fixtures/experience/project.json"
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--sdk", type=Path)
parser.add_argument("--out", type=Path)
args = parser.parse_args()
if args.out:
    args.out = args.out.resolve()


def run(*args):
    subprocess.run(args, cwd=root, check=True)


with tempfile.TemporaryDirectory() as tmp:
    scribe = root.parent / "blackaxiom-scribe"
    target = root / "target" / "authoring"
    os.environ["CARGO_PROFILE_DEV_DEBUG"] = "0"
    os.environ["CARGO_INCREMENTAL"] = "0"
    run("cargo", "build", "--locked", "-j", "2", "--manifest-path", scribe / "Cargo.toml",
        "--target-dir", target, "--bin", "scribe")
    os.environ["BLACKAXIOM_SCRIBE"] = str(target / "debug" / ("scribe.exe" if os.name == "nt" else "scribe"))
    fixture = root / "target" / "experience"
    fixture.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(example, fixture / "project.json")
    run(os.environ["BLACKAXIOM_SCRIBE"], "export", fixture)
    env = Path(tmp) / "env"
    # A stable interpreter path lets Cargo reuse PyO3 across isolated installs.
    base = subprocess.check_output(
        ["uv", "python", "find", "--no-project", "3.11"], cwd=root, text=True
    ).strip()
    run("uv", "venv", "--no-project", "--python", base, env)
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    run("uvx", "--from", "maturin==1.12.6", "maturin", "build", "--release",
        "--locked", "-j", "2", "--interpreter", base, "--out", tmp)
    wheel, = Path(tmp).glob("*.whl")
    run("uv", "pip", "install", "--no-index", "--no-deps", "--python", python, wheel)
    run(python, "-I", "-m", "unittest", "discover", "-s", "tests", "-v")
    run(python, "-I", "examples/quality.py")
    run(python, "-I", "examples/author.py",
        example, Path(tmp) / "winner")
    run(python, "-I", "examples/discover.py",
        example, Path(tmp) / "discovery")
    report = Path(tmp) / "capabilities.json"
    if args.sdk:
        run(python, "-I", "capabilities.py", "--sdk", args.sdk.resolve(),
            "--host", root.parent / "blackaxiom-host", "--report", report)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        shutil.copy2(wheel, args.out)
        if args.sdk:
            shutil.copy2(report, args.out)
