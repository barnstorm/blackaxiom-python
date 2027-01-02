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
            self.assertEqual(sim.host_intent_receipts(), [])
            key, epoch = intent["id"], lease["epoch"]
            self.assertIsNotNone(sim.explain(key))
            with self.assertRaises(BlackAxiomError):
                sim.report_outcome(key, True, "ok", executor="lab", epoch=epoch+1)
            sim.report_progress_as(key, "lab", epoch, 500)
            sim.report_outcome(key, True, "ok", executor="lab", epoch=epoch)
            self.assertEqual(sim.host_intents(), [])

    def test_executor_recovers_submitted_work(self):
        # Only the controller can act on its own behalf.
        for who, status in (("individual:controller", "completed"), ("individual:peer", "failed")):
            with self.subTest(who=who):
                self.recover_submission(who, status)

    def recover_submission(self, who, status):
        ok = status == "completed"
        with Session.open(EXPORT, "quality", 7) as sim:
            schedule(sim)
            sim.claim("agent:controller", "lab")
            sim.advance_to(20)
            intent, = sim.host_intents()
            key = intent["id"]
            sim.submit({"type": "quality:report", "params": {"who": "individual:controller"}})
            queued = sim.submit({"intent": key, "executor": intent["executor"], "epoch": intent["epoch"],
                                 "params": {"who": who}})
            self.assertEqual((queued["operation_id"], queued["status"]), (key, "queued"))
            pending = sim.save().require_complete()
        with Session.load(EXPORT, "quality", pending) as sim:
            self.assertEqual(sim.host_intent_receipts(), [queued])
            tick = sim.step()
            answer, = [r for r in tick["host_receipts"] if r["operation_id"] == key]
            self.assertEqual(answer["status"], status, answer)
            self.assertEqual([e["type"] for e in tick["world_events"]].count(intent["performs"]), int(ok))
            answered = sim.save().require_complete()
        with Session.load(EXPORT, "quality", answered) as sim:
            held, = sim.host_intents()
            receipt, = sim.host_intent_receipts()
            self.assertEqual(receipt, answer)
            self.assertEqual(held["id"], receipt["operation_id"])
            code = "OK" if ok else receipt["code"]
            with self.assertRaises(BlackAxiomError):
                sim.report_outcome(key, ok, code, executor=held["executor"], epoch=held["epoch"] + 1)
            self.assertEqual(sim.host_intent_receipts(), [answer])
            sim.report_outcome(key, ok, code, executor=held["executor"], epoch=held["epoch"])
            self.assertEqual(sim.explain(key)["state"], "committed" if ok else "failed")
            reported = sim.save().require_complete()
        with Session.load(EXPORT, "quality", reported) as sim:
            self.assertEqual(sim.host_intents(), [])
            self.assertEqual(sim.host_intent_receipts(), [])
            self.assertNotIn(intent["performs"], [e["type"] for e in sim.step()["world_events"]])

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
