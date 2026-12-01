"""The editor's data contract (skf.web.project) and its local API (skf.web.server).

Skipped when the optional UI dependencies (ruamel.yaml, fastapi, httpx) are missing.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import stat
import tempfile
import threading
import unittest
from pathlib import Path

from tests import ROOT

try:
    import ruamel.yaml  # noqa: F401
    from skf.web import project
except ImportError:  # pragma: no cover - optional dependency
    project = None

try:
    from fastapi.testclient import TestClient
    from skf.web import server
except (ImportError, RuntimeError):  # pragma: no cover - optional dependency
    TestClient = None
    server = None

from skf.generator.parser import read_lab_text

CONFIGS = ROOT / "configs"
FEATURE_LABS = ROOT / "tests" / "labs"


def all_labs() -> list[Path]:
    return sorted(CONFIGS.glob("*.yml")) + sorted(FEATURE_LABS.glob("*.yml"))


def small_document() -> dict:
    """client - r1 - server, the example in the UI proposal."""
    return {
        "version": 1,
        "revision": 1,
        "lab": {"name": "ui_small", "description": "drawn in the editor"},
        "addressing": {},
        "networks": [
            {"id": "a", "name": "lan_a", "kind": "lan", "subnet": "10.0.1.0/24", "capture": False},
            {"id": "b", "name": "lan_b", "kind": "lan", "subnet": "10.0.2.0/24", "capture": False},
        ],
        "nodes": [
            {"id": "c", "name": "client", "type": "host", "ports": [{"id": "c0", "network": "a", "ip": "auto"}]},
            {"id": "r", "name": "r1", "type": "router", "ports": [
                {"id": "r0", "network": "a", "ip": "10.0.1.1/24"},
                {"id": "r1", "network": "b", "ip": "10.0.2.1/24"},
            ]},
            {"id": "s", "name": "server", "type": "host", "ports": [{"id": "s0", "network": "b", "ip": "auto"}]},
        ],
        "layout": {"nodes": {"c": {"x": 0, "y": 0}, "r": {"x": 200, "y": 0}, "s": {"x": 400, "y": 0}},
                   "networks": {"a": {"x": 100, "y": 0}, "b": {"x": 300, "y": 0}}},
    }


@unittest.skipIf(project is None, "ruamel.yaml is not installed")
class ProjectTest(unittest.TestCase):
    def test_every_lab_round_trips(self):
        for path in all_labs():
            with self.subTest(lab=path.name):
                text = path.read_text(encoding="utf-8")
                config = project.load_yaml(text)
                document = project.config_to_document(config)
                again, _ = project.document_to_config(document)
                self.assertEqual(json.loads(json.dumps(again)), config)

    def test_unchanged_file_is_kept_byte_for_byte(self):
        for path in all_labs():
            with self.subTest(lab=path.name):
                text = path.read_text(encoding="utf-8")
                config, _ = project.document_to_config(project.config_to_document(project.load_yaml(text)))
                self.assertEqual(project.render_yaml(config, text), text)

    def test_comments_survive_a_rename_and_an_edit(self):
        text = (CONFIGS / "client-router-server.yml").read_text(encoding="utf-8")
        document = project.config_to_document(project.load_yaml(text))
        router = next(node for node in document["nodes"] if node["type"] == "router")
        old_name = router["name"]
        router["name"] = "edge"
        config, _ = project.document_to_config(document)
        rendered = project.render_yaml(config, text)
        comments = [line.strip() for line in text.splitlines() if line.strip().startswith("#")]
        for comment in comments:
            self.assertIn(comment, rendered)
        self.assertIn("edge:", rendered)
        self.assertNotIn(f"  {old_name}:", rendered)
        self.assertEqual(project.load_yaml(rendered), json.loads(json.dumps(config)))

    def test_document_is_valid_for_the_generator(self):
        config, _ = project.document_to_config(small_document())
        lab, report = read_lab_text(project.render_yaml(config), Path("ui_small.yml"))
        self.assertTrue(report.valid, report.issues)
        client = lab.nodes["client"]
        self.assertEqual(str(client.interfaces[0].ip), "10.0.1.10/24")
        self.assertEqual(str(client.gateway), "10.0.1.1")

    def test_routing_refers_to_ids(self):
        document = small_document()
        router = document["nodes"][1]
        router["ospf"] = {"router_id": "1.1.1.1", "areas": [{"id": "0.0.0.0", "type": "normal", "networks": ["a", "b"]}]}
        document["networks"][0]["name"] = "renamed"
        config, _ = project.document_to_config(document)
        self.assertEqual(config["nodes"]["r1"]["ospf"]["areas"][0]["networks"], ["renamed", "lan_b"])

    def test_bad_documents_are_rejected(self):
        broken = small_document()
        broken["nodes"][0]["ports"][0]["network"] = "nowhere"
        with self.assertRaises(project.DocumentError):
            project.document_to_config(broken)
        repeated = small_document()
        repeated["nodes"][1]["id"] = "c"
        with self.assertRaises(project.DocumentError):
            project.document_to_config(repeated)
        with self.assertRaises(project.DocumentError):
            project.project_file(Path("configs"), "../etc/passwd")

    def test_reopening_lays_out_automatically(self):
        # Only the YAML is saved: a reopened lab gets ids from names and an automatic layout.
        config, _ = project.document_to_config(small_document())
        reopened = project.config_to_document(config)
        self.assertEqual([node["id"] for node in reopened["nodes"]], ["n:client", "n:r1", "n:server"])
        self.assertEqual(set(reopened["layout"]["nodes"]), {"n:client", "n:r1", "n:server"})

    def test_auto_layout_places_everything(self):
        for path in all_labs():
            with self.subTest(lab=path.name):
                document = project.config_to_document(project.load_yaml(path.read_text(encoding="utf-8")))
                for node in document["nodes"]:
                    self.assertIn(node["id"], document["layout"]["nodes"])
                for network in document["networks"]:
                    if network["kind"] == "lan":
                        self.assertIn(network["id"], document["layout"]["networks"])

    def test_diagnostics_point_at_document_elements(self):
        document = small_document()
        document["nodes"][1]["ports"][1]["ip"] = "10.0.1.9/24"  # r1 port on lan_b, address of lan_a
        config, ids = project.document_to_config(document)
        _, report = read_lab_text(project.render_yaml(config), Path("ui_small.yml"))
        self.assertFalse(report.valid)
        targets = [project.locate(issue.path, ids) for issue in report.issues]
        port_ids = {port["id"] for node in document["nodes"] for port in node["ports"]}
        self.assertTrue(any(t["kind"] == "port" and t["id"] in port_ids for t in targets), targets)

    # -- switches -----------------------------------------------------------------

    @staticmethod
    def switch_document() -> dict:
        """sw1 with pc1, pc2 and r1; r1 runs OSPF on the switch's network (referred to by the switch id)."""
        return {
            "version": 1,
            "revision": 1,
            "lab": {"name": "ui_switch"},
            "addressing": {},
            "networks": [{"id": "b", "name": "lan_b", "kind": "lan", "subnet": "10.0.2.0/24", "capture": False}],
            "nodes": [
                {"id": "s", "name": "sw1", "type": "switch", "subnet": "10.0.1.0/24", "ports": [
                    {"id": "s0", "connect": "p1"}, {"id": "s1", "connect": "p2"}, {"id": "s2", "connect": "r"}]},
                {"id": "p1", "name": "pc1", "type": "host", "ports": [{"id": "a0", "switch": "s", "ip": "auto"}]},
                {"id": "p2", "name": "pc2", "type": "host", "ports": [{"id": "b0", "switch": "s", "ip": "auto"}]},
                {"id": "r", "name": "r1", "type": "router", "ports": [
                    {"id": "r0", "switch": "s", "ip": "auto"}, {"id": "r1", "network": "b", "ip": "auto"}],
                 "ospf": {"router_id": "1.1.1.1", "areas": [{"id": 0, "type": None, "networks": ["s", "b"]}]}},
                {"id": "h", "name": "srv", "type": "host", "ports": [{"id": "h0", "network": "b", "ip": "auto"}]},
            ],
            "layout": {"nodes": {}, "networks": {}},
        }

    def test_switch_document_becomes_a_valid_lab(self):
        config, ids = project.document_to_config(self.switch_document())
        self.assertEqual(config["nodes"]["sw1"], {"type": "switch", "ports": [{"connect": "pc1"}, {"connect": "pc2"}, {"connect": "r1"}]})
        self.assertEqual(config["nodes"]["pc1"]["interfaces"], [{"switch": "sw1", "ip": "auto"}])
        self.assertEqual(config["addressing"]["subnets"]["sw1"], "10.0.1.0/24")
        self.assertEqual(config["nodes"]["r1"]["ospf"]["areas"][0]["networks"], ["sw1", "lan_b"])
        lab, report = read_lab_text(project.render_yaml(config), Path("ui_switch.yml"))
        self.assertTrue(report.valid, report.issues)
        self.assertEqual(str(lab.nodes["pc1"].interfaces[0].ip), "10.0.1.10/24")
        self.assertEqual(str(lab.nodes["pc1"].gateway), "10.0.1.1")
        self.assertEqual(lab.nodes["pc1"].interfaces[0].domain, "sw1_eth0")

    def test_renaming_a_switch_renames_its_references(self):
        document = self.switch_document()
        document["nodes"][0]["name"] = "core"
        config, _ = project.document_to_config(document)
        self.assertIn("core", config["addressing"]["subnets"])
        self.assertEqual(config["nodes"]["pc2"]["interfaces"][0]["switch"], "core")
        self.assertEqual(config["nodes"]["r1"]["ospf"]["areas"][0]["networks"], ["core", "lan_b"])

    def test_switch_lab_opens_with_ids(self):
        text = (FEATURE_LABS / "switches.yml").read_text(encoding="utf-8")
        document = project.open_config(project.load_yaml(text))
        nodes = {node["name"]: node for node in document["nodes"]}
        self.assertEqual(nodes["sw2"]["subnet"], "10.0.1.0/24")  # declared under the second switch
        self.assertEqual(nodes["sw1"]["ports"][3]["connect"], nodes["sw2"]["id"])
        self.assertEqual(nodes["pc3"]["ports"][0]["switch"], nodes["sw2"]["id"])
        self.assertEqual(nodes["r2"]["ospf"]["areas"][0]["networks"][0], nodes["sw2"]["id"])
        self.assertNotIn("sw2", [network["name"] for network in document["networks"]])

    def test_switch_port_diagnostics_point_at_the_port(self):
        document = self.switch_document()
        document["nodes"][0]["ports"].append({"id": "s3", "connect": "p1"})  # a second cable to pc1, without its interface
        config, ids = project.document_to_config(document)
        _, report = read_lab_text(project.render_yaml(config), Path("ui_switch.yml"))
        self.assertFalse(report.valid)
        target = project.locate(report.issues[0].path, ids)
        self.assertEqual((target["kind"], target["node"], target["id"]), ("port", "s", "s0"))

    # -- review fixes: the editor never loses or hides anything ------------------

    def test_repeated_names_are_errors_not_losses(self):
        for collection, index in (("nodes", 2), ("networks", 1)):
            with self.subTest(collection=collection):
                document = small_document()
                first = document[collection][0]
                document[collection][index]["name"] = first["name"]
                issues = project.naming_issues(document)
                self.assertEqual({issue["target"]["id"] for issue in issues}, {first["id"], document[collection][index]["id"]})
                self.assertTrue(all(issue["target"]["field"] == "name" for issue in issues))
                with self.assertRaises(project.DocumentError):
                    project.document_to_config(document)

    def test_opening_never_changes_what_the_generator_says(self):
        # Every rule fixture is either refused or written back with the same diagnostics.
        for path in sorted((ROOT / "tests" / "rules").glob("*.yml")):
            text = path.read_text(encoding="utf-8")
            try:
                document = project.open_config(project.load_yaml(text))
            except Exception:  # noqa: BLE001 - not valid YAML, or refused: nothing to compare
                continue
            with self.subTest(rule=path.name):
                config, _ = project.document_to_config(document)
                _, before = read_lab_text(text, path)
                _, after = read_lab_text(project.render_yaml(config, text), path)
                self.assertEqual(sorted(i.message for i in before.issues), sorted(i.message for i in after.issues))

    def test_unknown_keys_and_missing_references_are_kept(self):
        text = (
            "lab: {name: x, colour: red}\n"
            "foo: bar\n"
            "addressing: {subnets: {a: 10.0.0.0/24}, pool: 10.9.0.0/16}\n"
            "nodes:\n"
            "  r1:\n"
            "    type: router\n"
            "    gatway: 1.2.3.4\n"
            "    interfaces: [{network: a, ip: 10.0.0.1/24, mtu: 9000}]\n"
            "    ospf: {router_id: 1.1.1.1, areas: [{id: 0, networks: [a, ghost_net], cost: 5}], hello: 3}\n"
            "    rip: {networks: [nowhere]}\n"
            "    bgp: {asn: 1, router_id: 1.1.1.1, neighbors: [ghost], networks: [a], timers: fast}\n"
        )
        config = project.load_yaml(text)
        written, _ = project.document_to_config(project.open_config(config))
        self.assertEqual(json.loads(json.dumps(written)), config)
        _, before = read_lab_text(text, Path("x.yml"))
        _, after = read_lab_text(project.render_yaml(written), Path("x.yml"))
        self.assertFalse(after.valid)
        self.assertEqual(sorted(i.message for i in before.issues), sorted(i.message for i in after.issues))
        # Once the unknown keys are gone, the missing references are still there to be reported.
        clean = text.replace("    gatway: 1.2.3.4\n", "").replace(", mtu: 9000", "").replace(", cost: 5", "")
        clean = clean.replace(", hello: 3", "").replace(", timers: fast", "").replace("foo: bar\n", "")
        clean = clean.replace(", colour: red", "").replace(", pool: 10.9.0.0/16", "")
        written, _ = project.document_to_config(project.open_config(project.load_yaml(clean)))
        _, report = read_lab_text(project.render_yaml(written), Path("x.yml"))
        messages = " ".join(issue.message for issue in report.issues)
        for missing in ("ghost", "ghost_net", "nowhere"):
            self.assertIn(missing, messages)

    def test_explicit_defaults_and_capture_order_are_kept(self):
        config = project.load_yaml(
            "lab: {name: x}\n"
            "capture: {networks: [b, a]}\n"
            "nodes:\n"
            "  h: {type: host, interfaces: [{network: a, ip: 10.0.0.2/24}, {network: b, ip: 10.0.1.2/24}]}\n"
            "  r:\n"
            "    type: router\n"
            "    interfaces: [{network: a, ip: 10.0.0.1/24}]\n"
            "    ospf: {router_id: 1.1.1.1, areas: [{id: 0, type: normal, networks: [a]}]}\n"
        )
        written, _ = project.document_to_config(project.open_config(config))
        self.assertEqual(json.loads(json.dumps(written)), config)

    def test_files_the_editor_cannot_draw_are_refused(self):
        for text in ("nodes: [oops]", "nodes: {r1: {interfaces: oops}}", "nodes: {r1: {interfaces: [], ospf: x}}",
                     "lab: just text", "nodes: {r1: {type: switch, interfaces: []}}", "- a list"):
            with self.subTest(text=text), self.assertRaises(project.NotRepresentable):
                project.open_config(project.load_yaml(text))

    def test_malformed_documents_are_rejected(self):
        changes = [
            lambda d: d["nodes"][1].__setitem__("ospf", "x"),
            lambda d: d["nodes"][1].__setitem__("ospf", {"areas": [{"networks": "a"}]}),
            lambda d: d["nodes"][1].__setitem__("bgp", {"neighbors": "c"}),
            lambda d: d["nodes"][1].__setitem__("rip", {"networks": ["nope"]}),
            lambda d: d["nodes"][0].__setitem__("ports", "eth0"),
            lambda d: d["networks"][0].__setitem__("subnet", 5),
            lambda d: d.__setitem__("extra", {"top": "x"}),
        ]
        for index, change in enumerate(changes):
            with self.subTest(change=index):
                document = small_document()
                change(document)
                with self.assertRaises(project.DocumentError):
                    project.document_to_config(document)

    def test_symbolic_links_are_refused(self):
        tmp = Path(tempfile.mkdtemp(prefix="skf-links-"))
        try:
            workspace, outside = tmp / "configs", tmp / "outside.yml"
            workspace.mkdir()
            outside.write_text("lab: {name: outside}\n")
            (workspace / "linked.yml").symlink_to(outside)
            (workspace / "folder.yml").mkdir()
            for name in ("linked", "folder"):
                with self.subTest(name=name), self.assertRaises(project.DocumentError):
                    project.project_file(workspace, name)
            self.assertEqual(project.project_file(workspace, "new"), workspace.resolve() / "new.yml")
        finally:
            shutil.rmtree(tmp)

    def test_atomic_write_keeps_permissions_and_leaves_nothing_behind(self):
        tmp = Path(tempfile.mkdtemp(prefix="skf-write-"))
        try:
            target = tmp / "lab.yml"
            target.write_text("old\n")
            os.chmod(target, 0o640)
            project.write_atomically(target, "new\n")
            self.assertEqual(target.read_text(), "new\n")
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o640)
            self.assertEqual(sorted(p.name for p in tmp.iterdir()), ["lab.yml"])
        finally:
            shutil.rmtree(tmp)


@unittest.skipIf(server is None or TestClient is None, "fastapi/httpx are not installed")
class ServerTest(unittest.TestCase):
    TOKEN = "test-token"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="skf-web-"))
        self.workspace = self.tmp / "configs"
        self.labs = self.tmp / "labs"
        self.workspace.mkdir()
        shutil.copy(CONFIGS / "client-router-server.yml", self.workspace / "client-router-server.yml")
        shutil.copytree(CONFIGS / "server", self.workspace / "server")
        app = server.create_app(self.workspace, self.labs, token=self.TOKEN, allowed_hosts=("testserver",))
        self.client = TestClient(app)
        self.headers = {server.TOKEN_HEADER: self.TOKEN}

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def api(self, method: str, url: str, **kwargs):
        headers = {**self.headers, **kwargs.pop("headers", {})}
        return self.client.request(method, url, headers=headers, **kwargs)

    def test_token_host_and_origin_are_checked(self):
        self.assertEqual(self.client.get("/api/schema").status_code, 401)
        self.assertEqual(self.api("GET", "/api/schema", headers={server.TOKEN_HEADER: "wrong"}).status_code, 401)
        self.assertEqual(self.api("GET", "/api/schema", headers={"host": "evil.example"}).status_code, 421)
        self.assertEqual(self.api("GET", "/api/schema", headers={"origin": "http://evil.example"}).status_code, 403)
        self.assertEqual(self.api("GET", "/api/schema", headers={"origin": "http://testserver"}).status_code, 200)

    def test_schema(self):
        schema = self.api("GET", "/api/schema").json()
        self.assertEqual(set(schema["node_types"]), {"host", "router", "switch"})
        self.assertIn("totally_stub", schema["area_types"])

    def test_list_and_open(self):
        listed = self.api("GET", "/api/projects").json()
        self.assertEqual([p["name"] for p in listed["projects"]], ["client-router-server"])
        opened = self.api("GET", "/api/projects/client-router-server").json()
        self.assertEqual(opened["document"]["lab"]["name"], "client-router-server")
        self.assertEqual(self.api("GET", "/api/projects/missing").status_code, 404)
        self.assertEqual(self.api("GET", "/api/projects/..%2Fsecret").status_code, 404)

    def test_validate_reports_derived_addresses_and_targets(self):
        document = small_document()
        result = self.api("POST", "/api/validate", json={"document": document}).json()
        self.assertTrue(result["valid"])
        self.assertEqual(result["revision"], 1)
        self.assertEqual(result["derived"]["ports"]["c0"], "10.0.1.10/24")
        self.assertEqual(result["derived"]["gateways"]["s"], {"ip": "10.0.2.1", "derived": True})
        self.assertIn("client:", result["yaml"])

        document["nodes"][0]["name"] = "bad name"
        result = self.api("POST", "/api/validate", json={"document": document}).json()
        self.assertFalse(result["valid"])
        self.assertTrue(result["issues"])
        self.assertEqual(self.api("POST", "/api/validate", json={"document": {"version": 99}}).status_code, 400)

    def test_save_writes_only_the_lab(self):
        document = small_document()
        saved = self.api("PUT", "/api/projects/ui_small", json={"document": document})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(sorted(p.name for p in self.workspace.glob("ui_small*")), ["ui_small.yml"])
        opened = self.api("GET", "/api/projects/ui_small").json()
        self.assertEqual(opened["base"], saved.json()["base"])
        self.assertEqual([n["name"] for n in opened["document"]["nodes"]], ["client", "r1", "server"])

        # Saving over an existing file needs the base it was opened with.
        self.assertEqual(self.api("PUT", "/api/projects/ui_small", json={"document": document}).status_code, 409)
        (self.workspace / "ui_small.yml").write_text((self.workspace / "ui_small.yml").read_text() + "# edited\n")
        conflict = self.api("PUT", "/api/projects/ui_small", json={"document": document, "base": opened["base"]})
        self.assertEqual(conflict.status_code, 409)

    def test_save_keeps_comments_of_the_file(self):
        opened = self.api("GET", "/api/projects/client-router-server").json()
        document = opened["document"]
        document["lab"]["description"] = "changed from the editor"
        saved = self.api("PUT", "/api/projects/client-router-server", json={"document": document, "base": opened["base"]})
        self.assertEqual(saved.status_code, 200, saved.text)
        original = (CONFIGS / "client-router-server.yml").read_text(encoding="utf-8")
        written = (self.workspace / "client-router-server.yml").read_text(encoding="utf-8")
        for line in original.splitlines():
            if line.strip().startswith("#"):
                self.assertIn(line.strip(), written)
        self.assertIn("changed from the editor", written)

    def test_invalid_documents_are_not_saved(self):
        document = small_document()
        document["nodes"][1]["ports"][1]["ip"] = "10.0.1.9/24"
        answer = self.api("PUT", "/api/projects/ui_small", json={"document": document})
        self.assertEqual(answer.status_code, 422)
        self.assertFalse((self.workspace / "ui_small.yml").exists())

    def test_generate_writes_the_same_lab_as_the_cli(self):
        from skf.generator.gen_lab import write_lab

        answer = self.api("POST", "/api/generate", json={"document": small_document()})
        self.assertEqual(answer.status_code, 200, answer.text)
        self.assertEqual(answer.json()["lab"], "ui_small")
        ui_lab = self.labs / "ui_small"

        config, _ = project.document_to_config(small_document())
        lab, _ = read_lab_text(project.render_yaml(config), self.workspace / "ui_small.yml")
        cli_dir = self.tmp / "cli"
        write_lab(lab, cli_dir, False, list(lab.capture), None)
        ui_files = sorted(p.relative_to(ui_lab) for p in ui_lab.rglob("*") if p.is_file())
        cli_files = sorted(p.relative_to(cli_dir / "ui_small") for p in (cli_dir / "ui_small").rglob("*") if p.is_file())
        self.assertEqual(ui_files, cli_files)
        for relative in ui_files:
            self.assertEqual((ui_lab / relative).read_bytes(), (cli_dir / "ui_small" / relative).read_bytes(), relative)

        self.assertEqual(self.api("POST", "/api/generate", json={"document": small_document()}).status_code, 409)
        again = self.api("POST", "/api/generate", json={"document": small_document(), "overwrite": True})
        self.assertEqual(again.status_code, 200)

        broken = copy.deepcopy(small_document())
        broken["nodes"][1]["ports"][1]["ip"] = "10.0.1.9/24"
        self.assertEqual(self.api("POST", "/api/generate", json={"document": broken}).status_code, 422)

    def test_index_without_build_and_with_token(self):
        page = self.client.get("/")
        self.assertIn(page.status_code, (200, 503))
        if page.status_code == 200:
            self.assertIn(self.TOKEN, page.text)
            self.assertNotIn("__SKF_TOKEN__", page.text)

    # -- review fixes -----------------------------------------------------------------

    def test_repeated_names_are_reported_and_block_writing(self):
        document = small_document()
        document["nodes"][2]["name"] = "client"
        result = self.api("POST", "/api/validate", json={"document": document}).json()
        self.assertFalse(result["valid"])
        self.assertEqual({issue["target"]["id"] for issue in result["issues"]}, {"c", "s"})
        self.assertEqual(self.api("POST", "/api/export", json={"document": document}).status_code, 422)
        self.assertEqual(self.api("PUT", "/api/projects/dup", json={"document": document}).status_code, 422)
        self.assertEqual(self.api("POST", "/api/generate", json={"document": document}).status_code, 422)
        self.assertFalse((self.workspace / "dup.yml").exists())
        self.assertFalse(self.labs.exists() and any(self.labs.iterdir()))

    def test_unopenable_files_get_a_422_with_diagnostics(self):
        (self.workspace / "broken.yml").write_text("lab: {name: broken}\nnodes: [oops]\n")
        answer = self.api("GET", "/api/projects/broken")
        self.assertEqual(answer.status_code, 422)
        detail = answer.json()["detail"]
        self.assertEqual(detail["reason"], "not-representable")
        self.assertTrue(detail["issues"])

    def test_malformed_documents_are_a_400(self):
        document = small_document()
        document["nodes"][1]["ospf"] = "x"
        for method, url in (("POST", "/api/validate"), ("POST", "/api/export"), ("PUT", "/api/projects/bad"),
                            ("POST", "/api/generate")):
            with self.subTest(url=url):
                self.assertEqual(self.api(method, url, json={"document": document}).status_code, 400)

    def test_saving_does_not_follow_symbolic_links(self):
        outside = self.tmp / "outside.yml"
        outside.write_text("lab: {name: outside}\n")
        (self.workspace / "linked.yml").symlink_to(outside)
        answer = self.api("PUT", "/api/projects/linked", json={"document": small_document(), "overwrite": True})
        self.assertEqual(answer.status_code, 400)
        self.assertEqual(outside.read_text(), "lab: {name: outside}\n")

    def test_concurrent_saves_from_the_same_version_conflict(self):
        first = self.api("PUT", "/api/projects/race", json={"document": small_document()})
        base = first.json()["base"]
        answers: list[int] = []

        def save(description: str) -> None:
            document = small_document()
            document["lab"]["description"] = description
            client = TestClient(self.client.app)
            answer = client.put("/api/projects/race", headers=self.headers, json={"document": document, "base": base})
            answers.append(answer.status_code)

        threads = [threading.Thread(target=save, args=(f"writer {index}",)) for index in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(answers), [200] + [409] * 5)
        leftovers = [p.name for p in self.workspace.iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
