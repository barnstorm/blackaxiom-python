"""Discovery is based on the decision record, not just event co-occurrence."""
from pathlib import Path
import unittest

from blackaxiom.authoring import Project
from blackaxiom.discovery import Study


class Discovery(unittest.TestCase):
    def setUp(self):
        self.project = Project.read(Path(__file__).resolve().parents[1] / "target/experience/project.json")
        self.study = Study(until=20, observe_at=15, actors=["agent:controller"], facts=["agent.risk"])

    def test_trace_and_controls(self):
        p = self.project
        steps = p.rows("living_runs")["run:two"]["steps"]
        original = p.fingerprint()
        trial = self.study.run(p, steps, seed=7)
        candidate, = trial.discover("agent:controller")
        self.assertEqual(candidate.contribution, 750)
        self.assertEqual(candidate.rule["id"], "quality:lesson")
        self.assertEqual(candidate.goal, "goal:test")
        reduced = candidate.without(p)
        self.assertEqual(reduced.source["learning"], [])
        self.assertEqual(reduced.rows("goals")[candidate.goal]["weights"], [])
        with self.assertRaises(ValueError):
            candidate.install(p, goal=candidate.goal, event="quality:notice", rule_id="copy")
        self.assertEqual(original, p.fingerprint())
        trial.beliefs["agent:controller", "agent.risk"] = 500
        self.assertEqual(trial.discover("agent:controller"), [])
        trial.source.source["project"]["seed"] = 8
        with self.assertRaises(ValueError):
            trial.discover("agent:controller")

    def test_no_decision_no_claim(self):
        trial = self.study.run(self.project, [], seed=7)
        with self.assertRaisesRegex(ValueError, "one committed decision"):
            trial.discover("agent:controller")
        with self.assertRaises(ValueError):
            self.study.run(self.project, [{"tick": 21}], seed=7)
