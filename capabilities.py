"""Compare what the pinned engines offer with what the installed wheel covers.

Run it with an interpreter that has the wheel installed:

    python -I capabilities.py --sdk ../blackaxiom-sdk --host ../blackaxiom-host

It reads engine sources and generated SDK schemas and changes nothing. Everything the
engines offer must be covered by the wheel or listed in `capabilities.json`:

* `renamed`      covered under another Python name
* `deliberate`   left out on purpose, with the reason
* `unbound`      a known gap. `"blocks": true` stops a release until it is bound
* `passthrough`  reaches the engines as plain project data. Listing a name records that
                 somebody looked at it, so a new one stops the release until reviewed
"""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent


def session_methods(host):
    """Public methods of `impl Session`, read from rustfmt-style source."""
    found = set()
    for file in [host / "src/session.rs", *sorted((host / "src/session").glob("*.rs"))]:
        inside = False
        for line in file.read_text(encoding="utf8").splitlines():
            if re.match(r"impl Session\b", line):
                inside = True
            elif line.startswith("}"):
                inside = False
            elif inside and (m := re.match(r"    pub (?:const |async |unsafe )*fn (\w+)", line)):
                found.add(m[1])
    return found


def offered(sdk, host):
    def schema(name):
        return json.loads((sdk / "schemas" / name).read_text(encoding="utf8"))

    sections = schema("project-sections.json")
    language = schema("narrative-language.json")
    attribute = next(k for k in schema("forms.json")["kinds"] if k["base"] == "attribute")
    types = next(f for f in attribute["fields"] if f["key"] == "type")
    keys = {f"{row['section']}.{key}" for row in sections["sections"]
            for key in row.get("entry_keys", []) + row.get("keys", [])}
    for part, row in sections["graph_parts"].items():
        keys.update(f"graphs.{part}.{key}" for key in row["keys"])
        keys.update(f"graphs.{part}.{at}.{key}" for at, nested in row["nested"].items() for key in nested)
    return {
        "host.session": session_methods(host),
        "scribe.sections": {row["section"] for row in sections["sections"]},
        "scribe.value_types": {option[0] for option in types["options"]},
        "scribe.keys": keys,
        "omen.conditions": set(language["conditions"]),
        "omen.effects": set(language["effects"]),
        "edict.operators": set(schema("edict-catalog.json")["operators"]),
    }


def covered():
    from blackaxiom import Session
    from blackaxiom.generate import annotation
    from blackaxiom.guidance import OWNER
    return {
        "host.session": {name for name in dir(Session) if not name.startswith("_")},
        "scribe.sections": set(OWNER),
        "scribe.value_types": lambda kind: annotation(kind) != "Any",
    }


def compare(offers, covers, ledger):
    """Return (failures, blocking, open gaps). An out-of-date ledger is a failure too."""
    failures, blocking, gaps = [], [], []
    for surface in sorted(offers.keys() | ledger.keys()):
        have, listed = offers.get(surface, set()), ledger.get(surface, {})
        if not have:
            failures.append(f"{surface}: the engines offer nothing. Has its source moved?")
            continue
        cover = covers.get(surface, set())
        is_covered = cover if callable(cover) else cover.__contains__
        groups = {
            "renamed": listed.get("renamed", {}),
            "deliberate": listed.get("deliberate", {}),
            "unbound": listed.get("unbound", {}),
            "passthrough": dict.fromkeys(listed.get("passthrough", "").split()),
        }
        names = [name for group in groups.values() for name in group]
        for name in sorted({n for n in names if names.count(n) > 1}):
            failures.append(f"{surface}: {name} is listed twice")
        for name in sorted(have):
            if not is_covered(name) and name not in names:
                failures.append(f"{surface}: {name} is new. Cover it or list it in capabilities.json")
        for name in sorted(set(names) - have):
            failures.append(f"{surface}: {name} is listed but no longer offered")
        for name, target in groups["renamed"].items():
            if not is_covered(target):
                failures.append(f"{surface}: {name} is listed as {target}, which the wheel lacks")
        for group in ("deliberate", "unbound"):
            for name, row in groups[group].items():
                if name in have and is_covered(name):
                    failures.append(f"{surface}: {name} is covered now. Remove it from {group}")
                if not row.get("why") or not row.get("since"):
                    failures.append(f"{surface}: {name} needs why and since")
        for name, row in groups["unbound"].items():
            (blocking if row.get("blocks") else gaps).append(f"{surface}: {name}")
    return failures, blocking, gaps


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sdk", type=Path, required=True)
    parser.add_argument("--host", type=Path, required=True)
    parser.add_argument("--report", type=Path, help="also write the result as JSON")
    args = parser.parse_args()
    ledger = json.loads((ROOT / "capabilities.json").read_text(encoding="utf8"))
    failures, blocking, gaps = compare(offered(args.sdk, args.host), covered(), ledger)
    for title, rows in (("FAIL", failures), ("BLOCKS RELEASE", blocking), ("not yet bound", gaps)):
        for row in rows:
            print(f"{title}  {row}")
    if args.report:
        args.report.write_text(json.dumps(
            {"failures": failures, "blocking": blocking, "unbound": gaps}, indent=2) + "\n", encoding="utf8")
    print(f"capabilities: {len(failures)} failures, {len(blocking)} blocking, {len(gaps)} known gaps")
    sys.exit(bool(failures or blocking))


if __name__ == "__main__":
    main()
