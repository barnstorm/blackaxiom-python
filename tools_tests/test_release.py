"""The release tools, without a build: python -m unittest discover -s tools_tests"""
import json
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import capabilities
import release


class Capabilities(unittest.TestCase):
    def check(self, offers, covers, ledger):
        return capabilities.compare({"s": set(offers)}, {"s": set(covers)}, {"s": ledger})

    def test_a_new_capability_fails_until_it_is_covered_or_listed(self):
        self.assertIn("new_thing is new", self.check(["open", "new_thing"], ["open"], {})[0][0])
        self.assertEqual(self.check(["open", "new_thing"], ["open", "new_thing"], {}), ([], [], []))
        row = {"since": "0.5.0", "why": "x"}
        self.assertEqual(self.check(["new_thing"], [], {"unbound": {"new_thing": row}}), ([], [], ["s: new_thing"]))
        self.assertEqual(self.check(["new_thing"], [], {"unbound": {"new_thing": row | {"blocks": True}}}),
                         ([], ["s: new_thing"], []))

    def test_a_stale_ledger_fails(self):
        row = {"since": "0.5.0", "why": "x"}
        self.assertIn("no longer offered", self.check(["a"], ["a"], {"deliberate": {"gone": row}})[0][0])
        self.assertIn("is covered now", self.check(["a"], ["a"], {"unbound": {"a": row}})[0][0])
        self.assertIn("which the wheel lacks", self.check(["a"], [], {"renamed": {"a": "b"}})[0][0])
        self.assertIn("needs why and since", self.check(["a"], [], {"deliberate": {"a": {}}})[0][0])
        self.assertIn("listed twice", self.check(["a"], [], {"passthrough": "a", "unbound": {"a": row}})[0][0])
        self.assertIn("offer nothing", self.check([], [], {})[0][0])

    def test_methods_are_read_only_from_impl_session(self):
        with TemporaryDirectory() as tmp:
            (Path(tmp) / "src/session").mkdir(parents=True)
            (Path(tmp) / "src/session.rs").write_text(
                "impl Other {\n    pub fn no(&self) {\n    }\n}\nimpl Session {\n    pub fn yes(&self) {\n    }\n"
                "    pub(super) fn hidden(&self) {}\n    fn private(&self) {}\n}\n", encoding="utf8")
            (Path(tmp) / "src/session/more.rs").write_text("impl Session {\n    pub fn also() {}\n}\n", encoding="utf8")
            self.assertEqual(capabilities.session_methods(Path(tmp)), {"yes", "also"})


class PersonalPaths(unittest.TestCase):
    def test_every_spelling_is_found(self):
        home = "C:\\Users\\Some One"
        with TemporaryDirectory() as tmp:
            for number, (text, found) in enumerate([
                (home.encode(), True), (b"c:/users/some one/x", True), (b"C:\\\\Users\\\\x", True),
                (b"file:///C:%5CUsers%5Cx", True), (home.encode("utf-16-le"), True), (b"/home/someone/x", True),
                (b"C:\\ProgramData\\ba-py-1\\src", False), (b"registry users / home", False),
            ]):
                file = Path(tmp) / f"{number}.zip"
                with zipfile.ZipFile(file, "w") as z:
                    z.writestr("m", text)
                with self.subTest(text):
                    self.assertEqual(release.personal_paths(file, [home, "/home/someone"]), ["m"] if found else [])


class Seal(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.sdk, self.out = Path(tmp.name) / "sdk", Path(tmp.name) / "out"
        for file in ("schemas/a.json", "examples/experience/project.json", "examples/market/project.json"):
            (self.sdk / file).parent.mkdir(parents=True, exist_ok=True)
            (self.sdk / file).write_text("{}\n")
        self.data = {"repositories": {name: {"commit": "a" * 40, "remote": "r"} for name in [*release.PINNED, release.NAME]}}
        release.write(self.sdk / "RELEASE-MANIFEST.json", self.data)
        subprocess.run(["git", "init", "-q", self.sdk], check=True)
        self.commit()
        self.out.mkdir()
        (self.out / "w.whl").write_bytes(b"wheel")
        (self.out / "e.zip").write_bytes(b"example")
        release.write(self.out / "release.json", {
            "python": {"commit": "a" * 40}, "engines": {name: "a" * 40 for name in release.PINNED},
            "wheel": {"file": "w.whl", "sha256": release.digest(self.out / "w.whl")},
            "example": {"file": "e.zip", "sha256": release.digest(self.out / "e.zip")},
            "sdk": {"commit": None, "inputs": release.inputs(self.sdk)}})

    def commit(self):
        release.git(self.sdk, "add", "-A")
        release.git(self.sdk, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "x")

    def test_seal_records_the_commit(self):
        # Bazel makes the outputs of a passed test read-only.
        (self.out / "release.json").chmod(stat.S_IREAD)
        release.seal(self.sdk, self.out)
        self.assertEqual(json.loads((self.out / "release.json").read_text())["sdk"]["commit"],
                         release.git(self.sdk, "rev-parse", "HEAD"))
        self.assertEqual(len((self.out / "SHA256SUMS.txt").read_text().splitlines()), 3)

    def test_seal_refuses_what_was_not_tested(self):
        def swap_wheel():
            (self.out / "w.whl").write_bytes(b"other")

        def move_engine():
            self.data["repositories"]["blackaxiom-omen"]["commit"] = "b" * 40
            release.write(self.sdk / "RELEASE-MANIFEST.json", self.data)

        def change_schema():
            (self.sdk / "schemas/a.json").write_text("[]\n")

        for change, message in ((swap_wheel, "not the one"), (move_engine, "pins have moved"), (change_schema, "schemas")):
            change()
            if release.git(self.sdk, "status", "--porcelain"):
                with self.assertRaisesRegex(SystemExit, "uncommitted"):
                    release.seal(self.sdk, self.out)
                self.commit()
            with self.subTest(message), self.assertRaisesRegex(SystemExit, message):
                release.seal(self.sdk, self.out)

    def test_pins_reject_a_short_commit(self):
        self.data["repositories"]["blackaxiom-omen"]["commit"] = "abc"
        with self.assertRaisesRegex(SystemExit, "blackaxiom-omen"):
            release.pins(self.data)


VERIFY = """import argparse, json, pathlib
p = argparse.ArgumentParser(); p.add_argument("--sdk"); p.add_argument("--out", type=pathlib.Path); a = p.parse_args()
here = pathlib.Path(__file__).resolve().parent
assert (here.parent / "blackaxiom-omen/engine.txt").read_text() == "pinned"
if (here / "fail").exists(): raise SystemExit("a check failed")
import zipfile
a.out.mkdir()
with zipfile.ZipFile(a.out / "x.whl", "w") as z: z.writestr("built", str(here) if not (here / "leak").exists() else "D:/Users/someone/x")
(here / "target/experience/dist").mkdir(parents=True)
for f in ("target/experience/project.json", "target/experience/dist/w.json"): (here / f).write_text("{}")
(a.out / "capabilities.json").write_text(json.dumps({"unbound": ["s: gap"]}))
"""


class Build(unittest.TestCase):
    """The whole path with stand-in repositories and a stand-in verifier."""

    def setUp(self):
        tmp = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.space = Path(tmp.name)
        self.sdk, self.out, self.python = self.space / "sdk", self.space / "out", self.space / release.NAME
        rows = {}
        for name in release.PINNED:
            self.repo(name, {"engine.txt": "pinned"})
            rows[name] = {"commit": release.git(self.space / name, "rev-parse", "HEAD"), "remote": "https://example.invalid/r"}
        self.data = {"repositories": rows}
        for file in ("schemas/a.json", "examples/experience/project.json", "examples/market/project.json"):
            (self.sdk / file).parent.mkdir(parents=True, exist_ok=True)
            (self.sdk / file).write_text("{}\n")
        self.repo(release.NAME, {"verify.py": VERIFY, "LICENSE": "MIT", "examples/quality.py": "", "Cargo.toml": '[package]\nversion = "0.5.0"\n',
                                 "fixtures/experience/project.json": "{}\n", "fixtures/market/project.json": "{}\n",
                                 "revisions.json": json.dumps(release.pins(self.data))})
        self.candidate()
        root, release.ROOT = release.ROOT, self.python
        self.addCleanup(setattr, release, "ROOT", root)

    def repo(self, name, files):
        folder = self.space / name
        for file, text in files.items():
            (folder / file).parent.mkdir(parents=True, exist_ok=True)
            (folder / file).write_text(text)
        if not (folder / ".git").exists():
            subprocess.run(["git", "init", "-q", folder], check=True)
        release.git(folder, "add", "-A")
        release.git(folder, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "x")

    def candidate(self):
        self.data["repositories"][release.NAME] = {"commit": release.git(self.python, "rev-parse", "HEAD"),
                                                   "remote": "https://example.invalid/r"}
        release.write(self.sdk / "RELEASE-MANIFEST.json", self.data)

    def test_builds_from_the_pins_and_not_the_working_trees(self):
        (self.space / "blackaxiom-omen/engine.txt").write_text("somebody is editing this")
        release.build(self.sdk, self.out)
        record = json.loads((self.out / "release.json").read_text())
        with zipfile.ZipFile(self.out / "quality-0.5.0.zip") as example:
            self.assertEqual(example.namelist(), ["LICENSE", "dist/w.json", "project.json", "quality.py"])
        self.assertEqual(record["wheel"]["sha256"], release.digest(self.out / "x.whl"))
        self.assertEqual(record["known_gaps"], ["s: gap"])
        self.assertIsNone(record["sdk"]["commit"])
        self.assertEqual((self.space / "blackaxiom-omen/engine.txt").read_text(), "somebody is editing this")

    def test_a_failed_check_leaves_no_wheel(self):
        self.repo(release.NAME, {"fail": ""})
        self.candidate()
        with self.assertRaises(subprocess.CalledProcessError):
            release.build(self.sdk, self.out)
        self.assertFalse(self.out.exists())

    def test_a_wheel_that_names_a_users_folder_is_refused(self):
        self.repo(release.NAME, {"leak": ""})
        self.candidate()
        with self.assertRaisesRegex(SystemExit, "names a user's folder in built"):
            release.build(self.sdk, self.out)
        self.assertFalse(self.out.exists())

    def test_refuses_before_building(self):
        def stale_pin():
            self.data["repositories"]["blackaxiom-omen"]["commit"] = "b" * 40
            self.candidate()

        def other_example():
            (self.sdk / "examples/market/project.json").write_text("[]\n")

        def dirty():
            (self.python / "verify.py").write_text("")

        def reused_version():
            release.git(self.python, "tag", "v0.5.0")
            self.repo(release.NAME, {"note": "later"})
            self.candidate()

        for change, message in ((reused_version, "Raise the version"), (dirty, "uncommitted"),
                                (other_example, "differs from the SDK's example"), (stale_pin, "blackaxiom-omen")):
            change()
            with self.subTest(message), self.assertRaisesRegex(SystemExit, message):
                release.build(self.sdk, self.out)
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
