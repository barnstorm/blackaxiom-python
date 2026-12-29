"""What the release workflow (.github/workflows/release.yml) does at each step.

    plan      say what is due: `test`, `draft` or `none`
    prepare   clone the engines and the SDK beside this checkout, move the pins to their main
              branches, raise a used version and generate the SDK candidate
    bundle    the commits that `prepare` made, for the job that may push
    land      check such a bundle and fast-forward to it
    notes     draft the notes for a GitHub release, keeping those a person has edited in an earlier draft

Python writes only to its own repository. The SDK's workflow picks up a tested commit from there,
runs its own gate and names the commit in its manifest. After that `plan` answers `draft`.
Nothing here publishes: a person does that by publishing the draft.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

import release

ROOT = release.ROOT
OWNER = "https://github.com/barnstorm"
# A change to anything else needs no new wheel.
WHEEL = ["Cargo.toml", "Cargo.lock", "pyproject.toml", "LICENSE", "src", "python", "revisions.json"]
MAY_CHANGE = {"revisions.json", "Cargo.toml", "Cargo.lock", "pyproject.toml", "README.md"}


def head(name):
    return subprocess.check_output(["git", "ls-remote", f"{OWNER}/{name}", "refs/heads/main"], text=True).split()[0]


def git(*args):
    return release.git(ROOT, *args)


def github(*args):
    return subprocess.check_output(["gh", *args], text=True)


def last_release():
    tags = git("tag", "--merged", "HEAD", "--list", "v*", "--sort=-v:refname").split()
    return tags[0] if tags else None


def version():
    return re.search(r'^version = "(.+)"', (ROOT / "Cargo.toml").read_text(encoding="utf8"), re.M)[1]


def wheel_changed(tag):
    return tag is None or bool(git("diff", "--name-only", tag, "HEAD", "--", *WHEEL))


def artifact_name(commit, sdk):
    """A tested wheel counts only for this commit and for the SDK files it was tested against."""
    inputs = json.dumps(release.inputs(sdk), sort_keys=True).encode()
    return f"tested-{commit}-{release.hashlib.sha256(inputs).hexdigest()[:12]}"


def trusted_runs(rows):
    """Runs of our own main branch. A pull request from a fork can upload an artifact under any name."""
    return [row["workflow_run"]["id"] for row in rows if not row["expired"]
            and row["workflow_run"]["head_branch"] == "main"
            and row["workflow_run"]["head_repository_id"] == row["workflow_run"]["repository_id"]]


def decide(commit, moved, changed, tested, named_by_sdk, released, force=False):
    """`tested` is the run that holds the tested wheel. `released` says a draft or release exists for the commit."""
    if force:
        return "test"
    if changed and tested and named_by_sdk and not released:
        return "draft"
    if moved or (changed and not tested and not released):
        return "test"
    return "none"


def plan(sdk, force):
    commit, tag = git("rev-parse", "HEAD"), last_release()
    pins = release.held_pins(ROOT)
    moved = [name for name in pins if head(name) != pins[name]["commit"]]
    name = artifact_name(commit, sdk)
    rows = json.loads(github("api", f"repos/{{owner}}/{{repo}}/actions/artifacts?per_page=100&name={name}"))["artifacts"]
    runs = trusted_runs(rows)
    releases = json.loads(github("api", "repos/{owner}/{repo}/releases?per_page=100"))
    data = release.manifest(sdk)["repositories"]
    named = data.get(release.NAME, {}).get("commit") == commit and all(
        data[part]["commit"] == pin["commit"] for part, pin in pins.items())
    stage = decide(commit, moved, wheel_changed(tag), bool(runs), named,
                   any(row["target_commitish"] == commit for row in releases), force)
    print(f"commit {commit}\nlast release {tag}\nmoved {moved}\ntested {runs}\nnamed by the SDK {named}\ndue: {stage}")
    output(stage=stage, commit=commit, artifact=name, run=runs[0] if runs else "")


def output(**values):
    if path := os.environ.get("GITHUB_OUTPUT"):
        with open(path, "a", encoding="utf8") as file:
            file.writelines(f"{key}={value}\n" for key, value in values.items())


def raise_version():
    old = version()
    major, minor, patch = map(int, old.split("."))
    new = f"{major}.{minor}.{patch + 1}"
    for name, pattern in (("Cargo.toml", r'(?m)^(version = )"{}"'), ("pyproject.toml", r'(?m)^(version = )"{}"'),
                          ("Cargo.lock", r'(name = "blackaxiom-python"\r?\nversion = )"{}"')):
        file = ROOT / name
        text, count = re.subn(pattern.replace("{}", re.escape(old)), rf'\g<1>"{new}"', file.read_bytes().decode())
        if count != 1:
            raise SystemExit(f"Cannot find version {old} in {name}")
        file.write_bytes(text.encode())
    readme = ROOT / "README.md"
    readme.write_bytes(readme.read_bytes().decode().replace(f"blackaxiom-{old}-", f"blackaxiom-{new}-").encode())
    return new


def commit_all(message):
    git("add", "-u")
    if git("diff", "--cached", "--name-only"):
        git("commit", "-q", "-m", message)


def prepare():
    sdk = ROOT.parent / "blackaxiom-sdk"
    for name in [*release.PINNED, "blackaxiom-sdk"]:
        subprocess.run(["git", "clone", "--quiet", f"{OWNER}/{name}", ROOT.parent / name], check=True)

    def generate():
        subprocess.run(["cargo", "run", "--quiet", "--locked", "--bin", "sdk", "--", "generate"],
                       cwd=sdk / "tools", check=True)
    generate()
    release.write(ROOT / "revisions.json", release.pins(release.manifest(sdk)))
    commit_all("Pin the engines at their main branches")
    tag = f"v{version()}"
    if git("tag", "--list", tag) and git("rev-parse", f"{tag}^{{commit}}") != git("rev-parse", "HEAD"):
        commit_all(f"Version {raise_version()}")
    generate()
    commit = git("rev-parse", "HEAD")
    print(f"candidate {commit}, version {version()}")
    output(commit=commit, artifact=artifact_name(commit, sdk), changed=str(commit != git("rev-parse", "origin/main")).lower())


def land(bundle, commit):
    git("fetch", "--quiet", str(bundle), "HEAD")
    if git("rev-parse", "FETCH_HEAD") != commit:
        raise SystemExit("The bundle holds another commit than the one that was tested")
    if git("merge-base", "HEAD", commit) != git("rev-parse", "HEAD"):
        raise SystemExit("main has moved since the test. The next run starts from it.")
    if extra := set(git("diff", "--name-only", "HEAD", commit).split("\n")) - MAY_CHANGE:
        raise SystemExit(f"The automation may not change {', '.join(sorted(extra))}")
    git("merge", "--quiet", "--ff-only", commit)


def notes(out):
    record = json.loads((out / "release.json").read_text(encoding="utf8"))
    new, tag, sdk = record["python"]["version"], last_release(), record["sdk"]["commit"]
    page = f"{OWNER}/{release.NAME}"
    wheel, example = record["wheel"]["file"], record["example"]["file"]
    lines = [
        "Run a BlackAxiom simulation directly in Python. The Windows x64 wheel embeds the Rust Host, EDICT, ANIMUS and "
        "OMEN. You can run the example below without Rust, a game engine or a server.", "",
        "## Try it on Windows x64", "",
        f"Download the [wheel]({page}/releases/download/v{new}/{wheel}) and "
        f"[quality-control example]({page}/releases/download/v{new}/{example}) to a new folder. "
        "Open PowerShell there with 64-bit CPython 3.11 on your path.", "",
        "```powershell", "python -m venv .venv",
        f".\\.venv\\Scripts\\python.exe -m pip install --no-index .\\{wheel}",
        f"Expand-Archive .\\{example} -DestinationPath .\\quality",
        ".\\.venv\\Scripts\\python.exe .\\quality\\quality.py .\\quality", "```", ""]
    if tag:
        lines += [f"## Changes since {tag[1:]}", ""]
        before = json.loads(git("show", f"{tag}:revisions.json"))
        ranges = [(release.NAME, "Python", tag, record["python"]["commit"])]
        ranges += [(name, name.removeprefix("blackaxiom-").upper(), before[name]["commit"], commit)
                   for name, commit in record["engines"].items() if name in before and before[name]["commit"] != commit]
        for name, title, old, commit in ranges:
            data = json.loads(github("api", f"repos/barnstorm/{name}/compare/{old}...{commit}"))
            subjects = [row["commit"]["message"].splitlines()[0] for row in data["commits"]]
            lines += [f"**{title}** ([compare]({OWNER}/{name}/compare/{old}...{commit}))", ""]
            # Backticks stop GitHub from reading names and numbers in a subject as mentions.
            lines += [f"- `{subject.replace('`', chr(39))}`" for subject in subjects[-30:]] + [""]
    lines += [
        "## Compatibility and provenance", "",
        "Tested on Windows x64 with CPython 3.11. The wheel targets its stable ABI. ORACLE is separate. See the "
        f"[Python capabilities]({page}/blob/v{new}/capabilities.json) for remaining gaps and the "
        f"[SDK release notes]({OWNER}/blackaxiom-sdk/blob/{sdk}/RELEASE-NOTES.md) for upgrades and saves.", "",
        f"The [SDK release manifest]({OWNER}/blackaxiom-sdk/blob/{sdk}/RELEASE-MANIFEST.json) names this build. "
        "`release.json` records the digests, source commits and known gaps. Compare downloads with `SHA256SUMS.txt`.", ""]
    return "\n".join(lines)


MARK = r"\n*<!-- drafted \w+ -->\s*$"


def stamp(text):
    """Notes end with their own digest, so that a later run can tell whether a person has edited them."""
    text = text.rstrip()
    return f"{text}\n\n<!-- drafted {hashlib.sha256(text.encode()).hexdigest()} -->\n"


def renew(draft, fresh, commit):
    """Notes for a draft that moves to `commit`. Edited notes stay, followed by what came after them."""
    body = draft["body"].replace("\r\n", "\n").rstrip() if draft else ""
    text = re.sub(MARK, "", body)
    if not text or stamp(text).rstrip() == body:
        return stamp(fresh)
    # The links to the SDK follow the new build.
    for file in ("RELEASE-NOTES.md", "RELEASE-MANIFEST.json"):
        pattern = rf"{re.escape(OWNER)}/blackaxiom-sdk/blob/\w+/{re.escape(file)}"
        if link := re.search(pattern, fresh):
            text = re.sub(pattern, link[0], text)
    subjects = git("log", "--reverse", "--format=%s", f"{draft['targetCommitish']}..{commit}").splitlines()
    lines = [text, "", "## Added since these notes were edited", ""]
    lines += [f"- `{subject.replace('`', chr(39))}`" for subject in subjects]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("plan")
    one.add_argument("--sdk", type=Path, required=True)
    one.add_argument("--force", action="store_true")
    commands.add_parser("prepare")
    one = commands.add_parser("bundle")
    one.add_argument("file", type=Path)
    one = commands.add_parser("land")
    one.add_argument("file", type=Path)
    one.add_argument("commit")
    one = commands.add_parser("notes")
    one.add_argument("--out", type=Path, required=True)
    one.add_argument("--to", type=Path, required=True)
    one.add_argument("--draft", type=Path, help="the draft to renew, from gh release view --json body,targetCommitish")
    args = parser.parse_args()
    if args.command == "plan":
        plan(args.sdk.resolve(), args.force)
    elif args.command == "prepare":
        prepare()
    elif args.command == "bundle":
        git("bundle", "create", str(args.file.resolve()), "origin/main..HEAD")
    elif args.command == "land":
        land(args.file.resolve(), args.commit)
    else:
        draft = json.loads(args.draft.read_text(encoding="utf8")) if args.draft else None
        args.to.write_text(renew(draft, notes(args.out), git("rev-parse", "HEAD")), encoding="utf8", newline="\n")


if __name__ == "__main__":
    main()
