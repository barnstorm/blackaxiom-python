import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from blackaxiom import BlackAxiomError, Checkpoint, Session, UNKNOWN

EXPORT = Path(__file__).resolve().parents[1] / "target/experience/dist"


def schedule(sim, suspended=False):
    sim.set_action_route("performs")
    sim.perceive_setup()
    commands = {2: "return", 9: "return", 16: "lot_ready"}
    if suspended:
        commands[8] = "suspend"
    for tick, action in sorted(commands.items()):
        sim.submit_at(tick, {"id": f"input-{tick}", "type": f"quality:{action}",
                             "params": {"who": "individual:controller"}})


def uninterrupted(suspended):
    with Session.open(EXPORT, "quality", 7) as sim:
        schedule(sim, suspended)
        return [sim.step() for _ in range(sim.tick(), 20)], sim.state_hashes()


class Sessions(unittest.TestCase):
    def test_checkpoint_and_parallel_runs(self):
        with ThreadPoolExecutor(2) as pool:
            runs = list(pool.map(uninterrupted, [False, True]))
        for suspended, (expected, hashes) in enumerate(runs):
            with self.subTest(suspended=suspended):
                with Session.open(EXPORT, "quality", 7) as sim:
                    schedule(sim, suspended)
                    reports = sim.advance_to(7)
                    block = sim.save().require_complete()
                with Session.load(EXPORT, "quality", block) as restored:
                    self.assertEqual(restored.tick(), 7)
                    reports.extend(restored.advance_to(20))
                    self.assertEqual(restored.state_hashes(), hashes)
                def events(rows):
                    return [e["type"] for r in rows for e in r["world_events"]]
                actual = events(reports)
                self.assertEqual(actual, events(expected))
                self.assertEqual(actual.count("quality:notice"), 2 - suspended)
                self.assertEqual(actual.count("quality:test"), 1 - suspended)
                self.assertEqual(actual.count("quality:release"), suspended)

    def test_record_and_query(self):
        with Session.open(EXPORT, "quality", 7) as sim:
            office = {"kind": "entity", "id": "office:quality"}
            self.assertTrue(sim.query("world", office)["items"][0]["attrs"]["cleared"])
            schedule(sim, suspended=True)
            sim.start_recording()
            sim.advance_to(8)
            self.assertFalse(sim.query("world", office)["items"][0]["attrs"]["cleared"])
            self.assertTrue(sim.export_recording())
            self.assertEqual(sim.stop_recording()["ticks"], 7)
            with self.assertRaises(BlackAxiomError):
                sim.export_recording()

    def test_executor(self):
        with Session.open(EXPORT, "quality", 7) as sim:
            schedule(sim)
            lease = sim.claim("agent:controller", "lab")
            sim.advance_to(20)
            intent, = sim.host_intents()
            block = sim.save().require_complete()
        with Session.load(EXPORT, "quality", block) as sim:
            self.assertEqual(sim.host_intents(), [intent])
            key, epoch = intent["id"], lease["epoch"]
            self.assertIsNotNone(sim.explain(key))
            with self.assertRaises(BlackAxiomError):
                sim.report_outcome(key, True, "ok", executor="lab", epoch=epoch+1)
            sim.report_progress_as(key, "lab", epoch, 500)
            sim.report_outcome(key, True, "ok", executor="lab", epoch=epoch)
            self.assertEqual(sim.host_intents(), [])

    def test_detached_data_and_retry(self):
        with Session.open(EXPORT, "quality") as sim:
            payload = [UNKNOWN, None, True, -2**63, 2**63 - 1, "測定"]
            command = {"id": "test", "type": "quality:return", "params": {"data": payload}}
            receipt = sim.submit_at(2, command)
            self.assertEqual(sim.submit_at(2, command), receipt)
            payload.clear()
            with self.assertRaises(BlackAxiomError):
                sim.submit_at(2, command)
            due, = sim.save()["due_commands"]
            values = due["command"]["params"]["data"]
            self.assertIs(values[0], UNKNOWN)
            self.assertEqual(values[1:], [None, True, -2**63, 2**63 - 1, "測定"])
            self.assertIs(values[2], True)
            with self.assertRaises(BlackAxiomError):
                sim.events(observer={"id": "guest", "unrestricted": True})

    def test_boundary(self):
        with Session.open(EXPORT, "quality") as sim:
            cycle = []
            cycle.append(cycle)
            for value, error in [(cycle, ValueError), (1.5, TypeError),
                                 (2**63, OverflowError), ({3: None}, TypeError)]:
                with self.assertRaises(error):
                    sim.submit({"params": value})
            with self.assertRaises(TypeError):
                sim.advance_to(True)
            with self.assertRaises(TypeError):
                sim.report_outcome("x", True, "ok", executor="lab", epoch=True)
            with self.assertRaises(TypeError):
                bool(UNKNOWN)
            with self.assertRaises(BlackAxiomError) as caught:
                sim.set_action_route("invalid")
            self.assertEqual(caught.exception.operation, "set_action_route")
            self.assertTrue(caught.exception.code)
            self.assertEqual(sim.tick(), 1)
        sim.close()
        self.assertTrue(sim.closed)
        with self.assertRaises(RuntimeError):
            sim.step()
        with self.assertRaises(ValueError):
            Checkpoint(unsaved=["world"]).require_complete()
