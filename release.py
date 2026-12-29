"""Make Python part of an SDK release. Nothing here pushes, tags or publishes.

    python release.py pins  --sdk ../blackaxiom-sdk            rewrite revisions.json from the manifest
    python release.py pins  --sdk ../blackaxiom-sdk --check    only compare
    python release.py build --sdk ../blackaxiom-sdk --out dist/release
    python release.py seal  --sdk ../blackaxiom-sdk --out dist/release

`build` clones the committed Python source and every pinned repository into a new temporary
workspace, runs verify.py there and keeps the wheel that passed with its record, `release.json`.
`seal` runs once the SDK is committed. It confirms that nothing the wheel was tested against has
changed and adds the SDK commit to the record. The manifest names the Python commit, so Python
does not pin the SDK: that would be a cycle.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parent
NAME = "blackaxiom-python"
# What the wheel is built from (ORACLE only so that Cargo can resolve Host) and SCRIBE, which compiles its fixtures.
PINNED = [f"blackaxiom-{part}" for part in ("host", "nexus", "edict", "animus", "omen", "oracle", "scribe")]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def text_digest(path):
    """The same on every checkout, whatever Git does to line endings."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def git(folder, *args):
    return subprocess.check_output(["git", "-C", str(folder), *args], text=True).strip()


def clean_head(folder):
    if git(folder, "status", "--porcelain"):
        raise SystemExit(f"{folder} has uncommitted changes. A release is built from commits.")
    return git(folder, "rev-parse", "HEAD")


def manifest(sdk):
    return json.loads((sdk / "RELEASE-MANIFEST.json").read_text(encoding="utf8"))


def pins(data):
    result = {}
    for name in PINNED:
        row = data["repositories"][name]
        if len(row["commit"]) != 40 or set(row["commit"]) - set("0123456789abcdef"):
            raise SystemExit(f"The manifest has no full commit for {name}")
        result[name] = {"commit": row["commit"], "remote": row["remote"]}
    return result


def held_pins(root):
    return json.loads((root / "revisions.json").read_text(encoding="utf8"))


def require_pins(root, data):
    wanted, held = pins(data), held_pins(root)
    if held != wanted:
        moved = [name for name in wanted | held if wanted.get(name) != held.get(name)]
        raise SystemExit(f"revisions.json differs from the SDK manifest for {', '.join(moved)}. "
                         "Run `python release.py pins --sdk SDK` and commit the result.")


def inputs(sdk):
    """What the tests and the capability check read from the SDK."""
    files = [*sorted((sdk / "schemas").glob("*.json")),
             *(sdk / "examples" / name / "project.json" for name in ("experience", "market"))]
    return {file.relative_to(sdk).as_posix(): text_digest(file) for file in files}


def require_fixtures(root, sdk):
    for name in ("experience", "market"):
        ours, theirs = (base / name / "project.json" for base in (root / "fixtures", sdk / "examples"))
        if text_digest(ours) != text_digest(theirs):
            raise SystemExit(f"fixtures/{name}/project.json differs from the SDK's example. Copy it again and commit.")


def clone(source, target, commit, remote):
    """An independent checkout. Never touches the working tree or worktree list of the source."""
    subprocess.run(["git", "clone", "--quiet", "--no-checkout", "--no-hardlinks", "--shared",
                    str(source), str(target)], check=True)
    git(target, "remote", "set-url", "origin", remote)
    git(target, "checkout", "--quiet", "--detach", commit)


def build_folder():
    """Compilers and the wheel's bill of materials record absolute paths, so build outside the user's own folder."""
    base = os.environ.get("BLACKAXIOM_BUILD_ROOT") or (os.environ.get("ProgramData", r"C:\ProgramData") if os.name == "nt" else None)
    return Path(tempfile.mkdtemp(prefix="ba-py-", dir=base))


def neutral_flags(work, env):
    """Rename the machine's folders in compiled code."""
    cargo = env.get("CARGO_HOME") or str(Path.home() / ".cargo")
    rustup = env.get("RUSTUP_HOME") or str(Path.home() / ".rustup")
    flags = env.pop("CARGO_ENCODED_RUSTFLAGS", "").split("\x1f") + env.pop("RUSTFLAGS", "").split()
    flags += [f"--remap-path-prefix={path}={name}" for path, name in ((cargo, "cargo"), (rustup, "rustup"), (work, "build"))]
    env["CARGO_ENCODED_RUSTFLAGS"] = "\x1f".join(flag for flag in flags if flag)


def personal_paths(archive, homes=None):
    """Members of a zip that name a user's folder, however the path is written."""
    homes = [str(Path.home())] if homes is None else homes
    slash = rb"(?:\\{1,2}|/|%5c|%2f)"
    patterns = [rb"[a-z]:" + slash + rb"users" + slash]
    for home in homes:
        parts = [re.escape(part.lower().encode()) for part in re.split(r"[\\/]+", home) if part]
        if len(parts) > 1:
            patterns.append(slash.join(parts))
    found = []
    with zipfile.ZipFile(archive) as files:
        for name in files.namelist():
            data = files.read(name).lower()
            # UTF-16 text is the same bytes with zeros between them.
            if any(re.search(p, text) for p in patterns for text in (data, data.replace(b"\0", b""))):
                found.append(name)
    return found


def pack_example(root, target):
    """What a reader needs to try the wheel: the example, its project and the compiled export."""
    project = root / "target/experience"
    files = {"quality.py": root / "examples/quality.py", "LICENSE": root / "LICENSE", "project.json": project / "project.json"}
    files |= {f"dist/{file.name}": file for file in (project / "dist").iterdir() if file.is_file()}
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
        for name in sorted(files):
            out.writestr(zipfile.ZipInfo(name), files[name].read_bytes(), zipfile.ZIP_DEFLATED)


def remove(folder):
    def writable(function, path, _):
        os.chmod(path, stat.S_IWRITE)
        function(path)
    # Git marks its objects read-only, which stops deletion on Windows.
    shutil.rmtree(folder, onerror=writable)


def build(sdk, out):
    data = manifest(sdk)
    require_pins(ROOT, data)
    require_fixtures(ROOT, sdk)
    commit = clean_head(ROOT)
    if data["repositories"].get(NAME, {}).get("commit") != commit:
        raise SystemExit(f"The manifest does not name this Python commit, {commit}. Generate the SDK candidate again.")
    version = tomllib.loads((ROOT / "Cargo.toml").read_text(encoding="utf8"))["package"]["version"]
    tag = f"v{version}"
    if git(ROOT, "tag", "--list", tag) and git(ROOT, "rev-parse", f"{tag}^{{commit}}") != commit:
        raise SystemExit(f"{tag} is another commit. Raise the version before releasing.")
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} is not empty. An earlier release may be there.")
    tested = inputs(sdk)
    work = build_folder()
    try:
        for name, pin in pins(data).items():
            clone(ROOT.parent / name, work / name, pin["commit"], pin["remote"])
        clone(ROOT, work / NAME, commit, data["repositories"][NAME]["remote"])
        env = {k: v for k, v in os.environ.items() if k != "CARGO_TARGET_DIR"}
        neutral_flags(work, env)
        (work / "tmp").mkdir()
        env.update(TEMP=str(work / "tmp"), TMP=str(work / "tmp"), TMPDIR=str(work / "tmp"))
        subprocess.run([sys.executable, work / NAME / "verify.py", "--sdk", sdk, "--out", work / "passed"],
                       cwd=work / NAME, env=env, check=True)
        for name in [*pins(data), NAME]:
            if git(work / name, "status", "--porcelain", "-uno"):
                raise SystemExit(f"The build changed tracked files in {name}")
        wheel, = (work / "passed").glob("*.whl")
        example = work / "passed" / f"quality-{version}.zip"
        pack_example(work / NAME, example)
        for archive in (wheel, example):
            if named := personal_paths(archive):
                raise SystemExit(f"{archive.name} names a user's folder in {', '.join(named)}")
        if inputs(sdk) != tested or clean_head(ROOT) != commit:
            raise SystemExit("The release inputs changed during the build. Build again.")
        record = {
            "format": "blackaxiom.python_release", "version": 1,
            "python": {"version": version, "commit": commit},
            "wheel": {"file": wheel.name, "sha256": digest(wheel), "bytes": wheel.stat().st_size},
            "example": {"file": example.name, "sha256": digest(example)},
            "engines": {name: pin["commit"] for name, pin in pins(data).items()},
            "sdk": {"commit": None, "inputs": tested},
            "known_gaps": json.loads((work / "passed/capabilities.json").read_text(encoding="utf8"))["unbound"],
        }
        out.mkdir(parents=True, exist_ok=True)
        shutil.copy2(wheel, out)
        shutil.copy2(example, out)
        write(out / "release.json", record)
    finally:
        remove(work)
    print(f"tested {out / wheel.name}\nsha256 {record['wheel']['sha256']}\nNot sealed: commit the SDK, then run seal.")


def seal(sdk, out):
    record = json.loads((out / "release.json").read_text(encoding="utf8"))
    data, commit = manifest(sdk), clean_head(sdk)
    problems = []
    if digest(out / record["wheel"]["file"]) != record["wheel"]["sha256"]:
        problems.append("the wheel is not the one that was tested")
    if digest(out / record["example"]["file"]) != record["example"]["sha256"]:
        problems.append("the example is not the one that was tested")
    if {name: pin["commit"] for name, pin in pins(data).items()} != record["engines"]:
        problems.append("the engine pins have moved")
    if data["repositories"].get(NAME, {}).get("commit") != record["python"]["commit"]:
        problems.append("the manifest names another Python commit")
    if inputs(sdk) != record["sdk"]["inputs"]:
        problems.append("the SDK schemas or examples have changed")
    if problems:
        raise SystemExit("Build again: " + "; ".join(problems))
    record["sdk"]["commit"] = commit
    write(out / "release.json", record)
    names = [record["wheel"]["file"], record["example"]["file"], "release.json"]
    (out / "SHA256SUMS.txt").write_text("".join(f"{digest(out / name)}  {name}\n" for name in names), newline="\n")
    print(f"sealed {record['wheel']['file']} with SDK {commit}")


def write(path, value):
    if path.exists():
        path.chmod(stat.S_IREAD | stat.S_IWRITE)  # Bazel keeps a test's outputs read-only.
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf8", newline="\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["pins", "build", "seal"])
    parser.add_argument("--sdk", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    sdk = args.sdk.resolve()
    if args.command == "pins":
        if args.check:
            require_pins(ROOT, manifest(sdk))
        else:
            write(ROOT / "revisions.json", pins(manifest(sdk)))
        print("revisions.json matches the SDK manifest")
    elif not args.out:
        parser.error("--out is required")
    else:
        (build if args.command == "build" else seal)(sdk, args.out.resolve())


if __name__ == "__main__":
    main()
