"""Exercise Host controls on an installed wheel and an actual export."""
import ast
import json
from pathlib import Path
import runpy
import unittest

from blackaxiom import BlackAxiomError, Session

ROOT = Path(__file__).resolve().parents[1]
EXPORT = ROOT / "target/experience/dist"


class Controls(unittest.TestCase):
    def test_session_coverage(self):
        methods = runpy.run_path(str(ROOT / "capabilities.py"))["session_methods"]
        public = methods(ROOT.parent / "blackaxiom-host")
        ledger = json.loads((ROOT / "capabilities.json").read_text())["host.session"]
        exposed = {name for name in dir(Session) if not name.startswith("_")}
        self.assertEqual(public - exposed, set().union(*ledger.values()))
        self.assertLessEqual(set(ledger["renamed"].values()), exposed)
        stub = ast.parse((ROOT / "python/blackaxiom/__init__.pyi").read_text())
        cls = next(n for n in stub.body if isinstance(n, ast.ClassDef) and n.name == "Session")
        self.assertLessEqual(exposed, {n.name for n in cls.body if isinstance(n, ast.FunctionDef)})

    def test_clock_and_profile(self):
        with Session.open(EXPORT, "quality", 7) as sim:
            profile = sim.profile()
            digest = sim.export_hash()
        with Session.open_with_profile(EXPORT, "quality", profile, 7) as sim:
            self.assertEqual(sim.profile(), profile)
            self.assertEqual(sim.export_hash(), digest)
            self.assertEqual(sim.world_hash(), sim.state_hashes()["world"])
            self.assertIsInstance(sim.world_frontier(), dict)
            sim.set_clock_owner("driver")
            self.assertEqual(sim.clock_owner(), sim.slots()["clock"])
            tick = sim.tick()
            with self.assertRaises(BlackAxiomError):
                sim.step_tick_as("other", tick + 1)
            self.assertEqual(sim.tick(), tick)
            sim.step_tick_as("driver", tick + 1)
            self.assertEqual(sim.tick(), tick + 1)

    def test_limits(self):
        with Session.open(EXPORT, "quality") as sim:
            limits = dict(sim.limits(), max_due_commands=8)
            sim.set_limits(limits)
            with self.assertRaises(BlackAxiomError):
                sim.set_limits(dict(limits, max_due_commands=0))
            self.assertEqual(sim.limits(), limits)
            sim.set_coordinator_limits(80, 60)
            self.assertEqual(sim.coordinator_limits(), dict(max_in_flight=80, max_queue_depth=60))
            sim.set_agency_queue_depth(50)
            sim.submit_at(8, {"id": "later", "type": "quality:return",
                              "params": {"who": "individual:controller"}})
            self.assertEqual(sim.due_commands()[0]["tick"], 8)
            with Session.load(EXPORT, "quality", sim.save().require_complete()) as restored:
                self.assertEqual(restored.due_commands(), sim.due_commands())
                self.assertEqual(restored.limits(), limits)

    def test_agency(self):
        with Session.open(EXPORT, "quality") as sim:
            sim.suspend_part("agency")
            self.assertEqual(sim.suspended_parts(), ["agency"])
            sim.resume_part("agency")
            self.assertEqual(sim.suspended_parts(), [])
            sim.set_observation_demand("agent:controller", 1)
            sim.set_promotion_rules([])
            sim.clear_promotion_callback()
            sim.clear_decision_point()
            for read in (sim.wanted_event_types, sim.decision_providers, sim.decisions,
                         sim.promotions, sim.representation_changes):
                self.assertIsInstance(read(), list)
            self.assertEqual(sim.open_intents("absent:"), [])
            self.assertIsInstance(sim.execution_checkpoint("agent:controller"), dict)
            for submit in (sim.acquire_reservation, sim.hand_off, sim.submit_agency,
                           sim.start_activity, sim.contract_cohort, sim.expand_cohort):
                with self.subTest(operation=submit.__name__):
                    with self.assertRaises(BlackAxiomError) as caught:
                        submit({})
                    self.assertEqual(caught.exception.operation, submit.__name__)

    def test_provider_operations(self):
        with Session.open(EXPORT, "quality", 7) as sim:
            activity = dict(activity_id="activity:1", definition_id="inspect",
                            subject_id="agent:controller", created_tick=sim.tick())
            self.assertEqual(sim.start_activity(activity), activity["activity_id"])
            with self.assertRaises(BlackAxiomError) as duplicate:
                sim.start_activity(activity)
            self.assertEqual(duplicate.exception.operation, "start_activity")
            with self.assertRaises(BlackAxiomError) as missing:
                sim.release_reservation("absent", 1)
            self.assertEqual(missing.exception.operation, "release_reservation")
            with self.assertRaises(TypeError):
                sim.release_reservation("absent", True)
            # This export grants no execution authority for the actor.
            with self.assertRaises(BlackAxiomError) as denied:
                sim.release_execution_authority("quality:return", "individual:controller")
            self.assertEqual(denied.exception.code, "UNKNOWN_REFERENCE")

    def test_recordings(self):
        with Session.open(EXPORT, "quality", 7) as sim:
            self.assertFalse(sim.is_recording())
            sim.start_recording()
            self.assertTrue(sim.is_recording())
            # Record a change in a Host control as well as a tick.
            sim.set_limits(dict(sim.limits(), max_due_commands=64))
            sim.step()
            record = sim.export_recording()
            sim.stop_recording()
        self.assertTrue(Session.compare_recordings(record, record)["identical"])
        self.assertTrue(Session.replay_recording(EXPORT, "quality", record)["identical"])
        with self.assertRaises(BlackAxiomError):
            Session.compare_recordings(record, {})
