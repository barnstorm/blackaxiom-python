import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from blackaxiom.authoring import Project, Reference, compile_project
from blackaxiom.experiment import Experiment

EXAMPLES = Path(__file__).resolve().parents[1] / "fixtures"


class Authoring(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.source = EXAMPLES / "experience/project.json"
        self.project = Project.read(self.source)

    def generate(self, project, name):
        path = self.folder / (name + ".py")
        project.generate(path)
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        self.addCleanup(sys.modules.pop, name)
        spec.loader.exec_module(module)
        return module

    def test_edit(self):
        copy = self.project.edit()
        office = copy.entities["office:quality"]
        notice = copy.world_actions["quality:notice"]
        guard = office.fields.cleared == True
        self.assertTrue(notice.precondition.same_tree(guard))
        with self.assertRaises(TypeError):
            bool(guard)
        with self.assertRaises(TypeError):
            office.attrs.cleared = 1
        office.attrs.cleared = False
        notice.precondition = office.fields.cleared.eq(True)
        self.assertTrue(self.project.entities["office:quality"].attrs.cleared)
        self.assertTrue(notice.precondition.same_tree(guard))
        self.project.write(self.folder / "project.json")
        self.assertEqual(json.loads(self.source.read_text(encoding="utf8")),
                         json.loads((self.folder / "project.json").read_text(encoding="utf8")))
        self.assertEqual(json.loads(compile_project(self.folder, "validate", "--json"))["modules"],
                         json.loads(compile_project(self.source.parent, "validate", "--json"))["modules"])
        result = self.simulate(copy)
        self.assertEqual(result.count("quality:notice"), 0)
        self.assertEqual(result.count("quality:release"), 1)

    def simulate(self, project):
        module = self.generate(project, "quality")
        module.verify(project)
        who = module.entities.individual_controller
        actions = module.actions
        self.assertEqual(actions.quality_return(who=who).wire(id="example"),
                         project.world_actions["quality:return"](who=who).wire(id="example"))
        with self.assertRaises(TypeError):
            actions.quality_return(who=False)
        with self.assertRaises(TypeError):
            actions.quality_return()
        result = (Experiment(project)
                  .at(2, actions.quality_return(who=who))
                  .at(9, actions.quality_return(who=who))
                  .at(16, actions.quality_lot_ready(who=who))
                  .run(20))
        raw = next(e for r in result.reports for e in r["world_events"] if e["type"] == "quality:return")
        self.assertEqual(module.events.quality_return.decode(raw).who, who)
        with self.assertRaises(ValueError):
            module.events.quality_notice.decode(raw)
        return result

    def test_publish(self):
        project = self.project
        node = project.graphs["quality:review"].nodes["quality:issue"]
        original = node.source.pop("start_effects")
        node.request(project.world_actions["quality:notice"](who="individual:controller"))
        self.assertEqual(node.source["start_effects"], original)
        ref = Reference("art", "placement", "bench7")
        project.mark(ref, "quality:inspection", scope="quality:assets")
        project.mark(ref, "quality:inspection", scope="quality:assets")
        self.assertEqual(len(project.source["associations"]), 1)
        result = self.simulate(project)
        self.assertEqual(result.count("quality:notice"), 2)
        self.assertEqual(result.count("quality:test"), 1)
        out = result.publish(self.folder / "winner", "run:winner",
                             watch=["quality:notice", "quality:test", "quality:release"])
        for name in ["quality.edictpack.json", "quality.cngpack.json", "quality.animuspack.json", "quality.sigil.json"]:
            self.assertTrue((out / name).is_file(), name)
        catalog = json.loads((out / "quality.sigil.json").read_text(encoding="utf8"))
        self.assertEqual(catalog["associations"][0]["reference"]["local_id"], "bench7")
        saved = Project.read(out.parent / "project.json")
        run = saved.rows("living_runs")["run:winner"]
        self.assertEqual(run["steps"], result.steps)
        self.assertEqual([check["min"] for check in run["expect"]], [2, 1, 0])
        result.reports.clear()
        with self.assertRaises(ValueError):
            result.publish(self.folder / "bad", "run:bad", watch=["quality:notice"])
        self.assertFalse((self.folder / "bad").exists())

    def test_generated_value_types(self):
        kinds = dict(cost="fixed", tag="symbol", items="list", context="map")
        self.project.source["world_actions"].append(
            dict(id="trade", inputs=list(kinds), parameter_types=kinds))
        trade = self.generate(self.project, "exchange").actions.trade
        values = dict(cost=125, tag="item:grain", items=["bag"], context={"count": 1})
        self.assertEqual(trade(**values).params, values)
        for key, invalid in [("cost", True), ("cost", 1.25), ("tag", 1),
                             ("items", {}), ("context", []), ("context", {1: 2})]:
            with self.subTest(key=key), self.assertRaises(TypeError):
                trade(**{**values, key: invalid})
        with self.assertRaises(OverflowError):
            trade(**dict(values, cost=2**63))

    def test_generation(self):
        market = Project.read(EXAMPLES / "market/project.json")
        for key in ("class", "a:b", "a-b", "7'\n#"):
            market.source["world_actions"].append(dict(id=key, inputs=["from"], parameter_types={"from": "int"}))
        module = self.generate(market, "market")
        market.generate(self.folder / "again.py")
        self.assertEqual((self.folder / "market.py").read_bytes(), (self.folder / "again.py").read_bytes())
        self.assertNotEqual(module.NAMES["actions"]["a:b"], module.NAMES["actions"]["a-b"])
        with self.assertRaises(TypeError):
            module.actions.class_(from_=True)
        self.assertEqual(module.actions.class_(from_=1).params, {"from": 1})
        market.source["world_actions"].pop()
        with self.assertRaises(ValueError):
            module.verify(market)
        with self.assertRaises(ValueError):
            Experiment(market).at(2, module.actions.class_(from_=1))

    def test_typed_and_reusable(self):
        module = self.generate(self.project, "quality")
        office = module.resources.office_quality.bind(self.project)
        self.assertIs(office.cleared, True)
        office.cleared = False
        self.assertIs(self.project.entities[office.id].attrs.cleared, False)
        with self.assertRaises(TypeError):
            office.cleared = 3
        copy = self.project.edit()
        copy.source["graphs"] = []
        copy.add("graphs", self.project.graphs["quality:review"])
        graph = self.project.graphs["quality:review"]
        self.assertEqual(copy.source["graphs"], [graph.source])
        copy.graphs[graph.id].source["label"] = "Changed"
        self.assertNotEqual(graph.source["label"], "Changed")
        with self.assertRaises(ValueError):
            copy.add("graphs", self.project.graphs["quality:review"])

    def test_intent_round_trip(self):
        p = self.project.edit()
        for section, create in (("entities", p.world.declare), ("world_actions", p.world.permits),
                                ("actions", p.actor.plans), ("goals", p.actor.pursues),
                                ("graphs", p.story.declare)):
            rows = p.source.pop(section)
            for row in rows:
                if section == "graphs":
                    triggers = row.pop("activation_triggers")
                create(**row)
                if section == "graphs":
                    for trigger in triggers:
                        p.story.when(trigger["event_type"]).opens(row["id"], id=trigger["id"])
        self.assertEqual(p.source, self.project.source)
        p.asset.represents(Reference("art", "placement", "bench7"), "quality:inspection", scope="quality:assets")
        api = self.generate(p, "quality")
        self.assertEqual(api.explain().to_dict(), p.explain().to_dict())
        self.assertEqual(len(api.explain("quality:notice").entries), 2)
        self.assertIn("entities/office:quality.cleared", str(api.explain("world_actions/quality:notice")))
        self.assertIn("world_actions/quality:notice", str(api.explain("quality:issue")))
        self.assertIn("event quality:return", str(api.explain("quality:review")))
        self.assertIn("world_actions/quality:test", str(api.explain("action:test")))
        self.assertIn("society/setup:controller", str(api.explain("agent:controller")))
        self.assertNotIn("bench7", str(api.explain("SIGIL")))
        dist = p.export(self.folder / "guided")
        manifest = json.loads((dist / "blackaxiom.manifest.json").read_text(encoding="utf8"))
        for key, owner in [("goal:test", "ANIMUS"), ("quality:issue", "OMEN"),
                           ("world_actions/quality:notice", "EDICT"), ("quality:inspection", "SIGIL"),
                           ("predicates/risk", "NEXUS")]:
            entry, = api.explain(key).entries
            self.assertEqual(entry.owner, owner)
            self.assertIn(entry.artifact, manifest["definitions"])
            self.assertIn(entry.id, (dist / entry.artifact).read_text(encoding="utf8"))
        draft = api.author(p)
        draft.actor.believes("agent:controller", "agent.ready", False)
        self.assertNotEqual(draft.source, p.source)
        with self.assertRaises(ValueError):
            api.author(draft)

    def test_guidance_and_enforcement(self):
        p = self.project
        with self.assertRaisesRegex(ValueError, "world_actions"):
            p.add("actions", p.world_actions["quality:notice"])
        with self.assertRaisesRegex(ValueError, "decision_profiles"):
            p.actor.pursues("goal:bad", wants={}, provider="oracle")
        self.assertNotIn("goal:bad", p.rows("goals"))
        goal = p.actor.pursues("goal:other", wants={"agent.ready": True})
        with self.assertRaisesRegex(ValueError, "goals"):
            p.add("graphs", goal)
        p.actor.needs("need:test", rate_per_tick=1, threshold=5)
        p.actor.decides("profile:test", agent="agent:controller", plan={"provider": "host:plan", "budget": 5})
        profile, = p.explain("profile:test").entries
        self.assertEqual(profile.owner, "ANIMUS")
        self.assertIn("goal → reference", profile.dependencies)
        self.assertIn("plan → host:plan", profile.dependencies)
        self.assertTrue(profile.warnings)
        self.assertIn("ORACLE is optional", profile.why)
        p.rows("goals")["goal:test"]["performs"] = {}
        self.assertIn("actor.plans", str(p.explain("goal:test")))
        p.source["modules"]["narrative"] = False
        self.assertIn("disabled", str(p.explain("OMEN")))
        with self.assertRaises(KeyError):
            p.explain("undeclared")
