"""What the nightly run decides and may change. No network."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import nightly
import release


class Decide(unittest.TestCase):
    def test_stages(self):
        def due(moved=(), changed=False, tested=False, named=False, released=False, force=False):
            return nightly.decide("c", list(moved), changed, tested, named, released, force)
        self.assertEqual(due(), "none")
        self.assertEqual(due(moved=["blackaxiom-omen"]), "test")
        self.assertEqual(due(changed=True), "test")
        self.assertEqual(due(changed=True, tested=True), "none", "wait for the SDK")
        self.assertEqual(due(changed=True, tested=True, named=True), "draft")
        self.assertEqual(due(moved=["blackaxiom-omen"], changed=True, tested=True, named=True), "draft", "finish first")
        self.assertEqual(due(changed=True, tested=True, named=True, released=True), "none")
        self.assertEqual(due(changed=True, named=True, released=True), "none", "a draft outlives its artifact")
        self.assertEqual(due(force=True), "test")


    def test_an_artifact_from_a_fork_or_another_branch_does_not_count(self):
        def row(id, branch="main", source=1, expired=False):
            return {"expired": expired, "workflow_run": {
                "id": id, "head_branch": branch, "head_repository_id": source, "repository_id": 1}}
        rows = [row(1, source=2), row(2, branch="topic"), row(3, expired=True), row(4)]
        self.assertEqual(nightly.trusted_runs(rows), [4])


class Repository(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "work"
        self.root.mkdir()
        for name, text in {
            "Cargo.toml": '[package]\nversion = "0.6.9"\n[dependencies]\npyo3 = { version = "0.6.9" }\n',
            "pyproject.toml": '[project]\nversion = "0.6.9"\n',
            "Cargo.lock": '[[package]]\nname = "other"\nversion = "0.6.9"\n\n[[package]]\nname = "blackaxiom-python"\nversion = "0.6.9"\n',
            "README.md": "dist/blackaxiom-0.6.9-cp311.whl\n", "release.py": "", "revisions.json": "{}\n",
        }.items():
            (self.root / name).write_text(text, newline="\n")
        subprocess.run(["git", "init", "-q", "-b", "main", self.root], check=True)
        for patch in (mock.patch.object(nightly, "ROOT", self.root),):
            patch.start()
            self.addCleanup(patch.stop)
        nightly.git("config", "user.name", "t")
        nightly.git("config", "user.email", "t@example.invalid")
        nightly.git("config", "core.autocrlf", "false")
        nightly.git("add", "-A")
        nightly.git("commit", "-qm", "x")
        self.base = nightly.git("rev-parse", "HEAD")

    def bundle(self, name):
        (self.root / name).write_text("changed\n")
        nightly.commit_all("change")
        commit = nightly.git("rev-parse", "HEAD")
        file = self.root.parent / f"{name}.bundle"
        nightly.git("bundle", "create", str(file), f"{self.base}..HEAD")
        nightly.git("reset", "-q", "--hard", self.base)
        return file, commit

    def test_the_version_is_raised_everywhere_and_nowhere_else(self):
        self.assertEqual(nightly.raise_version(), "0.6.10")
        self.assertEqual(nightly.version(), "0.6.10")
        self.assertIn('pyo3 = { version = "0.6.9" }', (self.root / "Cargo.toml").read_text())
        self.assertIn('name = "other"\nversion = "0.6.9"', (self.root / "Cargo.lock").read_text())
        self.assertIn("blackaxiom-0.6.10-", (self.root / "README.md").read_text())
        self.assertEqual(set(nightly.git("diff", "--name-only").split()), {"Cargo.toml", "Cargo.lock", "pyproject.toml", "README.md"})
        self.assertLessEqual({"Cargo.toml", "Cargo.lock", "pyproject.toml", "README.md"}, nightly.MAY_CHANGE)

    def test_only_a_tested_pin_change_lands(self):
        file, commit = self.bundle("revisions.json")
        with self.assertRaisesRegex(SystemExit, "another commit"):
            nightly.land(file, self.base)
        nightly.land(file, commit)
        self.assertEqual(nightly.git("rev-parse", "HEAD"), commit)

    def test_other_files_and_a_moved_main_are_refused(self):
        with self.assertRaisesRegex(SystemExit, "may not change release.py"):
            nightly.land(*self.bundle("release.py"))
        file, commit = self.bundle("revisions.json")
        (self.root / "README.md").write_text("somebody pushed\n")
        nightly.commit_all("theirs")
        with self.assertRaisesRegex(SystemExit, "main has moved"):
            nightly.land(file, commit)

    def test_a_draft_keeps_edited_notes(self):
        link = nightly.OWNER + "/blackaxiom-sdk/blob/{}/RELEASE-NOTES.md"
        (self.root / "README.md").write_text("more\n")
        nightly.commit_all("Later `work`")
        commit = nightly.git("rev-parse", "HEAD")
        fresh = "Fresh " + link.format("b2")

        def renew(body):
            return nightly.renew({"body": body, "targetCommitish": self.base}, fresh, commit)
        ours = nightly.stamp("First " + link.format("a1"))
        self.assertEqual(nightly.renew(None, fresh, commit), nightly.stamp(fresh))
        self.assertEqual(renew(ours), nightly.stamp(fresh))
        self.assertEqual(renew(ours.replace("\n", "\r\n")), nightly.stamp(fresh), "line endings are not an edit")
        for body in (ours.replace("First", "My words"), "My words " + link.format("a1")):
            kept = renew(body)
            self.assertTrue(kept.startswith("My words " + link.format("b2")))
            self.assertIn("- `Later 'work'`", kept)
            self.assertNotIn("Fresh", kept)
            self.assertIn("My words", renew(kept), "they stay at the next move too")

    def test_a_wheel_is_due_only_when_its_sources_change(self):
        nightly.git("tag", "v0.6.9")
        self.assertEqual(nightly.last_release(), "v0.6.9")
        (self.root / "release.py").write_text("tool\n")
        nightly.commit_all("tool")
        self.assertFalse(nightly.wheel_changed("v0.6.9"))
        (self.root / "revisions.json").write_text("[]\n")
        nightly.commit_all("pins")
        self.assertTrue(nightly.wheel_changed("v0.6.9"))


if __name__ == "__main__":
    unittest.main()
