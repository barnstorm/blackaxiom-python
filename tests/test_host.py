"""Saves across a changed export, and direct access to a running story."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from blackaxiom import BlackAxiomError, Session
from blackaxiom.authoring import Project

SOURCE = Path(__file__).resolve().parents[1] / "fixtures/experience/project.json"


class Exports(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.project = Project.read(SOURCE)


class Migration(Exports):
    def setUp(self):
        super().setUp()
        self.old = self.project.export(self.folder / "old")
        self.project.entities["office:quality"].attrs.cleared = False
        self.new = self.project.export(self.folder / "new")
        with Session.open(self.old, "quality", 7) as sim:
            sim.advance_to(4)
            self.save = sim.save().require_complete()
            self.hashes = sim.state_hashes()

    def archive(self, folder):
        return json.loads((folder / "quality.edictpack.json").read_text(encoding="utf8"))

    def test_a_save_follows_a_changed_export(self):
        with self.assertRaises(BlackAxiomError):
            Session.load(self.new, "quality", self.save)
        evidence = {"previous_world": self.archive(self.old)}
        with Session.load_migrated(self.new, "quality", self.save, evidence) as sim:
            self.assertEqual(sim.tick(), 4)
            self.assertEqual(sim.state_hashes()["world"], self.hashes["world"])
            self.assertNotEqual(sim.load_info["export_hash"], self.save["export_hash"])
            office, = sim.query("world", {"kind": "entity", "id": "office:quality"})["items"]
            self.assertTrue(office["attrs"]["cleared"], "the saved value wins over the new initial one")
            saved = sim.save().require_complete()
            expected = sim.advance_to(6)
        with Session.load(self.new, "quality", saved) as sim:
            self.assertEqual(sim.load_info["mismatched"], [])
            self.assertEqual(sim.advance_to(6), expected)

    def test_wrong_evidence_is_refused(self):
        for evidence, code in (({}, "INVALID_SCHEMA"),
                               ({"previous_world": self.archive(self.new)}, "INCOMPATIBLE_VERSION")):
            with self.subTest(code), self.assertRaises(BlackAxiomError) as caught:
                Session.load_migrated(self.new, "quality", self.save, evidence)
            self.assertEqual(caught.exception.operation, "load_migrated")
            self.assertEqual(caught.exception.code, code)


class Commitments(Exports):
    def test_settle_from_reserved_stock_after_load(self):
        resource = "quality:reagent"
        self.project.source["units"] = [dict(id="quality:unit", label="Units")]
        self.project.source["resources"] = [
            dict(id=resource, label="Reagent", unit="quality:unit", precision=1, allow_debt=False)
        ]
        export = self.project.export(self.folder / "ledger")

        def command(sim, action, **params):
            queued = sim.submit({"type": "core:" + action, "params": params})
            receipt, = [r for r in sim.step()["host_receipts"] if r["operation_id"] == queued["operation_id"]]
            self.assertEqual(receipt["status"], "completed", receipt)

        def balance(sim, account):
            row, = sim.query("world", dict(kind="balance", account=account, resource=resource))["items"]
            return row["balance"], row["available"]

        source, target = "pool:sender", "pool:recipient"
        debtor, creditor = "individual:controller", "individual:peer"
        with Session.open(export, "quality", 7) as sim:
            command(sim, "create_account", id=source, owner=debtor)
            command(sim, "create_account", id=target, owner=creditor)
            command(sim, "produce", account=source, resource=resource, quantity=4)
            command(sim, "create_commitment", id="commitment:1", debtor=debtor, creditor=creditor,
                    resource=resource, quantity=4, reservations=[dict(account=source, resource=resource, quantity=4)])
            command(sim, "transition_commitment", commitment="commitment:1", to="accepted")
            saved = sim.save().require_complete()
        with Session.load(export, "quality", saved) as sim:
            self.assertEqual(balance(sim, source), (4, 0))
            command(sim, "settle_commitment", commitment="commitment:1", from_account=source, to_account=target)
            self.assertEqual(balance(sim, source), (0, 0))
            self.assertEqual(balance(sim, target), (4, 4))


class Story(Exports):
    def test_start_a_story_and_answer_its_request(self):
        node = self.project.graphs["quality:followup"].nodes["quality:sample"].source
        node.update(kind="host_task", eligibility={"op": "all", "args": []},
                    start_effects=[{"type": "request_host_task", "task": "quality:file", "parameters": {"copies": 2}}])
        node["outcomes"][0]["when"] = {"op": "request_result_is", "value": "completed"}
        self.project.source["host_actions"] = [{"id": "quality:file"}]
        export = self.project.export(self.folder / "story")
        with Session.open(export, "quality", 7) as sim:
            self.assertEqual(sim.narrative_requests(), [])
            with self.assertRaises(BlackAxiomError) as caught:
                sim.narrative_input("start-0", "core:instantiate_graph", {"graph_id": "quality:missing"})
            self.assertEqual(caught.exception.operation, "narrative_input")
            sim.narrative_input("start-1", "core:instantiate_graph", {"graph_id": "quality:followup"})
            sim.step()
            request, = sim.narrative_requests()
            self.assertEqual((request["graph_id"], request["action_type"], request["parameters"]),
                             ("quality:followup", "quality:file", {"copies": 2}))
            self.assertEqual(sim.host_requests(), [request])
            sim.report_outcome(request["request_id"], True, "OK")
            sim.step()
            self.assertEqual(sim.narrative_requests(), [])
            events = sim.events(target="narrative")["events"]
            self.assertIn("graph.resolved", [e["type"] for e in events])


if __name__ == "__main__":
    unittest.main()
