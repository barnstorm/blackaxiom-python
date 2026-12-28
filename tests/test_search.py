import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from blackaxiom.authoring import Project
from blackaxiom.search import _flips, _run, _trace, RejectedInput, scan, minimize


class Search(unittest.TestCase):
    def setUp(self):
        self.source = Project.read(Path(__file__).resolve().parents[1] / "target/experience/project.json")

    def test_search_without_outcome_labels(self):
        p = self.source
        for row in p.source["living_runs"]:
            row.pop("expect", None)
        matches = scan(p)
        self.assertTrue(any("agent:peer" in m.explain() for m in matches))
        self.assertTrue(any(m.omitted["command"] == "quality:suspend" for m in matches))
        self.assertEqual(len({json.dumps(m.cases, sort_keys=True) for m in matches}), len(matches))
        with self.assertRaises(ValueError):
            minimize(p, matches[0], max_rules=1)
        with self.assertRaises(ValueError):
            scan(p, max_cases=1)
        p.source["project"]["seed"] += 1
        with self.assertRaises(ValueError):
            minimize(p, matches[0])

    def test_exact_subset_and_export(self):
        p = self.source
        p.source["living_runs"] = [p.rows("living_runs")["run:direct"]]
        p.source["modules"]["narrative"] = False
        p.source["graphs"] = []
        p.source["perception"] = [r for r in p.source["perception"] if r["event_type"] != "quality:shift"]
        match = scan(p, seeds=(7,))[0]
        result = minimize(p, match)
        proof = result.evidence
        self.assertIn("learning/quality:lesson", proof["minimum_with_original_support"])
        self.assertIn("goals/goal:test/weights/0", proof["minimum_with_original_support"])
        self.assertIn("perception/quality:start", proof["minimum_with_original_support"])
        self.assertNotIn("match", proof["single_deletion_checks"].values())
        self.assertNotIn("agent:peer", result.project.rows("actors"))
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "saved"
            result.export(out)
            self.assertTrue((out / "summary.json").exists())
            check = scan(Project.read(out / "project.json"), seeds=(7,))
            self.assertIn(match.changed, [m.changed for m in check])
            with self.assertRaises(FileExistsError):
                result.export(out)

    def test_missing_event_or_no_decision_is_not_a_reversal(self):
        tick = dict(tick=5, steps=[], intents=[dict(intent="i", actor="a", action="x",
                                                   status="committed")], events=[])
        self.assertIsNone(_trace({"ticks": [tick]}, {"steps": []}))
        trace = ((5, "a", "x", ((5, "e"),)),)
        self.assertFalse(_flips(trace, ()))
        self.assertFalse(_flips(trace, ((6, "a", "y", ((6, "e"),)),)))
        self.assertFalse(_flips(trace, ((5, "b", "y", ((5, "e"),)),)))

    def test_rejected_input_after_successful_run(self):
        p = self.source
        first = p.rows("living_runs")["run:two"]
        second = p.rows("living_runs")["run:refused"]
        p.source["world_actions"].remove(p.rows("world_actions")["quality:suspend"])
        with self.assertRaisesRegex(RejectedInput, "quality:suspend"):
            _run(p, [first, second], 7, None)
